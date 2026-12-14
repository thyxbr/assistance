import time
from datetime import datetime, timedelta

import pytest
from routine_fakes import NOW, ExplodingLLM, FakeClock, all_notices, make_reminder

from brain.config import Config
from brain.db import connect
from brain.notices import due_notices, waiting_notices
from brain.routines import get_routine, set_status
from brain.scheduler import RoutineScheduler, tick


@pytest.fixture
def config(tmp_path):
    return Config(data_dir=tmp_path, model="m")


def test_reminder_fires_on_time_without_any_ai(db, config):
    llm = ExplodingLLM()  # any call fails the test
    make_reminder(db, at=NOW + timedelta(minutes=1), text="Hora de treinar.")
    assert tick(db, llm, None, config, NOW)["notices"] == []
    result = tick(db, llm, None, config, NOW + timedelta(minutes=1, seconds=5))
    notice = due_notices(db, NOW + timedelta(minutes=2))[0]
    assert notice["text"] == "Hora de treinar." and notice["title"] == "Lembrete" and not notice["missed"]
    assert len(result["notices"]) == 1 and result["ran"] == [1] and notice["routine_id"] == 1
    assert get_routine(db, 1)["status"] == "done" and llm.calls == 0


def test_reminder_in_quiet_hours_goes_straight_to_the_waiting_list(db, config):
    make_reminder(db, at=datetime(2026, 12, 14, 23, 0), text="Tomar o remédio.")
    tick(db, ExplodingLLM(), None, config, datetime(2026, 12, 14, 23, 0, 10))
    [notice] = waiting_notices(db)
    assert notice["text"] == "Tomar o remédio." and not notice["missed"]
    assert due_notices(db, datetime(2026, 12, 14, 23, 1)) == []


def test_reminder_missed_while_the_pc_was_off(db, config):
    make_reminder(db, at=datetime(2026, 12, 14, 19, 30), text="Hora de treinar.")
    tick(db, ExplodingLLM(), None, config, datetime(2026, 12, 15, 9, 0))
    [notice] = waiting_notices(db)
    assert notice["missed"] and notice["text"] == "Lembrete perdido das 19:30: Hora de treinar."
    assert get_routine(db, 1)["status"] == "done"


def test_a_few_minutes_late_is_still_on_time(db, config):
    make_reminder(db, at=datetime(2026, 12, 14, 19, 30), text="Hora de treinar.")
    tick(db, ExplodingLLM(), None, config, datetime(2026, 12, 14, 19, 34))
    [notice] = due_notices(db, datetime(2026, 12, 14, 19, 34))
    assert not notice["missed"]
    tick(db, ExplodingLLM(), None, config, datetime(2026, 12, 14, 19, 34, 30))
    assert due_notices(db, datetime(2026, 12, 14, 19, 35)) != []  # not expired by its old due time


def test_daily_reminder_missed_for_three_days_warns_once(db, config):
    make_reminder(db, daily_time="08:00")
    tick(db, ExplodingLLM(), None, config, datetime(2026, 12, 18, 9, 0))
    assert len(waiting_notices(db)) == 1 and get_routine(db, 1)["next_run_at"] == "2026-12-19T08:00:00"
    assert get_routine(db, 1)["status"] == "active"


def test_daily_reminder_on_time_moves_to_the_next_day(db, config):
    make_reminder(db, daily_time="13:00")
    tick(db, ExplodingLLM(), None, config, datetime(2026, 12, 14, 13, 0, 3))
    routine = get_routine(db, 1)
    assert routine["next_run_at"] == "2026-12-15T13:00:00" and routine["last_run_at"] == "2026-12-14T13:00:03"


def test_paused_and_cancelled_routines_do_not_fire(db, config):
    make_reminder(db, in_minutes=1)
    make_reminder(db, in_minutes=1)
    set_status(db, 1, "pause", now=NOW)
    set_status(db, 2, "cancel", now=NOW)
    assert tick(db, ExplodingLLM(), None, config, NOW + timedelta(minutes=5))["notices"] == []
    assert all_notices(db) == []


def test_one_broken_routine_does_not_stop_the_others(db, config):
    make_reminder(db, in_minutes=1, text="quebrado")
    make_reminder(db, in_minutes=2, text="Hora de treinar.")
    with db:
        db.execute("update routines set schedule_json = '{nope' where id = 1")
    tick(db, ExplodingLLM(), None, config, NOW + timedelta(minutes=3))
    assert [n["text"] for n in all_notices(db)] == ["Hora de treinar."]
    broken = get_routine(db, 1)
    assert broken["error_count"] == 1 and broken["next_run_at"] == "2026-12-14T12:43:00"


def test_a_locked_database_is_retried_on_the_next_tick_not_counted(db, config, monkeypatch):
    import sqlite3

    import brain.scheduler as scheduler

    make_reminder(db, in_minutes=1, text="Hora de treinar.")
    before = get_routine(db, 1)
    real = scheduler.insert_notice
    calls = []

    def locked_once(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise sqlite3.OperationalError("database is locked")
        return real(*args, **kwargs)

    monkeypatch.setattr(scheduler, "insert_notice", locked_once)
    result = tick(db, ExplodingLLM(), None, config, NOW + timedelta(minutes=1))
    routine = get_routine(db, 1)
    assert result["ran"] == [] and all_notices(db) == []
    assert routine["error_count"] == 0 and routine["next_run_at"] == before["next_run_at"]
    tick(db, ExplodingLLM(), None, config, NOW + timedelta(minutes=1, seconds=15))
    assert [n["text"] for n in all_notices(db)] == ["Hora de treinar."]


def test_old_pending_notices_expire_on_tick(db, config):
    make_reminder(db, in_minutes=1)
    tick(db, ExplodingLLM(), None, config, NOW + timedelta(minutes=1))
    tick(db, ExplodingLLM(), None, config, NOW + timedelta(minutes=3))
    assert len(waiting_notices(db)) == 1


def test_scheduler_thread_ticks_with_its_own_connection(tmp_path, config):
    main = connect(tmp_path)
    make_reminder(main, at=NOW + timedelta(minutes=1), text="Hora de treinar.")
    opened = []

    def open_db():
        conn = connect(tmp_path)
        opened.append(conn)
        return conn

    llms = []

    def make_llm(conn):
        llms.append(conn)
        return ExplodingLLM()

    clock = FakeClock(NOW + timedelta(minutes=2))
    scheduler = RoutineScheduler(open_db, make_llm, None, config, clock=clock, every=0.05)
    scheduler.start()
    try:
        deadline = time.monotonic() + 5
        while not due_notices(main, clock.now) and time.monotonic() < deadline:
            time.sleep(0.02)
    finally:
        scheduler.stop()
    assert [n["text"] for n in due_notices(main, clock.now)] == ["Hora de treinar."]
    assert len(opened) == 1 and opened[0] is not main and llms == opened
    assert not scheduler.running
    main.close()


def test_run_once_ticks_now(tmp_path, config):
    main = connect(tmp_path)
    make_reminder(main, at=NOW + timedelta(minutes=1))
    scheduler = RoutineScheduler(lambda: connect(tmp_path), lambda conn: ExplodingLLM(), None, config,
                                 clock=FakeClock(NOW + timedelta(minutes=1)))
    result = scheduler.run_once()
    scheduler.stop()
    assert len(result["notices"]) == 1
    main.close()


# AI routines (watch and task)

from fakes import ConnectionFailure, JsonLLM, ScriptedLLM  # noqa: E402
from routine_fakes import make_task, make_watch, spend  # noqa: E402

from brain.llm import BudgetExceeded  # noqa: E402


def test_watch_notifies_only_when_something_changed(db, config):
    llm = JsonLLM()
    llm.returns({"changed": False, "state": "R$ 120", "notice": ""},
                {"changed": True, "state": "R$ 95", "notice": "O servo baixou para R$ 95."})
    make_watch(db, every_minutes=60, text="Avisa se o servo SG90 ficar abaixo de R$ 100.")
    tick(db, llm, None, config, NOW + timedelta(hours=1))
    assert all_notices(db) == [] and get_routine(db, 1)["state"] == "R$ 120"
    tick(db, llm, None, config, NOW + timedelta(hours=2))
    assert all_notices(db)[0]["text"] == "O servo baixou para R$ 95." and get_routine(db, 1)["state"] == "R$ 95"
    assert all_notices(db)[0]["kind"] == "watch"
    assert "R$ 120" in llm.all_prompts  # the second check got the previous state
    assert get_routine(db, 1)["next_run_at"] == "2026-12-14T15:30:00"


def test_task_result_is_spoken_short_with_details_in_the_panel(db, config):
    llm = ScriptedLLM()
    llm.replies.append('Hoje tem duas coisas. <painel titulo="Agenda">- a\n- b</painel>')
    make_task(db, at=NOW + timedelta(minutes=1), title="Resumo do dia")
    tick(db, llm, None, config, NOW + timedelta(minutes=1))
    [notice] = all_notices(db)
    assert (notice["kind"], notice["title"], notice["text"]) == ("task", "Resumo do dia", "Hoje tem duas coisas.")
    assert notice["panel"] == {"title": "Agenda", "markdown": "- a\n- b"} and notice["status"] == "pending"
    routine = get_routine(db, 1)
    assert routine["status"] == "done" and routine["last_result"] == "Hoje tem duas coisas."


def test_daily_limit_stops_ai_routines_but_not_reminders(db, config):
    spend(db, kind="routine_task", usd=1.0, when=NOW)
    make_task(db, at=NOW + timedelta(minutes=1))
    make_reminder(db, at=NOW + timedelta(minutes=1))
    result = tick(db, ExplodingLLM(), None, config, NOW + timedelta(minutes=2))
    kinds = sorted(n["kind"] for n in all_notices(db))
    assert kinds == ["reminder", "system"] and result["limit_reached"] and get_routine(db, 1)["error_count"] == 0
    assert "limite de gasto de hoje" in [n for n in all_notices(db) if n["kind"] == "system"][0]["text"]
    tick(db, ExplodingLLM(), None, config, NOW + timedelta(minutes=3))
    assert sorted(n["kind"] for n in all_notices(db)) == ["reminder", "system"]  # once per day
    assert get_routine(db, 1)["status"] == "active"


def test_limit_notice_comes_back_the_next_day(db, config):
    spend(db, kind="routine_task", usd=1.0, when=NOW)
    make_task(db, at=NOW + timedelta(minutes=1))
    tick(db, ExplodingLLM(), None, config, NOW + timedelta(minutes=2))
    tomorrow = NOW + timedelta(days=1)
    spend(db, kind="routine_task", usd=1.0, when=tomorrow)
    make_task(db, at=tomorrow + timedelta(minutes=1), now=tomorrow)
    tick(db, ExplodingLLM(), None, config, tomorrow + timedelta(minutes=2))
    assert [n["kind"] for n in all_notices(db)].count("system") == 2


def test_monthly_limit_also_stops_ai_routines_without_errors(db, config):
    llm = JsonLLM()
    llm.returns(BudgetExceeded())
    make_watch(db, every_minutes=60)
    result = tick(db, llm, None, config, NOW + timedelta(hours=1))
    assert result["limit_reached"] and get_routine(db, 1)["error_count"] == 0
    assert [n["kind"] for n in all_notices(db)] == ["system"]


def test_chat_spending_does_not_count_against_the_routine_limit(db, config):
    spend(db, kind="chat", usd=50.0, when=NOW)
    llm = JsonLLM()
    llm.returns({"changed": True, "state": "x", "notice": "Mudou."})
    make_watch(db, every_minutes=60)
    assert not tick(db, llm, None, config, NOW + timedelta(hours=1))["limit_reached"] and llm.calls == 1


def test_yesterdays_spending_does_not_count(db, config):
    spend(db, kind="routine_watch", usd=5.0, when=NOW - timedelta(days=1))
    llm = JsonLLM()
    llm.returns({"changed": False, "state": "x", "notice": ""})
    make_watch(db, every_minutes=60)
    tick(db, llm, None, config, NOW + timedelta(hours=1))
    assert llm.calls == 1


def test_three_errors_in_a_row_pause_the_routine_and_warn(db, config):
    llm = JsonLLM()
    llm.returns(ConnectionFailure(), ConnectionFailure(), ConnectionFailure())
    make_task(db, daily_time="08:00", title="Resumo do dia")
    for minutes in (0, 11, 22):
        tick(db, llm, None, config, datetime(2026, 12, 15, 8, minutes))
    routine = get_routine(db, 1)
    assert routine["status"] == "paused" and routine["error_count"] == 3 and routine["pause_reason"]
    assert "pausou depois de três erros" in all_notices(db)[-1]["text"]
    assert "retoma a rotina 1" in all_notices(db)[-1]["text"] and len(all_notices(db)) == 1
    assert llm.calls == 3


def test_a_failure_retries_in_ten_minutes(db, config):
    llm = JsonLLM()
    llm.returns(ConnectionFailure())
    make_watch(db, every_minutes=60)
    tick(db, llm, None, config, NOW + timedelta(hours=1))
    routine = get_routine(db, 1)
    assert routine["error_count"] == 1 and routine["next_run_at"] == "2026-12-14T13:40:00"
    assert routine["last_result"] and all_notices(db) == []


def test_success_resets_the_error_count(db, config):
    llm = JsonLLM()
    llm.returns(ConnectionFailure(), "não é json", {"changed": False, "state": "ok", "notice": ""})
    make_watch(db, every_minutes=60)
    tick(db, llm, None, config, NOW + timedelta(hours=1))
    tick(db, llm, None, config, NOW + timedelta(hours=1, minutes=10))
    assert get_routine(db, 1)["error_count"] == 2
    tick(db, llm, None, config, NOW + timedelta(hours=1, minutes=20))
    assert get_routine(db, 1)["error_count"] == 0 and get_routine(db, 1)["status"] == "active"


def test_task_more_than_six_hours_late_is_not_redone(db, config):
    make_task(db, at=datetime(2026, 12, 14, 13, 0), title="Resumo")
    make_task(db, daily_time="13:00", title="Diário")
    tick(db, ExplodingLLM(), None, config, datetime(2026, 12, 14, 20, 0))
    [notice] = waiting_notices(db)
    assert notice["missed"] and notice["text"] == "Tarefa perdida das 13:00: Resumo."
    assert get_routine(db, 1)["status"] == "done"
    assert get_routine(db, 2)["next_run_at"] == "2026-12-15T13:00:00" and get_routine(db, 2)["status"] == "active"


def test_only_one_ai_call_per_tick(db, config):
    llm = JsonLLM()
    llm.returns(*[{"changed": False, "state": "x", "notice": ""}] * 2)
    make_watch(db, every_minutes=60)
    make_watch(db, every_minutes=60)
    make_reminder(db, in_minutes=60)
    result = tick(db, llm, None, config, NOW + timedelta(hours=1))
    assert llm.calls == 1 and len(all_notices(db)) == 1  # the reminder still fired
    assert sorted(result["ran"]) == [1, 3]
    tick(db, llm, None, config, NOW + timedelta(hours=1, seconds=15))
    assert llm.calls == 2


def test_ai_notice_in_quiet_hours_waits(db, config):
    llm = JsonLLM()
    llm.returns({"changed": True, "state": "x", "notice": "Mudou."})
    make_watch(db, every_minutes=600)  # 22:30
    tick(db, llm, None, config, datetime(2026, 12, 14, 22, 30))
    assert [n["text"] for n in waiting_notices(db)] == ["Mudou."]