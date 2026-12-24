"""X through twscrape. The only module that knows twscrape exists."""
from contextlib import aclosing
from datetime import datetime, timezone
from pathlib import Path

import twscrape.api
from twscrape import API, NoAccountError
from twscrape.models import parse_tweet, parse_tweets, parse_user, parse_users
from twscrape.queue_client import AbortReqError, QueueClient, XClIdGenStore

from ..domain.errors import CollectionStopped, SessionUnavailable
from ..domain.model import Page, SessionInfo


class GatedQueueClient(QueueClient):
    """Every request twscrape makes goes through `req`, so this is where pacing lives.

    Counting pages from the outside would miss empty pages and profile lookups.
    """

    async def req(self, method, url, params=None):
        if gate := getattr(self.pool, "gate", None):
            await gate(self.queue)
        return await super().req(method, url, params)


twscrape.api.QueueClient = GatedQueueClient


def _profile(user) -> dict:
    return {"id": user.id, "username": user.username, "name": user.displayname, "bio": user.rawDescription,
            "followers": user.followersCount, "following": user.friendsCount, "tweets": user.statusesCount,
            "created": str(user.created), "protected": bool(user.protected), "location": user.location}


class TwscrapeGateway:
    """Implements both `XGateway` and `SessionStore`, since twscrape owns the cookie file."""

    def __init__(self, credentials: Path):
        self.api = API(str(credentials), raise_when_no_account=True)
        self.pool = self.api.pool
        self.active: str | None = None

    def use_gate(self, gate):
        self.pool.gate = gate

    def set_rate_limit_wait(self, minutes: int):
        self.pool._wait_timeout = minutes * 60 or None

    # accounts: many may be saved, but only one is ever active, so twscrape cannot rotate them

    async def info(self, username: str) -> SessionInfo | None:
        account = await self.pool.get_account(username)
        if not account:
            return None
        locked = [x for x in account.locks.values() if x > datetime.now(timezone.utc)]
        return SessionInfo(account.username, bool(account.active), account.error_msg or "",
                           max(locked).isoformat(timespec="seconds") if locked else None)

    async def save(self, username: str, auth_token: str, ct0: str):
        await self.pool.add_account_cookies(username, f"auth_token={auth_token}; ct0={ct0}")
        await self.pool.set_active(username, False)
        XClIdGenStore.items.pop(username, None)

    async def activate(self, username: str | None):
        for account in await self.pool.get_all():
            await self.pool.set_active(account.username, account.username == username)
        self.active = username

    async def delete(self, username: str):
        await self.pool.delete_accounts(username)
        XClIdGenStore.items.pop(username, None)

    # requests

    async def _explain(self, error: Exception) -> CollectionStopped:
        if isinstance(error, NoAccountError):
            info = await self.info(self.active) if self.active else None
            code = "no_session" if not info else "rate_limit" if info.active else "session_invalid"
            return SessionUnavailable(code, info.error if info else "")
        return CollectionStopped("error", f"{type(error).__name__}: {error}"[:300])

    async def _pages(self, raw, parse, cursor_type="Bottom"):
        try:
            async with aclosing(raw) as responses:
                async for response in responses:
                    cursor = self.api._get_cursor(response.json(), cursor_type)
                    yield parse(response, cursor)
        except (NoAccountError, AbortReqError) as error:
            raise await self._explain(error) from error

    @staticmethod
    def _posts(response, cursor):
        return Page(posts=[x.dict() for x in parse_tweets(response)], cursor=cursor)

    @staticmethod
    def _start(cursor):
        return {"cursor": cursor} if cursor else None

    def search(self, query, cursor=None):
        return self._pages(self.api.search_raw(query, kv=self._start(cursor)), self._posts)

    def timeline(self, user_id, cursor=None):
        return self._pages(self.api.user_tweets_and_replies_raw(user_id, kv=self._start(cursor)), self._posts)

    def replies(self, post_id, cursor=None):
        def parse(response, next_cursor):
            found = parse_tweets(response, accept=lambda x: x.inReplyToTweetId == post_id)
            return Page(posts=[x.dict() for x in found], cursor=next_cursor)

        return self._pages(self.api.tweet_replies_raw(post_id, kv=self._start(cursor)), parse, "ShowMoreThreads")

    def following(self, user_id, cursor=None):
        def parse(response, next_cursor):
            return Page(profiles=[_profile(x) for x in parse_users(response)], cursor=next_cursor)

        return self._pages(self.api.following_raw(user_id, kv=self._start(cursor)), parse)

    async def _one(self, request, parse):
        try:
            response = await request
            return parse(response) if response is not None else None
        except (NoAccountError, AbortReqError) as error:
            raise await self._explain(error) from error

    async def post(self, post_id):
        found = await self._one(self.api.tweet_details_raw(post_id), lambda x: parse_tweet(x, post_id))
        return found.dict() if found else None

    async def profile(self, username):
        found = await self._one(self.api.user_by_login_raw(username), parse_user)
        return _profile(found) if found else None
