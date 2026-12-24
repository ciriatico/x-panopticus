"""Planning and creating collections."""
from ..domain.errors import PlanError
from ..domain.planning import plan
from .ports import JobRepository, SettingsRepository

SHOWN = 300


class JobService:
    def __init__(self, jobs: JobRepository, settings: SettingsRepository):
        self.jobs, self.settings = jobs, settings

    def preview(self, kind: str, params: dict) -> dict:
        """What would run, without running it. The numbers are a floor: long results take more pages."""
        steps = plan(kind, params)
        searches = any(x.kind == "search" for x in steps)
        if kind == "top":  # windows that turn out empty, or already have enough, stop early
            requests = 2 * len({x.group for x in steps}) + 1
        else:
            per_step = 2 if kind in ("timeline", "following") else 1  # the profile lookup
            requests = per_step * len(steps) + searches
        pauses = requests if kind == "top" else len(steps)
        return {"count": len(steps), "requests": requests, "minutes": round(pauses * self.settings.load().query_pause / 60),
                "steps": [{"label": x.label, "kind": x.kind} for x in steps[:SHOWN]]}

    def create(self, name: str, kind: str, params: dict, collection: str = "", notes: str = "", queue: bool = False) -> int:
        steps = plan(kind, params)
        name = name.strip()[:200]
        if not name:
            raise PlanError("no_name")
        return self.jobs.create(name, kind, params, steps, collection.strip()[:100], notes.strip(), queue)
