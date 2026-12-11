"""签到与吧主考核回复的核心逻辑（不依赖 AstrBot，便于单元测试）。"""
from __future__ import annotations

import asyncio
from datetime import datetime

from .models import AssessResult, ForumConfig, SignReport
from .reply import reply_thread
from .schedule import now_cst
from .tieba_api import (
    ensure_login,
    error_text,
    fetch_followed_forums,
    is_already_signed_error,
    is_error,
    is_risk_error,
    select_thread,
)

# 一键签到后若仍有个别吧没签到，逐个补签的上限与间隔。
# 正常情况下一键签到一起覆盖，补签只是兜底，绝不能高频调用。
MAX_INDIVIDUAL_SIGNS = 30
INDIVIDUAL_SIGN_DELAY = 1.5

# 多个贴吧连续回帖之间保持间隔，降低风控风险。
ASSESS_DELAY = 2.5


async def sign_all(client) -> SignReport:
    """签到全部关注的贴吧，并用关注列表核对结果。"""
    response = await client.sign_forums()
    sign_err = getattr(response, "err", None)
    risk = is_risk_error(sign_err)

    # 关注列表接口需要 tbs；登录失败时直接放弃核对，以一键签到结果为准。
    login_err = await ensure_login(client)
    if login_err is None:
        forums, fetch_err = await fetch_followed_forums(client)
    else:
        forums, fetch_err = None, login_err
    if forums is None:
        # 无法核对关注列表时，只能以一键签到接口的结果为准。
        if sign_err is not None:
            return SignReport(ok=False, error=error_text(sign_err), risk=risk)
        return SignReport(ok=True)

    unsigned = [f for f in forums if not getattr(f, "is_signed", False)]
    newly = 0
    failed: list[str] = []
    attempted = unsigned[:MAX_INDIVIDUAL_SIGNS]

    for forum in attempted:
        result = await client.sign_forum(forum.fname)
        if is_error(result):
            if is_already_signed_error(result.err):
                # 一键签到其实已覆盖，只是关注列表的 is_sign 还没有刷新。
                newly += 1
            else:
                failed.append(forum.fname)
                risk = risk or is_risk_error(result.err)
        else:
            newly += 1
        if INDIVIDUAL_SIGN_DELAY:
            await asyncio.sleep(INDIVIDUAL_SIGN_DELAY)

    # 超过补签上限的部分不再尝试，按未签到处理。
    failed.extend(f.fname for f in unsigned[MAX_INDIVIDUAL_SIGNS:])

    signed = len(forums) - len(unsigned) + newly
    ok = signed == len(forums)
    return SignReport(
        ok=ok,
        total=len(forums),
        signed=signed,
        newly=newly,
        failed=failed,
        error="" if ok else error_text(fetch_err or sign_err),
        risk=risk and not ok,
    )


async def assess_forum(
    client,
    forum: ForumConfig,
    default_content: str,
    now: datetime | None = None,
) -> AssessResult:
    """在一个贴吧回复一次，用于满足吧主考核。"""
    now = now or now_cst()
    tid = int(forum.tid or 0)

    if not tid:
        threads = await client.get_threads(forum.fname, pn=1, rn=30)
        if is_error(threads):
            return AssessResult(
                forum.fname,
                False,
                reason=error_text(threads.err),
                risk=is_risk_error(threads.err),
            )
        thread = select_thread(threads)
        if thread is None:
            return AssessResult(forum.fname, False, reason="首页没有可回复的主题帖")
        tid = int(thread.tid)

    content = (forum.content or default_content or "").strip()
    if not content:
        return AssessResult(forum.fname, False, tid=tid, reason="回复内容为空")
    try:
        content = content.format(date=now.strftime("%Y-%m-%d"), forum=forum.fname)
    except (KeyError, IndexError, ValueError):
        # 用户内容里本来就有花括号时按原文发送，不因为格式化失败而跳过。
        pass

    # aiotieba 4.8 起移除了 add_post，回帖由 src/reply.py 内置实现。
    response = await reply_thread(client, forum.fname, tid=tid, content=content)
    if is_error(response):
        return AssessResult(
            forum.fname,
            False,
            tid=tid,
            reason=error_text(response.err),
            risk=is_risk_error(response.err),
        )
    return AssessResult(forum.fname, True, tid=tid)
