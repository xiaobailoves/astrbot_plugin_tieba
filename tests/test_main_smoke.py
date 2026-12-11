"""用最小假的 astrbot 模块加载 main.py，检查指令注册结构。

这里不测试 AstrBot 本身，只验证插件类能被正确构造、指令组/子指令
的装饰器组合没有写错（尤其是嵌套指令组和 GreedyStr 参数）。
"""
import importlib
import inspect
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


class FakeRegistering:
    """模拟 astrbot 的 RegisteringCommandable。"""

    def __init__(self, name):
        self.name = name
        self.commands = {}
        self.groups = {}

    def command(self, name, alias=None, **kwargs):
        def decorator(func):
            self.commands[name] = func
            return func

        return decorator

    def group(self, name, alias=None, **kwargs):
        child = FakeRegistering(f"{self.name} {name}")
        self.groups[name] = child

        def decorator(func):
            return child

        return decorator


class FakeFilter:
    class PermissionType:
        ADMIN = "admin"

    def command_group(self, name, alias=None, **kwargs):
        registering = FakeRegistering(name)

        def decorator(func):
            return registering

        return decorator

    def permission_type(self, *args, **kwargs):
        def decorator(func):
            return func

        return decorator


class FakeStar:
    plugin_id = "test/astrbot_plugin_tieba"

    def __init__(self, context=None, config=None):
        self.context = context
        self.logger = types.SimpleNamespace(
            info=lambda *a, **k: None,
            warning=lambda *a, **k: None,
            error=lambda *a, **k: None,
        )
        self._kv = {}

    async def get_kv_data(self, key, default):
        return self._kv.get(key, default)

    async def put_kv_data(self, key, value):
        self._kv[key] = value


class GreedyStr(str):
    pass


@pytest.fixture
def main_module(monkeypatch):
    astrbot = types.ModuleType("astrbot")
    astrbot.__path__ = []

    api = types.ModuleType("astrbot.api")
    api.__path__ = []
    api.AstrBotConfig = dict

    event = types.ModuleType("astrbot.api.event")
    event.__path__ = []
    event.AstrMessageEvent = object
    event.MessageChain = lambda *a, **k: None
    event.filter = FakeFilter()

    star = types.ModuleType("astrbot.api.star")
    star.__path__ = []
    star.Context = object
    star.Star = FakeStar
    star.register = lambda *a, **k: (lambda cls: cls)

    core = types.ModuleType("astrbot.core")
    core.__path__ = []
    core_star = types.ModuleType("astrbot.core.star")
    core_star.__path__ = []
    core_filter = types.ModuleType("astrbot.core.star.filter")
    core_filter.__path__ = []
    core_command = types.ModuleType("astrbot.core.star.filter.command")
    core_command.GreedyStr = GreedyStr

    modules = {
        "astrbot": astrbot,
        "astrbot.api": api,
        "astrbot.api.event": event,
        "astrbot.api.star": star,
        "astrbot.core": core,
        "astrbot.core.star": core_star,
        "astrbot.core.star.filter": core_filter,
        "astrbot.core.star.filter.command": core_command,
    }
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)

    package = types.ModuleType("tieba_smoke_pkg")
    package.__path__ = [str(ROOT)]
    monkeypatch.setitem(sys.modules, "tieba_smoke_pkg", package)
    monkeypatch.delitem(sys.modules, "tieba_smoke_pkg.main", raising=False)

    module = importlib.import_module("tieba_smoke_pkg.main")
    yield module

    monkeypatch.delitem(sys.modules, "tieba_smoke_pkg.main", raising=False)
    monkeypatch.delitem(sys.modules, "tieba_smoke_pkg.src", raising=False)
    for name in list(sys.modules):
        if name.startswith("tieba_smoke_pkg.src."):
            monkeypatch.delitem(sys.modules, name, raising=False)


def test_plugin_constructs(main_module):
    plugin = main_module.TiebaPlugin(context=None, config={})
    assert plugin.interval_days == 28
    assert plugin.bduss == ""


def test_command_tree(main_module):
    tieba = main_module.TiebaPlugin.__dict__["tieba"]
    assert set(tieba.commands) == {
        "sign",
        "status",
        "assess",
        "test",
        "notify",
        "pause",
        "resume",
    }
    assert "forum" in tieba.groups
    forum = tieba.groups["forum"]
    assert set(forum.commands) == {"list", "add", "del", "set", "content"}


def test_forum_content_uses_greedy_str(main_module):
    forum = main_module.TiebaPlugin.__dict__["tieba"].groups["forum"]
    func = forum.commands["content"]
    # AstrBot 用 eval_str=True 解析注解（main.py 开启了 postponed evaluation）
    annotations = inspect.signature(func, eval_str=True).parameters
    assert annotations["content"].annotation is GreedyStr


def test_config_properties(main_module):
    plugin = main_module.TiebaPlugin(
        context=None,
        config={
            "BDUSS": "  abc  ",
            "STOKEN": "st",
            "assess_interval_days": 3,
            "assess_content": "",
            "sign_enabled": False,
        },
    )
    assert plugin.bduss == "abc"
    assert plugin.stoken == "st"
    assert plugin.interval_days == 7  # 最小间隔保护
    assert plugin.default_content == main_module.DEFAULT_CONTENT
    assert plugin.sign_enabled is False


def test_redact_hides_cookies(main_module):
    plugin = main_module.TiebaPlugin(
        context=None,
        config={"BDUSS": "a" * 192, "STOKEN": "secret-stoken"},
    )
    text = plugin._redact(f"输入{'a' * 192}和secret-stoken都非法")
    assert "a" * 192 not in text
    assert "secret-stoken" not in text
    assert text.count("***") == 2


def test_conf_schema_covers_used_keys():
    import json

    schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
    for key in (
        "BDUSS",
        "STOKEN",
        "proxy",
        "sign_enabled",
        "sign_time",
        "assess_enabled",
        "assess_time",
        "assess_interval_days",
        "assess_content",
        "notify_on_success",
        "notify_session",
    ):
        assert key in schema
        assert "type" in schema[key]


# ── 定时任务流程 ─────────────────────────────────────────────


class FakeClientCtx:
    async def __aenter__(self):
        return object()

    async def __aexit__(self, *exc):
        return False


@pytest.mark.asyncio
async def test_tick_signs_once_per_day(main_module, monkeypatch):
    from datetime import datetime

    from src.schedule import CST

    plugin = main_module.TiebaPlugin(
        context=None,
        config={"BDUSS": "c", "sign_enabled": True, "sign_time": "00:00", "assess_enabled": False},
    )
    calls = []

    async def fake_sign_all(client):
        calls.append(1)
        return main_module.SignReport(ok=True, total=1, signed=1)

    now = {"value": datetime(2026, 12, 10, 12, 0, tzinfo=CST)}
    monkeypatch.setattr(main_module, "now_cst", lambda: now["value"])
    monkeypatch.setattr(main_module, "build_client", lambda *a, **k: FakeClientCtx())
    monkeypatch.setattr(main_module, "sign_all", fake_sign_all)

    await plugin._tick()
    assert len(calls) == 1
    assert await plugin.store.get_last_sign_date() == "2026-12-10"

    await plugin._tick()
    assert len(calls) == 1  # 当天不重复签到

    now["value"] = datetime(2026, 12, 11, 12, 0, tzinfo=CST)
    await plugin._tick()
    assert len(calls) == 2
    assert await plugin.store.get_last_sign_date() == "2026-12-11"


@pytest.mark.asyncio
async def test_tick_caps_sign_failures(main_module, monkeypatch):
    from datetime import datetime

    from src.schedule import CST

    plugin = main_module.TiebaPlugin(
        context=None,
        config={"BDUSS": "c", "sign_enabled": True, "sign_time": "00:00", "assess_enabled": False},
    )
    calls = []

    async def fake_sign_all(client):
        calls.append(1)
        return main_module.SignReport(ok=False)  # total=-1，无法核对

    now = datetime(2026, 12, 10, 12, 0, tzinfo=CST)
    monkeypatch.setattr(main_module, "now_cst", lambda: now)
    monkeypatch.setattr(main_module, "build_client", lambda *a, **k: FakeClientCtx())
    monkeypatch.setattr(main_module, "sign_all", fake_sign_all)

    for _ in range(3):
        plugin._retry_after.clear()
        await plugin._tick()
    assert len(calls) == 3

    plugin._retry_after.clear()
    await plugin._tick()
    assert len(calls) == 3  # 当天不再尝试
    assert await plugin.store.get_last_sign_date() == ""


@pytest.mark.asyncio
async def test_tick_skips_without_bduss(main_module, monkeypatch):
    plugin = main_module.TiebaPlugin(context=None, config={"sign_enabled": True})

    def boom(*a, **k):
        raise AssertionError("不应创建客户端")

    monkeypatch.setattr(main_module, "build_client", boom)
    await plugin._tick()


@pytest.mark.asyncio
async def test_blocked_assess_only_checks_once_per_day(main_module, monkeypatch):
    plugin = main_module.TiebaPlugin(
        context=None,
        config={
            "BDUSS": "c",
            "STOKEN": "s",
            "sign_enabled": False,
            "assess_enabled": True,
            "assess_time": "00:00",
        },
    )
    await plugin.store.set_blocked("验证码")

    def boom(*a, **k):
        raise AssertionError("暂停时不应创建客户端")

    monkeypatch.setattr(main_module, "build_client", boom)
    await plugin._tick()
    assert await plugin.store.get_last_assess_check() == main_module.today_str()


@pytest.mark.asyncio
async def test_risk_error_pauses_and_stops(main_module, monkeypatch):
    from datetime import datetime

    from src.models import AssessResult
    from src.schedule import CST

    plugin = main_module.TiebaPlugin(
        context=None,
        config={
            "BDUSS": "c",
            "STOKEN": "s",
            "sign_enabled": False,
            "assess_enabled": True,
            "assess_time": "00:00",
            "assess_interval_days": 28,
        },
    )
    await plugin.store.save_forums(
        [
            main_module.ForumConfig(fname="吧A"),
            main_module.ForumConfig(fname="吧B"),
        ]
    )

    now = datetime(2026, 12, 10, 12, 0, tzinfo=CST)
    monkeypatch.setattr(main_module, "now_cst", lambda: now)
    monkeypatch.setattr(main_module, "build_client", lambda *a, **k: FakeClientCtx())

    calls = []

    async def fake_assess(client, forum, default_content, now_):
        calls.append(forum.fname)
        return AssessResult(forum.fname, False, reason="Need verify code", risk=True)

    monkeypatch.setattr(main_module, "assess_forum", fake_assess)

    await plugin._tick()

    assert calls == ["吧A"]  # 触发风控后不再处理后面的吧
    assert "Need verify code" in await plugin.store.get_blocked()
    assert await plugin.store.get_last_assess_check() == "2026-12-10"
