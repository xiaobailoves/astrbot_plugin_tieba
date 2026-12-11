"""输出文本测试。"""
from datetime import datetime

from src.formatting import assess_summary, forum_line, forum_list_text, status_text
from src.models import AssessResult, ForumConfig
from src.schedule import CST

NOW = datetime(2026, 12, 10, 9, 0, tzinfo=CST)
TS = int(NOW.timestamp())


def test_forum_list_empty():
    text = forum_list_text([], 28, NOW)
    assert "还没有管理任何贴吧" in text
    assert "/tieba forum add" in text


def test_forum_list_states():
    forums = [
        ForumConfig(fname="吧A", last_ts=TS - 3 * 86400),
        ForumConfig(fname="吧B", tid=9),
        ForumConfig(fname="吧C", last_ts=TS, last_ok=False, last_error="验证码"),
    ]
    text = forum_list_text(forums, 28, NOW)

    assert "吧A" in text and "上次回复 3 天前" in text and "25 天后再次回复" in text
    assert "吧B" in text and "指定帖 9" in text and "尚未回复" in text
    assert "吧C" in text and "上次回复失败" in text and "验证码" in text


def test_forum_line_due_now():
    line = forum_line(ForumConfig(fname="吧A", last_ts=TS - 29 * 86400), 28, NOW)
    assert "已到间隔" in line


def test_status_text_sign_states():
    config = {"sign_enabled": True, "sign_time": "08:10", "assess_enabled": True}
    text = status_text(
        account="测试账号",
        now=NOW,
        last_sign_date="2026-12-10",
        last_report="✅ 贴吧签到完成\n第二行",
        config=config,
        forums=[ForumConfig(fname="吧A")],
        blocked="",
    )

    assert "今日已完成" in text
    assert "上次签到：✅ 贴吧签到完成" in text
    assert "测试账号" in text
    assert "吧A" in text


def test_status_text_blocked_and_disabled():
    config = {"sign_enabled": False, "assess_enabled": False}
    text = status_text(
        account="",
        now=NOW,
        last_sign_date="",
        last_report="",
        config=config,
        forums=[],
        blocked="验证码",
    )

    assert "自动签到已关闭" in text
    assert "已暂停（验证码）" in text
    assert "用 /tieba forum add 吧名 添加" in text


def test_assess_summary():
    results = [
        AssessResult("吧A", True, tid=1),
        AssessResult("吧B", False, reason="验证码", risk=True),
    ]
    text = assess_summary(results)

    assert "成功 1 个，失败 1 个" in text
    assert "✅ 吧A（tid 1）" in text
    assert "❌ 吧B：验证码" in text
