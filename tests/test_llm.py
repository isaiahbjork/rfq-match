from __future__ import annotations

import json

import pytest

from rfq_match.llm import LLM, BudgetExceeded, MissingTape, ReplayMismatch

SCHEMA = {"type": "object", "properties": {"a": {"type": "integer"}}, "required": ["a"], "additionalProperties": False}


def _ask(llm: LLM, user: str = "hello") -> dict:
    return llm.json("doc.step", model="claude-haiku-5-5", system="sys", user=user, schema=SCHEMA, effort="low")


def test_record_then_replay_then_mismatch(tmp_path, monkeypatch) -> None:
    calls = []

    def fake_call(self, request):  # a stand-in for the API: no network in unit tests
        calls.append(request)
        return {"a": 1}, {"input_tokens": 10, "output_tokens": 5, "cost_usd": 0.0001, "seconds": 0.1}, "msg_1"

    monkeypatch.setattr(LLM, "_call", fake_call)
    rec = LLM("record", tmp_path)
    assert _ask(rec) == {"a": 1}
    tape = json.loads((tmp_path / "doc.step.json").read_text())
    assert "api_key" not in json.dumps(tape).lower() and tape["request"]["model"] == "claude-haiku-5-5"

    again = LLM("record", tmp_path)
    assert _ask(again) == {"a": 1} and len(calls) == 1  # unchanged request: the tape is kept, nothing spent

    rep = LLM("replay", tmp_path)
    assert _ask(rep) == {"a": 1} and rep.usage["claude-haiku-5-5"].calls == 1
    with pytest.raises(ReplayMismatch, match="user message changed at line 1"):
        _ask(rep, user="hello there")


def test_missing_tape(tmp_path) -> None:
    with pytest.raises(MissingTape, match="rfq-match record"):
        _ask(LLM("replay", tmp_path))


def test_budget_cap(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        LLM, "_call", lambda self, r: ({"a": 1}, {"input_tokens": 1, "output_tokens": 1, "cost_usd": 0.6}, "m")
    )
    llm = LLM("live", tmp_path, max_usd=0.5)
    _ask(llm)
    with pytest.raises(BudgetExceeded):
        _ask(llm, "second")
