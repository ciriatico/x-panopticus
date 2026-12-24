"""Claude and OpenAI, through their official SDKs. Posts sent here leave the computer."""
import json
from contextlib import contextmanager

import anthropic
import openai

from ...application.ports import KeyStore
from ...domain.labelling import AnswerRejected, LabellerStopped, Reply

MAX_TOKENS = 16000  # room for thinking; the answer itself is short
OPTIONS = {"timeout": 180.0, "max_retries": 5}  # the SDKs wait and retry on rate limits by themselves


@contextmanager
def _explained(sdk):
    """Both SDKs name their errors alike. What stops everything is told apart from what spoils one post."""
    try:
        yield
    except (sdk.AuthenticationError, sdk.PermissionDeniedError):
        raise LabellerStopped("llm_key") from None  # no detail: providers may quote part of the key
    except sdk.NotFoundError as error:
        raise LabellerStopped("llm_model", str(error)[:300]) from None
    except sdk.RateLimitError as error:
        raise LabellerStopped("llm_credit" if "quota" in str(error) else "llm_rate", str(error)[:300]) from None
    except sdk.APIConnectionError as error:
        raise LabellerStopped("llm_offline", str(error)[:300]) from None
    except sdk.APIStatusError as error:
        if error.status_code >= 500:
            raise LabellerStopped("llm_down", str(error)[:300]) from None
        raise AnswerRejected("llm_refused_request", str(error)[:300]) from None


def _parsed(text: str, tokens_in: int, tokens_out: int, model: str) -> Reply:
    try:
        return Reply(json.loads(text), tokens_in, tokens_out, model)
    except ValueError:
        raise AnswerRejected("bad_answer", text[:300], tokens_in, tokens_out) from None


class _Hosted:
    local, at_once = False, 4
    PRICES: dict[str, tuple[float, float]] = {}

    def __init__(self, keys: KeyStore, **options):
        self.keys, self.options = keys, {**OPTIONS, **options}
        self._client, self._key = None, None

    def price(self, model: str) -> tuple[float, float] | None:
        return self.PRICES.get(model)

    def client(self):
        key = self.keys.get(self.name)
        if not key:
            raise LabellerStopped("llm_no_key")
        if key != self._key:
            self._client, self._key = self.make(api_key=key, **self.options), key
        return self._client


class Claude(_Hosted):
    name, suggested, make = "claude", "claude-opus-5-6", staticmethod(anthropic.AsyncAnthropic)
    # USD per million tokens, list prices in December 2026.
    PRICES = {"claude-fable-5-2": (8, 40), "claude-opus-5-6": (4, 20), "claude-opus-5-5": (4, 20), "claude-sonnet-5-6": (2, 10),
              "claude-sonnet-5-5": (2, 10), "claude-haiku-5-5": (.1, .5), "claude-haiku-4-5": (1, 5)}
    NO_EFFORT = ("claude-haiku-4", "claude-sonnet-4-5")

    async def models(self) -> list[str]:
        with _explained(anthropic):
            return [x.id async for x in self.client().models.list()]

    async def answer(self, model, system, post, schema, effort) -> Reply:
        config = {"format": {"type": "json_schema", "schema": schema}}
        if not model.startswith(self.NO_EFFORT):
            config["effort"] = effort
        with _explained(anthropic):
            r = await self.client().messages.create(
                model=model, max_tokens=MAX_TOKENS, output_config=config, messages=[{"role": "user", "content": post}],
                # The rubric is the same for every post, so it is cached.
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}])
        used = (r.usage.input_tokens + (r.usage.cache_read_input_tokens or 0) + (r.usage.cache_creation_input_tokens or 0), r.usage.output_tokens)
        if r.stop_reason == "refusal":
            # No fallback model on purpose: every label in a run must come from the model the person chose.
            raise AnswerRejected("refused", getattr(r.stop_details, "category", None) or "", *used)
        if r.stop_reason != "end_turn":
            raise AnswerRejected("cut_short" if r.stop_reason == "max_tokens" else "bad_answer", r.stop_reason or "", *used)
        return _parsed(next((x.text for x in reversed(r.content) if x.type == "text"), ""), *used, r.model)


class OpenAI(_Hosted):
    name, suggested, make = "openai", "gpt-6.3-astra", staticmethod(openai.AsyncOpenAI)
    PRICES = {"gpt-6.3-astra": (8, 40), "gpt-6.2-sol": (2, 10), "gpt-6.1-sol": (2, 10), "gpt-6.1-terra": (1, 5), "gpt-6-luna": (.1, .5)}
    NOT_FOR_TEXT = ("audio", "realtime", "image", "transcribe", "tts", "search", "instruct")

    async def models(self) -> list[str]:
        with _explained(openai):
            found = [x.id async for x in self.client().models.list()]
        return sorted((x for x in found if x.startswith("gpt-") and not any(w in x for w in self.NOT_FOR_TEXT)), reverse=True)

    async def answer(self, model, system, post, schema, effort) -> Reply:
        thinking = {} if model.startswith(("gpt-3", "gpt-4")) else {"reasoning": {"effort": effort}}
        with _explained(openai):
            r = await self.client().responses.create(
                model=model, instructions=system, input=post, max_output_tokens=MAX_TOKENS, store=False, **thinking,
                text={"format": {"type": "json_schema", "name": "label", "strict": True, "schema": schema}})
        used = (r.usage.input_tokens, r.usage.output_tokens) if r.usage else (0, 0)
        parts = [part for item in r.output if item.type == "message" for part in item.content]
        if refusal := next((x.refusal for x in parts if x.type == "refusal"), None):
            raise AnswerRejected("refused", refusal[:300], *used)
        if r.status != "completed":
            reason = r.incomplete_details.reason if r.incomplete_details else r.status
            raise AnswerRejected({"max_output_tokens": "cut_short", "content_filter": "refused"}.get(reason, "bad_answer"), str(reason), *used)
        return _parsed(r.output_text, *used, r.model)
