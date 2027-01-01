"""Hard spending limit for paid models.

The amount spent is kept in a file, so the limit covers all runs together and survives an interruption. Before each request the highest
possible price of that request is set aside; a request that could pass the limit is not sent. Only the unused part is given back.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class Budget:
    path: Path
    limit: float       # US dollars
    price_in: float    # US dollars per million tokens
    price_out: float

    def read(self) -> dict:
        """A damaged file raises an error: counting again from zero could pass the limit."""
        if not self.path.exists():
            return {"spent_usd": 0.0, "requests": 0, "input_tokens": 0, "output_tokens": 0}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _write(self, d: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(d), encoding="utf-8")
        os.replace(tmp, self.path)

    def cost(self, tokens_in: int, tokens_out: int) -> float:
        return (tokens_in * self.price_in + tokens_out * self.price_out) / 1e6

    def reserve(self, chars: int, max_out: int) -> float:
        """Two characters per token is a deliberately high estimate for English text and table names."""
        d, amount = self.read(), self.cost(chars // 2 + 100, max_out)
        if d["spent_usd"] + amount > self.limit:
            raise BudgetExceeded(f"spending limit of ${self.limit:.2f} reached (${d['spent_usd']:.2f} used); request not sent")
        d["spent_usd"] += amount
        self._write(d)
        return amount

    def settle(self, reserved: float, tokens_in: int | None, tokens_out: int | None) -> None:
        """Replace the reserved amount by the real one. Without token counts from the server the reserved amount stays."""
        d = self.read()
        d["requests"] += 1
        if tokens_in is not None and tokens_out is not None:
            d["spent_usd"] += self.cost(tokens_in, tokens_out) - reserved
            d["input_tokens"] += tokens_in
            d["output_tokens"] += tokens_out
        self._write(d)

    def release(self, reserved: float) -> None:
        """The server refused the request, so nothing was charged."""
        d = self.read()
        d["spent_usd"] = max(0.0, d["spent_usd"] - reserved)
        self._write(d)
