"""Composition root: the only place that knows every layer."""
import os
from pathlib import Path

from .application.accounts import Accounts
from .application.archive import Archive
from .application.collector import Collector
from .application.environments import Environments
from .application.folders import Folders
from .application.jobs import JobService
from .application.labelling import Labelling
from .application.networks import Networks
from .application.pacing import Pacer
from .application.ports import KeyStore, Labeller, SessionStore, XGateway
from .application.providers import Providers
from .application.scheduler import Queue, Scheduler
from .domain.model import EnvironmentInfo
from .infrastructure.graph import NetworkxEngine
from .infrastructure.paths import credentials_file, data_folder, shown_data_folder
from .infrastructure.sqlite.database import Database
from .infrastructure.sqlite.environments import SqliteEnvironments, open_shared
from .infrastructure.sqlite.folders import SqliteFolders
from .infrastructure.sqlite.labels import SqliteLabels
from .infrastructure.sqlite.repositories import (
    SqliteAccounts, SqliteGroupings, SqliteJobs, SqliteNetwork, SqlitePosts, SqliteRequestLog, SqliteSettings)


class Workspace:
    """One environment: its own file, and the use cases over it."""

    def __init__(self, db: Database, shared: "Container"):
        self.db = db
        self.jobs, self.posts, self.network = SqliteJobs(db), SqlitePosts(db), SqliteNetwork(db)
        self.labels = SqliteLabels(db, self.posts)
        self.collector = Collector(shared.x, self.jobs, self.posts, self.network, shared.settings, shared.pacer)
        self.queue = Queue(self.jobs, self.collector, shared.scheduler)
        self.job_service = JobService(self.jobs, shared.settings)
        self.archive = Archive(self.posts, self.network, self.labels, self.jobs)
        self.folders = Folders(SqliteFolders(db), self.jobs)
        self.networks = Networks(self.network, self.posts, SqliteGroupings(db), NetworkxEngine())
        self.labelling = Labelling(self.labels, self.posts, shared.providers)

    def close(self):
        self.db.close()


class Container:
    """What every environment shares, and the environments."""

    def __init__(self, folder: Path, x: XGateway, sessions: SessionStore, keys: KeyStore, providers: dict[str, Labeller], shown_as: str = ""):
        self.folder, self.shown, self.x = folder, shown_as or str(folder), x
        self.db = open_shared(folder)
        self.settings, self.requests = SqliteSettings(self.db), SqliteRequestLog(self.db)
        self.accounts = Accounts(SqliteAccounts(self.db), sessions, x, self._requeue, self.settings)
        self.pacer = Pacer(self.settings, self.requests, self.accounts.speaking_as)
        x.use_gate(self.pacer.gate)
        self.scheduler = Scheduler(lambda: self.environments.queues(), self.settings, self.accounts, self.pacer)
        self.providers = Providers(keys, providers)
        self.environments = Environments(SqliteEnvironments(self.db, folder), self._open)

    def _open(self, info: EnvironmentInfo) -> Workspace:
        return Workspace(Database(self.folder / info.file, f"{self.shown}/{info.file}"), self)

    def _requeue(self, reason: str):
        for queue in self.environments.queues():
            queue.jobs.requeue(reason)

    def start(self):
        """Must be called inside the event loop."""
        for space in self.environments.open.values():
            space.labels.recover()
        self.scheduler.start()

    async def stop(self):
        for space in self.environments.open.values():
            await space.labelling.stop()
        await self.scheduler.stop()
        self.close()

    def close(self):
        for space in self.environments.open.values():
            space.close()
        self.db.close()


def build():
    """App factory, used by uvicorn."""
    from .infrastructure.llm.hosted import Claude, OpenAI
    from .infrastructure.llm.keys import FileKeyStore
    from .infrastructure.llm.ollama import Ollama
    from .infrastructure.twscrape_gateway import TwscrapeGateway
    from .presentation.api import create_api

    gateway = TwscrapeGateway(credentials_file())
    keys = FileKeyStore(credentials_file("llm.json"))
    providers = {x.name: x for x in (Ollama(keys), Claude(keys), OpenAI(keys))}
    return create_api(Container(data_folder(), gateway, gateway, keys, providers, shown_data_folder()))


def run():
    import uvicorn

    # Loopback only. The Docker image overrides the host, and compose publishes it on loopback.
    host, port = os.environ.get("PANOPTICUS_HOST", "127.0.0.1"), int(os.environ.get("PANOPTICUS_PORT", "8787"))
    print(f"X Panopticus: http://localhost:{port}", flush=True)
    uvicorn.run("x_panopticus.main:build", factory=True, host=host, port=port, log_level="warning", timeout_graceful_shutdown=5)
