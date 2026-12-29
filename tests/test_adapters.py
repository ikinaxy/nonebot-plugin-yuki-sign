"""Exercise each adapter through its own send implementation up to the network boundary."""

from types import SimpleNamespace

from nonebot.adapters.onebot.v11 import Bot as OneBot
from nonebot.adapters.qq import Bot as QQBot
from nonebot.adapters.qq.config import BotInfo
from test_dispatch import official, one


async def test_qq_api_payload(plugin, monkeypatch):
    from nonebot import get_adapter
    from nonebot.adapters.qq import Adapter

    from nonebot_plugin_yuki_sign import cards

    requests = []

    async def record(self, api, **kwargs):
        requests.append((api, kwargs))
        return SimpleNamespace(file_info="mock-media")

    monkeypatch.setattr(QQBot, "call_api", record)
    bot = QQBot(get_adapter(Adapter), "101", BotInfo(id="101", secret="mock-only"))
    event = official("签到", True)
    jpg = cards.jpeg("winter-4", 353)
    await bot.send(event, plugin.as_message(plugin.Reply("一串猫爪印", jpg), "qq"))
    assert [api for api, data in requests] == ["post_group_files", "post_group_messages"]
    upload, reply = [data for api, data in requests]
    assert upload["file_data"] == jpg and upload["srv_send_msg"] is False
    assert reply["group_openid"] == "room" and reply["msg_id"] == event.id
    assert reply["msg_type"] == 7 and reply["media"].file_info == "mock-media"
    assert reply["content"] == "一串猫爪印"


async def test_ob_api_payload(plugin, monkeypatch):
    from nonebot import get_adapter
    from nonebot.adapters.onebot.v11 import Adapter

    from nonebot_plugin_yuki_sign import cards

    requests = []

    async def record(self, api, **kwargs):
        requests.append((api, kwargs))
        return {"message_id": 99}

    monkeypatch.setattr(OneBot, "call_api", record)
    bot = OneBot(get_adapter(Adapter), "101")
    jpg = cards.jpeg("aquarium-6", 564)
    await bot.send(one("签到"), plugin.as_message(plugin.Reply("你还在", jpg), "onebot.v11"))
    assert len(requests) == 1
    api, payload = requests[0]
    assert api == "send_msg" and payload["message_type"] == "group" and payload["group_id"] == 103
    assert [s.type for s in payload["message"]] == ["image", "text"]
    assert payload["message"].extract_plain_text() == "\n你还在"


async def test_bot_message_ignored(app, plugin):
    async with app.test_matcher(plugin.matcher) as ctx:
        ctx.receive_event(ctx.create_bot(self_id="101"), official("签到", False, robot=True))
        ctx.should_not_pass_rule()
    assert not plugin.STORE.path.exists()


async def test_failure_resend_text(app, plugin, monkeypatch):
    from nonebot.adapters.onebot.v11 import MessageSegment
    from nonebot.exception import AdapterException

    from nonebot_plugin_yuki_sign import cards

    event = one("签到")
    result = plugin.Reply("签到图文", cards.jpeg("chibi-1", 66), "凶 · 雨比伞跑得快")
    monkeypatch.setattr(plugin.STORE, "handle", lambda *args: result)
    async with app.test_matcher(plugin.matcher) as ctx:
        ctx.receive_event(ctx.create_bot(self_id="101"), event)
        ctx.should_pass_rule()
        ctx.should_call_send(
            event, plugin.as_message(result, "onebot.v11"), exception=AdapterException("offline")
        )
        ctx.should_call_send(
            event,
            MessageSegment.text(
                "凶 · 雨比伞跑得快\n签到图文\n图片发送失败，可用「签到回看」重试。"
            ),
        )
