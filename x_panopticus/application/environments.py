"""Environments: separate pieces of research, side by side.

Each has its own collections, posts, folders, networks, rubrics and labels, in its own file.
The X accounts, the pace and the queue are shared, because X sees one person whatever the subject.
"""
from collections.abc import Callable
from typing import Protocol

from ..domain.errors import Conflict, DomainError, NotFound
from ..domain.model import EnvironmentInfo
from .folders import Folders
from .labelling import Labelling
from .ports import EnvironmentBook, JobRepository, LabelRepository
from .scheduler import Queue


class Workspace(Protocol):
    """The use cases of one environment, over its own data."""
    jobs: JobRepository
    labels: LabelRepository
    queue: Queue
    folders: Folders
    labelling: Labelling
    def close(self) -> None: ...


class Environments:
    def __init__(self, book: EnvironmentBook, assemble: Callable[[EnvironmentInfo], Workspace]):
        self.book, self.assemble = book, assemble
        self.open: dict[int, Workspace] = {x.id: assemble(x) for x in book.all() or [book.add("")]}

    def get(self, environment_id: int) -> Workspace:
        if environment_id not in self.open:
            raise NotFound("environment_not_found")
        return self.open[environment_id]

    def queues(self) -> list[Queue]:
        return [x.queue for x in self.open.values()]

    def running(self) -> dict | None:
        for environment_id, space in self.open.items():
            if space.queue.current:
                return {"environment": environment_id, "job": space.queue.current}
        return None

    def names(self) -> list[dict]:
        return [{"id": x.id, "name": x.name} for x in self.book.all()]

    def overview(self) -> list[dict]:
        out = []
        for x in self.book.all():
            space = self.get(x.id)
            out.append({"id": x.id, "name": x.name, "description": x.description, "created_at": x.created_at, "jobs": len(space.jobs.summaries()), **space.folders.stored()})
        return out

    def create(self, name: str, description: str = "") -> int:
        info = self.book.add(self._free(name), self._short(description))
        self.open[info.id] = self.assemble(info)
        return info.id

    def describe(self, environment_id: int, name: str, description: str):
        self.get(environment_id)
        self.book.describe(environment_id, self._free(name, environment_id), self._short(description))

    def delete(self, environment_id: int):
        """For good, with everything in it."""
        space = self.get(environment_id)
        if len(self.open) == 1:
            raise Conflict("last_environment")
        if space.queue.current or space.labelling.busy:
            raise Conflict("pause_first")
        del self.open[environment_id]
        space.close()
        self.book.delete(environment_id)

    @staticmethod
    def _short(description: str) -> str:
        return description.strip()[:2000]

    def _free(self, name: str, but: int = 0) -> str:
        name = name.strip()[:100]
        if not name:
            raise DomainError("no_environment_name")
        if any(x.name.casefold() == name.casefold() and x.id != but for x in self.book.all()):
            raise Conflict("environment_exists", name)
        return name
