"""Configurable LLM provider.

* `none`              – no LLM; agents run their deterministic logic only (default; no paid API needed).
* `ollama`            – local models through Ollama (`/api/chat`), e.g. qwen2.5:3b-instruct (Q4) on a 6 GB GPU or CPU.
* `openai_compatible` – any `/v1/chat/completions` endpoint (OpenAI, Groq, vLLM, LM Studio, ...). Key from env only.

The LLM is an enhancer. Its outputs are always validated against known assets/metrics and are never
used as evidence, query results or scores.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import Settings, get_settings
from app.llm.budget import Budget, BudgetExceeded

log = logging.getLogger(__name__)

RETRY_WAITS = (5, 20, 60)  # seconds, for "too many requests" and overloaded servers


@dataclass
class LLMConfig:
    provider: str
    model: str
    base_url: str
    api_key: str | None
    timeout: float
    temperature: float
    context_tokens: int = 4096
    seed: int = 0
    reasoning: bool = False
    thinking_tokens: int = 4000
    budget: Budget | None = None

    @classmethod
    def from_settings(cls, s: Settings, overrides: dict | None = None) -> "LLMConfig":
        o = overrides or {}
        provider = (o.get("provider") or s.llm_provider).lower()
        base_url = (o.get("base_url") or s.llm_base_url).rstrip("/")
        # The server's key goes to the server's own endpoint only, never to an address a user typed in.
        api_key = s.llm_api_key if base_url == s.llm_base_url.rstrip("/") else None
        budget = None
        if provider == "openai_compatible" and s.llm_budget_usd is not None:
            if s.llm_price_in is None or s.llm_price_out is None:
                raise ValueError("LLM_BUDGET_USD needs LLM_PRICE_IN and LLM_PRICE_OUT")
            budget = Budget(s.data_dir / "llm_spend.json", s.llm_budget_usd, s.llm_price_in, s.llm_price_out)
        return cls(provider=provider, model=o.get("model") or s.llm_model,
                   base_url=base_url, api_key=api_key,
                   timeout=s.llm_timeout_seconds, temperature=o.get("temperature", s.llm_temperature),
                   context_tokens=s.llm_context_tokens, reasoning=s.llm_reasoning, thinking_tokens=s.llm_thinking_tokens, budget=budget)


class LLMError(RuntimeError):
    pass


class LLMClient:
    def __init__(self, config: LLMConfig, transport: httpx.BaseTransport | None = None):
        self.config = config
        self._transport = transport
        self.calls = 0
        self.failures = 0

    @property
    def enabled(self) -> bool:
        return self.config.provider in ("ollama", "openai_compatible")

    @property
    def label(self) -> str:
        return f"{self.config.provider}:{self.config.model}" if self.enabled else "none"

    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=self.config.timeout, transport=self._transport)

    def chat(self, system: str, user: str, *, json_mode: bool = False, max_tokens: int = 800, schema: dict | None = None) -> str:
        """`schema` limits the reply to a JSON schema where the server supports it (Ollama); elsewhere it means JSON mode."""
        if not self.enabled:
            raise LLMError("LLM provider is disabled")
        self.calls += 1
        c = self.config
        try:
            with self._client() as http:
                if c.provider == "ollama":
                    body: dict[str, Any] = {"model": c.model, "stream": False,
                                            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                                            "options": {"temperature": c.temperature, "num_predict": max_tokens,
                                                        "num_ctx": c.context_tokens, "seed": c.seed}}
                    if json_mode or schema:
                        body["format"] = schema or "json"
                    r = http.post(f"{c.base_url}/api/chat", json=body)
                    r.raise_for_status()
                    return r.json()["message"]["content"]
                return self._hosted(http, system, user, json_mode or schema is not None, max_tokens)
        except (httpx.HTTPError, KeyError, ValueError, BudgetExceeded) as e:
            self.failures += 1
            raise LLMError(f"{type(e).__name__}: {str(e)[:200]}") from e

    def _hosted(self, http: httpx.Client, system: str, user: str, want_json: bool, max_tokens: int) -> str:
        c = self.config
        headers = {"Authorization": f"Bearer {c.api_key}"} if c.api_key else {}
        body: dict[str, Any] = {"model": c.model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        room = max_tokens
        if c.reasoning:  # these models refuse a temperature, some refuse JSON mode; the prompts ask for JSON and every reply is checked
            room += c.thinking_tokens
            body["max_completion_tokens"] = room
        else:
            body |= {"temperature": c.temperature, "max_tokens": room}
            if want_json:
                body["response_format"] = {"type": "json_object"}
        base = c.base_url if c.base_url.endswith("/v1") else f"{c.base_url}/v1"
        for wait in (*RETRY_WAITS, None):
            reserved = c.budget.reserve(len(system) + len(user), room) if c.budget else 0.0
            try:
                r = http.post(f"{base}/chat/completions", json=body, headers=headers)  # after a timeout the reserved amount stays: it may be charged
            except (httpx.ConnectError, httpx.ConnectTimeout):  # the request never reached the server
                if c.budget:
                    c.budget.release(reserved)
                raise
            if r.is_success:
                break
            if c.budget:
                c.budget.release(reserved)
            if r.status_code not in (429, 500, 502, 503, 529) or wait is None:
                raise ValueError(f"HTTP {r.status_code}: {r.text[:180]}")
            asked = r.headers.get("retry-after", "")
            time.sleep(min(float(asked), 120) if asked.replace(".", "", 1).isdigit() else wait)
        out = r.json()
        if c.budget:
            usage = out.get("usage") or {}
            c.budget.settle(reserved, usage.get("prompt_tokens"), usage.get("completion_tokens"))
        return out["choices"][0]["message"].get("content") or ""  # empty when the thinking used up all the room

    def chat_json(self, system: str, user: str, **kw: Any) -> dict:
        text = self.chat(system, user, json_mode=True, **kw)
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise LLMError("model did not return JSON")
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError as e:
            raise LLMError(f"invalid JSON from model: {e.msg}") from e

    def health(self) -> dict:
        if not self.enabled:
            return {"ok": True, "provider": "none", "detail": "LLM disabled; deterministic agents only"}
        try:
            with self._client() as http:
                if self.config.provider == "ollama":
                    r = http.get(f"{self.config.base_url}/api/tags")
                    r.raise_for_status()
                    models = [m.get("name") for m in r.json().get("models", [])]
                    want = self.config.model if ":" in self.config.model else f"{self.config.model}:latest"
                    ok = want in models
                    return {"ok": ok, "provider": "ollama", "models": models,
                            "detail": None if ok else f"model {self.config.model} not pulled (run: ollama pull {self.config.model})"}
                base = self.config.base_url if self.config.base_url.endswith("/v1") else f"{self.config.base_url}/v1"
                headers = {"Authorization": f"Bearer {self.config.api_key}"} if self.config.api_key else {}
                r = http.get(f"{base}/models", headers=headers)
                r.raise_for_status()
                try:
                    models = [m.get("id") for m in r.json().get("data", [])]
                except (ValueError, AttributeError):
                    models = []
                return {"ok": True, "provider": self.config.provider, "models": models}
        except httpx.HTTPError as e:
            return {"ok": False, "provider": self.config.provider, "detail": f"{type(e).__name__}: {str(e)[:200]}"}


def available_models(client: LLMClient) -> list[str]:
    """Chat models the configured server offers. Embedding models cannot answer prompts, so they are left out."""
    return sorted(m for m in client.health().get("models") or [] if m and "embed" not in m.lower())


def get_llm(overrides: dict | None = None) -> LLMClient:
    return LLMClient(LLMConfig.from_settings(get_settings(), overrides))
