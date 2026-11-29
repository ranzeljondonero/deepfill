"""LLM calls with a hard spend cap.

Every call is priced from the token usage it returns and added to a ledger file. Once the ledger
reaches the cap, the next call raises BudgetStop instead of spending. The run stops cleanly, and
because results are cached, rerunning after raising the cap picks up where it left off.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import threading
import time
from pathlib import Path

# USD per 1M tokens (input, output). Update when prices change.
PRICES = {
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1-nano": (0.10, 0.40),
    "gpt-4o-mini": (0.15, 0.60),
    "claude-haiku-5-5": (1.00, 5.00),
    "mock": (0.0, 0.0),
}


class BudgetStop(Exception):
    """Raised before a call that would start once the cap is reached."""


class Ledger:
    def __init__(self, path: str | Path, cap_usd: float):
        self.path, self.cap = Path(path), float(cap_usd)
        self.lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def spent(self) -> float:
        try:
            return json.loads(self.path.read_text())["usd"]
        except Exception:
            return 0.0

    def check(self):
        if self.spent() >= self.cap:
            raise BudgetStop(f"spent ${self.spent():.2f} of ${self.cap:.2f} cap")

    def charge(self, usd: float):
        with self.lock:
            self.path.write_text(json.dumps({"usd": round(self.spent() + usd, 5),
                                             "updated": datetime.datetime.now().isoformat(timespec="seconds")}))


class LLM:
    """Provider-agnostic JSON-mode call. provider: openai | anthropic | mock."""

    def __init__(self, provider: str, model: str, ledger: Ledger, mock_answers: dict | None = None):
        self.provider, self.model, self.ledger = provider, model, ledger
        self.mock_answers = mock_answers or {}
        if provider == "openai":
            from openai import OpenAI  # pip install openai
            self.client = OpenAI()
        elif provider == "anthropic":
            import anthropic  # pip install anthropic
            self.client = anthropic.Anthropic()

    def _price(self, tokens_in: int, tokens_out: int) -> float:
        p_in, p_out = PRICES.get(self.model, (1.0, 5.0))  # unknown model: assume pricier, never cheaper
        return (tokens_in * p_in + tokens_out * p_out) / 1e6

    def json(self, prompt: str, key: str = "") -> dict:
        self.ledger.check()
        if self.provider == "mock":
            return dict(self.mock_answers.get(key, {}))
        for attempt in range(3):
            try:
                if self.provider == "openai":
                    r = self.client.chat.completions.create(
                        model=self.model, temperature=0, response_format={"type": "json_object"},
                        messages=[{"role": "user", "content": prompt}])
                    self.ledger.charge(self._price(r.usage.prompt_tokens, r.usage.completion_tokens))
                    return json.loads(r.choices[0].message.content)
                r = self.client.messages.create(
                    model=self.model, max_tokens=1500, temperature=0,
                    messages=[{"role": "user", "content": prompt + "\n\nReply with the JSON object only."}])
                self.ledger.charge(self._price(r.usage.input_tokens, r.usage.output_tokens))
                text = r.content[0].text
                return json.loads(text[text.find("{"): text.rfind("}") + 1])
            except Exception as e:  # noqa: BLE001 - retry anything except "you're out of credit"
                if re.search(r"insufficient_quota|billing|credit balance", str(e), re.I):
                    raise BudgetStop(f"provider says out of credit: {e}") from e
                time.sleep(5 * (attempt + 1))
        return {}


def mock_answers_from(path: str | Path | None) -> dict:
    if path and os.path.exists(path):
        return json.loads(Path(path).read_text(encoding="utf-8"))
    return {}
