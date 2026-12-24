import csv
import io
from collections import Counter

import networkx
import pytest
from conftest import make_post, make_profile
from fastapi.testclient import TestClient

from x_panopticus.domain.networks import Link, authors_behind, interactions, strongest
from x_panopticus.presentation.api import create_api


def tie(author, retweet=None, quote=None, reply=None, mentions=()):
    return dict(author=author, retweet=retweet, quote=quote, reply=reply, mentions=list(mentions))


def test_a_post_counts_once_per_person_by_its_strongest_tie():
    posts = [tie("Ada", reply="Bob", mentions=["bob", "Eve"]), tie("ada", retweet="Eve", mentions=["Bob"]), tie("Ada", quote="Ada", reply="ADA")]
    assert interactions(posts, ["retweet", "quote", "reply", "mention"]) == [Link("Ada", "Bob", 1), Link("Ada", "Eve", 2)]
    assert interactions(posts, ["mention"]) == [Link("Ada", "Eve", 1)]


def test_large_networks_keep_the_best_connected():
    links = [Link("hub", f"n{i:02}", i + 1) for i in range(10)]
    kept, left_out = strongest(links, 4)
    assert left_out == 7 and {x.target for x in kept} == {"n09", "n08", "n07"}


def test_how_few_wrote_most():
    assert authors_behind(Counter(a=90, b=5, c=5)) == 1 and authors_behind(Counter(a=1, b=1)) == 2 and authors_behind(Counter()) == 0


@pytest.fixture
def client(world):
    ids = {x: i for i, x in enumerate(["Ada", "Bob", "Eve", "Star", "Odd"], 1)}
    for source, targets in {"ada": ["Bob", "Star"], "Bob": ["Ada", "Star", "Odd"], "Eve": ["Star"]}.items():
        world.e.network.save_follows(source, [make_profile(ids[x], x) for x in targets])
    with TestClient(create_api(world.c), base_url="http://localhost:8787", headers={"x-panopticus": "1"}) as c:
        c.world = world
        yield c


def links(client, **params):
    return {tuple(x) for x in client.get("/api/environments/1/networks", params=params).json()["links"]}


def test_follow_networks(client):
    out = client.get("/api/environments/1/networks", params={"kind": "follows"}).json()
    assert {(a.lower(), b.lower()) for a, b, _ in out["links"]} == {("ada", "bob"), ("bob", "ada")}
    assert [x["name"].lower() for x in out["nodes"]] == ["bob", "eve", "ada"] and out["collected"] == 3  # Eve is there, alone
    shared = links(client, kind="shared", least=3)
    assert {b for _, b, _ in shared} == {"Star"} and len(shared) == 3
    assert len({a.lower() for a, *_ in links(client, kind="shared", least=1)}) == 3
    nodes = client.get("/api/environments/1/networks", params={"kind": "shared", "least": 1}).json()["nodes"]
    assert len({x["name"].lower() for x in nodes}) == len(nodes) == 5  # one account, one node, whatever the capitals
    assert all(0 <= x["x"] <= 1 and 0 <= x["y"] <= 1 for x in nodes)


def test_interactions_and_exports(client):
    user = lambda name: {"id": 9, "username": name}  # noqa: E731
    client.world.e.posts.save([make_post(1, "ada", inReplyToTweetId=5, inReplyToUser=user("Bob"), mentionedUsers=[user("Bob")]), make_post(2, "ada", mentionedUsers=[user("Bob")]),
                               make_post(3, "eve", "RT @Odd: hi"), make_post(4, "eve", quotedTweet=make_post(8, "ada"), date="2020-01-01 00:00:00+00:00")], "q", "search")
    every = "retweet,quote,reply,mention"
    assert links(client, kind="interactions", ways=every) == {("ada", "Bob", 2), ("eve", "Odd", 1), ("eve", "ada", 1)}
    assert links(client, kind="interactions", ways=every, least=2) == {("ada", "Bob", 2)}
    assert links(client, kind="interactions", ways=every, since="2022-01-01", author="eve") == {("eve", "Odd", 1)}
    assert client.get("/api/environments/1/networks", params={"kind": "interactions"}).json()["code"] == "bad_network"
    params = {"kind": "interactions", "ways": every}
    graph = networkx.read_gexf(io.BytesIO(client.get("/api/environments/1/export/network.gexf", params=params).content))
    assert graph.edges["ada", "Bob"]["weight"] == 2 and graph.nodes["ada"]["collected"] is False  # two posts say little about ada
    assert "viz" in graph.nodes["ada"]
    rows = list(csv.DictReader(io.StringIO(client.get("/api/environments/1/export/network.csv", params=params).content.decode("utf-8-sig"))))
    assert {"source": "ada", "target": "Bob", "weight": "2"} in rows


def test_the_drawing_is_reproducible_and_empty_is_fine(client):
    first, second = (client.get("/api/environments/1/networks", params={"kind": "shared", "least": 1}).json() for _ in range(2))
    assert first == second
    assert client.get("/api/environments/1/networks", params={"kind": "shared", "least": 9}).json()["nodes"] == []


@pytest.mark.parametrize("method", ["louvain", "leiden", "greedy", "propagation"])
def test_every_method_finds_two_obvious_groups_without_moving_the_drawing(client, method):
    for side in ("a", "b"):
        for i in range(5):
            client.world.e.posts.save([make_post(1000 * ord(side) + 10 * i + j, f"{side}{i}", mentionedUsers=[{"username": f"{side}{j}"}]) for j in range(5)], "q", "search")
    client.world.e.posts.save([make_post(7, "a0", mentionedUsers=[{"username": "b0"}])], "q", "search")
    base = {"kind": "interactions", "ways": "mention"}
    plain, out = client.get("/api/environments/1/networks", params=base).json(), client.get("/api/environments/1/networks", params={**base, "method": method}).json()
    groups = {}
    for x in out["nodes"]:
        groups.setdefault(x["group"], set()).add(x["name"][0])
    assert list(groups.values()) in ([{"a"}, {"b"}], [{"b"}, {"a"}])
    assert [(x["x"], x["y"]) for x in out["nodes"]] == [(x["x"], x["y"]) for x in plain["nodes"]]


def test_groups_made_by_a_person_reach_the_files(client):
    body = {"name": "Camps", "groups": [{"id": 1, "name": "Core", "colour": "#102030"}], "members": {"Star": {"group": 1, "sure": True}, "bob": {"group": 1}, "eve": {"group": 9}}}
    id = client.post("/api/environments/1/groupings", json=body).json()["id"]
    saved = client.get("/api/environments/1/groupings").json()[0]
    assert saved["members"] == {"star": {"group": 1, "sure": True}, "bob": {"group": 1, "sure": False}}  # group 9 does not exist
    params = {"kind": "shared", "least": 1, "grouping": id}
    graph = networkx.read_gexf(io.BytesIO(client.get("/api/environments/1/export/network.gexf", params=params).content))
    assert graph.nodes["Star"]["my_group"] == "Core" and graph.nodes["Star"]["viz"]["color"]["g"] == 0x20 and graph.nodes["Odd"]["my_group"] == ""
    rows = {x["account"].lower(): x for x in csv.DictReader(io.StringIO(client.get("/api/environments/1/export/network-accounts.csv", params=params).content.decode("utf-8-sig")))}
    assert (rows["star"]["my_group"], rows["star"]["decided_by_person"], rows["bob"]["decided_by_person"]) == ("Core", "True", "False")
    assert client.put(f"/api/environments/1/groupings/{id}", json={**body, "name": " "}).json()["code"] == "grouping_name"
    assert client.put(f"/api/environments/1/groupings/{id}", json={**body, "groups": [{"id": 1, "colour": "red"}]}).json()["code"] == "bad_grouping"
    client.delete(f"/api/environments/1/groupings/{id}")
    assert client.get("/api/environments/1/export/network.gexf", params=params).status_code == 404
