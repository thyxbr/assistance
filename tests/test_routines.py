from datetime import datetime, timedelta
from pathlib import Path

import pytest
from routine_fakes import NOW, make_reminder, make_task, make_watch

from brain.config import Config, load_config
from brain.db import SCHEMA_VERSION, connect
from brain.memory import add_fact
from brain.routines import (
    cancel_all,
    create_routine,
    describe_schedule,
    get_routine,
    is_quiet,
    list_routines,
    next_run,
    parse_schedule,
    quiet_window,
    set_quiet_hours,
    set_status,
)


def test_old_database_gains_the_routine_tables(tmp_path):
    conn = connect(tmp_path)
    add_fact(conn, "Mora em Curitiba", None)
    conn.execute("drop table notices")
    conn.execute("drop table routines")
    conn.execute("pragma user_version = 3")
    conn.commit()
    conn.close()
    conn = connect(tmp_path)
    assert conn.execute("select text from facts").fetchone()[0] == "Mora em Curitiba"
    assert conn.execute("select count(*) from routines").fetchone()[0] == 0
    assert conn.execute("select count(*) from notices").fetchone()[0] == 0
    assert conn.execute("pragma user_version").fetchone()[0] == SCHEMA_VERSION == 4


def test_connection_waits_for_a_busy_database(db):
    assert db.execute("pragma busy_timeout").fetchone()[0] == 5000


def test_config_has_quiet_hours_and_daily_limit():
    config = load_config({"ASSISTENTE_DATA_DIR": "x"})
    assert config.quiet_hours == "22:00-07:00" and config.routines_daily_limit_usd == 1.0
    config = load_config({"ASSISTENTE_QUIET_HOURS": "off", "ASSISTENTE_ROUTINES_DAILY_LIMIT_USD": "0.5"})
    assert config.quiet_hours == "off" and config.routines_daily_limit_usd == 0.5


def test_once_today_and_relative():
    assert parse_schedule({"at": "2026-12-14T19:30"}, "reminder", NOW).at == datetime(2026, 12, 14, 19, 30)
    assert parse_schedule({"in_minutes": 10}, "reminder", NOW).at == datetime(2026, 12, 14, 12, 40)


@pytest.mark.parametrize("args,kind,message", [
    ({"at": "2026-12-14T08:00"}, "reminder", "já passou"),
    ({}, "reminder", "quando"),
    ({"at": "2026-12-14T19:30", "daily_time": "08:00"}, "reminder", "só um"),
    ({"every_minutes": 5}, "watch", "30 minutos"),
    ({"every_minutes": 15}, "task", "60 minutos"),
    ({"daily_time": "25:00"}, "task", "hora"),
    ({"at": "amanhã"}, "reminder", "AAAA-MM-DDTHH:MM"),
    ({"in_minutes": 0}, "reminder", "minutos"),
    ({"daily_time": "08:00", "weekdays": [7]}, "reminder", "segunda"),
    ({"in_minutes": 5}, "alarm", "Tipo"),
])
def test_bad_schedules_explain_in_portuguese(args, kind, message):
    with pytest.raises(ValueError, match=message):
        parse_schedule(args, kind, NOW)


def test_daily_next_run_skips_to_tomorrow_and_respects_weekdays():
    daily = parse_schedule({"daily_time": "08:00"}, "task", NOW)
    assert next_run(daily, NOW) == datetime(2026, 12, 15, 8, 0)
    gym = parse_schedule({"daily_time": "07:00", "weekdays": [0, 2, 4]}, "reminder", NOW)
    assert next_run(gym, NOW) == datetime(2026, 12, 16, 7, 0)  # quarta
    late = parse_schedule({"daily_time": "19:00"}, "task", NOW)
    assert next_run(late, NOW) == datetime(2026, 12, 14, 19, 0)


def test_once_and_interval_next_run():
    once = parse_schedule({"at": "2026-12-14T19:30"}, "reminder", NOW)
    assert next_run(once, NOW) == datetime(2026, 12, 14, 19, 30)
    assert next_run(once, datetime(2026, 12, 14, 19, 30)) is None
    hourly = parse_schedule({"every_minutes": 60}, "watch", NOW)
    assert next_run(hourly, NOW) == NOW + timedelta(hours=1)


def test_descriptions_are_ready_to_show():
    assert describe_schedule(parse_schedule({"at": "2026-12-14T19:30"}, "reminder", NOW), NOW) == "hoje às 19:30"
    assert describe_schedule(parse_schedule({"at": "2026-12-15T07:05"}, "reminder", NOW), NOW) == "amanhã às 07:05"
    assert describe_schedule(parse_schedule({"at": "2026-12-20T09:00"}, "reminder", NOW), NOW) == "20/12 às 09:00"
    assert describe_schedule(parse_schedule({"daily_time": "08:00"}, "task", NOW), NOW) == "todo dia às 08:00"
    gym = parse_schedule({"daily_time": "07:00", "weekdays": [4, 0, 2]}, "reminder", NOW)
    assert describe_schedule(gym, NOW) == "seg, qua e sex às 07:00"
    assert describe_schedule(parse_schedule({"every_minutes": 60}, "watch", NOW), NOW) == "a cada 60 minutos"


def test_created_routine_has_the_contract_shape(db):
    routine_id = make_reminder(db, at=datetime(2026, 12, 14, 19, 30), text="Hora de treinar.")
    routine = get_routine(db, routine_id, now=NOW)
    assert {k: routine[k] for k in ("id", "kind", "title", "text", "schedule", "next_run_at", "status")} == {
        "id": routine_id, "kind": "reminder", "title": "Treinar", "text": "Hora de treinar.",
        "schedule": "hoje às 19:30", "next_run_at": "2026-12-14T19:30:00", "status": "active",
    }
    assert routine["pause_reason"] is None and routine["last_run_at"] is None and routine["error_count"] == 0
    assert get_routine(db, 999) is None


def test_list_is_ordered_by_next_run_and_hides_finished(db):
    later = make_reminder(db, at=datetime(2026, 12, 14, 20, 0))
    sooner = make_task(db, at=datetime(2026, 12, 14, 13, 0))
    gone = make_watch(db, every_minutes=60)
    set_status(db, gone, "cancel", now=NOW)
    assert [r["id"] for r in list_routines(db, now=NOW)] == [sooner, later]
    assert gone in [r["id"] for r in list_routines(db, include_finished=True, now=NOW)]


def test_pause_resume_cancel(db):
    routine_id = make_watch(db, every_minutes=60)
    assert set_status(db, routine_id, "pause", now=NOW)["status"] == "paused"
    with pytest.raises(ValueError):
        set_status(db, routine_id, "pause", now=NOW)
    later = NOW + timedelta(hours=5)
    resumed = set_status(db, routine_id, "resume", now=later)
    assert resumed["status"] == "active" and resumed["next_run_at"] == "2026-12-14T18:30:00"
    assert set_status(db, routine_id, "cancel", now=later)["status"] == "cancelled"
    with pytest.raises(ValueError):
        set_status(db, routine_id, "cancel", now=later)
    with pytest.raises(LookupError):
        set_status(db, 999, "pause", now=NOW)
    with pytest.raises(ValueError):
        set_status(db, routine_id, "explode", now=NOW)


def test_resume_clears_errors_and_retries_a_past_once_routine(db):
    routine_id = make_task(db, at=datetime(2026, 12, 14, 13, 0))
    with db:
        db.execute("update routines set status = 'paused', error_count = 3, pause_reason = 'x' where id = ?",
                   (routine_id,))
    later = datetime(2026, 12, 14, 15, 0)
    resumed = set_status(db, routine_id, "resume", now=later)
    assert resumed["error_count"] == 0 and resumed["pause_reason"] is None
    assert resumed["next_run_at"] == "2026-12-14T15:00:00"


def test_at_most_fifty_active_routines(db):
    for n in range(50):
        make_reminder(db, at=NOW + timedelta(minutes=n + 1))
    with pytest.raises(ValueError, match="50"):
        make_reminder(db, at=NOW + timedelta(hours=5))
    set_status(db, 1, "cancel", now=NOW)
    make_reminder(db, at=NOW + timedelta(hours=5))


def test_empty_title_or_text_is_refused(db):
    schedule = parse_schedule({"in_minutes": 5}, "reminder", NOW)
    with pytest.raises(ValueError):
        create_routine(db, "reminder", " ", "Hora de treinar.", schedule, now=NOW)
    with pytest.raises(ValueError):
        create_routine(db, "reminder", "Treinar", "", schedule, now=NOW)


def test_cancel_all(db):
    make_reminder(db, in_minutes=5)
    paused = make_watch(db, every_minutes=60)
    set_status(db, paused, "pause", now=NOW)
    assert cancel_all(db) == 2 and list_routines(db, now=NOW) == []
    assert cancel_all(db) == 0


def test_quiet_hours_cross_midnight_and_can_be_changed(db):
    config = Config(data_dir=Path(), model="m")
    assert is_quiet(db, config, datetime(2026, 12, 14, 23, 0)) and is_quiet(db, config, datetime(2026, 12, 15, 6, 59))
    assert not is_quiet(db, config, datetime(2026, 12, 15, 7, 0))
    set_quiet_hours(db, "23:30", "06:00")
    assert not is_quiet(db, config, datetime(2026, 12, 14, 23, 0))
    set_quiet_hours(db, None, None)
    assert not is_quiet(db, config, datetime(2026, 12, 15, 3, 0))
    assert quiet_window(db, config) is None


def test_quiet_hours_from_config_and_daytime_window(db):
    off = Config(data_dir=Path(), model="m", quiet_hours="off")
    assert not is_quiet(db, off, datetime(2026, 12, 14, 23, 0))
    nap = Config(data_dir=Path(), model="m", quiet_hours="13:00-15:00")
    assert is_quiet(db, nap, datetime(2026, 12, 14, 14, 0)) and not is_quiet(db, nap, datetime(2026, 12, 14, 15, 0))
    with pytest.raises(ValueError):
        set_quiet_hours(db, "25:00", "06:00")
