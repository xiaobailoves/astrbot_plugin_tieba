"""状态持久化。

底层使用 AstrBot 的插件 KV 存储（Star.get_kv_data / put_kv_data），
这里只做一层薄封装，方便在测试中用内存字典替换。
"""
from __future__ import annotations

from typing import Any, Protocol

from .models import ForumConfig


class KVBackend(Protocol):
    async def get(self, key: str, default: Any) -> Any: ...

    async def put(self, key: str, value: Any) -> None: ...


class StateStore:
    KEY_FORUMS = "forums"
    KEY_LAST_SIGN_DATE = "last_sign_date"
    KEY_LAST_SIGN_REPORT = "last_sign_report"
    KEY_LAST_ASSESS_CHECK = "last_assess_check_date"
    KEY_BLOCKED = "blocked_reason"

    def __init__(self, kv: KVBackend) -> None:
        self.kv = kv

    async def load_forums(self) -> list[ForumConfig]:
        raw = await self.kv.get(self.KEY_FORUMS, [])
        if not isinstance(raw, list):
            return []
        forums: list[ForumConfig] = []
        seen: set[str] = set()
        for item in raw:
            if not isinstance(item, dict):
                continue
            forum = ForumConfig.from_dict(item)
            if not forum.fname or forum.fname in seen:
                continue
            seen.add(forum.fname)
            forums.append(forum)
        return forums

    async def save_forums(self, forums: list[ForumConfig]) -> None:
        await self.kv.put(self.KEY_FORUMS, [f.to_dict() for f in forums])

    async def get_last_sign_date(self) -> str:
        return str(await self.kv.get(self.KEY_LAST_SIGN_DATE, "") or "")

    async def set_last_sign_date(self, value: str) -> None:
        await self.kv.put(self.KEY_LAST_SIGN_DATE, value)

    async def get_last_sign_report(self) -> str:
        return str(await self.kv.get(self.KEY_LAST_SIGN_REPORT, "") or "")

    async def set_last_sign_report(self, value: str) -> None:
        await self.kv.put(self.KEY_LAST_SIGN_REPORT, value)

    async def get_last_assess_check(self) -> str:
        return str(await self.kv.get(self.KEY_LAST_ASSESS_CHECK, "") or "")

    async def set_last_assess_check(self, value: str) -> None:
        await self.kv.put(self.KEY_LAST_ASSESS_CHECK, value)

    async def get_blocked(self) -> str:
        return str(await self.kv.get(self.KEY_BLOCKED, "") or "")

    async def set_blocked(self, reason: str) -> None:
        await self.kv.put(self.KEY_BLOCKED, reason)

    async def clear_blocked(self) -> None:
        await self.kv.put(self.KEY_BLOCKED, "")
