import pytest
from fakes import usage

from brain.llm import LLM, BudgetExceeded, cost_usd


def test_cost():
    u = usage(input_tokens=1_000_000, output_tokens=100_000, cache_read=1_000_000, cache_write=0, searches=2)
    assert cost_usd(u) == pytest.approx(3.12)


def test_limit_blocks_before_calling(db, fake_client):
    db.execute("insert into usage(kind, cost_usd) values ('chat', 90)")
    with pytest.raises(BudgetExceeded):
        LLM(fake_client, db, "claude-sonnet-5-5", 90).create("chat", messages=[])
    assert fake_client.calls == []


def test_last_month_does_not_count(db, fake_client):
    db.execute("insert into usage(kind, cost_usd, created_at) values ('chat', 90, '2020-01-01T00:00:00Z')")
    assert LLM(fake_client, db, "claude-sonnet-5-5", 90).month_cost() == 0
