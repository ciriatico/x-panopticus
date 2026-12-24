"""The X accounts used for collecting: a list the person controls.

Only one is in use at a time and the app never switches by itself. When an account goes
down the queue stops and says so, and a person decides what comes next. An automatic
switch would carry on doing whatever took the first one down.
"""
import asyncio
import re
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime, timezone

from ..domain.errors import Conflict, DomainError, NotFound, SessionUnavailable
from ..domain.model import Account, AccountStatus
from ..domain.planning import usernames
from .ports import AccountRepository, SessionStore, SettingsRepository, XGateway

LOST_SESSION = ("session_invalid", "no_session")


class Accounts:
    def __init__(self, book: AccountRepository, sessions: SessionStore, x: XGateway, requeue: Callable[[str], None], settings: SettingsRepository):
        self.book, self.sessions, self.x, self.requeue, self.settings = book, sessions, x, requeue, settings
        self.lock = asyncio.Lock()  # held while an account is talking to X
        self._testing: str | None = None

    # used by the queue

    def current(self) -> Account | None:
        return next((x for x in self.book.list() if x.in_use), None)

    def speaking_as(self) -> str:
        """Who the next request belongs to."""
        return self._testing or (current.username if (current := self.current()) else "")

    async def prepare(self) -> bool:
        """Makes the account in use the only active one. False when there is none that works."""
        current = self.current()
        if not current or current.down_at or not await self.sessions.info(current.username):
            return False
        await self.sessions.activate(current.username)
        return True

    def mark_down(self, reason: str, username: str | None = None):
        if username := username or self.speaking_as():
            self.book.update(username, down_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), down_reason=reason[:300])

    # used by people

    async def overview(self) -> list[dict]:
        out = []
        for account in self.book.list():
            info = await self.sessions.info(account.username)
            limited = info.limited_until if info and not self.lock.locked() else None
            status = (AccountStatus.DOWN if account.down_at or not info else AccountStatus.LIMITED if limited
                      else AccountStatus.IN_USE if account.in_use else AccountStatus.READY)
            out.append({**asdict(account), "status": status, "limited_until": limited})
        return out

    async def add(self, username: str, auth_token: str, ct0: str) -> str:
        """Adds an account, or gives a known one fresh cookies."""
        names = usernames(username)
        if len(names) != 1:
            raise DomainError("bad_username", username)
        name, auth_token, ct0 = names[0], auth_token.strip(), ct0.strip()
        # Checked here because a wrong paste would otherwise only fail on X, looking like a lost account.
        if not re.fullmatch(r"[0-9a-fA-F]{20,100}", auth_token):
            raise DomainError("bad_auth_token")
        if not re.fullmatch(r"[0-9a-fA-F]{20,300}", ct0):
            raise DomainError("bad_ct0")
        self._not_while_collecting()
        known = next((x.username for x in self.book.list() if x.username.lower() == name.lower()), name)
        await self.sessions.save(known, auth_token, ct0)
        self.book.add(known)
        current = self.current()
        if not current or current.down_at or current.username == known:
            self._choose(known)
        return known

    async def use(self, username: str):
        account = self._get(username)
        self._not_while_collecting()
        if account.down_at:
            raise Conflict("account_down")
        self._choose(account.username)

    async def test(self, username: str) -> bool:
        """One request: the account looks up its own profile. Settles whether it is down."""
        account = self._get(username)
        self._not_while_collecting()
        async with self.lock:
            self._testing = account.username
            try:
                await self.sessions.activate(account.username)
                await self.x.profile(account.username)
            except SessionUnavailable as error:
                if error.code not in LOST_SESSION:
                    raise
                self.mark_down(error.detail, account.username)
                return False
            finally:
                self._testing = None
                await self.sessions.activate(None)
        self.book.update(account.username, down_at=None, down_reason="")
        return True

    def set_note(self, username: str, note: str):
        self.book.update(self._get(username).username, note=note.strip())

    async def delete(self, username: str):
        account = self._get(username)
        self._not_while_collecting()
        await self.sessions.delete(account.username)
        self.book.delete(account.username)

    def _choose(self, username: str):
        self.book.set_in_use(username)
        if self.settings.hold() in LOST_SESSION:
            # The person just dealt with it, so what stopped because of the account goes on.
            self.settings.set_hold("")
            for reason in LOST_SESSION:
                self.requeue(reason)

    def _get(self, username: str) -> Account:
        for account in self.book.list():
            if account.username.lower() == username.lower():
                return account
        raise NotFound("account_not_found", username)

    def _not_while_collecting(self):
        if self.lock.locked():
            raise Conflict("pause_first")
