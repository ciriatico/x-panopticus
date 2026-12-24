"""The real twscrape, with only its last step (sending to X) replaced."""
import asyncio
import json
import os

import pytest
import twscrape.api
from twscrape.queue_client import QueueClient

from x_panopticus.domain.errors import CollectionStopped, SessionUnavailable
from x_panopticus.infrastructure.twscrape_gateway import GatedQueueClient, TwscrapeGateway


class Response:
    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


def timeline(ids, cursor):
    user = {"__typename": "User", "rest_id": "7", "core": {"name": "Ada", "screen_name": "ada", "created_at": "Mon Jan 02 10:00:00 +0000 2017"},
            "legacy": {"name": "Ada", "screen_name": "ada", "created_at": "Mon Jan 02 10:00:00 +0000 2017", "description": "", "location": "",
                       "followers_count": 1, "friends_count": 2, "statuses_count": 3, "favourites_count": 0, "listed_count": 0,
                       "media_count": 0, "profile_image_url_https": "", "entities": {}}}
    entries = [{"entryId": f"tweet-{i}", "content": {"itemContent": {"tweet_results": {"result": {
        "__typename": "Tweet", "rest_id": str(i), "core": {"user_results": {"result": user}},
        "legacy": {"id_str": str(i), "user_id_str": "7", "created_at": "Sun Jan 08 12:00:00 +0000 2023", "full_text": f"post {i}",
                   "lang": "pt", "reply_count": 0, "retweet_count": 0, "favorite_count": 5, "quote_count": 0, "bookmark_count": 0,
                   "conversation_id_str": str(i), "entities": {}}}}}}} for i in ids]
    entries.append({"entryId": "cursor-bottom", "content": {"cursorType": "Bottom", "value": cursor}})
    return {"data": {"search": {"entries": entries}}}


@pytest.fixture
def gateway(tmp_path, monkeypatch):
    sent = []

    async def send(self, method, url, params=None):
        account = await self.pool.get_for_queue_or_wait(self.queue)
        await self.pool.unlock(account.username, self.queue)
        cursor = json.loads(params["variables"]).get("cursor")
        sent.append((account.username, cursor))
        ids = {None: [1, 2], "c1": [3]}.get(cursor, [])
        return Response(timeline(ids, {None: "c1"}.get(cursor, "end")))

    monkeypatch.setattr(QueueClient, "req", send)

    async def enter(self):
        return self

    monkeypatch.setattr(QueueClient, "__aenter__", enter)
    file = tmp_path / "session.db"
    file.touch(mode=0o600)
    g = TwscrapeGateway(file)
    g.sent = sent
    asyncio.run(g.save("one", "a" * 40, "b" * 160))
    asyncio.run(g.save("two", "a" * 40, "b" * 160))
    asyncio.run(g.activate("two"))
    return g


def test_every_request_passes_the_gate_and_resumes_from_a_cursor(gateway):
    gated = []

    async def gate(op):
        gated.append(op)

    gateway.use_gate(gate)

    async def read(cursor=None):
        return [([x["id"] for x in p.posts], p.cursor) async for p in gateway.search("q", cursor)]

    assert asyncio.run(read())[:2] == [([1, 2], "c1"), ([3], "end")]
    assert len(gated) == len(gateway.sent) and gated[0] == "SearchTimeline"
    assert {x[0] for x in gateway.sent} == {"two"}  # only the active account ever speaks
    assert asyncio.run(read("c1"))[0] == ([3], "end")
    assert twscrape.api.QueueClient is GatedQueueClient


def test_gate_can_stop_a_request(gateway):
    async def gate(op):
        raise CollectionStopped("budget")

    gateway.use_gate(gate)

    async def read():
        async for _ in gateway.search("q"):
            pass

    with pytest.raises(CollectionStopped):
        asyncio.run(read())
    assert gateway.sent == []


def test_lost_account_is_told_apart_from_rate_limit(gateway):
    async def read():
        async for _ in gateway.search("q"):
            pass

    asyncio.run(gateway.pool.lock_until("two", "SearchTimeline", 4102444800))
    with pytest.raises(SessionUnavailable) as limited:
        asyncio.run(read())
    assert limited.value.code == "rate_limit" and asyncio.run(gateway.info("two")).limited_until
    asyncio.run(gateway.pool.mark_inactive("two", "(32) Could not authenticate you"))
    with pytest.raises(SessionUnavailable) as lost:
        asyncio.run(read())
    assert lost.value.code == "session_invalid"


def test_telemetry_is_off():
    from twscrape import telemetry
    assert os.environ["TWS_TELEMETRY"] == "0" and telemetry._is_disabled()
