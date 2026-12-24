"""Runs one job, step by step.

The rules here came from collections that went wrong:
  * a broken search returns zero results without any error, so a zero only counts after a
    control search (or any later search) proves that search still works;
  * at the first sign of trouble, stop, and never insist;
  * keep the place, so nothing is fetched twice.
"""
import asyncio

from ..domain.errors import CollectionStopped
from ..domain.model import Job, Page, Step, StepState
from ..domain.planning import expected_authors
from .pacing import Pacer
from .ports import JobRepository, NetworkRepository, PostRepository, SettingsRepository, XGateway

EMPTIES_BEFORE_CONTROL = 3
COMPLETE_ENOUGH = 0.8
GRACE = 300  # seconds a single response may take, on top of the pauses


class Collector:
    def __init__(self, x: XGateway, jobs: JobRepository, posts: PostRepository, network: NetworkRepository,
                 settings: SettingsRepository, pacer: Pacer):
        self.x, self.jobs, self.posts, self.network = x, jobs, posts, network
        self.settings, self.pacer = settings, pacer

    async def run(self, job: Job):
        self.x.set_rate_limit_wait(self.settings.load().rate_limit_wait)
        steps = self.jobs.steps(job.id)
        for step in steps:
            if step.state == StepState.UNVERIFIED:
                self._update(step, state=StepState.PENDING)

        control_done, empties = False, 0
        for step in steps:
            if step.state in StepState.FINISHED or self._settle_without_request(job, step, steps):
                continue
            is_search = step.kind == "search"
            if is_search and not control_done:
                await self._control_search(job, steps)
                control_done = True
            self.pacer.next_step()
            self._update(step, state=StepState.RUNNING)
            await self._run_step(job, step)
            if not is_search:
                continue
            if step.found:
                empties = 0
                self._confirm_empties(steps)
            else:
                empties += 1
                if empties >= EMPTIES_BEFORE_CONTROL:
                    await self._control_search(job, steps)
                    empties = 0
        if any(x.state == StepState.UNVERIFIED for x in steps):
            await self._control_search(job, steps)

    # deciding whether a step needs to run

    def _settle_without_request(self, job: Job, step: Step, steps: list[Step]) -> bool:
        if reason := self._skip_reason(step, steps):
            self._update(step, state=StepState.SKIPPED, meta={**step.meta, "skipped": reason})
            return True
        if step.kind == "search" and not step.cursor and self.settings.load().skip_done:
            if before := self.jobs.done_before(step):
                self._update(step, state=before["state"], found=before["found"], meta={**step.meta, "reused": before["finished_at"][:10]})
                return True
        return False

    @staticmethod
    def _skip_reason(step: Step, steps: list[Step]) -> str:
        tier = step.meta.get("tier")
        if tier is None:
            return ""
        window = [x for x in steps if x.group == step.group and x.idx < step.idx]
        collected = sum(x.found for x in window if x.meta["tier"] != "probe")
        if tier == "probe":
            return "not_needed" if collected else ""
        probe = next((x for x in window if x.meta["tier"] == "probe"), None)
        if probe and probe.state in (StepState.EMPTY, StepState.UNVERIFIED):
            return "window_empty"
        return "goal_met" if step.meta.get("goal") is not None and tier < 500 and collected >= step.meta["goal"] else ""

    # trusting zeros

    def _confirm_empties(self, steps: list[Step]):
        for step in steps:
            if step.state == StepState.UNVERIFIED:
                self._update(step, state=StepState.EMPTY)

    async def _control_search(self, job: Job, steps: list[Step]):
        query = self.settings.load().canary_query
        self.pacer.next_step()
        page = await self._first(self.x.search(query))
        if page and page.posts:
            self.jobs.log(job.id, "control_ok", query=query)
            self._confirm_empties(steps)
            return
        # Whatever was decided because of an unconfirmed zero has to be decided again.
        doubtful = {x.group for x in steps if x.state == StepState.UNVERIFIED and x.group}
        for step in steps:
            if step.state == StepState.UNVERIFIED or (step.state == StepState.SKIPPED and step.group in doubtful):
                self._update(step, state=StepState.PENDING)
        raise CollectionStopped("canary_failed", query)

    # running a step

    async def _run_step(self, job: Job, step: Step):
        if step.kind == "tweet":
            post = await self._timed(self.x.post(int(step.target)))
            if not post:
                return self._finish(job, step, StepState.NOT_FOUND)
            step.found = 1
            step.new = self.posts.save([post], step.target, step.kind, job.collection)
            return self._finish(job, step, StepState.DONE)

        source, expected = None, None
        if step.kind in ("timeline", "following"):
            profile = await self._timed(self.x.profile(step.target))
            if not profile:
                return self._finish(job, step, StepState.NOT_FOUND)
            self.network.save_profile(profile)
            if profile["protected"]:
                return self._finish(job, step, StepState.PROTECTED)
            source, expected = profile["id"], profile["following"]

        resumed = bool(step.cursor)
        got_pages = await self._read_pages(job, step, source)
        if resumed and not got_pages:
            # The saved place expired. Starting over costs requests, but a silent gap costs more.
            self.jobs.log(job.id, "cursor_expired", "warning", step=step.label)
            self._update(step, cursor=None, found=0)
            await self._read_pages(job, step, source)

        limit = step.meta.get("limit") or 0
        if step.kind == "following" and expected:
            wanted = min(expected, limit) if limit else expected
            if step.found < wanted * COMPLETE_ENOUGH:
                self.jobs.log(job.id, "following_incomplete", "warning", step=step.label, found=step.found, expected=wanted)
                if not step.meta.get("retried"):
                    self._update(step, state=StepState.PENDING, cursor=None, found=0, meta={**step.meta, "retried": True})
                    raise CollectionStopped("incomplete", step.label)
        empty_search = step.kind == "search" and not step.found
        self._finish(job, step, StepState.UNVERIFIED if empty_search else StepState.DONE)

    async def _read_pages(self, job: Job, step: Step, source: int | None) -> int:
        limit = step.meta.get("limit") or 0
        one_page = step.meta.get("tier") == "probe"
        authors = expected_authors(step.target) if step.kind == "search" else None
        seen, base, pages = set(), step.found, 0
        stream = self._open(step, source)
        try:
            while (page := await self._next(stream)) is not None:
                pages += 1
                if authors and (others := {x["user"]["username"].lower() for x in page.posts} - authors):
                    raise CollectionStopped("foreign_author", ", ".join(sorted(others)[:5]))
                if step.kind == "following":
                    new = self.network.save_follows(step.target, page.profiles)
                else:
                    new = self.posts.save(page.posts, step.target, step.kind, job.collection)
                seen.update(x["id"] for x in page.posts or page.profiles)
                self._update(step, cursor=page.cursor, pages=step.pages + 1, found=base + len(seen), new=step.new + new)
                if one_page or (limit and step.found >= limit):
                    break
        finally:
            await stream.aclose()
        return pages

    def _open(self, step: Step, source: int | None):
        if step.kind == "search":
            return self.x.search(step.target, step.cursor)
        if step.kind == "timeline":
            return self.x.timeline(source, step.cursor)
        if step.kind == "following":
            return self.x.following(source, step.cursor)
        return self.x.replies(int(step.target), step.cursor)

    # plumbing

    async def _first(self, stream) -> Page | None:
        try:
            return await self._next(stream)
        finally:
            await stream.aclose()

    async def _next(self, stream) -> Page | None:
        return await self._timed(anext(stream, None))

    async def _timed(self, awaitable):
        s = self.settings.load()
        try:
            async with asyncio.timeout(s.page_pause + s.query_pause + s.rate_limit_wait * 60 + GRACE):
                return await awaitable
        except TimeoutError:
            raise CollectionStopped("stalled") from None

    def _update(self, step: Step, **values):
        for key, value in values.items():
            setattr(step, key, value)
        self.jobs.update_step(step.id, **values)

    def _finish(self, job: Job, step: Step, state: str):
        self._update(step, state=state, found=step.found, new=step.new, cursor=None)
        self.jobs.log(job.id, f"step_{state}", step=step.label, found=step.found, new=step.new)
