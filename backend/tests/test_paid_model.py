"""Hosted models: request format, spending limit, retries, and where the key may go. A fake server stands in for the paid one."""
import json

import httpx
import pytest

from app.agents.autonomous import investigate_autonomously
from app.agents.builders import bundle_from_directory, context_from_bundle
from app.core.config import Settings
from app.evaluation.scenarios import build_scenario, get_spec
from app.llm import provider
from app.llm.budget import Budget
from app.llm.provider import LLMClient, LLMConfig, LLMError
from app.retrieval.embeddings import HashingEmbedder


def _ok(content, tokens=(1000, 100)):
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}], "usage": {"prompt_tokens": tokens[0], "completion_tokens": tokens[1]}})


def _client(tmp_path, replies, limit=1.0, reasoning=True):
    seen = []

    def handler(request):
        seen.append(request)
        r = replies[min(len(seen), len(replies)) - 1]
        if isinstance(r, Exception):
            raise r
        return r
    budget = Budget(tmp_path / "spend.json", limit, 2.0, 10.0)
    cfg = LLMConfig("openai_compatible", "big", "https://llm", "test-key", 5, 0.0, reasoning=reasoning, budget=budget)
    return LLMClient(cfg, transport=httpx.MockTransport(handler)), seen, budget


def test_thinking_model_gets_no_temperature_or_json_mode(tmp_path):
    llm, seen, _ = _client(tmp_path, [_ok("{}")])
    llm.chat("s", "u", json_mode=True, max_tokens=300)
    body = json.loads(seen[0].content)
    assert set(body) == {"model", "messages", "max_completion_tokens"} and body["max_completion_tokens"] == 4300


def test_ordinary_hosted_model_is_called_as_before(tmp_path):
    llm, seen, _ = _client(tmp_path, [_ok("{}")], reasoning=False)
    llm.chat("s", "u", json_mode=True, max_tokens=300)
    body = json.loads(seen[0].content)
    assert body["temperature"] == 0.0 and body["max_tokens"] == 300 and body["response_format"] == {"type": "json_object"}


def test_real_cost_is_recorded(tmp_path):
    llm, _, budget = _client(tmp_path, [_ok("a")])
    llm.chat("s", "u")
    assert budget.read()["spent_usd"] == pytest.approx(0.003) and budget.read()["output_tokens"] == 100


def test_nothing_is_sent_once_the_limit_could_be_passed(tmp_path):
    llm, seen, budget = _client(tmp_path, [_ok("a", (1000, 4000))], limit=0.1)
    with pytest.raises(LLMError, match="spending limit"):
        for _ in range(10):
            llm.chat("s", "u", max_tokens=300)
    assert len(seen) == 2 and budget.read()["spent_usd"] <= 0.1
    again, seen2, _ = _client(tmp_path, [_ok("a")], limit=0.1)  # a new run continues from the same amount
    with pytest.raises(LLMError, match="spending limit"):
        again.chat("s", "u", max_tokens=300)
    assert not seen2


def test_timeout_counts_as_spent_and_refusal_does_not(tmp_path):
    llm, _, budget = _client(tmp_path, [httpx.Response(400, text="bad"), httpx.ReadTimeout("slow")])
    with pytest.raises(LLMError, match="400"):
        llm.chat("s", "u")
    assert budget.read()["spent_usd"] == 0
    with pytest.raises(LLMError):
        llm.chat("s", "u")
    assert budget.read()["spent_usd"] > 0.04


def test_no_connection_is_not_counted(tmp_path):
    llm, _, budget = _client(tmp_path, [httpx.ConnectError("offline")])
    with pytest.raises(LLMError, match="ConnectError"):
        llm.chat("s", "u")
    assert budget.read()["spent_usd"] == 0


def test_busy_server_is_tried_again(tmp_path, monkeypatch):
    waits = []
    monkeypatch.setattr(provider.time, "sleep", waits.append)
    llm, _, budget = _client(tmp_path, [httpx.Response(429, headers={"retry-after": "7"}), httpx.Response(529), _ok("fine")])
    assert llm.chat("s", "u") == "fine" and waits == [7.0, 20]
    assert budget.read()["spent_usd"] == pytest.approx(0.003)


def test_empty_reply_is_text(tmp_path):
    llm, _, _ = _client(tmp_path, [_ok(None)])
    assert llm.chat("s", "u") == ""


def test_key_is_not_sent_to_an_address_a_user_typed_in():
    s = Settings(_env_file=None, llm_provider="openai_compatible", llm_base_url="https://real/", llm_api_key="test-key")
    assert LLMConfig.from_settings(s).api_key == "test-key"
    assert LLMConfig.from_settings(s, {"base_url": "https://real"}).api_key == "test-key"
    assert LLMConfig.from_settings(s, {"base_url": "https://other"}).api_key is None


def test_limit_needs_prices():
    s = Settings(_env_file=None, llm_provider="openai_compatible", llm_budget_usd=5)
    with pytest.raises(ValueError, match="LLM_PRICE"):
        LLMConfig.from_settings(s)


def test_autonomous_mode_tells_a_hosted_model_the_reply_format(tmp_path):
    b = build_scenario(get_spec("filter_change_a"), tmp_path / "s")
    ctx = context_from_bundle(bundle_from_directory(b.root), b.warehouse_path, HashingEmbedder(), None)
    calls = [{"tool": t, "table": "fct_revenue"} for t in ("profile", "recent_changes", "compare_days", "tests_and_logs")]
    calls.append({"tool": "report_fault", "table": "fct_revenue", "kind": "filter_change"})
    llm, seen, _ = _client(tmp_path, [_ok(json.dumps(c)) for c in calls])
    out = investigate_autonomously(ctx, b.incident, llm)
    assert out["answer"] == {"table": "fct_revenue", "kind": "filter_change"}
    assert all('"tool"' in json.loads(r.content)["messages"][1]["content"] for r in seen)
