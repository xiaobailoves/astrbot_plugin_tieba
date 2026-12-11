"""插件内部使用的数据结构。"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ForumConfig:
    """一个需要做吧主考核保活的贴吧。"""

    fname: str
    tid: int = 0
    """指定回复的主题帖 tid；0 表示自动选择首页最近回复的帖子。"""
    content: str = ""
    """该吧专用的回复内容；空字符串表示使用全局模板。"""
    last_ts: int = 0
    """上次成功回复的时间戳（秒）。"""
    last_ok: bool = True
    """上次尝试是否成功；从未尝试时为 True。"""
    last_error: str = ""
    """上次失败原因。"""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ForumConfig":
        return cls(
            fname=str(data.get("fname", "")).strip(),
            tid=_as_int(data.get("tid")),
            content=str(data.get("content", "") or ""),
            last_ts=_as_int(data.get("last_ts")),
            last_ok=bool(data.get("last_ok", True)),
            last_error=str(data.get("last_error", "") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


def _as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


@dataclass
class SignReport:
    """一次“签到全部关注贴吧”的结果。"""

    ok: bool
    total: int = -1
    """关注的贴吧数量；-1 表示无法核对（获取列表失败）。"""
    signed: int = -1
    """已签到的贴吧数量；-1 表示未知。"""
    newly: int = 0
    """本次通过逐个补签成功的数量。"""
    failed: list[str] = field(default_factory=list)
    error: str = ""
    risk: bool = False

    @property
    def verified(self) -> bool:
        """是否已经用关注列表核对过（即使核对结果是部分失败）。"""
        return self.total >= 0

    def text(self) -> str:
        if self.ok:
            if self.total >= 0:
                extra = f"，本次补签 {self.newly} 个" if self.newly else ""
                return f"✅ 贴吧签到完成：关注 {self.total} 个吧，已全部签到{extra}"
            return "✅ 贴吧一键签到成功（关注列表核对失败，数量未知）"
        lines = ["❌ 贴吧签到未完成"]
        if self.total >= 0:
            lines.append(f"关注 {self.total} 个吧，已签到 {max(self.signed, 0)} 个")
        if self.failed:
            names = "、".join(self.failed[:10])
            if len(self.failed) > 10:
                names += "…"
            lines.append(f"失败：{names}")
        if self.error:
            lines.append(self.error)
        return "\n".join(lines)


@dataclass
class AssessResult:
    """单个贴吧的一次考核回复结果。"""

    fname: str
    ok: bool
    tid: int = 0
    reason: str = ""
    risk: bool = False
