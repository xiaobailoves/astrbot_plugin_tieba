"""状态存储测试。"""
import pytest

from src.models import ForumConfig
from src.store import StateStore


class FakeKV:
    def __init__(self):
        self.data = {}

    async def get(self, key, default):
        return self.data.get(key, default)

    async def put(self, key, value):
        self.data[key] = value


@pytest.fixture
def store():
    return StateStore(FakeKV())


@pytest.mark.asyncio
async def test_load_forums_defaults_to_empty(store):
    assert await store.load_forums() == []


@pytest.mark.asyncio
async def test_save_and_load_roundtrip(store):
    forums = [
        ForumConfig(fname="吧A", tid=123, content="hello", last_ts=456),
        ForumConfig(fname="吧B"),
    ]
    await store.save_forums(forums)

    loaded = await store.load_forums()

    assert [f.fname for f in loaded] == ["吧A", "吧B"]
    assert loaded[0].tid == 123
    assert loaded[0].content == "hello"
    assert loaded[0].last_ts == 456


@pytest.mark.asyncio
async def test_load_forums_ignores_invalid_entries(store):
    await store.kv.put(
        StateStore.KEY_FORUMS,
        [
            {"fname": "吧A"},
            {"fname": ""},
            "not-a-dict",
            {"fname": "吧A", "tid": 9},
            {"fname": "吧B", "tid": "bad"},
        ],
    )

    loaded = await store.load_forums()

    assert [f.fname for f in loaded] == ["吧A", "吧B"]
    assert loaded[0].tid == 0
    assert loaded[1].tid == 0


@pytest.mark.asyncio
async def test_load_forums_handles_non_list(store):
    await store.kv.put(StateStore.KEY_FORUMS, {"fname": "吧A"})
    assert await store.load_forums() == []


@pytest.mark.asyncio
async def test_string_keys(store):
    await store.set_last_sign_date("2026-12-10")
    await store.set_last_sign_report("✅ 完成")
    await store.set_last_assess_check("2026-12-10")
    await store.set_blocked("验证码")

    assert await store.get_last_sign_date() == "2026-12-10"
    assert await store.get_last_sign_report() == "✅ 完成"
    assert await store.get_last_assess_check() == "2026-12-10"
    assert await store.get_blocked() == "验证码"

    await store.clear_blocked()
    assert await store.get_blocked() == ""
