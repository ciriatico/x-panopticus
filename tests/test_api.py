import csv
import io
import json

import pytest
from conftest import make_post
from fastapi.testclient import TestClient

from x_panopticus.presentation.api import create_api

JSON = {"x-panopticus": "1"}


@pytest.fixture
def client(world):
    with TestClient(create_api(world.c), base_url="http://localhost:8787", headers=JSON) as c:
        c.world = world
        yield c


def lines(*items):
    return "\n".join(json.dumps(x) for x in items).encode()


def load(client, *items, **params):
    return client.post("/api/environments/1/import", params=params, content=lines(*items)).json()


def test_other_sites_cannot_reach_the_app(client):
    assert client.get("/api/state", headers={"host": "evil.example"}).status_code == 403
    assert client.post("/api/queue/release", headers={"x-panopticus": ""}).status_code == 403


def test_cookies_never_come_back(client):
    secret = "c" * 40
    assert client.post("/api/accounts", json={"username": "@New", "auth_token": secret, "ct0": "d" * 160}).json() == {"username": "New"}
    assert secret not in client.get("/api/state").text
    bad = client.post("/api/accounts", json={"username": "x", "auth_token": "super secret!", "ct0": "zz"})
    assert bad.status_code == 422 and "secret!" not in bad.text


def test_import_from_the_old_scripts_search_and_export(client):
    out = load(client, make_post(2000000000000000003, text="Ônibus grátis já", busca="from:ada", coletado_em="2026-12-01T00:00:00+00:00"),
               make_post(11, "bob", text="nada =1+1", resposta_a="99"), {"broken": 1},
               {"id": 5, "username": "eve", "followers": 9, "seguido_por": "ada", "coletado_em": "2026-12-01"}, name="old.jsonl", collection="buses")
    assert out == {"read": 4, "posts": 2, "new_posts": 2, "follows": 1, "skipped": 1}
    found = client.get("/api/environments/1/posts", params={"text": "onibus gratis ja"}).json()["items"]
    assert [x["id"] for x in found] == ["2000000000000000003"] and found[0]["sources"][0]["query"] == "from:ada"
    assert client.get("/api/environments/1/posts/overview", params={"collection": "buses"}).json()["total"] == 2
    client.patch("/api/environments/1/posts/11", json={"starred": True, "note": "read again"})
    rows = list(csv.DictReader(io.StringIO(client.get("/api/environments/1/export/posts.csv").content.decode("utf-8-sig"))))
    assert rows[1]["url"] == "https://x.com/ada/status/2000000000000000003" or rows[0]["url"].endswith("2000000000000000003")
    assert client.get("/api/environments/1/follows", params={"source": "ada"}).json()["items"][0]["username"] == "eve"
    assert client.get("/api/environments/1/export/follows.csv").text.splitlines()[1].startswith("ada,eve,5")


def test_jsonl_round_trip_keeps_marks_and_origins(client, tmp_path):
    from x_panopticus.infrastructure.sqlite.database import Database
    from x_panopticus.infrastructure.sqlite.repositories import SqliteJobs, SqliteNetwork, SqlitePosts
    from x_panopticus.application.archive import Archive
    load(client, make_post(11, query="q1"), name="a", collection="c1")
    client.patch("/api/environments/1/posts/11", json={"starred": True, "note": "n"})
    exported = client.get("/api/environments/1/export/posts.jsonl").content
    other = Database(tmp_path / "other.db")
    posts = SqlitePosts(other)
    Archive(posts, SqliteNetwork(other), None, SqliteJobs(other)).load(exported.splitlines(), "x")
    row = posts.page({}, "newest", 1, 0)["items"][0]
    assert (row["starred"], row["note"], row["sources"][0]["query"], row["sources"][0]["collection"]) == (1, "n", "q1", "c1")
    assert [(x["name"], x["collection"], x["found"]) for x in SqliteJobs(other).summaries()] == [("x", "c1", 1)]
    other.close()


@pytest.mark.parametrize("text", ['"', "a OR", "OR", "(", "x* -y NEAR(", "col:x", "'; DROP"])
def test_any_search_text_is_safe(client, text):
    assert client.get("/api/environments/1/posts", params={"text": text}).status_code == 200


def test_jobs_through_the_api(client):
    body = {"kind": "search", "params": {"accounts": "ada"}, "name": "one"}
    assert client.post("/api/environments/1/plan", json=body).json()["steps"][0]["label"] == "from:ada"
    job = client.post("/api/environments/1/jobs", json=body).json()["id"]
    assert client.get(f"/api/environments/1/jobs/{job}").json()["status"] == "draft"
    assert client.post("/api/environments/1/plan", json={"kind": "search", "params": {}}).json()["code"] == "empty_query"
    assert client.post(f"/api/environments/1/jobs/{job}/pause").status_code == 409
    client.delete(f"/api/environments/1/jobs/{job}")
    assert client.get(f"/api/environments/1/jobs/{job}").status_code == 404


def test_settings_are_clamped(client):
    out = client.put("/api/settings", json={"page_pause": 0, "daily_cap": 50, "unknown": 1}).json()
    assert out["page_pause"] == 3 and out["daily_cap"] == 50 and "unknown" not in out
