"""Models running on the person's own machine, through Ollama. Posts go nowhere else."""
import json

import httpx

from ...application.ports import KeyStore
from ...domain.labelling import AnswerRejected, LabellerStopped, Reply, estimate_tokens

ANSWER_ROOM = 4096


class Ollama:
    name, local, at_once, suggested = "ollama", True, 1, ""

    def __init__(self, keys: KeyStore, transport: httpx.AsyncBaseTransport | None = None):
        self.keys, self.transport = keys, transport
        self._thinks: dict[str, bool] = {}

    def price(self, model: str) -> None:
        return None

    async def _call(self, method: str, path: str, body: dict | None = None, timeout: float = 15) -> dict:
        url = self.keys.url(self.name)
        try:
            # trust_env off: a system proxy must never see what is meant to stay local.
            async with httpx.AsyncClient(transport=self.transport, timeout=timeout, trust_env=False) as client:
                response = await client.request(method, url + path, json=body)
                data = response.json()
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as error:
            raise LabellerStopped("ollama_offline", f"{url} ({type(error).__name__})") from None
        if response.is_success:
            return data
        detail = str(data.get("error") or response.status_code)[:300]
        if response.status_code == 404:
            raise LabellerStopped("llm_model", detail)
        if response.status_code >= 500:
            raise LabellerStopped("llm_down", detail)
        raise AnswerRejected("llm_refused_request", detail)

    async def models(self) -> list[str]:
        found = (await self._call("GET", "/api/tags")).get("models") or []
        return [x["name"] for x in found if "completion" in (x.get("capabilities") or ["completion"])]

    async def _can_think(self, model: str) -> bool:
        if model not in self._thinks:
            shown = await self._call("POST", "/api/show", {"model": model})
            self._thinks[model] = "thinking" in (shown.get("capabilities") or [])
        return self._thinks[model]

    async def answer(self, model, system, post, schema, effort) -> Reply:
        # Fixed for the whole run, because Ollama reloads the model when it changes.
        room = 8192 * -(-(estimate_tokens(system) + ANSWER_ROOM + 2048) // 8192)
        if estimate_tokens(system) + estimate_tokens(post) + ANSWER_ROOM > room:
            raise AnswerRejected("too_long")  # Ollama would silently drop the beginning, which is the rubric
        body = {"model": model, "stream": False, "format": schema, "keep_alive": "10m",
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": post}],
                "options": {"temperature": 0, "seed": 1, "num_ctx": room, "num_predict": ANSWER_ROOM}}
        if await self._can_think(model):
            body["think"] = effort != "low"
        r = await self._call("POST", "/api/chat", body, timeout=600)
        used = (r.get("prompt_eval_count") or 0, r.get("eval_count") or 0)
        if r.get("done_reason") == "length":
            raise AnswerRejected("cut_short", "", *used)
        text = (r.get("message") or {}).get("content") or ""
        try:
            return Reply(json.loads(text), *used, r.get("model") or model)
        except ValueError:
            raise AnswerRejected("bad_answer", text[:300], *used) from None
