"""群签到入口。提供 OneBot v11 和可选的 QQ 官方群事件支持。"""

import asyncio
import sqlite3
from datetime import date, datetime, timedelta, timezone

from nonebot import get_driver, get_plugin_config, logger, on_message, require
from nonebot.adapters import Bot, Event
from nonebot.adapters.onebot.v11 import GroupMessageEvent, MessageSegment
from nonebot.exception import AdapterException
from nonebot.plugin import PluginMetadata
from nonebot.rule import Rule
from nonebot.typing import T_State

from .accounts import REDRAW_COST, SONG_COST
from .config import Config
from .store import Reply, Scope, Store

try:
    from nonebot.adapters.qq import MessageSegment as QQSegment
    from nonebot.adapters.qq.event import GroupMessageCreateEvent
except ModuleNotFoundError as error:
    if error.name != "nonebot.adapters.qq":
        raise
    GroupMessageCreateEvent = None

require("nonebot_plugin_localstore")
import nonebot_plugin_localstore as localstore  # noqa: E402

HELP = (
    "真冬的每日签 · 北京时间零点换日\n"
    "签到　每天一签，跨群取回也免费\n"
    f"换一首　保留签图，消耗 {SONG_COST} 点体力\n"
    f"重新抽签　保留歌曲，消耗 {REDRAW_COST} 点体力\n"
    "签到统计　查看天数和五项余额\n"
    "🍬 糖果　❤️ 爱心　🍜 体力\n"
    "🎨 灵感　❄️\n"
    "签到记录　最近七次签到\n"
    "签到回看 2026-01-27　按日期取回\n"
    "成就　下个目标和本月未收录\n"
    "成就 累计 / 收藏 / 年份 / 章名"
)

__plugin_meta__ = PluginMetadata(
    name="真冬的每日签",
    description="QQ 群签到、25 时随机推荐曲和成就纪念册",
    usage=HELP,
    type="application",
    homepage="https://github.com/ikinaxy/nonebot-plugin-yuki-sign",
    config=Config,
    supported_adapters={"~onebot.v11", "~qq"},
)

CONFIG = get_plugin_config(Config)
STORE = Store(CONFIG.yuki_sign_db or localstore.get_plugin_data_file("sign.sqlite3"), CONFIG)
BEIJING = timezone(timedelta(hours=8))
COMMANDS = {
    "签到": "sign",
    "真冬签到": "sign",
    "换一首": "song",
    "换一首歌": "song",
    "签到换歌": "song",
    "重新抽签": "redraw",
    "重新抽签一次": "redraw",
    "签到重抽": "redraw",
    "成就": "album",
    "签到成就": "album",
    "收集册": "album",
    "签到回看": "review",
    "签到统计": "stats",
    "签到记录": "history",
    "签到帮助": "help",
}
PREFIXES = set(get_driver().config.command_start)
if CONFIG.yuki_sign_bare:
    PREFIXES.add("")
else:
    PREFIXES.discard("")


def today() -> date:
    return datetime.now(BEIJING).date()


def parse(text: str, prefixes: set[str]) -> tuple[str, str] | None:
    text = text.strip()
    for prefix in sorted(prefixes, key=len, reverse=True):
        if not text.startswith(prefix):
            continue
        parts = text[len(prefix) :].split(maxsplit=1)
        if not parts:
            continue
        action = COMMANDS.get(parts[0])
        if action is None or (len(parts) > 1 and action not in {"album", "review"}):
            continue
        return action, parts[1] if len(parts) > 1 else ""
    return None


async def select(bot: Bot, event: Event, state: T_State) -> bool:
    if isinstance(event, GroupMessageEvent):
        if event.anonymous is not None or event.sub_type == "anonymous":
            return False
        scope = Scope("onebot.v11", str(bot.self_id), str(event.group_id), str(event.user_id))
        mid = str(event.message_id)
    elif GroupMessageCreateEvent is not None and isinstance(event, GroupMessageCreateEvent):
        if event.author.bot:
            return False
        scope = Scope("qq", str(bot.self_id), event.group_openid, event.author.member_openid)
        mid = event.id
    else:
        return False
    if not all(scope) or scope.bot == scope.member:
        return False
    msg = event.get_message()
    if not msg or any(seg.type != "text" for seg in msg):
        return False
    request = parse(msg.extract_plain_text(), PREFIXES)
    if request is None:
        return False
    state["yuki"] = (scope, today(), *request, mid)
    return True


# A single exact parser handles native prefixes and bare phrases without competing matchers.
matcher = on_message(rule=Rule(select), priority=12, block=True)


def as_message(reply: Reply, adapter: str):
    if adapter == "onebot.v11":
        if reply.image:
            return MessageSegment.image(reply.image) + MessageSegment.text("\n" + reply.text)
        return MessageSegment.text(reply.text)
    if reply.image:
        return QQSegment.file_image(reply.image) + QQSegment.text(reply.text)
    return QQSegment.text(reply.text)


@matcher.handle()
async def handle(state: T_State):
    scope, day, action, arg, mid = state["yuki"]
    try:
        if action == "help":
            text = "\n".join(
                line
                for line in HELP.splitlines()
                if (CONFIG.yuki_sign_reroll or not line.startswith("换一首"))
                and (CONFIG.yuki_sign_redraw or not line.startswith("重新抽签"))
            )
            if "" not in PREFIXES:
                text += "\n请在指令前加上机器人的命令前缀。"
            result = Reply(text)
        else:
            result = await asyncio.to_thread(STORE.handle, scope, day, action, arg, mid)
    except (sqlite3.Error, OSError) as error:
        logger.error("真冬签到读写失败，检查数据库权限和签卡资源 ({})", type(error).__name__)
        result = Reply("……刚才没能翻开纪念册。请稍后再试。")
    try:
        await matcher.send(as_message(result, scope.adapter))
    except (AdapterException, TimeoutError, asyncio.TimeoutError) as error:
        logger.warning("签到消息发送失败 ({})", type(error).__name__)
        if result.image:
            caption = result.image_caption + "\n" if result.image_caption else ""
            await matcher.send(
                as_message(
                    Reply(caption + result.text + "\n图片发送失败，可用「签到回看」重试。"),
                    scope.adapter,
                )
            )
