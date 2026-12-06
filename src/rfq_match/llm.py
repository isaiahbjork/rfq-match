"""Claude calls with structured output, recorded to tapes and replayed without a key.

`mode="live"` calls the API. `mode="record"` calls it and writes each request and its parsed output
to `<tapes>/<key>.json`, keeping any existing tape whose request is unchanged (so after a retrieval
change only the affected calls are paid for again). `mode="replay"` reads the tape instead of calling, and refuses to continue if
the request it would send differs from the recorded one, naming what changed (model, prompt, schema
or document text). Tapes hold the request body and the model's output, never headers or keys.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

Mode = Literal["live", "record", "replay"]
PRICES = {  # USD per million input / output tokens
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}


class LLMError(RuntimeError):
    usage: dict[str, Any] | None = None  # set when the call was billed before it failed


class MissingTape(LLMError):
    pass


class ReplayMismatch(LLMError):
    pass


class BudgetExceeded(LLMError):
    pass


def _canon(obj: object) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def request_hash(request: dict[str, Any]) -> str:
    return hashlib.sha256(_canon(request).encode()).hexdigest()[:16]


def explain_mismatch(old: dict[str, Any], new: dict[str, Any]) -> str:
    for field, label in (
        ("model", "the model"),
        ("system", "the system prompt"),
        ("output_config", "the output schema or effort"),
        ("max_tokens", "max_tokens"),
    ):
        if _canon(old.get(field)) != _canon(new.get(field)):
            return f"{label} changed"
    a, b = old["messages"][0]["content"], new["messages"][0]["content"]
    for i, (x, y) in enumerate(zip(a.splitlines(), b.splitlines(), strict=False)):
        if x != y:
            return f"the user message changed at line {i + 1}: recorded {x[:80]!r}, now {y[:80]!r}"
    return "the user message changed length"


def cost_of(model: str, input_tokens: int, output_tokens: int) -> float:
    if model not in PRICES:
        raise LLMError(f"no price for {model}: add it to PRICES in llm.py, or RFQ_MATCH_MAX_USD could not cap the run")
    pin, pout = PRICES[model]
    return (input_tokens * pin + output_tokens * pout) / 1_000_000


def worst_case_cost(request: dict[str, Any]) -> float:
    """An upper bound for one call, reserved against the cap before the call is sent: about one token
    per three bytes of request, and every allowed output token."""
    return cost_of(request["model"], len(_canon(request).encode()) // 3, request["max_tokens"])


@dataclass
class Usage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    seconds: float = 0.0

    def add(self, u: dict[str, Any]) -> None:
        self.calls += 1
        self.input_tokens += int(u["input_tokens"])
        self.output_tokens += int(u["output_tokens"])
        self.cost_usd += float(u["cost_usd"])
        self.seconds += float(u.get("seconds", 0.0))


class LLM:
    def __init__(self, mode: Mode, tapes: Path, max_usd: float = 10.0) -> None:
        self.mode, self.tapes, self.max_usd = mode, tapes, max_usd
        self.usage: dict[str, Usage] = {}
        self._client: Any = None
        self._lock = threading.Lock()  # documents run in parallel threads
        self._reserved = 0.0  # worst-case cost of calls in flight
        self.new_spend = 0.0  # what this process paid for; kept and replayed tapes cost nothing again

    def _track(self, model: str, u: dict[str, Any]) -> None:
        with self._lock:
            self.usage.setdefault(model, Usage()).add(u)

    @property
    def spent(self) -> float:
        return sum(u.cost_usd for u in self.usage.values())

    def json(
        self,
        key: str,
        *,
        model: str,
        system: str,
        user: str,
        schema: dict[str, Any],
        effort: str,
        max_tokens: int = 16000,
    ) -> dict[str, Any]:
        request: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "output_config": {"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        }
        h = request_hash(request)
        path = self.tapes / f"{key}.json"
        if self.mode == "record" and path.exists():
            tape = json.loads(path.read_text(encoding="utf-8"))
            if tape["request_hash"] == h:  # unchanged request: keep the recording, spend nothing
                self._track(model, tape["usage"])
                kept: dict[str, Any] = tape["output"]
                return kept
        if self.mode == "replay":
            if not path.exists():
                raise MissingTape(
                    f"no recording for {key} in {self.tapes}; run `rfq-match record` with a key, or use --picker rules"
                )
            tape = json.loads(path.read_text(encoding="utf-8"))
            if tape["request_hash"] != h:
                raise ReplayMismatch(
                    f"{key}: {explain_mismatch(tape['request'], request)}. Record again to score the change."
                )
            self._track(model, tape["usage"])
            out: dict[str, Any] = tape["output"]
            return out
        hold = worst_case_cost(request)
        with self._lock:  # check and reserve together, so parallel threads cannot overshoot the cap
            if self.new_spend + self._reserved + hold > self.max_usd:
                raise BudgetExceeded(
                    f"spent ${self.new_spend:.2f} with ${self._reserved:.2f} in flight; one more call could pass "
                    f"the ${self.max_usd:.2f} cap (RFQ_MATCH_MAX_USD)"
                )
            self._reserved += hold
        try:
            data, usage, response_id = self._call(request)
        except LLMError as e:
            if e.usage:  # billed, then refused, cut off or not JSON: it still counts against the cap
                with self._lock:
                    self.new_spend += float(e.usage["cost_usd"])
                self._track(model, e.usage)
            raise
        finally:
            with self._lock:
                self._reserved -= hold
        with self._lock:
            self.new_spend += float(usage["cost_usd"])
        self._track(model, usage)
        if self.mode == "record":
            self.tapes.mkdir(parents=True, exist_ok=True)
            tape = {
                "key": key,
                "model": model,
                "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "response_id": response_id,
                "request_hash": h,
                "request": request,
                "output": data,
                "usage": usage,
            }
            path.write_text(json.dumps(tape, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        return data

    def _call(self, request: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], str]:
        import anthropic

        if self._client is None:
            self._client = anthropic.Anthropic(max_retries=4)
        t0 = time.monotonic()
        resp = self._client.messages.create(**request)
        seconds = round(time.monotonic() - t0, 2)
        u = resp.usage
        usage = {
            "input_tokens": u.input_tokens,
            "output_tokens": u.output_tokens,
            "cost_usd": round(cost_of(request["model"], u.input_tokens, u.output_tokens), 6),
            "seconds": seconds,
        }

        def fail(msg: str) -> LLMError:
            err = LLMError(msg)
            err.usage = usage
            return err

        if resp.stop_reason == "refusal":
            raise fail(f"{request['model']} declined the request ({getattr(resp.stop_details, 'category', None)})")
        if resp.stop_reason == "max_tokens":
            raise fail(f"{request['model']} hit max_tokens={request['max_tokens']} before finishing the JSON")
        text = next((b.text for b in resp.content if b.type == "text"), "")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise fail(f"{request['model']} returned text that is not JSON: {text[:120]!r}") from e
        return data, usage, resp.id
