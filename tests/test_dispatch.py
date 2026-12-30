import base64
from datetime import date, datetime, timezone

import pytest
from nonebot.adapters.onebot.v11 import (
    GroupMessageEvent,
    Message,
    MessageSegment,
    PrivateMessageEvent,
)
from nonebot.adapters.qq import MessageSegment as QSeg
from nonebot.adapters.qq.event import GroupAtMessageCreateEvent, GroupMessageCreateEvent


def one(text, private=False, group_id=103):
    content = Message(text)
    fields = dict(
        time=123,
        self_id=101,
        post_type="message",
        sub_type="friend" if private else "normal",
        user_id=102,
        message_type="private" if private else "group",
        message_id=88,
        message=content,
        original_message=content.copy(),
        raw_message=str(content),
        font=0,
        sender={"user_id": 102},
    )
    if private:
        return PrivateMessageEvent(**fields)
    return GroupMessageEvent(**fields, group_id=group_id)


def official(text, at, robot=False, room="room"):
    model = GroupAtMessageCreateEvent if at else GroupMessageCreateEvent
    return model(
        id="g-msg-123",
        content=text,
        timestamp=datetime.now(timezone.utc).isoformat(),
        group_id="gid",
        group_openid=room,
        author={"id": "opaque", "bot": robot, "member_openid": "member", "member_role": "member"},
    )


@pytest.mark.parametrize("platform", ["onebot", "onebot-prefix", "qq", "qq-at"])
async def test_send_one_image_and_text(app, plugin, platform, monkeypatch):
    from nonebot_plugin_yuki_sign import cards

    monkeypatch.setattr(plugin, "today", lambda: date(2027, 3, 5))
    plugin.STORE.config.yuki_sign_candy_base = (7, 7)
    monkeypatch.setattr(cards, "pick_card", lambda weights: "watercolor-6")
    monkeypatch.setattr(cards, "pick_song", lambda previous: 66)
    picture = cards.jpeg("watercolor-6", 66)
    line = (
        "Yuki　……给你。最后那声猫叫，我没删。\n♪ ハロ／ハワユ\n🔥 连续 1 天　📅 累计 1 天\n"
        "今日　🍬 糖果 +18　❤️ 爱心 +1\n　　　🍜 体力 +30　🎨 灵感 +5　❄️+1\n"
        "持有　🍬 糖果 18　❤️ 爱心 1\n　　　🍜 体力 30/100　🎨 灵感 5　❄️1\n"
        "🏅 新章入册\n「初次连接」……在。找我吗。"
    )
    if platform.startswith("onebot"):
        event = one("签到" if platform == "onebot" else "/签到")
        expected = MessageSegment.image(picture) + MessageSegment.text("\n" + line)
        assert expected[0].data["file"] == "base64://" + base64.b64encode(picture).decode()
    else:
        event = official(" 签到", at=platform == "qq-at")
        expected = QSeg.file_image(picture) + QSeg.text(line)
    async with app.test_matcher(plugin.matcher) as ctx:
        bot = ctx.create_bot(self_id="101")
        ctx.receive_event(bot, event)
        ctx.should_pass_rule()
        ctx.should_call_send(event, expected)


@pytest.mark.parametrize("adapter", ["onebot.v11", "qq"])
async def test_in_another_group_returns_same_draw(app, plugin, adapter, monkeypatch):
    from nonebot_plugin_yuki_sign import cards

    day = date(2027, 3, 5)
    monkeypatch.setattr(plugin, "today", lambda: day)
    actor = "102" if adapter == "onebot.v11" else "member"
    first = plugin.STORE.handle(plugin.Scope(adapter, "101", "103", actor), day, "sign")
    # A second group must load the saved card directly, without drawing another one.
    monkeypatch.setattr(cards, "pick_card", lambda _: pytest.fail("card drawn twice"))
    monkeypatch.setattr(cards, "pick_song", lambda _: pytest.fail("song drawn twice"))
    event = (
        one("签到", group_id=404)
        if adapter == "onebot.v11"
        else official("签到", at=True, room="404")
    )
    lines = first.text.split("\n🏅")[0].splitlines()
    lines[3:] = [line.replace("+", "") for line in lines[3:]]
    reply = plugin.Reply("今天已经签到了，奖励已领。\n" + "\n".join(lines), first.image)
    async with app.test_matcher(plugin.matcher) as ctx:
        ctx.receive_event(ctx.create_bot(self_id="101"), event)
        ctx.should_pass_rule()
        ctx.should_call_send(event, plugin.as_message(reply, adapter))


async def test_anonymous_message_has_no_shared_identity(app, plugin):
    event = one("签到")
    event.sub_type = "anonymous"
    async with app.test_matcher(plugin.matcher) as ctx:
        ctx.receive_event(ctx.create_bot(self_id="101"), event)
        ctx.should_not_pass_rule()
    assert not plugin.STORE.path.exists()


@pytest.mark.parametrize(
    "text",
    [
        "签到成功",
        "签到 额外参数",
        "/签到x",
        "！签到",
        "我想签到",
        "/签到统计一下",
        "普通聊天",
        MessageSegment.at(111) + MessageSegment.text("/签到"),
    ],
)
async def test_unrelated(app, plugin, text):
    async with app.test_matcher(plugin.matcher) as ctx:
        ctx.receive_event(ctx.create_bot(self_id="101"), one(text))
        ctx.should_not_pass_rule()
    assert not plugin.STORE.path.exists()


async def test_private_event(app, plugin):
    async with app.test_matcher(plugin.matcher) as ctx:
        ctx.receive_event(ctx.create_bot(self_id="101"), one("/签到", private=True))
        ctx.should_not_pass_rule()
    assert not plugin.STORE.path.exists()


@pytest.mark.parametrize("prefix", ["!", "/", ""])
async def test_help(app, plugin, prefix):
    assert all(s in plugin.HELP for s in ("🍬 糖果", "❤️ 爱心", "🍜 体力", "🎨 灵感", "❄️"))
    assert "雪花" not in plugin.HELP and "跨群" in plugin.HELP
    e = one(prefix + "签到帮助")
    async with app.test_matcher(plugin.matcher) as ctx:
        ctx.receive_event(ctx.create_bot(self_id="101"), e)
        ctx.should_pass_rule()
        ctx.should_call_send(e, MessageSegment.text(plugin.HELP))


def test_parse(plugin):
    assert plugin.parse("签到", {"/"}) is None
    assert plugin.parse("  /签到  ", {"/"}) == ("sign", "")
    assert plugin.parse("换一首", {""}) == ("song", "")
    assert plugin.parse("/成就 收藏", {"/"}) == ("album", "收藏")
    assert plugin.parse("!签到回看 2026-01-27", {"!"}) == ("review", "2026-01-27")
