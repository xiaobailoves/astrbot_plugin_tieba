"""时间工具测试。"""
from datetime import datetime

from src.schedule import (
    CST,
    days_since,
    days_until_due,
    is_due,
    parse_hhmm,
    time_reached,
    today_str,
)

NOW = datetime(2026, 12, 10, 9, 0, tzinfo=CST)
TS = int(NOW.timestamp())


def test_parse_hhmm_valid():
    assert parse_hhmm("08:30") == (8, 30)
    assert parse_hhmm("8:5") == (8, 5)
    assert parse_hhmm(" 23:59 ") == (23, 59)


def test_parse_hhmm_invalid_falls_back():
    assert parse_hhmm("24:00") == (8, 0)
    assert parse_hhmm("08-30") == (8, 0)
    assert parse_hhmm(None) == (8, 0)
    assert parse_hhmm("", (9, 30)) == (9, 30)


def test_time_reached():
    assert time_reached(NOW, "09:00") is True
    assert time_reached(NOW, "08:59") is True
    assert time_reached(NOW, "09:01") is False
    assert time_reached(NOW, "bad", default=(10, 0)) is False


def test_today_str():
    assert today_str(NOW) == "2026-12-10"


def test_is_due():
    assert is_due(0, 28, NOW) is True
    assert is_due(TS, 28, NOW) is False
    assert is_due(TS - 28 * 86400, 28, NOW) is True
    assert is_due(TS - 28 * 86400 + 60, 28, NOW) is False


def test_days_since():
    assert days_since(0, NOW) == -1
    assert days_since(TS, NOW) == 0
    assert days_since(TS - 3 * 86400 - 10, NOW) == 3


def test_days_until_due():
    assert days_until_due(0, 28, NOW) == 0
    assert days_until_due(TS, 28, NOW) == 28
    assert days_until_due(TS - 27 * 86400, 28, NOW) == 1
    assert days_until_due(TS - 28 * 86400, 28, NOW) == 0
