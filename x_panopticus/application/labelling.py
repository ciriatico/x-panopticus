"""Pre-labelling runs: draw a sample, ask a model, keep every answer, let a person decide."""
import asyncio
import logging
import random
from collections import Counter

from ..domain.errors import Conflict, DomainError, NotFound
from ..domain.labelling import (
    EFFORTS, MAX_SAMPLE, AnswerRejected, LabellerStopped, LabelRun, Rubric, agreement, answer_schema, draw,
    estimate_tokens, post_prompt, read_answer, system_prompt)
from ..domain.model import JobStatus
from .ports import KeyStore, Labeller, LabelRepository, PostRepository

log = logging.getLogger(__name__)
MAX_FAILURES_IN_A_ROW = 5
EXPECTED_ANSWER_TOKENS = 250  # the answer and a little thinking; only used for the estimate


class Labelling:
    def __init__(self, labels: LabelRepository, posts: PostRepository, keys: KeyStore, providers: dict[str, Labeller]):
        self.labels, self.posts, self.keys, self.providers = labels, posts, keys, providers
        self._tasks: dict[int, asyncio.Task] = {}
        self._closing = False

    async def stop(self):
        self._closing = True
        for task in self._tasks.values():
            task.cancel()
        await asyncio.gather(*self._tasks.values(), return_exceptions=True)
        self.labels.recover()

    # providers

    def provider(self, name: str) -> Labeller:
        if name not in self.providers:
            raise NotFound("provider_not_found", name)
        return self.providers[name]

    def overview(self) -> list[dict]:
        """Which providers can be used. Keys are write-only: only whether there is one."""
        return [{"id": name, "local": x.local, "ready": x.local or self.keys.has(name), "suggested": x.suggested,
                 "url": self.keys.url(name) if x.local else None} for name, x in self.providers.items()]

    async def models(self, name: str) -> list[dict]:
        """Also the connection test: it costs nothing and fails when the key or address is wrong."""
        provider = self.provider(name)
        return [{"id": x, "price": provider.price(x)} for x in await provider.models()]

    def set_key(self, name: str, key: str):
        if self.provider(name).local or not (key := key.strip()) or not key.isascii() or any(x.isspace() for x in key):
            raise DomainError("bad_key")
        self.keys.set(name, key)

    def set_url(self, name: str, url: str):
        url = url.strip().rstrip("/")
        if not self.provider(name).local or not url.startswith(("http://", "https://")):
            raise DomainError("bad_url")
        self.keys.set_url(name, url)

    # rubrics

    def save_rubric(self, values: dict, rubric_id: int | None = None) -> int:
        rubric = Rubric.of(values)
        if rubric_id and not self.labels.rubric(rubric_id):
            raise NotFound("rubric_not_found")
        return self.labels.save_rubric(rubric, rubric_id)

    def _rubric(self, rubric_id: int) -> Rubric:
        if not (rubric := self.labels.rubric(rubric_id)):
            raise NotFound("rubric_not_found")
        return rubric

    # samples

    def _sample(self, params: dict) -> tuple[list[int], int, dict]:
        """(chosen ids, how many matched, posts per group)"""
        if params.get("same_as"):
            ids = self.labels.post_ids(self._run(params["same_as"]).id)
            return ids, len(ids), {}
        size = int(params.get("size") or 0)
        if not 1 <= size <= MAX_SAMPLE:
            raise DomainError("bad_sample_size", str(MAX_SAMPLE))
        candidates = self.posts.candidates(params.get("filters") or {}, params.get("split") or "")
        chosen = draw(candidates, size, int(params["seed"]))
        group = dict(candidates)
        return chosen, len(candidates), dict(Counter(group[x] for x in chosen)) if params.get("split") else {}

    def preview(self, rubric_id: int, provider: str, model: str, params: dict) -> dict:
        """What would be sent, before sending anything."""
        rubric, labeller = self._rubric(rubric_id), self.provider(provider)
        params = {**params, "seed": _seed(params)}
        ids, matching, groups = self._sample(params)
        system = system_prompt(rubric)
        show = bool(params.get("show_author"))
        looked = [post_prompt(x["raw"], show) for x in self.posts.by_ids(ids[:200])]
        each = sum(map(estimate_tokens, looked)) / len(looked) if looked else 0
        tokens_in = round((estimate_tokens(system) + each) * len(ids))
        tokens_out = EXPECTED_ANSWER_TOKENS * len(ids)
        return {"seed": params["seed"], "size": len(ids), "matching": matching, "groups": groups, "system": system,
                "example": looked[0] if looked else "", "tokens_in": tokens_in, "tokens_out": tokens_out,
                "cost": cost(labeller.price(model), tokens_in, tokens_out)}

    # runs

    def create(self, name: str, rubric_id: int, provider: str, model: str, params: dict) -> int:
        rubric, model = self._rubric(rubric_id), model.strip()
        self.provider(provider)
        if not model:
            raise DomainError("no_model")
        if params.get("effort") not in EFFORTS:
            params = {**params, "effort": "low"}
        params = {**params, "seed": _seed(params)}
        ids, matching, _ = self._sample(params)
        if not ids:
            raise DomainError("empty_sample")
        run_id = self.labels.create_run(name.strip()[:200] or rubric.name, rubric, provider, model, {**params, "matching": matching}, ids)
        if (origin := params.get("same_as")) and self._run(origin).rubric.names == rubric.names:
            # The same people already read the same posts: their decisions are compared with the new model too.
            self.labels.copy_reviews(origin, run_id)
        return run_id

    def _run(self, run_id: int) -> LabelRun:
        if not (run := self.labels.run(run_id)):
            raise NotFound("run_not_found")
        return run

    def read(self, run_id: int) -> dict:
        run = self._run(run_id)
        reviewed = self.labels.reviews(run_id)
        blind = [(x["labels"], x["person"]) for x in reviewed if x["blind"]]
        labeller = self.providers.get(run.provider)
        return {"run": run, "system": system_prompt(run.rubric), "tally": self.labels.tally(run_id),
                "agreement": agreement(run.rubric, blind), "not_blind": len(reviewed) - len(blind),
                "cost": cost(labeller.price(run.model) if labeller else None, run.tokens_in, run.tokens_out)}

    def start(self, run_id: int):
        """Must be called inside the event loop. Posts that failed are tried again."""
        run = self._run(run_id)
        if run_id in self._tasks:
            raise Conflict("not_startable")
        self.labels.retry_failed(run_id)
        self.labels.set_status(run_id, JobStatus.RUNNING)
        task = self._tasks[run_id] = asyncio.create_task(self._work(run))
        task.add_done_callback(lambda done: self._conclude(run_id, done))

    def _conclude(self, run_id: int, task: asyncio.Task):
        self._tasks.pop(run_id, None)
        if task.cancelled():
            return self.labels.set_status(run_id, JobStatus.PAUSED, "restart" if self._closing else "user")
        error = task.exception()
        if error is None:
            self.labels.set_status(run_id, JobStatus.DONE)
        elif isinstance(error, DomainError):
            self.labels.set_status(run_id, JobStatus.PAUSED, error.code, error.detail)
        else:
            log.error("Labelling run %s failed", run_id, exc_info=error)
            self.labels.set_status(run_id, JobStatus.PAUSED, "error", f"{type(error).__name__}: {error}"[:300])

    def pause(self, run_id: int):
        self._run(run_id)
        if run_id not in self._tasks:
            raise Conflict("not_pausable")
        self._tasks[run_id].cancel()

    def delete(self, run_id: int):
        self._run(run_id)
        if run_id in self._tasks:
            raise Conflict("pause_first")
        self.labels.delete_run(run_id)

    async def _work(self, run: LabelRun):
        labeller = self.provider(run.provider)
        system, schema = system_prompt(run.rubric), answer_schema(run.rubric)
        effort, show = run.params.get("effort", "low"), bool(run.params.get("show_author"))
        waiting, failures = iter(self.labels.pending(run.id)), 0

        async def worker():
            nonlocal failures
            for post_id in waiting:
                found = self.posts.by_ids([post_id])
                if not found:
                    continue
                try:
                    reply = await labeller.answer(run.model, system, post_prompt(found[0]["raw"], show), schema, effort)
                    self.labels.add_tokens(run.id, reply.tokens_in, reply.tokens_out)
                    self.labels.save_answer(run.id, post_id, read_answer(run.rubric, reply.data), reply.model or run.model)
                    failures = 0
                except AnswerRejected as error:
                    self.labels.add_tokens(run.id, error.tokens_in, error.tokens_out)
                    self.labels.fail(run.id, post_id, error.code, error.detail)
                    failures += 1
                    if failures >= MAX_FAILURES_IN_A_ROW:
                        raise LabellerStopped("too_many_failures", f"{error.code}: {error.detail}"[:300]) from None

        try:
            async with asyncio.TaskGroup() as group:
                for _ in range(labeller.at_once):
                    group.create_task(worker())
        except* DomainError as errors:
            raise errors.exceptions[0] from None

    # people

    def review(self, run_id: int, post_id: int, labels: list[str] | None, note: str, blind: bool):
        """A person's decision. `blind` says the model's answer was hidden when it was made."""
        run = self._run(run_id)
        if not self.labels.review(run_id, post_id, None if labels is None else run.rubric.check(labels), note.strip(), blind):
            raise NotFound("post_not_found")


def _seed(params: dict) -> int:
    value = params.get("seed")
    return random.randrange(1, 10 ** 6) if value in (None, "") else int(value)


def cost(price: tuple[float, float] | None, tokens_in: int, tokens_out: int) -> float | None:
    return None if price is None else (tokens_in * price[0] + tokens_out * price[1]) / 1_000_000
