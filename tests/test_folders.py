from conftest import make_post, make_profile
from test_api import client, load  # noqa: F401


def folders(client):
    return {x["name"]: (x["jobs"], x["posts"], x["loose"]) for x in client.get("/api/environments/1/folders").json()["folders"]}


def total(client, **params):
    return client.get("/api/environments/1/posts/overview", params=params).json()["total"]


def jobs(client):
    return {x["name"]: x for x in client.get("/api/environments/1/jobs").json()}


def test_an_imported_file_becomes_a_finished_collection(client):
    load(client, make_post(1, busca="from:ada"), make_post(2, busca="from:ada"), make_post(3, "bob"), name="a.jsonl", collection="A")
    load(client, make_post(1, busca="from:ada"), {"id": 5, "username": "eve", "seguido_por": "ada"}, name="b.jsonl")
    a, b = jobs(client)["a.jsonl"], jobs(client)["b.jsonl"]
    assert (a["status"], a["kind"], a["steps"], a["found"], a["new"], a["collection"]) == ("done", "import", 2, 3, 3, "A")
    assert (b["found"], b["new"], b["collection"]) == (2, 1, "")
    assert total(client, job=a["id"]) == 3 and folders(client)["A"] == (1, 3, 0)
    load(client, {"broken": 1}, name="c.jsonl")
    assert "c.jsonl" not in jobs(client)


def test_moving_a_collection_takes_its_posts_along(client):
    load(client, make_post(1, busca="x"), make_post(2, busca="same"), name="one", collection="A")
    load(client, make_post(2, busca="same"), make_post(3, busca="y"), name="two", collection="A")
    one = jobs(client)["one"]["id"]
    assert client.post("/api/environments/1/folders/move", json={"jobs": [one], "to": " B "}).json() == {"ok": True}
    assert folders(client) == {"A": (1, 2, 0), "B": (1, 2, 0), "": (0, 0, 0)}
    assert total(client, collection="A") == 2 and total(client, collection="B") == 2  # post 2 was found by both
    client.post("/api/environments/1/folders/move", json={"jobs": [one, jobs(client)["two"]["id"]], "to": ""})
    assert folders(client) == {"A": (0, 0, 0), "B": (0, 0, 0), "": (2, 3, 0)}
    assert client.post("/api/environments/1/folders/move", json={"jobs": [999], "to": "A"}).status_code == 404


def test_folders_are_created_renamed_joined_and_undone_without_losing_posts(client):
    load(client, make_post(1, busca="x"), name="one", collection="A")
    load(client, make_post(1, busca="x"), make_post(2, busca="y"), name="two", collection="B")
    assert client.post("/api/environments/1/folders", json={"name": "Empty / one"}).json() == {"name": "Empty / one"}
    assert client.post("/api/environments/1/folders", json={"name": "a"}).json()["code"] == "folder_exists"
    assert client.post("/api/environments/1/folders", json={"name": "  "}).status_code == 422
    client.patch("/api/environments/1/folders", json={"name": "Empty / one", "to": "C"})
    client.patch("/api/environments/1/folders", json={"name": "A", "to": "B"})
    assert folders(client) == {"B": (2, 2, 0), "C": (0, 0, 0), "": (0, 0, 0)}
    client.post("/api/environments/1/folders/dissolve", json={"name": "B"})
    assert folders(client) == {"C": (0, 0, 0), "": (2, 2, 0)} and total(client) == 2


def test_posts_stay_in_the_folder_when_the_collection_is_deleted(client):
    load(client, make_post(1, busca="x"), name="one", collection="A")
    client.delete(f"/api/environments/1/jobs/{jobs(client)['one']['id']}")
    assert folders(client)["A"] == (0, 1, 1)


def test_a_running_collection_is_not_moved(client):
    job = client.world.add(queue=False, mode="raw", queries="x")
    client.world.e.jobs.set_status(job, "running")
    for path, body in (("move", {"jobs": [job], "to": "B"}), ("dissolve", {"name": "study"})):
        assert client.post(f"/api/environments/1/folders/{path}", json=body).json()["code"] == "pause_first"
    client.world.e.jobs.set_status(job, "draft")


def test_reused_searches_count_in_both_folders(world):
    posts, repo = world.e.posts, world.e.jobs
    posts.save([make_post(1)], "q", "search", "old")
    job = repo.create("again", "search", {}, repo_steps("q"), "new", "", False)
    repo.update_step(repo.steps(job)[0].id, state="done", found=1)
    assert posts.overview({"collection": "new"})["total"] == posts.overview({"collection": "old"})["total"] == 1


def repo_steps(*queries):
    from x_panopticus.domain.model import StepPlan
    return [StepPlan("search", q, q) for q in queries]


def test_sample_and_read_from_several_collections(client):
    for name, ids in (("one", (1, 2)), ("two", (3,)), ("three", (4, 5))):
        load(client, *(make_post(i, busca=name) for i in ids), name=name, collection="A")
    found = jobs(client)
    chosen = f"{found['one']['id']},{found['two']['id']}"
    assert total(client, job=chosen) == 3 and client.get("/api/environments/1/posts", params={"job": "1;2"}).status_code == 422
    rubric = client.post("/api/environments/1/rubrics", json={"name": "r", "categories": [{"name": "a", "definition": "x"}, {"name": "b", "definition": "y"}]}).json()["id"]
    body = {"rubric": rubric, "provider": "ollama", "model": "fake-1", "params": {"filters": {"job": chosen}, "size": 100, "seed": 1}}
    out = client.post("/api/environments/1/labels/preview", json=body).json()
    assert (out["size"], out["matching"]) == (3, 3)


def test_rename_a_collection_and_see_where_things_are(client):
    load(client, make_post(1), name="one")
    client.world.e.network.save_follows("ada", [make_profile(9, "eve")])
    client.patch(f"/api/environments/1/jobs/{jobs(client)['one']['id']}", json={"name": "First"})
    assert "First" in jobs(client) and [x["name"] for x in client.get("/api/environments/1/facets").json()["jobs"]] == ["First"]
    stored = client.get("/api/environments/1/folders").json()["stored"]
    assert stored["posts"] == 1 and stored["lists"] == 1 and stored["bytes"] > 0 and stored["file"]
