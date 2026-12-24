import asyncio
import csv
import io
import json
import stat
from collections import Counter

import anthropic
import httpx
import httpx2
import openai
import pytest
from conftest import make_post
from fastapi.testclient import TestClient

from x_panopticus.domain.errors import DomainError
from x_panopticus.domain.labelling import (
    AnswerRejected, LabellerStopped, Rubric, agreement, answer_schema, draw, post_prompt, read_answer, system_prompt)
from x_panopticus.infrastructure.llm.hosted import Claude, OpenAI
from x_panopticus.infrastructure.llm.ollama import Ollama
from x_panopticus.presentation.api import create_api

RUBRIC = {"name": "Hostility", "instructions": "", "categories": [{"name": "attack", "definition": "insults"}, {"name": "defence", "definition": ""}]}
ONE, MANY = Rubric.of(RUBRIC), Rubric.of({**RUBRIC, "multiple": True})
GOOD = {"rationale": "x", "label": "attack", "certainty": "clear", "needs_context": False}


# rules

def test_sample_is_reproducible_even_and_complete():
    posts = [(i, "big") for i in range(1000)] + [(2000 + i, "small") for i in range(3)] + [(3000 + i, "mid") for i in range(40)]
    chosen = draw(posts, 60, 7)
    group = dict(posts)
    assert chosen == draw(posts[::-1], 60, 7) != draw(posts, 60, 8)
    assert Counter(group[x] for x in chosen) == {"small": 3, "mid": 28, "big": 29} and len(set(chosen)) == 60
    assert sorted(draw(posts, 9999, 1)) == sorted(group)
    for size in range(1, 80):
        assert len(draw(posts, size, 1)) == size


@pytest.mark.parametrize("change, code", [({"name": " "}, "rubric_name"), ({"categories": []}, "rubric_categories"),
                                          ({"categories": [{"name": "A"}, {"name": "a"}]}, "rubric_repeated"), ({"categories": [{"name": "None"}]}, "rubric_repeated"),
                                          ({"categories": [{"name": "", "definition": "x"}]}, "rubric_categories")])
def test_rubric_problems(change, code):
    with pytest.raises(DomainError) as error:
        Rubric.of({**RUBRIC, **change})
    assert error.value.code == code


def test_answers_must_follow_the_rubric():
    assert read_answer(ONE, GOOD).labels == ["attack"] and read_answer(ONE, {**GOOD, "label": "none"}).labels == []
    assert read_answer(MANY, {**GOOD, "labels": ["defence", "attack", "attack"]}).labels == ["attack", "defence"]
    for bad in ({**GOOD, "label": "other"}, {}, {**GOOD, "certainty": "very"}, {**GOOD, "needs_context": "no"}, [], {**GOOD, "label": None}):
        with pytest.raises(AnswerRejected):
            read_answer(ONE, bad)


def test_the_author_is_hidden_unless_asked():
    post = make_post(1, "ada", "hi", quotedTweet=make_post(2, "bob", "yo"))
    assert "ada" not in post_prompt(post, False) and "bob" not in post_prompt(post, False) and "yo" in post_prompt(post, False)
    assert "ada" in post_prompt(post, True) and "bob" in post_prompt(post, True)


def test_agreement():
    A, D = ["attack"], ["defence"]
    out = agreement(ONE, [(A, A)] * 20 + [(A, D)] * 5 + [(D, A)] * 10 + [(D, D)] * 15)
    assert out["exact"] == .7 and out["kappa"] == pytest.approx(.4)  # the textbook example
    assert out["categories"][0] == {"name": "attack", "model": 25, "person": 30, "both": 20, "kappa": pytest.approx(.4)}
    assert agreement(ONE, []) is None and agreement(ONE, [(A, A)])["kappa"] is None


# runs

@pytest.fixture
def client(world):
    world.e.posts.save([make_post(i, "ada" if i % 3 else "bob", f"an attack {i}" if i % 2 else f"calm {i}", date=f"202{i % 3}-01-08 12:00:00+00:00") for i in range(1, 31)], "q", "search")
    world.e.posts.save([make_post(99, text="RT @x: attack", retweetedTweet=make_post(98))], "q", "search")
    with TestClient(create_api(world.c), base_url="http://localhost:8787", headers={"x-panopticus": "1"}) as c:
        c.world = world
        c.rubric = c.post("/api/environments/1/rubrics", json=RUBRIC).json()["id"]
        yield c


def begin(client, provider="ollama", **params):
    return client.post("/api/environments/1/labels", json={"rubric": client.rubric, "provider": provider, "model": "fake-1", "params": {"size": 10, "seed": 5, "filters": {"type": "own"}, **params}}).json()["id"]


def finished(client, run):
    import time
    for _ in range(200):
        if (out := client.get(f"/api/environments/1/labels/{run}").json())["run"]["status"] != "running":
            return out
        time.sleep(.02)
    raise AssertionError("still running")


def items(client, run, **params):
    return client.get(f"/api/environments/1/labels/{run}/items", params={"limit": 100, **params}).json()


def test_preview_sends_nothing(client):
    body = {"rubric": client.rubric, "provider": "claude", "model": "m", "params": {"size": 12, "split": "author", "filters": {"type": "own"}}}
    out = client.post("/api/environments/1/labels/preview", json=body).json()
    assert (out["matching"], out["size"], out["groups"]) == (30, 12, {"ada": 6, "bob": 6}) and out["cost"] > 0 and "insults" in out["system"]
    assert client.world.hosted.seen == [] and client.get("/api/environments/1/labels").json() == []


def test_run_review_and_export(client):
    run = begin(client)
    out = finished(client, run)
    assert out["run"]["status"] == "done" and out["run"]["counts"] == {"total": 10, "done": 10, "failed": 0, "reviewed": 0}
    assert out["run"]["tokens_in"] == 1000 and out["agreement"] is None
    page = items(client, run)["items"]
    hit = next(x for x in page if x["labels"])
    miss = next(x for x in page if not x["labels"])
    url = f"/api/environments/1/labels/{run}/items/"
    client.put(url + hit["post"]["id"], json={"labels": ["attack"], "note": "clear", "blind": True})
    client.put(url + miss["post"]["id"], json={"labels": ["defence"], "blind": False})
    assert client.put(url + miss["post"]["id"], json={"labels": ["nope"]}).json()["code"] == "bad_labels"
    out = client.get(f"/api/environments/1/labels/{run}").json()
    assert out["agreement"]["n"] == 1 and out["not_blind"] == 1
    assert [x["post"]["id"] for x in items(client, run, show="disagree")["items"]] == [miss["post"]["id"]] and items(client, run, show="unreviewed")["total"] == 8
    rows = list(csv.DictReader(io.StringIO(client.get(f"/api/environments/1/export/labels-{run}.csv").content.decode("utf-8-sig"))))
    row = next(x for x in rows if x["id"] == hit["post"]["id"])
    assert len(rows) == 10 and (row["model_labels"], row["person_labels"], row["person_note"], row["model"]) == ("attack", "attack", "clear", "fake-1")
    # another model over the same posts keeps the human decisions
    second = begin(client, "claude", same_as=run)
    assert finished(client, second)["run"]["counts"]["reviewed"] == 2
    assert [x["post"]["id"] for x in items(client, second)["items"]] == [x["post"]["id"] for x in page]
    client.delete(f"/api/environments/1/labels/{run}")
    assert client.get(f"/api/environments/1/labels/{run}").status_code == 404 and client.get("/api/environments/1/posts/overview").json()["total"] == 31


def test_editing_a_rubric_does_not_change_past_runs(client):
    run = begin(client)
    finished(client, run)
    client.put(f"/api/environments/1/rubrics/{client.rubric}", json={**RUBRIC, "name": "New", "categories": [{"name": "other"}]})
    assert client.get(f"/api/environments/1/labels/{run}").json()["run"]["rubric"]["name"] == "Hostility"


def test_a_bad_answer_marks_the_post_and_can_be_retried(client):
    client.world.local.wrong = {"attack 7": AnswerRejected("refused", "", 50, 0)}
    run = begin(client, size=30)
    out = finished(client, run)
    assert out["run"]["status"] == "done" and out["run"]["counts"]["failed"] == 1 and out["run"]["tokens_in"] == 2950
    client.world.local.wrong = {}
    client.post(f"/api/environments/1/labels/{run}/start")
    assert finished(client, run)["run"]["counts"]["done"] == 30 and len(client.world.local.seen) == 31


def test_a_dead_provider_pauses_and_resuming_continues(client):
    client.world.local.wrong = {"calm": LabellerStopped("llm_rate", "slow down")}
    run = begin(client)
    out = finished(client, run)
    assert (out["run"]["status"], out["run"]["reason"]) == ("paused", "llm_rate") and out["run"]["counts"]["failed"] == 0
    client.world.local.wrong = {"calm": AnswerRejected("bad_answer"), "attack": AnswerRejected("bad_answer")}
    client.post(f"/api/environments/1/labels/{run}/start")
    assert finished(client, run)["run"]["reason"] == "too_many_failures"
    client.world.local.wrong = {}
    client.post(f"/api/environments/1/labels/{run}/start")
    assert finished(client, run)["run"]["counts"]["done"] == 10


def test_pause_keeps_answers(client):
    client.world.local.delay = .05
    run = begin(client, size=30)
    assert client.delete(f"/api/environments/1/labels/{run}").json()["code"] == "pause_first"
    client.post(f"/api/environments/1/labels/{run}/pause")
    out = finished(client, run)
    assert (out["run"]["status"], out["run"]["reason"]) == ("paused", "user") and out["run"]["counts"]["done"] < 30


def test_keys_are_write_only_and_private(client):
    assert client.put("/api/llm/claude", json={"key": "sk-secret-1"}).status_code == 200
    out = client.get("/api/llm")
    assert "sk-secret-1" not in out.text and [x["ready"] for x in out.json()] == [True, True]
    assert stat.S_IMODE(client.world.keys.path.stat().st_mode) == 0o600
    assert client.put("/api/llm/claude", json={"key": "two words"}).json()["code"] == "bad_key"
    assert client.put("/api/llm/ollama", json={"url": "file:///etc/passwd"}).json()["code"] == "bad_url"
    client.delete("/api/llm/claude")
    assert client.get("/api/llm").json()[1]["ready"] is False


# providers, over a fake network

class Net:
    """Answers with what it is told and keeps the requests."""
    def __init__(self, lib):
        self.lib, self.sent, self.reply = lib, [], (200, {})

    def __call__(self, request):
        self.sent.append((request.url.path, json.loads(request.content or b"null"), dict(request.headers)))
        status, body = self.reply(request) if callable(self.reply) else self.reply
        return self.lib.Response(status, json=body)


def ask(provider, model="m", effort="low"):
    return asyncio.run(provider.answer(model, system_prompt(ONE), "{}", answer_schema(ONE), effort))


def code_of(error, provider, **kw):
    with pytest.raises(error) as caught:
        ask(provider, **kw)
    return caught.value


@pytest.fixture
def claude(world):
    world.keys.set("claude", "sk-a")
    net = Net(httpx2)
    provider = Claude(world.keys, max_retries=0, http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(net)))
    return provider, net


def message(text=json.dumps(GOOD), stop="end_turn"):
    return 200, {"id": "m", "type": "message", "role": "assistant", "model": "claude-opus-5-6", "content": [{"type": "text", "text": text}] if text else [],
                 "stop_reason": stop, "stop_sequence": None, "usage": {"input_tokens": 10, "cache_read_input_tokens": 90, "cache_creation_input_tokens": 0, "output_tokens": 7}}


def test_claude(claude):
    provider, net = claude
    net.reply = message()
    out = ask(provider, "claude-opus-5-6")
    assert (out.data, out.tokens_in, out.tokens_out) == (GOOD, 100, 7)
    path, body, headers = net.sent[0]
    assert path == "/v1/messages" and "sk-a" in headers["authorization"] and body["output_config"]["effort"] == "low" and body["output_config"]["format"]["schema"] == answer_schema(ONE)
    assert not {"temperature", "thinking", "tools"} & set(body)
    net.reply = message("", "refusal")
    refused = code_of(AnswerRejected, provider)
    assert (refused.code, refused.tokens_in) == ("refused", 100)
    net.reply = message('{"rat', "max_tokens")
    assert code_of(AnswerRejected, provider).code == "cut_short"
    net.reply = message("", "schema_enforcement_failed")
    assert code_of(AnswerRejected, provider).code == "bad_answer"


@pytest.mark.parametrize("status, kind, code", [(401, LabellerStopped, "llm_key"), (404, LabellerStopped, "llm_model"), (429, LabellerStopped, "llm_rate"),
                                                (529, LabellerStopped, "llm_down"), (400, AnswerRejected, "llm_refused_request")])
def test_claude_errors(claude, status, kind, code):
    provider, net = claude
    net.reply = status, {"type": "error", "error": {"type": "x", "message": "no"}}
    assert code_of(kind, provider).code == code


def test_openai(world):
    world.keys.set("openai", "sk-o")
    lib = httpx2 if "httpx2" in str(openai.DefaultAsyncHttpxClient.__mro__) else httpx
    net = Net(lib)
    provider = OpenAI(world.keys, max_retries=0, http_client=openai.DefaultAsyncHttpxClient(transport=lib.MockTransport(net)))

    def response(part, status="completed", **extra):
        return 200, {"id": "r", "object": "response", "created_at": 1, "model": "gpt-6.3-astra", "status": status, "parallel_tool_calls": False, "tool_choice": "auto", "tools": [],
                     "output": [{"type": "message", "id": "o", "role": "assistant", "status": "completed", "content": [part]}],
                     "usage": {"input_tokens": 5, "output_tokens": 3, "total_tokens": 8, "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}, **extra}

    text = {"type": "output_text", "text": json.dumps(GOOD), "annotations": []}
    net.reply = response(text)
    out = ask(provider, "gpt-6.3-astra", "high")
    assert (out.data, out.tokens_in, out.tokens_out) == (GOOD, 5, 3)
    path, body, _ = net.sent[0]
    assert path == "/v1/responses" and body["store"] is False and body["reasoning"] == {"effort": "high"} and body["text"]["format"]["strict"] is True
    ask(provider, "gpt-4o")
    assert "reasoning" not in net.sent[1][1]
    net.reply = response({"type": "refusal", "refusal": "no"})
    assert code_of(AnswerRejected, provider).code == "refused"
    net.reply = response(text, "incomplete", incomplete_details={"reason": "max_output_tokens"})
    assert code_of(AnswerRejected, provider).code == "cut_short"
    net.reply = 429, {"error": {"message": "You exceeded your current quota", "code": "insufficient_quota", "type": "insufficient_quota"}}
    assert code_of(LabellerStopped, provider).code == "llm_credit"
    net.reply = 401, {"error": {"message": "Incorrect API key provided: sk-o", "code": "invalid_api_key", "type": "x"}}
    assert "sk-o" not in str(code_of(LabellerStopped, provider))


def test_ollama(world):
    net = Net(httpx)
    provider = Ollama(world.keys, httpx.MockTransport(net))
    chat = {"message": {"content": json.dumps(GOOD)}, "done_reason": "stop", "prompt_eval_count": 4, "eval_count": 2, "model": "m"}
    net.reply = lambda r: (200, {"capabilities": ["completion", "thinking"]} if r.url.path == "/api/show" else chat)
    assert ask(provider).data == GOOD
    path, body, _ = net.sent[1]
    assert path == "/api/chat" and body["think"] is False and body["format"] == answer_schema(ONE) and body["options"]["num_ctx"] == 8192
    chat["done_reason"] = "length"
    assert code_of(AnswerRejected, provider).code == "cut_short"
    with pytest.raises(AnswerRejected) as error:
        asyncio.run(provider.answer("m", "s", "x" * 60000, {}, "low"))
    assert error.value.code == "too_long"
    net.reply = lambda r: (200, {"models": [{"name": "a", "capabilities": ["completion"]}, {"name": "e", "capabilities": ["embedding"]}, {"name": "old"}]})
    assert asyncio.run(provider.models()) == ["a", "old"]
    net.reply = 404, {"error": "model not found"}
    assert code_of(LabellerStopped, provider).code == "llm_model"

    def down(_):
        raise httpx.ConnectError("no")
    net.reply = down
    assert code_of(LabellerStopped, provider).code == "ollama_offline"
