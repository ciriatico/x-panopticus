"""Composition root: the only place that knows every layer."""
import os
from dataclasses import dataclass, field

from .application.accounts import Accounts
from .application.archive import Archive
from .application.collector import Collector
from .application.folders import Folders
from .application.jobs import JobService
from .application.labelling import Labelling
from .application.networks import Networks
from .application.pacing import Pacer
from .application.ports import KeyStore, Labeller, SessionStore, XGateway
from .application.scheduler import Scheduler
from .infrastructure.graph import NetworkxEngine
from .infrastructure.paths import credentials_file, data_file, shown_data_file
from .infrastructure.sqlite.database import Database
from .infrastructure.sqlite.folders import SqliteFolders
from .infrastructure.sqlite.labels import SqliteLabels
from .infrastructure.sqlite.repositories import (
    SqliteAccounts, SqliteGroupings, SqliteJobs, SqliteNetwork, SqlitePosts, SqliteRequestLog, SqliteSettings)


@dataclass
class Container:
    db: Database
    x: XGateway
    sessions: SessionStore
    keys: KeyStore | None = None
    providers: dict[str, Labeller] = field(default_factory=dict)

    def __post_init__(self):
        self.settings, self.requests = SqliteSettings(self.db), SqliteRequestLog(self.db)
        self.jobs, self.posts, self.network = SqliteJobs(self.db), SqlitePosts(self.db), SqliteNetwork(self.db)
        self.labels = SqliteLabels(self.db, self.posts)
        self.accounts = Accounts(SqliteAccounts(self.db), self.sessions, self.x, self.jobs, self.settings)
        self.pacer = Pacer(self.settings, self.requests, self.accounts.speaking_as)
        self.x.use_gate(self.pacer.gate)
        self.collector = Collector(self.x, self.jobs, self.posts, self.network, self.settings, self.pacer)
        self.scheduler = Scheduler(self.collector, self.jobs, self.settings, self.accounts, self.pacer)
        self.job_service = JobService(self.jobs, self.settings)
        self.archive = Archive(self.posts, self.network, self.labels, self.jobs)
        self.folders = Folders(SqliteFolders(self.db), self.jobs)
        self.networks = Networks(self.network, self.posts, SqliteGroupings(self.db), NetworkxEngine())
        self.labelling = Labelling(self.labels, self.posts, self.keys, self.providers)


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
    return create_api(Container(Database(data_file(), shown_data_file()), gateway, gateway, keys, providers))


def run():
    import uvicorn

    # Loopback only. The Docker image overrides the host, and compose publishes it on loopback.
    host, port = os.environ.get("PANOPTICUS_HOST", "127.0.0.1"), int(os.environ.get("PANOPTICUS_PORT", "8787"))
    print(f"X Panopticus: http://localhost:{port}", flush=True)
    uvicorn.run("x_panopticus.main:build", factory=True, host=host, port=port, log_level="warning", timeout_graceful_shutdown=5)
