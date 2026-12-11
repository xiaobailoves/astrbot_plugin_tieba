"""签到与考核逻辑测试。"""
from datetime import datetime
from types import SimpleNamespace

import pytest

from src import service
from src.models import ForumConfig, SignReport
from src.schedule import CST


class Err(Exception):
    def __init__(self, msg="", code=None):
        super().__init__(msg)
        self.msg = msg
        self.code = code


class Resp:
    def __init__(self, err=None):
        self.err = err


class FollowForum:
    def __init__(self, fname, is_signed):
        self.fname = fname
        self.is_signed = is_signed


class FollowPage(Resp):
    def __init__(self, objs=(), err=None):
        super().__init__(err)
        self.objs = list(objs)


class Threads(Resp):
    def __init__(self, objs=(), err=None):
        super().__init__(err)
        self.objs = list(objs)


class Thread:
    def __init__(self, tid, is_top=False, is_hide=False, title="t"):
        self.tid = tid
        self.is_top = is_top
        self.is_hide = is_hide
        self.title = title


class FakeClient:
    def __init__(self):
        self.sign_forums_result = Resp()
        self.sign_forum_results = {}
        self.sign_forum_calls = []
        self.follow_pages = [[]]
        self.follow_err = None
        self.login_err = None
        self.follow_calls = 0
        self.threads = {}
        self.add_post_result = Resp()
        self.add_post_calls = []

    async def get_self_info(self, require=None):
        return Resp(self.login_err)

    async def sign_forums(self):
        return self.sign_forums_result

    async def sign_forum(self, fname):
        self.sign_forum_calls.append(fname)
        return self.sign_forum_results.get(fname, Resp())

    async def get_self_follow_forums(self):
        self.follow_calls += 1
        if self.follow_err is not None:
            return FollowPage(err=self.follow_err)
        return FollowPage(self.follow_pages[0])

    async def get_threads(self, fname, pn=1, rn=30):
        return self.threads.get(fname, Threads())

    async def add_post(self, fname, tid, content):
        self.add_post_calls.append((fname, tid, content))
        return self.add_post_result


@pytest.fixture(autouse=True)
def no_delay(monkeypatch):
    monkeypatch.setattr(service, "INDIVIDUAL_SIGN_DELAY", 0)


@pytest.fixture(autouse=True)
def reply_via_fake_client(monkeypatch):
    """service 通过 src.reply.reply_thread 回帖，测试中改走假客户端。"""

    async def reply_thread(client, fname, tid, content):
        return await client.add_post(fname, tid, content)

    monkeypatch.setattr(service, "reply_thread", reply_thread)


def test_sign_report_verified():
    assert SignReport(ok=True).verified is False
    assert SignReport(ok=False, total=2, signed=1).verified is True
    assert SignReport(ok=False, total=-1).verified is False


class TestSignAll:
    @pytest.mark.asyncio
    async def test_all_already_signed(self):
        client = FakeClient()
        client.follow_pages = [[FollowForum("a", True), FollowForum("b", True)]]

        report = await service.sign_all(client)

        assert report.ok is True
        assert (report.total, report.signed) == (2, 2)
        assert client.sign_forum_calls == []

    @pytest.mark.asyncio
    async def test_individual_fallback_signs_unsigned(self):
        client = FakeClient()
        client.follow_pages = [
            [FollowForum("a", True), FollowForum("b", False), FollowForum("c", True)]
        ]

        report = await service.sign_all(client)

        assert report.ok is True
        assert report.newly == 1
        assert client.sign_forum_calls == ["b"]

    @pytest.mark.asyncio
    async def test_individual_failure_reported(self):
        client = FakeClient()
        client.follow_pages = [[FollowForum("a", True), FollowForum("b", False)]]
        client.sign_forum_results["b"] = Resp(Err("bad", 1))

        report = await service.sign_all(client)

        assert report.ok is False
        assert report.failed == ["b"]
        assert (report.total, report.signed) == (2, 1)

    @pytest.mark.asyncio
    async def test_already_signed_point_zero_counts_as_success(self):
        client = FakeClient()
        client.follow_pages = [[FollowForum("a", True), FollowForum("b", False)]]
        client.sign_forum_results["b"] = Resp(
            ValueError("sign_bonus_point is 0")
        )

        report = await service.sign_all(client)

        assert report.ok is True
        assert report.newly == 1
        assert report.failed == []

    @pytest.mark.asyncio
    async def test_follow_list_failure_falls_back_to_one_click(self):
        client = FakeClient()
        client.follow_err = Err("network")

        report = await service.sign_all(client)

        assert report.ok is True
        assert report.total == -1

    @pytest.mark.asyncio
    async def test_login_failure_skips_follow_check(self):
        client = FakeClient()
        client.login_err = Err("bad cookie")

        report = await service.sign_all(client)

        assert report.ok is True
        assert report.total == -1
        assert client.follow_calls == 0

    @pytest.mark.asyncio
    async def test_one_click_error_but_already_signed(self):
        client = FakeClient()
        client.sign_forums_result = Resp(Err("already signed", 160002))
        client.follow_pages = [[FollowForum("a", True)]]

        report = await service.sign_all(client)

        assert report.ok is True
        assert report.error == ""

    @pytest.mark.asyncio
    async def test_cap_on_individual_signs(self):
        client = FakeClient()
        client.follow_pages = [
            [FollowForum(f"f{i}", False) for i in range(service.MAX_INDIVIDUAL_SIGNS + 5)]
        ]

        report = await service.sign_all(client)

        assert len(client.sign_forum_calls) == service.MAX_INDIVIDUAL_SIGNS
        assert len(report.failed) == 5
        assert report.ok is False

    @pytest.mark.asyncio
    async def test_risk_flag(self):
        client = FakeClient()
        client.sign_forums_result = Resp(ValueError("Need verify code"))
        client.follow_pages = [[FollowForum("a", False)]]
        client.sign_forum_results["a"] = Resp(Err("验证码", 340006))

        report = await service.sign_all(client)

        assert report.ok is False
        assert report.risk is True


NOW = datetime(2026, 12, 10, 9, 0, tzinfo=CST)


class TestAssessForum:
    @pytest.mark.asyncio
    async def test_uses_configured_tid_and_formats_content(self):
        client = FakeClient()
        forum = ForumConfig(fname="吧A", tid=123)

        result = await service.assess_forum(client, forum, "巡查 {date} {forum}", NOW)

        assert result.ok is True
        assert result.tid == 123
        assert client.add_post_calls == [("吧A", 123, "巡查 2026-12-10 吧A")]

    @pytest.mark.asyncio
    async def test_per_forum_content_overrides_default(self):
        client = FakeClient()
        forum = ForumConfig(fname="吧A", tid=1, content="专用内容")

        await service.assess_forum(client, forum, "默认内容", NOW)

        assert client.add_post_calls[0][2] == "专用内容"

    @pytest.mark.asyncio
    async def test_auto_selects_latest_reply_thread(self):
        client = FakeClient()
        client.threads["吧A"] = Threads(
            [
                Thread(1, is_top=True),
                Thread(2, is_hide=True),
                Thread(3, title="active"),
            ]
        )
        forum = ForumConfig(fname="吧A")

        result = await service.assess_forum(client, forum, "打卡", NOW)

        assert result.ok is True
        assert result.tid == 3
        assert client.add_post_calls == [("吧A", 3, "打卡")]

    @pytest.mark.asyncio
    async def test_no_thread_available(self):
        client = FakeClient()
        client.threads["吧A"] = Threads([Thread(1, is_top=True)])
        forum = ForumConfig(fname="吧A")

        result = await service.assess_forum(client, forum, "打卡", NOW)

        assert result.ok is False
        assert "没有可回复" in result.reason
        assert client.add_post_calls == []

    @pytest.mark.asyncio
    async def test_thread_fetch_error(self):
        client = FakeClient()
        client.threads["吧A"] = Threads(err=Err("denied", 4))
        forum = ForumConfig(fname="吧A")

        result = await service.assess_forum(client, forum, "打卡", NOW)

        assert result.ok is False
        assert "denied" in result.reason
        assert result.risk is False

    @pytest.mark.asyncio
    async def test_add_post_error(self):
        client = FakeClient()
        client.add_post_result = Resp(Err("帖子不存在", 4))
        forum = ForumConfig(fname="吧A", tid=1)

        result = await service.assess_forum(client, forum, "打卡", NOW)

        assert result.ok is False
        assert "帖子不存在" in result.reason

    @pytest.mark.asyncio
    async def test_vcode_is_risk(self):
        client = FakeClient()
        client.add_post_result = Resp(ValueError("Need verify code"))
        forum = ForumConfig(fname="吧A", tid=1)

        result = await service.assess_forum(client, forum, "打卡", NOW)

        assert result.ok is False
        assert result.risk is True

    @pytest.mark.asyncio
    async def test_empty_content_is_rejected(self):
        client = FakeClient()
        forum = ForumConfig(fname="吧A", tid=1)

        result = await service.assess_forum(client, forum, "  ", NOW)

        assert result.ok is False
        assert "内容为空" in result.reason
        assert client.add_post_calls == []

    @pytest.mark.asyncio
    async def test_unknown_placeholder_keeps_text(self):
        client = FakeClient()
        forum = ForumConfig(fname="吧A", tid=1, content="{foo} 巡查")

        result = await service.assess_forum(client, forum, "默认", NOW)

        assert result.ok is True
        assert client.add_post_calls[0][2] == "{foo} 巡查"
