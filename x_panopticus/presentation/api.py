"""HTTP interface. Translates requests into use cases, and nothing else."""
import re
import tempfile
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, FastAPI, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import __version__
from ..application.archive import post_url
from ..domain.errors import CollectionStopped, Conflict, DomainError, NotFound

STATIC = Path(__file__).parent / "static"
LOCAL_HOST = re.compile(r"^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$")
Page = Annotated[int, Query(ge=0)]
PostType = Literal["", "own", "original", "reply", "quote", "retweet"]


class PlanIn(BaseModel):
    kind: Literal["search", "top", "timeline", "following", "tweets", "replies"]
    params: dict = {}


class JobIn(PlanIn):
    name: str
    collection: str = ""
    notes: str = ""
    queue: bool = False


JobIds = Annotated[str, Field(pattern=r"^(\d{1,15}(,\d{1,15})*)?$")]  # one or more collections: "3" or "3,8"


class JobChange(BaseModel):
    name: str


class MoveIn(BaseModel):
    jobs: list[int]
    to: str


class FolderIn(BaseModel):
    name: str
    to: str = ""


class EnvironmentIn(BaseModel):
    name: str
    description: str = ""


class NoteIn(BaseModel):
    note: str = Field(max_length=1000)


class AccountIn(BaseModel):
    username: str
    auth_token: str = Field(repr=False)
    ct0: str = Field(repr=False)


class MarkIn(BaseModel):
    starred: bool | None = None
    note: str | None = Field(None, max_length=10000)


class KeyIn(BaseModel):
    key: str = Field("", repr=False, max_length=1000)
    url: str = Field("", max_length=500)


class RubricIn(BaseModel):
    name: str = ""
    instructions: str = ""
    categories: list[dict] = []
    multiple: bool = False


class FiltersIn(BaseModel):
    text: str = ""
    author: str = ""
    since: str = ""
    until: str = ""
    min_likes: int | None = None
    type: PostType = ""
    starred: bool = False
    noted: bool = False
    collection: str = ""
    job: JobIds = ""


class SampleIn(BaseModel):
    filters: FiltersIn = FiltersIn()
    size: int = 0
    split: Literal["", "author", "year", "month"] = ""
    seed: int | None = None
    same_as: int | None = None
    show_author: bool = False
    effort: Literal["low", "medium", "high"] = "low"


class RunIn(BaseModel):
    name: str = ""
    rubric: int
    provider: str
    model: str = ""
    params: SampleIn


class ReviewIn(BaseModel):
    labels: list[str] | None
    note: str = Field("", max_length=10000)
    blind: bool = False


def post_filters(text: str = "", author: str = "", since: str = "", until: str = "", min_likes: int | None = None,
                 type: PostType = "", starred: bool = False, noted: bool = False,
                 collection: str = "", job: JobIds = "") -> dict:
    return dict(text=text, author=author, since=since, until=until, min_likes=min_likes, type=type, starred=starred,
                noted=noted, collection=collection, job=job)


def follow_filters(source: str = "", text: str = "") -> dict:
    return dict(source=source, text=text)


class GroupIn(BaseModel):
    id: int
    name: str = ""
    colour: str


class MemberIn(BaseModel):
    group: int
    sure: bool = False


class GroupingIn(BaseModel):
    name: str = ""
    groups: list[GroupIn] = []
    members: dict[str, MemberIn] = {}
    origin: str = ""


def network_options(kind: Literal["follows", "shared", "interactions"] = "follows", least: int = 1, ways: str = "", author: str = "",
                    collection: str = "", since: str = "", until: str = "",
                    method: Literal["louvain", "leiden", "greedy", "propagation"] = "louvain", detail: float = 1) -> dict:
    return dict(kind=kind, least=least, method=method, detail=detail, ways=[x for x in ways.split(",") if x],
                filters=dict(author=author, collection=collection, since=since, until=until))


NetworkOptions = Annotated[dict, Depends(network_options)]
PostFilter = Annotated[dict, Depends(post_filters)]
FollowFilter = Annotated[dict, Depends(follow_filters)]


def _embedded(post: dict | None) -> dict | None:
    if not post or not post.get("user"):
        return None
    return {"id": str(post["id"]), "username": post["user"]["username"], "name": post["user"].get("displayname") or "",
            "date": str(post.get("date") or ""), "text": post.get("rawContent") or ""}


def post_view(row: dict) -> dict:
    """What the reading screen needs. Ids go out as text: JavaScript rounds numbers this large."""
    raw = row["raw"]
    media = raw.get("media") or {}
    return {
        **{k: row[k] for k in ("username", "date", "type", "text", "likes", "retweets", "replies", "views", "note", "sources")},
        "id": str(row["id"]), "url": post_url(row), "starred": bool(row["starred"]),
        "name": raw["user"].get("displayname") or "", "reply_to": (raw.get("inReplyToUser") or {}).get("username"),
        "retweeted": _embedded(raw.get("retweetedTweet")), "quoted": _embedded(raw.get("quotedTweet")),
        "links": [x["url"] for x in raw.get("links") or [] if str(x.get("url", "")).startswith(("http://", "https://"))],
        "media": {k: len(media.get(k) or []) for k in ("photos", "videos", "animated") if media.get(k)}}


def _download(chunks, filename: str, media_type: str):
    return StreamingResponse(chunks, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def create_api(c) -> FastAPI:
    """`c` is the container built in `main.py`."""

    @asynccontextmanager
    async def lifespan(_app):
        c.start()
        yield
        await c.stop()

    app = FastAPI(title="X Panopticus", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def only_this_computer(request: Request, call_next):
        # The app has no login, so other websites open in the same browser must not reach it.
        # Checking Host stops DNS rebinding; the custom header stops cross-site requests.
        if not LOCAL_HOST.match(request.headers.get("host", "")):
            return JSONResponse({"code": "forbidden_host"}, 403)
        if request.method not in ("GET", "HEAD") and request.headers.get("x-panopticus") != "1":
            return JSONResponse({"code": "forbidden"}, 403)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-cache"
        return response

    @app.exception_handler(DomainError)
    async def explain(_request, error: DomainError):
        status = 404 if isinstance(error, NotFound) else 409 if isinstance(error, (Conflict, CollectionStopped)) else 422
        return JSONResponse({"code": error.code, "detail": error.detail}, status)

    async def here(environment: int):
        return c.environments.get(environment)

    # Everything about one environment says which one, so two tabs can be in different ones.
    space, Here = APIRouter(prefix="/api/environments/{environment}"), Annotated[Any, Depends(here)]

    # overview

    @app.get("/api/state")
    async def state():
        accounts, settings = await c.accounts.overview(), c.settings.load()
        return {"version": __version__, "accounts": accounts, "hold": c.settings.hold(),
                "running": c.environments.running(), "environments": c.environments.names(), "waiting_until": c.pacer.waiting_until, "settings": asdict(settings)}

    @app.put("/api/settings")
    async def save_settings(values: dict):
        try:
            settings = c.settings.load().changed(values)
        except (TypeError, ValueError):
            raise DomainError("bad_number") from None
        c.settings.store(settings)
        c.scheduler.wake()
        return asdict(settings)

    # environments

    @app.get("/api/environments")
    def list_environments():
        return c.environments.overview()

    @app.post("/api/environments")
    async def add_environment(body: EnvironmentIn):
        return {"id": c.environments.create(body.name, body.description)}

    @app.patch("/api/environments/{environment}")
    async def change_environment(environment: int, body: EnvironmentIn):
        c.environments.describe(environment, body.name, body.description)
        return {"ok": True}

    @app.delete("/api/environments/{environment}")
    async def delete_environment(environment: int):
        c.environments.delete(environment)
        return {"ok": True}

    # accounts

    @app.post("/api/accounts")
    async def add_account(body: AccountIn):
        username = await c.accounts.add(body.username, body.auth_token, body.ct0)
        c.scheduler.wake()
        return {"username": username}

    @app.post("/api/accounts/{username}/use")
    async def use_account(username: str):
        await c.accounts.use(username)
        c.scheduler.wake()
        return {"ok": True}

    @app.post("/api/accounts/{username}/test")
    async def test_account(username: str):
        return {"ok": await c.accounts.test(username)}

    @app.patch("/api/accounts/{username}")
    async def note_account(username: str, body: NoteIn):
        c.accounts.set_note(username, body.note)
        return {"ok": True}

    @app.delete("/api/accounts/{username}")
    async def delete_account(username: str):
        await c.accounts.delete(username)
        return {"ok": True}

    # collections

    @space.post("/plan")
    async def preview(e: Here, body: PlanIn):
        return e.job_service.preview(body.kind, body.params)

    @space.get("/jobs")
    def list_jobs(e: Here):
        return e.jobs.summaries()

    @space.post("/jobs")
    async def create_job(e: Here, body: JobIn):
        job_id = e.job_service.create(**body.model_dump())
        c.scheduler.wake()
        return {"id": job_id}

    @space.get("/jobs/{job_id}")
    def read_job(e: Here, job_id: int):
        job = next((x for x in e.jobs.summaries() if x["id"] == job_id), None)
        if not job:
            raise NotFound("job_not_found")
        steps = [{k: v for k, v in asdict(x).items() if k not in ("cursor", "job_id")} for x in e.jobs.steps(job_id)]
        return {**job, "step_list": steps, "events": e.jobs.events(job_id)}

    @space.post("/jobs/{job_id}/start")
    async def start_job(e: Here, job_id: int):
        e.queue.enqueue(job_id)
        return {"ok": True}

    @space.post("/jobs/{job_id}/pause")
    async def pause_job(e: Here, job_id: int):
        e.queue.pause(job_id)
        return {"ok": True}

    @space.delete("/jobs/{job_id}")
    async def delete_job(e: Here, job_id: int):
        e.queue.delete(job_id)
        return {"ok": True}

    @space.patch("/jobs/{job_id}")
    def rename_job(e: Here, job_id: int, body: JobChange):
        e.folders.rename_job(job_id, body.name)
        return {"ok": True}

    # folders. Names go in the body: they may have slashes.

    @space.get("/folders")
    def list_folders(e: Here):
        return e.folders.overview()

    @space.post("/folders")
    async def add_folder(e: Here, body: FolderIn):
        return {"name": e.folders.create(body.name)}

    @space.patch("/folders")
    async def rename_folder(e: Here, body: FolderIn):
        return {"name": e.folders.rename(body.name, body.to)}

    @space.post("/folders/dissolve")
    async def dissolve_folder(e: Here, body: FolderIn):
        e.folders.dissolve(body.name)
        return {"ok": True}

    @space.post("/folders/move")
    async def move_jobs(e: Here, body: MoveIn):
        e.folders.move(body.jobs, body.to)
        return {"ok": True}

    @app.post("/api/queue/release")
    async def release_queue():
        c.scheduler.release()
        return {"ok": True}

    # reading

    @space.get("/posts")
    def list_posts(e: Here, filters: PostFilter, sort: str = "newest", offset: Page = 0, limit: Annotated[int, Query(ge=1, le=100)] = 30):
        return {"items": [post_view(x) for x in e.posts.page(filters, sort, limit, offset)["items"]]}

    @space.get("/posts/overview")
    def posts_overview(e: Here, filters: PostFilter):
        return e.posts.overview(filters)

    @space.get("/facets")
    def facets(e: Here):
        return {**e.posts.facets(), "sources": e.network.sources(),
                "jobs": [{k: x[k] for k in ("id", "name", "collection", "status", "found", "finished_at")} for x in e.jobs.summaries() if x["has_posts"] and x["found"]]}

    @space.patch("/posts/{post_id}")
    def mark_post(e: Here, post_id: int, body: MarkIn):
        if not e.posts.mark(post_id, body.starred, body.note):
            raise NotFound("post_not_found")
        return {"ok": True}

    @space.get("/follows")
    def list_follows(e: Here, filters: FollowFilter, offset: Page = 0, limit: Annotated[int, Query(ge=1, le=200)] = 50):
        page = e.network.page(filters, limit, offset)
        return {**page, "items": [{**x, "id": str(x["id"])} for x in page["items"]]}

    # networks

    @space.get("/networks")
    def draw_network(e: Here, options: NetworkOptions):
        return e.networks.draw(**options)

    @space.get("/export/network.gexf")
    def export_gexf(e: Here, options: NetworkOptions, grouping: int | None = None):
        return _download(iter([e.networks.gexf(grouping, **options)]), f"{options['kind']}.gexf", "application/gexf+xml")

    @space.get("/export/network.csv")
    def export_ties(e: Here, options: NetworkOptions):
        return _download(e.networks.ties_csv(**options), f"{options['kind']}-ties.csv", "text/csv; charset=utf-8")

    @space.get("/export/network-accounts.csv")
    def export_accounts(e: Here, options: NetworkOptions, grouping: int | None = None):
        return _download(e.networks.accounts_csv(grouping, **options), f"{options['kind']}-accounts.csv", "text/csv; charset=utf-8")

    @space.get("/groupings")
    def list_groupings(e: Here):
        return e.networks.groupings.list()

    @space.post("/groupings")
    def add_grouping(e: Here, body: GroupingIn):
        return {"id": e.networks.save_grouping(body.model_dump())}

    @space.put("/groupings/{grouping_id}")
    def change_grouping(e: Here, grouping_id: int, body: GroupingIn):
        return {"id": e.networks.save_grouping(body.model_dump(), grouping_id)}

    @space.delete("/groupings/{grouping_id}")
    def delete_grouping(e: Here, grouping_id: int):
        e.networks.groupings.delete(grouping_id)
        return {"ok": True}

    # labelling with language models

    @app.get("/api/llm")
    def list_providers():
        return c.providers.overview()

    @app.get("/api/llm/{provider}/models")
    async def list_models(provider: str):
        return await c.providers.models(provider)

    @app.put("/api/llm/{provider}")
    def configure_provider(provider: str, body: KeyIn):
        c.providers.set_url(provider, body.url) if body.url else c.providers.set_key(provider, body.key)
        return {"ok": True}

    @app.delete("/api/llm/{provider}")
    def forget_key(provider: str):
        c.providers.forget_key(provider)
        return {"ok": True}

    @space.get("/rubrics")
    def list_rubrics(e: Here):
        return e.labels.rubrics()

    @space.post("/rubrics")
    def add_rubric(e: Here, body: RubricIn):
        return {"id": e.labelling.save_rubric(body.model_dump())}

    @space.put("/rubrics/{rubric_id}")
    def change_rubric(e: Here, rubric_id: int, body: RubricIn):
        return {"id": e.labelling.save_rubric(body.model_dump(), rubric_id)}

    @space.delete("/rubrics/{rubric_id}")
    def delete_rubric(e: Here, rubric_id: int):
        e.labels.delete_rubric(rubric_id)
        return {"ok": True}

    def run_view(run) -> dict:
        return {**asdict(run), "rubric": run.rubric.data()}

    @space.post("/labels/preview")
    def preview_run(e: Here, body: RunIn):
        return e.labelling.preview(body.rubric, body.provider, body.model, body.params.model_dump())

    @space.get("/labels")
    def list_runs(e: Here):
        return [run_view(x) for x in e.labels.runs()]

    @space.post("/labels")
    async def create_run(e: Here, body: RunIn):
        run_id = e.labelling.create(body.name, body.rubric, body.provider, body.model, body.params.model_dump())
        e.labelling.start(run_id)
        return {"id": run_id}

    @space.get("/labels/{run_id}")
    def read_run(e: Here, run_id: int):
        out = e.labelling.read(run_id)
        return {**out, "run": run_view(out["run"])}

    @space.post("/labels/{run_id}/start")
    async def start_run(e: Here, run_id: int):
        e.labelling.start(run_id)
        return {"ok": True}

    @space.post("/labels/{run_id}/pause")
    async def pause_run(e: Here, run_id: int):
        e.labelling.pause(run_id)
        return {"ok": True}

    @space.delete("/labels/{run_id}")
    async def delete_run(e: Here, run_id: int):
        e.labelling.delete(run_id)
        return {"ok": True}

    @space.get("/labels/{run_id}/items")
    def list_items(e: Here, run_id: int, show: str = "all", label: str = "", offset: Page = 0, limit: Annotated[int, Query(ge=1, le=100)] = 20):
        page = e.labels.items(run_id, show, label, limit, offset)
        fields = ("state", "labels", "certainty", "rationale", "model", "error", "detail", "person", "person_note")
        return {**page, "items": [{**{k: x[k] for k in fields}, "needs_context": bool(x["needs_context"]), "blind": bool(x["blind"]),
                                   "post": post_view(x["post"])} for x in page["items"]]}

    @space.put("/labels/{run_id}/items/{post_id}")
    def review_item(e: Here, run_id: int, post_id: int, body: ReviewIn):
        e.labelling.review(run_id, post_id, body.labels, body.note, body.blind)
        return {"ok": True}

    # files

    @space.get("/export/labels-{run_id}.csv")
    def export_labels(e: Here, run_id: int):
        e.labelling.read(run_id)  # 404 when it does not exist
        return _download(e.archive.labels_csv(run_id), f"labels-{run_id}.csv", "text/csv; charset=utf-8")

    @space.get("/export/posts.csv")
    def export_posts_csv(e: Here, filters: PostFilter):
        return _download(e.archive.posts_csv(filters), "posts.csv", "text/csv; charset=utf-8")

    @space.get("/export/posts.jsonl")
    def export_posts_jsonl(e: Here, filters: PostFilter):
        return _download(e.archive.posts_jsonl(filters), "posts.jsonl", "application/x-ndjson")

    @space.get("/export/follows.csv")
    def export_follows(e: Here, filters: FollowFilter):
        return _download(e.archive.follows_csv(filters), "follows.csv", "text/csv; charset=utf-8")

    @space.post("/import")
    async def import_file(e: Here, request: Request, name: str = "file", collection: str = ""):
        with tempfile.TemporaryFile() as file:
            async for chunk in request.stream():
                file.write(chunk)
            file.seek(0)
            return await run_in_threadpool(e.archive.load, file, name[:200], collection.strip()[:100])

    app.include_router(space)

    # pages

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC))
    return app
