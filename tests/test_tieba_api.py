"""aiotieba 适配层测试（不依赖 aiotieba 本体）。"""
from types import SimpleNamespace

import pytest

from src import tieba_api


class Err(Exception):
    def __init__(self, msg="", code=None):
        super().__init__(msg)
        self.msg = msg
        self.code = code


class Resp:
    def __init__(self, err=None):
        self.err = err


class FollowPage(Resp):
    def __init__(self, objs=(), err=None):
        super().__init__(err)
        self.objs = list(objs)


def test_is_error():
    assert tieba_api.is_error(Resp()) is False
    assert tieba_api.is_error(Resp(Err("x"))) is True
    assert tieba_api.is_error(object()) is False


def test_error_text_with_server_error():
    assert tieba_api.error_text(Err("帖子不存在", 4)) == "帖子不存在（错误码 4）"
    assert tieba_api.error_text(Err("操作太频繁")) == "操作太频繁"
    assert tieba_api.error_text(ValueError("Need verify code")) == "Need verify code"
    assert tieba_api.error_text(None) == ""


def test_is_risk_error():
    assert tieba_api.is_risk_error(ValueError("Need verify code")) is True
    assert tieba_api.is_risk_error(Err("验证码错误", 340006)) is True
    assert tieba_api.is_risk_error(Err("操作太频繁")) is True
    assert tieba_api.is_risk_error(Err("帖子不存在", 4)) is False
    assert tieba_api.is_risk_error(None) is False


def test_is_already_signed_error():
    assert tieba_api.is_already_signed_error(ValueError("sign_bonus_point is 0")) is True
    assert tieba_api.is_already_signed_error(Err("帖子不存在", 4)) is False
    assert tieba_api.is_already_signed_error(None) is False


def test_select_thread_skips_top_and_hidden():
    threads = SimpleNamespace(
        objs=[
            SimpleNamespace(tid=0),
            SimpleNamespace(tid=1, is_top=True, is_hide=False),
            SimpleNamespace(tid=2, is_top=False, is_hide=True),
            SimpleNamespace(tid=4, is_top=False, is_hide=False, is_livepost=True),
            SimpleNamespace(tid=3, is_top=False, is_hide=False, title="target"),
        ]
    )
    assert tieba_api.select_thread(threads).tid == 3


def test_select_thread_none():
    assert tieba_api.select_thread(SimpleNamespace(objs=[])) is None
    assert tieba_api.select_thread(SimpleNamespace()) is None


class FakeClient:
    def __init__(self, forums):
        self.forums = forums
        self.calls = 0

    async def get_self_follow_forums(self):
        self.calls += 1
        if isinstance(self.forums, Exception):
            return FollowPage(err=self.forums)
        return FollowPage(self.forums)


@pytest.mark.asyncio
async def test_fetch_followed_forums():
    client = FakeClient(["a", "b"])
    forums, err = await tieba_api.fetch_followed_forums(client)
    assert forums == ["a", "b"]
    assert err is None
    assert client.calls == 1


@pytest.mark.asyncio
async def test_fetch_followed_forums_error():
    error = Err("not logged in")
    client = FakeClient(error)
    forums, err = await tieba_api.fetch_followed_forums(client)
    assert forums is None
    assert err is error
