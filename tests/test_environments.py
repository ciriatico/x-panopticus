import asyncio
import sqlite3

import pytest
from conftest import World, make_post
from test_api import client, load  # noqa: F401
from test_labelling import RUBRIC


def make(client, name):
    return client.post("/api/environments", json={"name": name}).json()["id"]


def named(client):
    return {x["name"]: x for x in client.get("/api/environments").json()}


def test_nothing_in_one_environment_shows_up_in_another(client):
    covid = f"/api/environments/{make(client, 'COVID')}"
    load(client, make_post(1, busca="x"), {"id": 5, "username": "eve", "seguido_por": "ada"}, name="one", collection="A")
    client.post("/api/environments/1/rubrics", json=RUBRIC)
    assert client.get(f"{covid}/posts/overview").json()["total"] == 0
    for path in ("jobs", "rubrics", "labels", "groupings", "posts", "follows"):
        out = client.get(f"{covid}/{path}").json()
        assert (out if isinstance(out, list) else out["items"]) == [], path
    assert [x["name"] for x in client.get(f"{covid}/folders").json()["folders"]] == [""]
    # The same post can be in both, with its own note in each.
    client.post(f"{covid}/import", content=client.get("/api/environments/1/export/posts.jsonl").content)
    client.patch(f"{covid}/posts/1", json={"note": "only here"})
    notes = [client.get(f"/api/environments/{x}/posts").json()["items"][0]["note"] for x in (1, covid[-1])]
    assert notes == ["", "only here"]


def test_names(client):
    make(client, "COVID")
    assert client.post("/api/environments", json={"name": " covid "}).json()["code"] == "environment_exists"
    assert client.post("/api/environments", json={"name": " "}).json()["code"] == "no_environment_name"
    client.patch("/api/environments/1", json={"name": "Far right"})
    assert client.patch("/api/environments/1", json={"name": "far right"}).status_code == 200
    assert [x["name"] for x in client.get("/api/state").json()["environments"]] == ["far right", "COVID"]
    assert client.get("/api/environments/99/jobs").json()["code"] == "environment_not_found"


def test_files_are_named_after_the_environment_and_never_reused(client):
    folder = client.world.c.folder
    (folder / "covid.db").write_text("someone else's")
    names = ["COVID", "../../Vacinação & máscaras", "疫情", "app", "Panopticus"]
    for name in names:
        make(client, name)
    files = [x["file"].rsplit("/", 1)[1] for x in client.get("/api/environments").json()]
    assert files == ["panopticus.db", "covid-2.db", "vacinacao-mascaras.db", "environment.db", "app-2.db", "panopticus-2.db"]
    assert all((folder / x).exists() for x in files) and (folder / "covid.db").read_text() == "someone else's"


def test_deleting_takes_only_that_environment(client):
    assert client.delete("/api/environments/1").json()["code"] == "last_environment"
    covid = make(client, "COVID")
    load(client, make_post(1))
    file = client.world.c.folder / "covid.db"
    assert file.exists() and client.delete(f"/api/environments/{covid}").json() == {"ok": True}
    assert list(client.world.c.folder.glob("covid*")) == [] and list(named(client)) == [""]
    assert client.get("/api/environments/1/posts/overview").json()["total"] == 1
    assert make(client, "Other") > covid  # an old address must not open a new environment


def test_a_running_environment_is_not_deleted(client):
    covid = make(client, "COVID")
    space = client.world.c.environments.get(covid)
    space.queue.current = 7
    assert client.delete(f"/api/environments/{covid}").json()["code"] == "pause_first"
    assert client.get("/api/state").json()["running"] == {"environment": covid, "job": 7}
    space.queue.current = None


def test_one_queue_in_the_order_things_were_added(world):
    other = world.c.environments.get(world.c.environments.create("COVID"))
    spaces = [world.e, other, world.e]
    for i, space in enumerate(spaces):
        world.x.pages[f"q{i}"] = [[make_post(100 + i)]]
        job = space.job_service.create(f"j{i}", "search", {"mode": "raw", "queries": f"q{i}"}, "", "", True)
        space.db.run("UPDATE jobs SET queued_at=? WHERE id=?", (f"2026-01-01T00:00:0{i}", job))
    world.drain()
    assert [x for x in world.x.sent if x != "news"] == ["q0", "q1", "q2"]
    assert [x.posts.overview({})["total"] for x in (world.e, other)] == [2, 1]
    assert world.c.requests.today("reader") == len(world.x.sent)  # one account, one count
    assert sum(x["requests"] for space in (world.e, other) for x in space.jobs.summaries()) == len(world.x.sent)
    assert len([x for x in world.slept if x > 0]) == len(world.x.sent) - 1  # the pace does not restart


def test_a_lost_account_holds_and_frees_every_environment(world):
    other = world.c.environments.get(world.c.environments.create("COVID"))
    world.x.pages.update({"a": [[make_post(1)]], "b": [[make_post(2)]]})
    job = other.job_service.create("j", "search", {"mode": "raw", "queries": "a"}, "", "", True)
    mine = world.add(mode="raw", queries="b")
    world.x.lost.add("reader")
    world.drain()
    assert world.c.settings.hold() == "session_invalid" and world.x.sent == []
    world.x.lost.clear()
    asyncio.run(world.c.accounts.add("reader", "c" * 40, "d" * 160))
    world.drain()
    assert other.jobs.get(job).status == world.job(mine).status == "done"


@pytest.fixture
def old_data(tmp_path):
    """A folder from before environments existed, when one file held everything."""
    con = sqlite3.connect(tmp_path / "panopticus.db")
    con.executescript("""
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO settings VALUES ('settings', '{"page_pause": 33}'), ('hold', '"rate_limit"');
        CREATE TABLE requests (at TEXT NOT NULL, day TEXT NOT NULL, op TEXT NOT NULL, job_id INTEGER, account TEXT NOT NULL COLLATE NOCASE);
        INSERT INTO requests VALUES ('2025-01-01', '2025-01-01', 'Search', 1, 'veteran'), ('2025-01-01', '2025-01-01', 'Search', 1, 'veteran');
        CREATE TABLE accounts (username TEXT PRIMARY KEY COLLATE NOCASE, added_at TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
          in_use INTEGER NOT NULL DEFAULT 0, down_at TEXT, down_reason TEXT NOT NULL DEFAULT '');
        INSERT INTO accounts VALUES ('veteran', '2025-01-01', 'mine', 1, NULL, '');
        CREATE TABLE jobs (id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, params TEXT NOT NULL,
          collection TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', status TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '',
          detail TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, queued_at TEXT, started_at TEXT, finished_at TEXT);
        INSERT INTO jobs (name, kind, params, status, created_at) VALUES ('old one', 'search', '{}', 'done', '2025-01-01');""")
    con.commit()
    con.close()
    return tmp_path


def test_data_from_before_environments_becomes_the_first_one(old_data):
    for _ in range(2):  # opening again must not copy again
        world = World(old_data, account="reader")
        assert [(x.id, x.name, x.file) for x in world.c.environments.book.all()] == [(1, "", "panopticus.db")]
        [job] = world.e.jobs.summaries()
        assert (job["name"], job["requests"]) == ("old one", 2)
        assert world.c.settings.load().page_pause == 33 and world.c.settings.hold() == "rate_limit"
        veteran = next(x for x in world.c.accounts.book.list() if x.username == "veteran")
        assert veteran.note == "mine" and veteran.in_use and veteran.requests_total == 2
        world.c.close()


def test_description(client):
    covid = client.post("/api/environments", json={"name": "COVID", "description": " Vaccines, 2021 "}).json()["id"]
    assert named(client)["COVID"]["description"] == "Vaccines, 2021"
    client.patch(f"/api/environments/{covid}", json={"name": "COVID", "description": "Vaccines\nand masks"})
    assert named(client)["COVID"]["description"] == "Vaccines\nand masks" and named(client)[""]["description"] == ""


def test_a_list_without_descriptions_gains_them(tmp_path):
    con = sqlite3.connect(tmp_path / "app.db")
    con.executescript("""CREATE TABLE environments (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, file TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL);
        INSERT INTO environments VALUES (1, 'Mine', 'panopticus.db', '2026-01-01');""")
    con.close()
    world = World(tmp_path)
    assert [(x.name, x.description) for x in world.c.environments.book.all()] == [("Mine", "")]
    world.c.close()
