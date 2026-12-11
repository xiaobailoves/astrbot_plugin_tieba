"""百度贴吧签到与吧主考核保活。

设计要点：
- 签到使用一键签到接口，一次覆盖全部关注贴吧，再用关注列表核对；
- 吧主考核只在到达间隔（默认 28 天）时回复一次，频率远低于风控阈值；
- 触发验证码/风控时立刻暂停自动回复并通知，不会反复重试。
"""
from __future__ import annotations

import asyncio
from typing import Any

from astrbot.api import AstrBotConfig
from astrbot.api.event import AstrMessageEvent, MessageChain, filter
from astrbot.api.star import Context, Star, register
from astrbot.core.star.filter.command import GreedyStr

from .src import formatting
from .src.models import AssessResult, ForumConfig, SignReport
from .src.schedule import is_due, now_cst, time_reached, today_str
from .src.service import ASSESS_DELAY, assess_forum, sign_all
from .src.store import StateStore
from .src.tieba_api import (
    account_name,
    build_client,
    error_text,
    is_error,
    select_thread,
)

PLUGIN_NAME = "astrbot_plugin_tieba"
DEFAULT_CONTENT = "{date} 吧务组例行巡查，感谢吧友们的支持与配合。"
MIN_INTERVAL_DAYS = 7
MANUAL_DEDUPE_SECONDS = 86400


class _StarKV:
    """把 Star 的 KV 方法包装成 StateStore 需要的 get/put 接口。"""

    def __init__(self, star: "TiebaPlugin") -> None:
        self._star = star

    async def get(self, key: str, default: Any) -> Any:
        return await self._star.get_kv_data(key, default)

    async def put(self, key: str, value: Any) -> None:
        await self._star.put_kv_data(key, value)


@register(
    PLUGIN_NAME,
    "Xiaobailoves",
    "贴吧每日签到（全部关注贴吧）与吧主考核保活",
    "1.0.2",
    "https://github.com/xiaobailoves/astrbot_plugin_tieba",
)
class TiebaPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig) -> None:
        super().__init__(context)
        self.config = config
        self.store = StateStore(_StarKV(self))
        self._loop_task: asyncio.Task | None = None
        self._run_lock = asyncio.Lock()
        self._retry_after: dict[str, float] = {}
        self._sign_fail_day = ""
        self._sign_fail_count = 0

    # ── 配置读取 ──────────────────────────────────────────────
    def _cfg(self, key: str, default: Any = None) -> Any:
        value = self.config.get(key, default)
        return default if value is None else value

    def _int_cfg(self, key: str, default: int) -> int:
        try:
            return int(self._cfg(key, default))
        except (TypeError, ValueError):
            return default

    def _redact(self, text: str) -> str:
        """把可能出现在异常消息里的 BDUSS/STOKEN 替换掉。"""
        for secret in (self.bduss, self.stoken):
            if secret:
                text = text.replace(secret, "***")
        return text

    @property
    def bduss(self) -> str:
        return str(self._cfg("BDUSS", "")).strip()

    @property
    def stoken(self) -> str:
        return str(self._cfg("STOKEN", "")).strip()

    @property
    def proxy(self) -> str:
        return str(self._cfg("proxy", "")).strip()

    @property
    def sign_enabled(self) -> bool:
        return bool(self._cfg("sign_enabled", True))

    @property
    def assess_enabled(self) -> bool:
        return bool(self._cfg("assess_enabled", True))

    @property
    def interval_days(self) -> int:
        return max(MIN_INTERVAL_DAYS, self._int_cfg("assess_interval_days", 28))

    @property
    def default_content(self) -> str:
        return str(self._cfg("assess_content", DEFAULT_CONTENT) or DEFAULT_CONTENT)

    @property
    def notify_session(self) -> str:
        return str(self._cfg("notify_session", "")).strip()

    # ── 生命周期 ──────────────────────────────────────────────
    async def initialize(self) -> None:
        if self._loop_task and not self._loop_task.done():
            return
        if not self.bduss:
            self.logger.warning("未配置 BDUSS，贴吧自动签到和考核回复不会运行")
        self._loop_task = asyncio.create_task(self._scheduler_loop())
        self.logger.info("贴吧插件已启动")

    async def terminate(self) -> None:
        task = self._loop_task
        self._loop_task = None
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    # ── 定时任务 ──────────────────────────────────────────────
    async def _scheduler_loop(self) -> None:
        await asyncio.sleep(8)
        while True:
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.logger.error(f"贴吧定时检查失败: {exc}", exc_info=True)
            await asyncio.sleep(30)

    async def _tick(self) -> None:
        if not self.bduss:
            return
        now = now_cst()
        today = today_str(now)
        if self._sign_fail_day != today:
            self._sign_fail_day = today
            self._sign_fail_count = 0

        if (
            self.sign_enabled
            and time_reached(now, self._cfg("sign_time", "08:10"))
            and self._sign_fail_count < 3
        ):
            last = await self.store.get_last_sign_date()
            if last != today and now.timestamp() >= self._retry_after.get("sign", 0):
                report = await self._run_sign()
                if report.ok or report.verified:
                    # 核对过关注列表就视为今日已完成：即使个别吧失败，
                    # 也不要在同一天反复补签，避免高频调用。
                    self._sign_fail_count = 0
                    await self.store.set_last_sign_date(today)
                    await self.store.set_last_sign_report(report.text())
                else:
                    # 连签到结果都无法确认（网络/登录问题）时半小时后重试，
                    # 同一天最多 3 次，避免坏配置导致整点刷接口。
                    self._sign_fail_count += 1
                    self._retry_after["sign"] = now.timestamp() + 1800
                await self._notify(report.text(), success=report.ok)

        if self.assess_enabled and time_reached(now, self._cfg("assess_time", "09:40")):
            checked = await self.store.get_last_assess_check()
            if checked != today and now.timestamp() >= self._retry_after.get("assess", 0):
                await self._scheduled_assess(now, today)

    async def _scheduled_assess(self, now, today: str) -> None:
        if not self.stoken:
            self.logger.warning("未配置 STOKEN，跳过自动考核回复")
            await self.store.set_last_assess_check(today)
            return

        blocked = await self.store.get_blocked()
        if blocked:
            self.logger.warning(f"考核回复处于暂停状态: {blocked}")
            # 暂停期间不再每 30 秒重复检查；手动 resume/assess 仍可用。
            await self.store.set_last_assess_check(today)
            return

        forums = await self.store.load_forums()
        targets = [f for f in forums if is_due(f.last_ts, self.interval_days, now)]
        if targets:
            results = await self._run_assess(forums, targets, now)
            if results is None:
                self._retry_after["assess"] = now.timestamp() + 3600
                return
            await self._notify(
                formatting.assess_summary(results),
                success=all(r.ok for r in results),
            )
        await self.store.set_last_assess_check(today)

    async def _run_sign(self) -> SignReport:
        async with self._run_lock:
            try:
                client = build_client(self.bduss, self.stoken, self.proxy)
            except Exception as exc:
                # aiotieba 校验 BDUSS 时会把原值放进异常消息，不能直接外发。
                detail = self._redact(f"{type(exc).__name__}: {exc}")
                self.logger.error(f"创建贴吧客户端失败: {detail}")
                return SignReport(
                    ok=False,
                    error=f"创建客户端失败：{detail}\n请检查 BDUSS/STOKEN 是否填写完整。",
                )
            try:
                async with client:
                    report = await sign_all(client)
            except Exception as exc:
                detail = self._redact(f"{type(exc).__name__}: {exc}")
                self.logger.error(f"签到过程异常: {detail}", exc_info=True)
                return SignReport(ok=False, error=detail)

        log = self.logger.info if report.ok else self.logger.warning
        log(f"贴吧签到结果: {report.text()}")
        return report

    async def _run_assess(
        self,
        forums: list[ForumConfig],
        targets: list[ForumConfig],
        now,
    ) -> list[AssessResult] | None:
        async with self._run_lock:
            try:
                client = build_client(self.bduss, self.stoken, self.proxy)
            except Exception as exc:
                detail = self._redact(f"{type(exc).__name__}: {exc}")
                self.logger.error(f"创建贴吧客户端失败: {detail}")
                return None

            results: list[AssessResult] = []
            try:
                async with client:
                    for index, forum in enumerate(targets):
                        result = await assess_forum(
                            client, forum, self.default_content, now
                        )
                        results.append(result)

                        if result.ok:
                            forum.last_ts = int(now.timestamp())
                            forum.last_ok = True
                            forum.last_error = ""
                            self.logger.info(f"考核回复成功: {forum.fname} tid={result.tid}")
                        else:
                            forum.last_ok = False
                            forum.last_error = result.reason
                            self.logger.warning(
                                f"考核回复失败: {forum.fname} {result.reason}"
                            )
                        # 每处理一个就落盘，进程中断也不会重复回复同一个吧。
                        await self.store.save_forums(forums)

                        if result.risk:
                            reason = f"{forum.fname}：{result.reason}"
                            await self.store.set_blocked(reason)
                            self.logger.error(f"触发风控，已暂停考核回复: {reason}")
                            await self._notify(
                                "⚠️ 贴吧回复触发验证码/风控，已自动暂停考核保活。\n"
                                f"{reason}\n请手动处理后在群里发送 /tieba resume 恢复。",
                                success=False,
                                force=True,
                            )
                            break

                        if index < len(targets) - 1:
                            await asyncio.sleep(ASSESS_DELAY)
            except Exception as exc:
                detail = self._redact(f"{type(exc).__name__}: {exc}")
                self.logger.error(f"考核回复过程异常: {detail}", exc_info=True)
                results.append(
                    AssessResult("(运行中断)", False, reason=detail)
                )
            return results

    async def _notify(self, text: str, success: bool, force: bool = False) -> None:
        session = self.notify_session
        if not session:
            return
        if success and not force and not bool(self._cfg("notify_on_success", True)):
            return
        try:
            await self.context.send_message(session, MessageChain().message(text))
        except Exception as exc:
            self.logger.warning(f"推送失败: {exc}")

    # ── 命令：签到 ────────────────────────────────────────────
    @filter.command_group("tieba", alias={"贴吧"})
    def tieba(self):
        """贴吧签到与吧主考核"""
        pass

    @filter.permission_type(filter.PermissionType.ADMIN)
    @tieba.command("sign", alias={"签到"})
    async def cmd_sign(self, event: AstrMessageEvent):
        """立即签到全部关注的贴吧"""
        if not self.bduss:
            yield event.plain_result(
                "❌ 还没有配置 BDUSS。请先在 AstrBot WebUI 的插件配置里填写 BDUSS 和 STOKEN。"
            )
            return
        yield event.plain_result("⏳ 正在签到全部关注的贴吧…")
        report = await self._run_sign()
        if report.ok or report.verified:
            await self.store.set_last_sign_date(today_str())
            await self.store.set_last_sign_report(report.text())
        yield event.plain_result(report.text())

    # ── 命令：状态 ────────────────────────────────────────────
    @filter.permission_type(filter.PermissionType.ADMIN)
    @tieba.command("status", alias={"状态"})
    async def cmd_status(self, event: AstrMessageEvent):
        """查看签到与考核状态"""
        now = now_cst()
        account = ""
        if self.bduss:
            try:
                async with build_client(self.bduss, self.stoken, self.proxy) as client:
                    user = await client.get_self_info()
                    if is_error(user):
                        account = f"检查失败（{error_text(user.err)}）"
                    else:
                        account = account_name(user)
            except Exception as exc:
                account = f"检查失败（{type(exc).__name__}）"

        text = formatting.status_text(
            account=account,
            now=now,
            last_sign_date=await self.store.get_last_sign_date(),
            last_report=await self.store.get_last_sign_report(),
            config=self.config,
            forums=await self.store.load_forums(),
            blocked=await self.store.get_blocked(),
        )
        yield event.plain_result(text)

    # ── 命令：管理贴吧 ────────────────────────────────────────
    @tieba.group("forum", alias={"管理"})
    def forum_group(self):
        """管理需要考核保活的贴吧"""
        pass

    @filter.permission_type(filter.PermissionType.ADMIN)
    @forum_group.command("list", alias={"列表"})
    async def forum_list(self, event: AstrMessageEvent):
        """查看管理中的贴吧"""
        yield event.plain_result(
            formatting.forum_list_text(
                await self.store.load_forums(), self.interval_days, now_cst()
            )
        )

    @filter.permission_type(filter.PermissionType.ADMIN)
    @forum_group.command("add", alias={"添加"})
    async def forum_add(self, event: AstrMessageEvent, name: str, tid: int = 0):
        """添加贴吧：/tieba forum add 吧名 [tid]"""
        name = name.strip()
        if not name:
            yield event.plain_result("用法：/tieba forum add 吧名 [tid]")
            return
        forums = await self.store.load_forums()
        if any(f.fname == name for f in forums):
            yield event.plain_result(f"「{name}」已经在管理列表里了。")
            return
        stored_tid = max(0, tid)
        forums.append(ForumConfig(fname=name, tid=stored_tid))
        await self.store.save_forums(forums)
        target = f"指定帖 {stored_tid}" if stored_tid else "自动选帖"
        yield event.plain_result(
            f"✅ 已添加「{name}」（{target}）。\n"
            "到达间隔后会回复一次；可用 /tieba assess 吧名 立即测试。"
        )

    @filter.permission_type(filter.PermissionType.ADMIN)
    @forum_group.command("del", alias={"删除"})
    async def forum_del(self, event: AstrMessageEvent, name: str):
        """删除贴吧：/tieba forum del 吧名"""
        name = name.strip()
        forums = await self.store.load_forums()
        remaining = [f for f in forums if f.fname != name]
        if len(remaining) == len(forums):
            yield event.plain_result(f"「{name}」不在管理列表里。")
            return
        await self.store.save_forums(remaining)
        yield event.plain_result(f"✅ 已删除「{name}」。")

    @filter.permission_type(filter.PermissionType.ADMIN)
    @forum_group.command("set", alias={"设置"})
    async def forum_set(self, event: AstrMessageEvent, name: str, tid: int):
        """设置指定回复帖：/tieba forum set 吧名 tid（0 表示自动选帖）"""
        name = name.strip()
        forums = await self.store.load_forums()
        for forum in forums:
            if forum.fname == name:
                forum.tid = max(0, tid)
                await self.store.save_forums(forums)
                target = f"指定帖 {tid}" if tid else "自动选帖"
                yield event.plain_result(f"✅ 「{name}」改为{target}。")
                return
        yield event.plain_result(f"「{name}」不在管理列表里，请先 add。")

    @filter.permission_type(filter.PermissionType.ADMIN)
    @forum_group.command("content", alias={"内容"})
    async def forum_content(
        self, event: AstrMessageEvent, name: str, content: GreedyStr
    ):
        """设置该吧回复内容：/tieba forum content 吧名 内容（- 表示恢复默认）"""
        name = name.strip()
        forums = await self.store.load_forums()
        for forum in forums:
            if forum.fname == name:
                text = str(content).strip()
                forum.content = "" if text in ("-", "默认", "default") else text
                await self.store.save_forums(forums)
                state = "恢复默认内容" if not forum.content else "已更新回复内容"
                yield event.plain_result(f"✅ 「{name}」{state}。")
                return
        yield event.plain_result(f"「{name}」不在管理列表里，请先 add。")

    # ── 命令：考核 ────────────────────────────────────────────
    @filter.permission_type(filter.PermissionType.ADMIN)
    @tieba.command("assess", alias={"考核"})
    async def cmd_assess(self, event: AstrMessageEvent, name: str = ""):
        """立即执行考核回复：/tieba assess [吧名]"""
        if not self.bduss or not self.stoken:
            yield event.plain_result(
                "❌ 需要同时配置 BDUSS 和 STOKEN 才能回帖。请先到插件配置里填写。"
            )
            return

        blocked = await self.store.get_blocked()
        if blocked:
            yield event.plain_result(
                f"⏸ 考核回复已暂停：{blocked}\n处理后在群里发送 /tieba resume 恢复。"
            )
            return

        now = now_cst()
        forums = await self.store.load_forums()
        if not forums:
            yield event.plain_result(
                "还没有管理任何贴吧。用 /tieba forum add 吧名 添加。"
            )
            return

        if name:
            targets = [f for f in forums if f.fname == name.strip()]
            if not targets:
                yield event.plain_result(f"「{name}」不在管理列表里。")
                return
            forum = targets[0]
            if (
                forum.last_ok
                and forum.last_ts
                and now.timestamp() - forum.last_ts < MANUAL_DEDUPE_SECONDS
            ):
                yield event.plain_result(
                    f"「{forum.fname}」24 小时内已经成功回复过，为避免重复回帖已跳过。"
                )
                return
        else:
            targets = [f for f in forums if is_due(f.last_ts, self.interval_days, now)]
            if not targets:
                yield event.plain_result(
                    f"所有贴吧都还没到 {self.interval_days} 天的回复间隔，无需执行。"
                )
                return

        yield event.plain_result(f"⏳ 正在为 {len(targets)} 个贴吧执行考核回复…")
        results = await self._run_assess(forums, targets, now)
        if results is None:
            yield event.plain_result("❌ 创建贴吧客户端失败，请检查依赖和网络。")
            return
        yield event.plain_result(formatting.assess_summary(results))

    # ── 命令：演练 ────────────────────────────────────────────
    @filter.permission_type(filter.PermissionType.ADMIN)
    @tieba.command("test", alias={"测试"})
    async def cmd_test(self, event: AstrMessageEvent):
        """演练：只检查登录和选帖，不实际回复"""
        if not self.bduss:
            yield event.plain_result("❌ 还没有配置 BDUSS。")
            return

        forums = await self.store.load_forums()
        lines = ["🧪 考核演练（不会实际回复）"]
        try:
            async with build_client(self.bduss, self.stoken, self.proxy) as client:
                user = await client.get_self_info()
                if is_error(user):
                    lines.append(f"登录检查：❌ {error_text(user.err)}")
                else:
                    lines.append(f"登录检查：✅ {account_name(user)}")

                for forum in forums:
                    if forum.tid:
                        lines.append(f"• {forum.fname}：使用指定帖 tid={forum.tid}")
                        continue
                    threads = await client.get_threads(forum.fname, pn=1, rn=30)
                    if is_error(threads):
                        lines.append(
                            f"• {forum.fname}：获取帖子失败 {error_text(threads.err)}"
                        )
                        continue
                    thread = select_thread(threads)
                    if thread is None:
                        lines.append(f"• {forum.fname}：首页没有可回复的主题帖")
                        continue
                    title = str(
                        getattr(thread, "title", "")
                        or getattr(thread, "text", "")
                        or ""
                    )[:30]
                    lines.append(
                        f"• {forum.fname}：将回复 tid={thread.tid}"
                        + (f"「{title}」" if title else "")
                    )
        except Exception as exc:
            lines.append(f"运行失败：{type(exc).__name__}")
        yield event.plain_result("\n".join(lines))

    # ── 命令：推送与风控开关 ──────────────────────────────────
    @filter.permission_type(filter.PermissionType.ADMIN)
    @tieba.command("notify", alias={"推送"})
    async def cmd_notify(self, event: AstrMessageEvent, action: str = "here"):
        """把当前会话设为推送目标：/tieba notify [here|off]"""
        if action.strip().lower() in ("off", "关闭", "取消"):
            self.config["notify_session"] = ""
            self.config.save_config()
            yield event.plain_result("✅ 已关闭结果推送。")
            return
        self.config["notify_session"] = event.unified_msg_origin
        self.config.save_config()
        yield event.plain_result(
            "✅ 已把当前会话设为推送目标。签到和考核结果会发到这里。"
        )

    @filter.permission_type(filter.PermissionType.ADMIN)
    @tieba.command("pause", alias={"暂停"})
    async def cmd_pause(self, event: AstrMessageEvent):
        """暂停自动考核回复"""
        await self.store.set_blocked("手动暂停")
        yield event.plain_result(
            "⏸ 已暂停自动考核回复。签到不受影响。发送 /tieba resume 恢复。"
        )

    @filter.permission_type(filter.PermissionType.ADMIN)
    @tieba.command("resume", alias={"恢复"})
    async def cmd_resume(self, event: AstrMessageEvent):
        """恢复自动考核回复"""
        await self.store.clear_blocked()
        yield event.plain_result("▶️ 已恢复自动考核回复。")
