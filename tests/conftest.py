from pathlib import Path

import pytest
from nonebug import NONEBOT_INIT_KWARGS


def pytest_configure(config):
    config.stash[NONEBOT_INIT_KWARGS] = {
        "driver": "~fastapi+~httpx+~websockets",
        "command_start": {"/", "!"},
        "log_level": "WARNING",
        "yuki_sign_db": Path(".pytest_cache/yuki-unused.sqlite3"),
    }


@pytest.fixture(scope="session", autouse=True)
async def after_nonebot_init():
    import nonebot
    from nonebot.adapters.onebot.v11 import Adapter as OneBot
    from nonebot.adapters.qq import Adapter as QQ

    driver = nonebot.get_driver()
    driver.register_adapter(OneBot)
    driver.register_adapter(QQ)
    assert nonebot.load_plugin("nonebot_plugin_yuki_sign") is not None


@pytest.fixture
def plugin(tmp_path, monkeypatch):
    import nonebot_plugin_yuki_sign as yuki

    monkeypatch.setattr(yuki, "STORE", yuki.Store(tmp_path / "stamp.db", yuki.Config()))
    return yuki
