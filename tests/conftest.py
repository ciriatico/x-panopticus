import asyncio

import pytest

from x_panopticus.domain.labelling import Reply
from x_panopticus.domain.errors import SessionUnavailable
from x_panopticus.domain.model import Page, SessionInfo
from x_panopticus.infrastructure.llm.keys import FileKeyStore
from x_panopticus.infrastructure.sqlite.database import Database
from x_panopticus.main import Container


def make_post(id, username="ada", text="hello", date="2023-01-08 12:00:00+00:00", likes=10, **extra):
    return {"id": id, "user": {"id": 1, "username": username, "displayname": username.title()}, "date": date,
            "rawContent": text, "likeCount": likes, "retweetCount": 0, "replyCount": 0, "viewCount": None, **extra}


def make_profile(id, username, following=0, protected=False):
    return {"id": id, "username": username, "name": username, "bio": "", "followers": 1, "following": following,
            "tweets": 1, "created": "2020-01-01", "protected": protected, "location": ""}


class FakeX:
    """X as a dictionary: target -> list of pages. Every page fetched goes through the gate, as in the real one."""

    def __init__(self):
        self.pages, self.profiles, self.sent = {"news": [[make_post(1, "press")]]}, {}, []
        self.fail_after = None
        self.sessions, self.active, self.lost = {}, None, set()

    def use_gate(self, gate):
        self.gate = gate

    def set_rate_limit_wait(self, minutes):
        pass

    async def _request(self, what):
        await self.gate("Fake")
        if self.active in self.lost:
            raise SessionUnavailable("session_invalid", "(32) Could not authenticate you")
        if self.fail_after is not None and len(self.sent) >= self.fail_after:
            raise SessionUnavailable("rate_limit")
        self.sent.append(what)

    async def _stream(self, target, cursor, field="posts"):
        pages = self.pages.get(target, [])
        for i in range(int(cursor or 0), max(len(pages), 1)):
            await self._request(target if i == 0 else f"{target}#{i}")
            if i < len(pages):
                yield Page(**{field: pages[i]}, cursor=str(i + 1))

    def search(self, query, cursor=None):
        return self._stream(query, cursor)

    def timeline(self, user_id, cursor=None):
        return self._stream(user_id, cursor)

    def replies(self, post_id, cursor=None):
        return self._stream(post_id, cursor)

    def following(self, user_id, cursor=None):
        return self._stream(user_id, cursor, "profiles")

    async def post(self, post_id):
        await self._request(post_id)
        return self.pages.get(post_id)

    async def profile(self, username):
        await self._request(username)
        return self.profiles.get(username)

    async def info(self, username):
        return self.sessions.get(username)

    async def save(self, username, auth_token, ct0):
        self.sessions[username] = SessionInfo(username)

    async def activate(self, username):
        self.active = username

    async def delete(self, username):
        del self.sessions[username]


class FakeModel:
    """Labels by a word in the text. `wrong` maps a word in the text to the error raised for it."""
    at_once, suggested = 2, "fake-1"

    def __init__(self, local=True):
        self.local, self.seen, self.wrong, self.delay = local, [], {}, 0

    def price(self, model):
        return None if self.local else (4, 20)

    async def models(self):
        return ["fake-1", "fake-2"]

    async def answer(self, model, system, post, schema, effort):
        await asyncio.sleep(self.delay)
        self.seen.append(post)
        for word, error in self.wrong.items():
            if word in post:
                raise error
        attack = "attack" in post
        label = {"labels": ["attack"] if attack else []} if "labels" in schema["properties"] else {"label": "attack" if attack else "none"}
        return Reply({"rationale": "because of a word", "certainty": "clear" if attack else "doubtful", "needs_context": False, **label}, 100, 10, model)


class World:
    def __init__(self, db, folder, account="reader"):
        self.x = FakeX()
        self.local, self.hosted = FakeModel(), FakeModel(local=False)
        self.keys = FileKeyStore(folder / "llm.json")
        self.c = Container(db, self.x, self.x, self.keys, {"ollama": self.local, "claude": self.hosted})
        self.add_account(account)
        self.slept = []
        self.now = 0.0

        async def sleep(seconds):
            self.slept.append(round(seconds))
            self.now += seconds
            await asyncio.sleep(0)

        self.c.pacer.sleep, self.c.pacer.clock = sleep, lambda: self.now

    def add_account(self, name):
        asyncio.run(self.c.accounts.add(name, "a" * 40, "b" * 160))

    def add(self, kind="search", queue=True, **params):
        return self.c.job_service.create("job", kind, params, "study", "", queue)

    def drain(self):
        async def go():
            while await self.c.scheduler.run_next():
                pass
        asyncio.run(go())

    def job(self, id):
        return self.c.jobs.get(id)

    def states(self, id):
        return [x.state for x in self.c.jobs.steps(id)]


@pytest.fixture
def world(tmp_path):
    db = Database(tmp_path / "t.db")
    yield World(db, tmp_path)
    db.close()
