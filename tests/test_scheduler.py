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
