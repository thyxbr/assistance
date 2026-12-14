"""Claude calls, spending records and the monthly limit."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

# Claude Sonnet 5.5, USD per million tokens. Checked on 2026-12-14 at
# https://platform.claude.com/docs/en/about-claude/pricing
PRICE_INPUT = 2.00
PRICE_OUTPUT = 10.00
PRICE_CACHE_WRITE = 2.50  # 5-minute cache
PRICE_CACHE_READ = 0.10
PRICE_SEARCH = 0.01  # USD 10 per 1,000 web searches


class BudgetExceeded(Exception):
    """The monthly spending limit was reached. No call was made."""


def _count(obj, name: str) -> int:
    return int(getattr(obj, name, 0) or 0)


def _searches(usage) -> int:
    server = getattr(usage, "server_tool_use", None)
    return _count(server, "web_search_requests") if server is not None else 0


def cost_usd(usage) -> float:
    return (
        _count(usage, "input_tokens") * PRICE_INPUT
        + _count(usage, "output_tokens") * PRICE_OUTPUT
        + _count(usage, "cache_creation_input_tokens") * PRICE_CACHE_WRITE
        + _count(usage, "cache_read_input_tokens") * PRICE_CACHE_READ
    ) / 1_000_000 + _searches(usage) * PRICE_SEARCH


def _month_start(now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    return now.strftime("%Y-%m-01T00:00:00Z")


class LLM:
    def __init__(self, client, db: sqlite3.Connection, model: str, monthly_limit_usd: float):
        self.client = client
        self.db = db
        self.model = model
        self.monthly_limit_usd = monthly_limit_usd

    def month_cost(self) -> float:
        """Spending in the current calendar month, UTC."""
        row = self.db.execute(
            "select coalesce(sum(cost_usd), 0) from usage where created_at >= ?",
            (_month_start(),),
        ).fetchone()
        return float(row[0])

    def create(self, kind: str, **params):
        """messages.create with this model. Refuses before calling once the limit is reached,
        and records what the call cost."""
        if self.month_cost() >= self.monthly_limit_usd:
            raise BudgetExceeded
        params.setdefault("model", self.model)
        # Requests that use beta features go through the beta endpoint.
        endpoint = self.client.beta.messages if "betas" in params else self.client.messages
        message = endpoint.create(**params)
        usage = message.usage
        with self.db:
            self.db.execute(
                "insert into usage(kind, input_tokens, output_tokens, cache_read, cache_write, searches, cost_usd) "
                "values (?, ?, ?, ?, ?, ?, ?)",
                (
                    kind,
                    _count(usage, "input_tokens"),
                    _count(usage, "output_tokens"),
                    _count(usage, "cache_read_input_tokens"),
                    _count(usage, "cache_creation_input_tokens"),
                    _searches(usage),
                    cost_usd(usage),
                ),
            )
        return message
