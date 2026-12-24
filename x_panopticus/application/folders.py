"""Keeping collections in order. A folder holds collections, and through them the posts they found."""
from ..domain.errors import Conflict, DomainError, NotFound
from ..domain.model import JobStatus
from .ports import FolderRepository, JobRepository

LONGEST = 100


def _name(value: str) -> str:
    if not (name := " ".join(value.split())[:LONGEST]):
        raise DomainError("no_name")
    return name


class Folders:
    def __init__(self, folders: FolderRepository, jobs: JobRepository):
        self.folders, self.jobs = folders, jobs

    def stored(self) -> dict:
        """Where the data is, and how much of it."""
        return self.folders.stored()

    def overview(self) -> dict:
        return {"folders": self.folders.all(), "stored": self.folders.stored()}

    def create(self, name: str) -> str:
        name = _name(name)
        if any(x["name"].lower() == name.lower() for x in self.folders.all()):
            raise Conflict("folder_exists", name)
        self.folders.add(name)
        return name

    def rename(self, name: str, to: str) -> str:
        """Renaming to a folder that exists puts the two together."""
        to = _name(to)
        self._idle(x for x in self.jobs.summaries() if x["collection"] == name)
        if to != name:
            self.folders.merge(name, to)
        return to

    def dissolve(self, name: str):
        """Removes the folder and nothing else: what was inside is left without one."""
        self._idle(x for x in self.jobs.summaries() if x["collection"] == name)
        self.folders.merge(name, "")

    def move(self, job_ids: list[int], to: str):
        to = _name(to) if to.strip() else ""
        jobs = {x["id"]: x for x in self.jobs.summaries()}
        if any(x not in jobs for x in job_ids):
            raise NotFound("job_not_found")
        self._idle(jobs[x] for x in job_ids)
        self.folders.move(job_ids, to)

    def rename_job(self, job_id: int, name: str):
        if not self.jobs.get(job_id):
            raise NotFound("job_not_found")
        self.jobs.rename(job_id, _name(name))

    @staticmethod
    def _idle(jobs):
        # A running collection already decided where its posts go.
        if any(x["status"] == JobStatus.RUNNING for x in jobs):
            raise Conflict("pause_first")
