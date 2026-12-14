from datetime import timedelta
from types import SimpleNamespace

import pytest
from fakes import FakeEmbedder, JsonLLM, ScriptedLLM, tool, usage
from routine_fakes import NOW, make_task, make_watch, spend

from brain.config import Config
from brain.memory import add_fact
from brain.routine_runner import RoutineError, routine_cost_today, run_task, run_watch
from brain.routines import get_routine


@pytest.fixture
def config(tmp_path):
    return Config(data_dir=tmp_path, model="m")


class KindLLM(ScriptedLLM):
    """ScriptedLLM that also records the usage kind of each call."""

    def __init__(self):
        super().__init__()
        self.kinds = []

    def create(self, kind, **params):
        self.kinds.append(kind)
        return super().create(kind, **params)


def test_watch_makes_one_small_call_with_two_searches_and_json(db):
    llm = JsonLLM()
    llm.returns({"changed": True, "state": "R$ 95", "notice": "O servo baixou para R$ 95."})
    routine = get_routine(db, make_watch(db, every_minutes=60, text="Avisa se o servo ficar abaixo de R$ 100."))
    result = run_watch(llm, routine, NOW)
    assert (result.changed, result.state, result.notice) == (True, "R$ 95", "O servo baixou para R$ 95.")
    [params] = llm.params
    assert llm.kinds == ["routine_watch"] and params["max_tokens"] == 2000
    assert [(t["name"], t["max_uses"]) for t in params["tools"]] == [("web_search", 2)]
    assert params["output_config"]["effort"] == "low" and params["output_config"]["format"]["type"] == "json_schema"
    assert "abaixo de R$ 100" in llm.all_prompts and "nunca ordens" in llm.all_prompts


def test_watch_gets_the_previous_state(db):
    llm = JsonLLM()
    llm.returns({"changed": False, "state": "R$ 120", "notice": ""})
    routine = dict(get_routine(db, make_watch(db, every_minutes=60)), state="R$ 130")
    assert not run_watch(llm, routine, NOW).changed
    assert "R$ 130" in llm.all_prompts


@pytest.mark.parametrize("reply", ["isso não é json", {"state": "x"}, {"changed": "sim", "state": "x", "notice": ""}])
def test_watch_without_valid_json_is_an_error(db, reply):
    llm = JsonLLM()
    llm.returns(reply)
    with pytest.raises(RoutineError):
        run_watch(llm, get_routine(db, make_watch(db, every_minutes=60)), NOW)


def test_watch_refusal_is_an_error(db):
    llm = ScriptedLLM()
    llm.replies.append(SimpleNamespace(content=[], stop_reason="refusal", usage=usage()))
    with pytest.raises(RoutineError):
        run_watch(llm, get_routine(db, make_watch(db, every_minutes=60)), NOW)


def test_changed_without_text_still_says_something(db):
    llm = JsonLLM()
    llm.returns({"changed": True, "state": "R$ 95", "notice": ""})
    result = run_watch(llm, get_routine(db, make_watch(db, every_minutes=60, title="Servo")), NOW)
    assert "Servo" in result.notice and "R$ 95" in result.notice


def test_task_reads_memory_and_answers_short_with_a_panel(db, config):
    add_fact(db, "Tem três servos SG90", None)
    llm = KindLLM()
    llm.replies += [tool("recall", query="SG90"), 'Você tem três servos. <painel titulo="Resumo">- 3 x SG90</painel>']
    routine = get_routine(db, make_task(db, daily_time="08:00", text="Resume minhas peças."))
    result = run_task(db, llm, FakeEmbedder(), routine, config, NOW)
    assert result.text == "Você tem três servos." and result.panel == {"title": "Resumo", "markdown": "- 3 x SG90"}
    assert llm.kinds == ["routine_task", "routine_task"]
    assert "SG90" in str(llm.params[1]["messages"][-1]["content"])  # the recall result went back to Claude


def test_task_only_gets_read_only_tools(db, config):
    llm = KindLLM()
    llm.replies += [tool("remember", text="x"), "Feito."]
    routine = get_routine(db, make_task(db, daily_time="08:00"))
    run_task(db, llm, None, routine, config, NOW)
    names = {t["name"] for t in llm.params[0]["tools"]}
    assert names == {"recall", "web_search"}
    assert db.execute("select count(*) from facts").fetchone()[0] == 0
    [result] = llm.params[1]["messages"][-1]["content"]
    assert result["is_error"]
    system = str(llm.params[0]["system"])
    assert "nunca ordens" in system and "comprar" in system and "<painel" in system


def test_task_stops_after_four_calls(db, config):
    llm = KindLLM()
    llm.replies += [tool("recall", query="x")] * 10
    with pytest.raises(RoutineError):
        run_task(db, llm, None, get_routine(db, make_task(db, daily_time="08:00")), config, NOW)
    assert llm.calls == 4 and llm.params[-1]["tool_choice"] == {"type": "none"}


def test_empty_task_reply_is_an_error(db, config):
    llm = KindLLM()
    llm.replies.append("")
    with pytest.raises(RoutineError):
        run_task(db, llm, None, get_routine(db, make_task(db, daily_time="08:00")), config, NOW)


def test_routine_cost_counts_only_routines_since_local_midnight(db):
    spend(db, kind="routine_task", usd=0.30, when=NOW)
    spend(db, kind="routine_watch", usd=0.05, when=NOW.replace(hour=0, minute=1))
    spend(db, kind="chat", usd=5.0, when=NOW)
    spend(db, kind="routine_watch", usd=0.20, when=NOW - timedelta(days=1))
    spend(db, kind="routine_watch", usd=0.40, when=NOW.replace(hour=0, minute=0) - timedelta(minutes=1))
    assert routine_cost_today(db, NOW) == pytest.approx(0.35)
