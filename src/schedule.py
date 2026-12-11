"""时间计算工具。

贴吧按北京时间（UTC+8）结算签到和考核周期，不跟随宿主机时区，
避免 Docker 容器默认使用 UTC 时把“今天”算错一天。
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

CST = timezone(timedelta(hours=8))
DAY_SECONDS = 86400


def now_cst() -> datetime:
    return datetime.now(CST)


def parse_hhmm(value: object, default: tuple[int, int] = (8, 0)) -> tuple[int, int]:
    """把 "08:30" 解析成 (8, 30)；非法值回退到 default。"""
    try:
        hour_str, minute_str = str(value).strip().split(":", 1)
        hour, minute = int(hour_str), int(minute_str)
    except (TypeError, ValueError):
        return default
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return hour, minute
    return default


def time_reached(now: datetime, hhmm: object, default: tuple[int, int] = (8, 0)) -> bool:
    """当天的 HH:MM 是否已经到达。"""
    hour, minute = parse_hhmm(hhmm, default)
    return (now.hour, now.minute) >= (hour, minute)


def today_str(now: datetime | None = None) -> str:
    return (now or now_cst()).strftime("%Y-%m-%d")


def is_due(last_ts: int, interval_days: int, now: datetime | None = None) -> bool:
    """距离上次成功回复是否已经达到间隔天数；从未回复过视为到期。"""
    if not last_ts:
        return True
    current = (now or now_cst()).timestamp()
    return current - int(last_ts) >= max(1, int(interval_days)) * DAY_SECONDS


def days_since(last_ts: int, now: datetime | None = None) -> int:
    """距离上次成功回复过了多少天；从未回复返回 -1。"""
    if not last_ts:
        return -1
    current = (now or now_cst()).timestamp()
    return max(0, int((current - int(last_ts)) // DAY_SECONDS))


def days_until_due(
    last_ts: int, interval_days: int, now: datetime | None = None
) -> int:
    """距离下次可回复还有多少天（向上取整）；从未回复或已到期返回 0。"""
    if not last_ts:
        return 0
    current = (now or now_cst()).timestamp()
    remaining = max(1, int(interval_days)) * DAY_SECONDS - (current - int(last_ts))
    if remaining <= 0:
        return 0
    return math.ceil(remaining / DAY_SECONDS)
