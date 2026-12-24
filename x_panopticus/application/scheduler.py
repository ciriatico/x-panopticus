"""The queue: one job at a time, and it knows when to hold."""
import asyncio
import logging

from ..domain.errors import CollectionStopped, Conflict, NotFound
from ..domain.model import HOLDING_REASONS, JobStatus, StepState
from .accounts import Accounts
from .collector import Collector
from .pacing import Pacer
from .ports import JobRepository, SettingsRepository

log = logging.getLogger(__name__)


class Scheduler:
    def __init__(self, collector: Collector, jobs: JobRepository, settings: SettingsRepository, accounts: Accounts, pacer: Pacer):
        self.collector, self.jobs, self.settings = collector, jobs, settings
        self.accounts, self.pacer = accounts, pacer
        self.current: int | None = None
        self._task: asyncio.Task | None = None
        self._loop: asyncio.Task | None = None
        self._wake = asyncio.Event()

    # lifecycle

    def start(self):
        self.jobs.recover()
        self._loop = asyncio.create_task(self._run_forever())

    async def stop(self):
        if self._loop:
            self._loop.cancel()
            await asyncio.gather(self._loop, return_exceptions=True)
        self.jobs.recover()

    async def _run_forever(self):
        while True:
            self._wake.clear()
            try:
                ran = await self.run_next()
            except Exception:
                log.exception("The queue failed to pick the next job")
                ran = False
            if not ran:
                try:
                    await asyncio.wait_for(self._wake.wait(), 30)
                except TimeoutError:
                    pass

    async def run_next(self) -> bool:
        """Runs the next job to its end or pause. False when there is nothing to do now."""
        if self.settings.hold() or not self.pacer.has_budget():
            return False
        self.jobs.requeue("budget")
        async with self.accounts.lock:
            if not await self.accounts.prepare():
                return False
            # Read after the last await, so a job paused meanwhile is not started.
            job = self.jobs.next_queued()
            if not job:
                return False
            self.current = self.pacer.job_id = job.id
            self.jobs.set_status(job.id, JobStatus.RUNNING)
            self.jobs.log(job.id, "started")
            self._task = asyncio.create_task(self.collector.run(job))
            try:
                await asyncio.wait({self._task})
                self._conclude(job.id, self._task)
            finally:
                if not self._task.done():  # the app is shutting down
                    self._task.cancel()
                    await asyncio.wait({self._task})
                self._task = self.current = self.pacer.job_id = None
        return True

    def _conclude(self, job_id: int, task: asyncio.Task):
        if task.cancelled():
            return self._pause(job_id, "user")
        error = task.exception()
        if error is None:
            self.jobs.set_status(job_id, JobStatus.DONE)
            self.jobs.log(job_id, "finished")
        elif isinstance(error, CollectionStopped):
            self._pause(job_id, error.code, error.detail)
        else:
            log.error("Job %s failed", job_id, exc_info=error)
            self._pause(job_id, "error", f"{type(error).__name__}: {error}"[:300])

    def _pause(self, job_id: int, reason: str, detail: str = ""):
        for step in self.jobs.steps(job_id):
            if step.state == StepState.RUNNING:
                self.jobs.update_step(step.id, state=StepState.PENDING)
        self.jobs.set_status(job_id, JobStatus.PAUSED, reason, detail)
        holding = reason in HOLDING_REASONS
        self.jobs.log(job_id, "paused", "error" if holding else "info", reason=reason, detail=detail)
        if holding:
            self.settings.set_hold(reason)
        if reason == "session_invalid":
            self.accounts.mark_down(detail)

    # what people can do

    def _job(self, job_id: int):
        if not (job := self.jobs.get(job_id)):
            raise NotFound("job_not_found")
        return job

    def wake(self):
        self._wake.set()

    def enqueue(self, job_id: int):
        """Starts a draft or resumes a paused job. Resuming says "I looked into it", so it lifts the hold."""
        if self._job(job_id).status not in (JobStatus.DRAFT, JobStatus.PAUSED):
            raise Conflict("not_startable")
        self.jobs.set_status(job_id, JobStatus.QUEUED)
        self.release()

    def pause(self, job_id: int):
        job = self._job(job_id)
        if job_id == self.current and self._task:
            self._task.cancel()
        elif job.status == JobStatus.QUEUED:
            self._pause(job_id, "user")
        else:
            raise Conflict("not_pausable")

    def delete(self, job_id: int):
        if self._job(job_id).status == JobStatus.RUNNING:
            raise Conflict("pause_first")
        self.jobs.delete(job_id)

    def release(self):
        self.settings.set_hold("")
        self.wake()
