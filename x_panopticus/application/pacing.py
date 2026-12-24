"""The one door every request to X goes through."""
import asyncio
import time
from collections.abc import Callable

from ..domain.errors import CollectionStopped
from .ports import RequestLog, SettingsRepository


class Pacer:
    def __init__(self, settings: SettingsRepository, requests: RequestLog, account: Callable[[], str], sleep=asyncio.sleep, clock=time.monotonic):
        self.settings, self.requests, self.account = settings, requests, account
        self.sleep, self.clock = sleep, clock
        self.tally: Callable[[str, str], None] | None = None  # the running job keeps its own count
        self.waiting_until: float | None = None  # wall clock, for the UI
        self._last: float | None = None
        self._between_steps = False

    def next_step(self):
        """The next request opens a new step, so the longer pause applies."""
        self._between_steps = True

    def has_budget(self) -> bool:
        cap = self.settings.load().daily_cap
        return not cap or self.requests.today(self.account()) < cap

    async def gate(self, op: str):
        if not self.has_budget():
            raise CollectionStopped("budget")
        settings = self.settings.load()
        pause = max(settings.page_pause, settings.query_pause if self._between_steps else 0)
        if self._last is not None and (wait := self._last + pause - self.clock()) > 0:
            self.waiting_until = time.time() + wait
            try:
                await self.sleep(wait)
            finally:
                self.waiting_until = None
        self._between_steps = False
        self._last = self.clock()
        # Counted before it is sent: a request that fails still reached X.
        account = self.account()
        self.requests.record(op, account)
        if self.tally:
            self.tally(op, account)
