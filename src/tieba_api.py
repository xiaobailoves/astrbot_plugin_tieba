"""aiotieba 适配层。

aiotieba 只在真正需要联网时才导入：这样插件在依赖尚未安装、或在本机
跑单元测试时也能正常导入，并给出可读的错误提示。
"""
from __future__ import annotations

import signal
from typing import Any

# 出现这些字样时认为触发了验证码/风控，应立刻停止自动回帖并通知用户。
RISK_MARKERS = (
    "验证码",
    "vcode",
    "verify code",
    "need verify",
    "频繁",
    "封禁",
    "风控",
    "安全风险",
    "账号异常",
    "blocked",
    "forbidden",
)


def _import_aiotieba():
    """导入 aiotieba，并尽量恢复原有的 SIGTERM 处理器。

    aiotieba 在 POSIX 下导入时会覆盖 SIGTERM 处理器；AstrBot 依赖它做
    优雅退出，所以导入完成后把原处理器换回来。
    """
    previous = None
    try:
        previous = signal.getsignal(signal.SIGTERM)
    except (AttributeError, ValueError):
        pass

    import aiotieba

    if previous is not None:
        try:
            signal.signal(signal.SIGTERM, previous)
        except (OSError, ValueError):
            pass
    return aiotieba


def build_client(bduss: str, stoken: str, proxy: str = ""):
    """创建一个 aiotieba.Client（尚未建立连接，需 async with 使用）。"""
    aiotieba = _import_aiotieba()
    from aiotieba.config import ProxyConfig

    timeout = aiotieba.TimeoutConfig(
        http_acquire_conn=10.0,
        http_connect=10.0,
        http_read=30.0,
    )
    kwargs: dict[str, Any] = {
        "try_ws": False,
        "proxy": False,
        "timeout": timeout,
    }
    if proxy:
        kwargs["proxy"] = ProxyConfig(proxy)
    return aiotieba.Client(bduss, stoken, **kwargs)


def is_error(response: Any) -> bool:
    """aiotieba 的返回值把异常放在 .err 里；None 表示成功。"""
    return getattr(response, "err", None) is not None


def error_text(err: Exception | None) -> str:
    if err is None:
        return ""
    code = getattr(err, "code", None)
    msg = getattr(err, "msg", None)
    if code is not None and msg:
        return f"{msg}（错误码 {code}）"
    if msg:
        return str(msg)
    text = str(err).strip()
    return text or type(err).__name__


def is_risk_error(err: Exception | None) -> bool:
    if err is None:
        return False
    text = f"{err} {getattr(err, 'msg', '') or ''}".casefold()
    return any(marker in text for marker in RISK_MARKERS)


def account_name(user: Any) -> str:
    if user is None:
        return ""
    for attr in ("show_name", "nick_name", "nick_name_old", "user_name"):
        value = getattr(user, attr, "")
        if value:
            return str(value)
    return str(user)


def is_already_signed_error(err: Exception | None) -> bool:
    """单个吧签到时，sign_bonus_point 为 0 表示今天已经签过了。"""
    return err is not None and "sign_bonus_point" in str(err)


async def ensure_login(client) -> Exception | None:
    """登录一次以初始化 tbs；部分 Web 接口（如关注列表）需要它。

    返回异常表示登录失败；调用方通常可以继续尝试原来的接口，因为
    “登录失败”判断只用于决定是否还要去核对关注列表。
    """
    try:
        from aiotieba import ReqUInfo

        info = await client.get_self_info(require=ReqUInfo.BASIC)
    except ImportError:
        info = await client.get_self_info()
    return getattr(info, "err", None)


async def fetch_followed_forums(
    client, max_pages: int = 10
) -> tuple[list | None, Exception | None]:
    """分页拉取本账号关注的贴吧；失败返回 (None, err)。"""
    forums: list = []
    for page in range(1, max_pages + 1):
        response = await client.get_self_follow_forums(pn=page, rn=200)
        if is_error(response):
            return None, response.err
        forums.extend(list(getattr(response, "objs", []) or []))
        if not getattr(response, "has_more", False):
            break
    return forums, None


def select_thread(threads: Any):
    """从首页帖子中挑一个适合回复的：跳过置顶、置顶话题和被屏蔽的帖子。"""
    for thread in getattr(threads, "objs", []) or []:
        if not getattr(thread, "tid", 0):
            continue
        if (
            getattr(thread, "is_top", False)
            or getattr(thread, "is_livepost", False)
            or getattr(thread, "is_hide", False)
        ):
            continue
        return thread
    return None
