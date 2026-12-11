"""命令输出与状态文本。"""
from __future__ import annotations

from .models import AssessResult, ForumConfig
from .schedule import days_since, days_until_due, today_str


def _cfg(config, key, default):
    value = config.get(key, default) if hasattr(config, "get") else default
    return default if value is None else value


def forum_line(forum: ForumConfig, interval_days: int, now) -> str:
    if not forum.last_ts:
        status = "尚未回复"
    elif forum.last_ok:
        used = days_since(forum.last_ts, now)
        left = days_until_due(forum.last_ts, interval_days, now)
        status = f"上次回复 {used} 天前"
        status += f"，{left} 天后再次回复" if left else "，已到间隔"
    else:
        status = "上次回复失败"

    target = f"指定帖 {forum.tid}" if forum.tid else "自动选帖"
    line = f"  • {forum.fname}（{target}）— {status}"
    if not forum.last_ok and forum.last_error:
        line += f"：{forum.last_error}"
    return line


def forum_list_text(forums: list[ForumConfig], interval_days: int, now) -> str:
    if not forums:
        return "还没有管理任何贴吧。\n用 /tieba forum add 吧名 添加需要做考核保活的吧。"
    lines = [f"管理中的贴吧（{len(forums)} 个，间隔 {interval_days} 天）："]
    lines.extend(forum_line(f, interval_days, now) for f in forums)
    return "\n".join(lines)


def status_text(
    *,
    account: str,
    now,
    last_sign_date: str,
    last_report: str,
    config,
    forums: list[ForumConfig],
    blocked: str,
) -> str:
    lines = ["📋 贴吧插件状态"]

    sign_enabled = bool(_cfg(config, "sign_enabled", True))
    sign_time = _cfg(config, "sign_time", "08:10")
    today = today_str(now)
    if last_sign_date == today:
        lines.append("签到：今日已完成")
    elif sign_enabled:
        lines.append(f"签到：今日尚未完成（每天 {sign_time} 自动）")
    else:
        lines.append("签到：自动签到已关闭")

    if last_report:
        lines.append(f"上次签到：{last_report.splitlines()[0]}")

    assess_enabled = bool(_cfg(config, "assess_enabled", True))
    try:
        interval = int(_cfg(config, "assess_interval_days", 28) or 28)
    except (TypeError, ValueError):
        interval = 28
    if blocked:
        lines.append(f"考核保活：已暂停（{blocked}）")
    elif assess_enabled:
        lines.append(f"考核保活：开启（间隔 {interval} 天）")
    else:
        lines.append("考核保活：已关闭")

    if account:
        lines.append(f"账号：{account}")
    lines.append(f"管理贴吧（{len(forums)} 个）：")
    if not forums:
        lines.append("  （空，用 /tieba forum add 吧名 添加）")
    for forum in forums:
        lines.append(forum_line(forum, interval, now))

    if not assess_enabled:
        lines.append("提示：自动考核已关闭，可用 /tieba assess 手动执行。")
    return "\n".join(lines)


def assess_summary(results: list[AssessResult]) -> str:
    ok = sum(1 for r in results if r.ok)
    lines = [f"考核回复：成功 {ok} 个，失败 {len(results) - ok} 个"]
    for result in results:
        mark = "✅" if result.ok else "❌"
        extra = f"（tid {result.tid}）" if result.tid else ""
        reason = "" if result.ok else f"：{result.reason}"
        lines.append(f"{mark} {result.fname}{extra}{reason}")
    return "\n".join(lines)
