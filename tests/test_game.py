import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta

import pytest

USER = ("onebot.v11", "bot-1", "room-1", "person-1")
DAY = date(2027, 1, 2)


def test_atomic_and_restart(plugin):
    def work(_):
        store = plugin.Store(plugin.STORE.path, plugin.Config(yuki_sign_candy_base=(7, 7)))
        return store.handle(USER, DAY, "sign")

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(work, range(20)))
    assert (
        sum(
            "今日　🍬 糖果 +18　❤️ 爱心 +1\n　　　🍜 体力 +30　🎨 灵感 +5　❄️+1" in r.text
            for r in results
        )
        == 1
    )
    assert all(
        "持有　🍬 糖果 18　❤️ 爱心 1\n　　　🍜 体力 30/100　🎨 灵感 5　❄️1" in r.text for r in results
    )
    assert sum("初次连接" in r.text for r in results) == 1
    assert len({r.image for r in results}) == 1
    assert plugin.STORE.handle(USER, DAY, "review").image == results[0].image
    assert (
        "🍬 糖果 18　❤️ 爱心 1　🍜 体力 30/100\n🎨 灵感 5　❄️1"
        in plugin.STORE.handle(USER, DAY, "stats").text
    )
    with closing(sqlite3.connect(plugin.STORE.path)) as db:
        assert db.execute("SELECT COUNT(*) FROM visit_items").fetchone() == (1,)


def test_reward_icons_survive_restart_and_settings_change(plugin):
    store = plugin.Store(
        plugin.STORE.path,
        plugin.Config(
            yuki_sign_hearts=3,
            yuki_sign_inspiration=8,
            yuki_sign_candy_base=(4, 4),
            yuki_sign_candy_daily=8,
            yuki_sign_energy=20,
            yuki_sign_snow_stamp=2,
        ),
    )
    first = store.handle(USER, DAY, "sign")
    assert (
        "🔥 连续 1 天　📅 累计 1 天\n今日　🍬 糖果 +13　❤️ 爱心 +3\n　　　🍜 体力 +20　🎨 灵感 +8　❄️+2"
        in first.text
    )
    assert "🏅 新章入册" in first.text

    # A new process with a different config should show the original visit's rewards.
    store = plugin.STORE
    store.config.yuki_sign_candy_base = (7, 7)
    repeated = store.handle(USER, DAY, "sign")
    tomorrow = DAY + timedelta(days=1)
    second = store.handle(USER, tomorrow, "sign")
    assert "今日　🍬 糖果 +19　❤️ 爱心 +1\n　　　🍜 体力 +30　🎨 灵感 +5　❄️0" in second.text
    assert "持有　🍬 糖果 32　❤️ 爱心 4\n　　　🍜 体力 50/100　🎨 灵感 13　❄️2" in second.text
    past = store.handle(USER, tomorrow, "review", DAY.isoformat())
    for record in (repeated, past):
        assert record.image == first.image
        assert "🔥 连续 1 天　📅 累计 1 天" in record.text
        assert "🍬 糖果 13　❤️ 爱心 3\n　　　🍜 体力 20　🎨 灵感 8　❄️2" in record.text
        assert "🍬 糖果 13　❤️ 爱心 3\n　　　🍜 体力 20/100　🎨 灵感 8　❄️2" in record.text
        assert "已领" in record.text
        assert "🍬 糖果 +" not in record.text and "❤️ 爱心 +" not in record.text
        assert "新章入册" not in record.text
    assert "当日　🍬 糖果 13" in past.text and "当时　🍬 糖果 13" in past.text
    assert "🍬 糖果　基础 4 · 连签 1 · 打卡 8" in past.text
    assert "🏅 当日纪念" in past.text
    stats = store.handle(USER, tomorrow, "stats").text
    assert (
        "🔥 连续 2 天　📅 累计 2 天\n🍬 糖果 32　❤️ 爱心 4　🍜 体力 50/100\n🎨 灵感 13　❄️2\n🏆 最长 2 天"
        in stats
    )
    assert "+" not in stats


def test_cold_start_retries_only_busy(plugin, monkeypatch):
    from nonebot_plugin_yuki_sign import store

    connect = sqlite3.connect
    attempts = []

    def busy_once(*args, **kwargs):
        attempts.append(True)
        if len(attempts) == 1:
            raise sqlite3.OperationalError("database is locked")
        return connect(*args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(store.sqlite3, "connect", busy_once)
        plugin.STORE._prepare()
        assert len(attempts) == 2
    assert "❤️ 爱心 +1" in plugin.STORE.handle(USER, DAY, "sign").text

    def bad_file(*args, **kwargs):
        raise sqlite3.OperationalError("unable to open database file")

    monkeypatch.setattr(store.sqlite3, "connect", bad_file)
    monkeypatch.setattr(store.time, "sleep", lambda _: pytest.fail("permanent error retried"))
    with pytest.raises(sqlite3.OperationalError, match="unable to open"):
        plugin.Store(plugin.STORE.path, plugin.Config())._prepare()


def test_upgrade_credits_only_missing_rewards_once(plugin, tmp_path):
    path = tmp_path / "legacy.sqlite3"
    old = plugin.Store(path, plugin.Config(yuki_sign_hearts=3, yuki_sign_inspiration=8))
    eve, birthday = date(2028, 1, 26), date(2028, 1, 27)
    original = old.handle(USER, eve, "sign")
    next_card = old.handle(USER, birthday, "sign")
    # Reproduce the pre-1.1 schema on this test's temporary database.
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DROP TABLE visit_items")
        before = db.execute("SELECT * FROM visit ORDER BY day").fetchall()
        stamps = db.execute("SELECT * FROM stamp ORDER BY rowid").fetchall()

    def first_access(_):
        store = plugin.Store(path, plugin.Config(yuki_sign_candy_base=(7, 7)))
        return store.handle(USER, birthday, "stats").text

    with ThreadPoolExecutor(max_workers=4) as pool:
        reports = list(pool.map(first_access, range(8)))
    assert len(set(reports)) == 1
    assert "🍬 糖果 37　❤️ 爱心 6　🍜 体力 60/100\n🎨 灵感 16　❄️8" in reports[0]
    store = plugin.Store(path, plugin.Config(yuki_sign_candy_base=(12, 12)))
    past = store.handle(USER, birthday, "review", str(eve))
    assert past.image == original.image
    assert "当时　🍬 糖果 18　❤️ 爱心 3\n　　　🍜 体力 30/100　🎨 灵感 8　❄️2" in past.text
    repeat = store.handle(USER, birthday, "sign")
    assert repeat.image == next_card.image
    assert "今日　🍬 糖果 19　❤️ 爱心 3\n　　　🍜 体力 30　🎨 灵感 8　❄️6" in repeat.text
    assert store.handle(USER, birthday, "stats").text == reports[0]
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT * FROM visit ORDER BY day").fetchall() == before
        assert db.execute("SELECT * FROM stamp ORDER BY rowid").fetchall() == stamps
        assert db.execute("SELECT COUNT(*) FROM visit_items").fetchone() == (2,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_candy_streak_energy_and_snow_limits(plugin):
    s = plugin.STORE
    s.config.yuki_sign_candy_base = (7, 7)
    for i in range(1, 32):
        day = DAY + timedelta(days=i - 1)
        result = s.handle(USER, day, "sign").text
        assert f"🍬 糖果 +{17 + min(i, 30)}　" in result
        assert f"🍜 体力 {min(i * 30, 100)}/100" in result
        gain = {4: "+10"}.get(i, "+30" if i <= 3 else "0")
        assert f"🍜 体力 {gain}　🎨 灵感 +5" in result
        if i == 7:  # January 8 is also Shiho's birthday.
            assert "❄️+2" in result
        if i == 25:
            assert "❄️+1" in result
    late = s.handle(USER, DAY + timedelta(days=32), "sign").text
    assert "连续 1 天" in late and "🍬 糖果 +18" in late and "🍜 体力 0　🎨 灵感 +5" in late
    assert "🍬 糖果 1040" in s.handle(USER, DAY + timedelta(days=32), "stats").text


def test_snow_only_on_new_achievements(plugin):
    s = plugin.STORE
    s.config.yuki_sign_snow_stamp = 2
    s.config.yuki_sign_snow_collection = 9
    start = date(2028, 1, 26)
    assert "❄️+4" in s.handle(USER, start, "sign").text
    birthday = date(2028, 1, 27)
    assert "❄️+11" in s.handle(USER, birthday, "sign").text
    s.handle(USER, birthday, "song")
    s.handle(USER, birthday, "sign")
    s.handle(USER, birthday, "review")
    last = date(2028, 1, 28)
    assert "❄️0" in s.handle(USER, last, "sign").text
    assert "❄️15" in s.handle(USER, last, "stats").text


@pytest.mark.parametrize("base", [(-1, 2), (5, 4), (2, 100001)])
def test_invalid_candy_range(plugin, base):
    with pytest.raises(ValueError, match="YUKI_SIGN_CANDY_BASE"):
        plugin.Config(yuki_sign_candy_base=base).check()


def test_lunar_new_year_spans_two_months(plugin):
    store = plugin.STORE
    for day in (date(2033, 1, 30), date(2033, 2, 1)):
        assert "1月30日–2月2日 春节" in store.handle(USER, day, "album").text
    assert "窗上的倒影" in store.handle(USER, date(2033, 2, 1), "sign").text
    assert "春节" not in store.handle(USER, date(2033, 2, 1), "album").text


def test_isolation(plugin):
    s = plugin.STORE
    s.handle(USER, DAY, "sign")
    for i in (0, 1, 3):  # Different adapter, bot, or sender.
        other = list(USER)
        other[i] = "unrelated"
        assert "还没有记录" in s.handle(other, DAY, "stats").text
        assert "初次连接" in s.handle(other, DAY, "sign").text
    assert "累计 1 天" in s.handle(USER, DAY, "stats").text


@pytest.mark.parametrize("adapter", ["onebot.v11", "qq"])
def test_one_account_shared_by_all_groups(plugin, adapter):
    a = plugin.Scope(adapter, "bot-1", "room-1", "person-1")
    b = a._replace(group="room-2")
    c = a._replace(group="room-3")
    s = plugin.STORE
    first = s.handle(a, DAY, "sign")
    again = s.handle(b, DAY, "sign")
    assert first.image == again.image and first.image_caption == again.image_caption
    assert "今天已经签到了" in again.text and "已领" in again.text
    assert "初次连接" not in again.text and "🍬 糖果 +" not in again.text
    assert "room-1" not in again.text
    assert s.handle(c, DAY, "review") == s.handle(a, DAY, "review")
    # Identical message IDs may occur in distinct rooms. Only replay of the same event is ignored.
    changed = s.handle(b, DAY, "song", message_id="1")
    assert changed.image != first.image
    replay = s.handle(b, DAY, "song", message_id="1")
    assert replay.image == changed.image and replay.image_caption == changed.image_caption
    assert "没有重复扣除体力" in replay.text and "🍜 体力 20/100" in replay.text
    assert s.handle(c, DAY, "sign").image == changed.image
    final = s.handle(a, DAY, "song", message_id="1")
    assert changed.image != final.image
    tomorrow = DAY + timedelta(days=1)
    assert "连续 2 天" in s.handle(b, tomorrow, "sign").text
    assert s.handle(c, tomorrow, "review", str(DAY)).image == final.image
    for command in ("stats", "history", "album", "review", "sign"):
        x = s.handle(c, tomorrow, command)
        assert x == s.handle(b, tomorrow, command) == s.handle(a, tomorrow, command)
        assert "雪花" not in x.text and "本群" not in x.text
    assert "❤️ 爱心 2" in s.handle(a, tomorrow, "stats").text
    assert "🎨 灵感 10　❄️1" in s.handle(a, tomorrow, "stats").text


def test_simultaneous_group_signs(plugin):
    def work(n):
        scope = plugin.Scope(*USER)._replace(group=str(n))
        return plugin.Store(plugin.STORE.path, plugin.Config()).handle(scope, DAY, "sign")

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(work, range(24)))
    assert sum("今天已经签到了" in r.text for r in results) == 23
    assert sum("🏅 新章入册" in r.text for r in results) == 1
    assert sum("❤️ 爱心 +1" in r.text for r in results) == 1
    assert len({r.image for r in results}) == 1
    with closing(sqlite3.connect(plugin.STORE.path)) as db:
        for table in ("member", "visit", "visit_items", "stamp"):
            assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (1,)


def test_song_review_and_replay(plugin, monkeypatch):
    from nonebot_plugin_yuki_sign import cards

    monkeypatch.setattr(cards, "pick_card", lambda weights: "aquarium-6")
    store = plugin.STORE
    assert store.handle(USER, DAY, "song").image is None
    orig = store.handle(USER, DAY, "sign")
    assert orig.image_caption == "超大吉 · 天亮了，你还在"
    other = store.handle(USER, DAY, "song", message_id="echo")
    assert orig.image != other.image
    assert orig.text.splitlines()[0] == other.text.splitlines()[0]
    assert "❤️ 爱心 +" not in other.text and "新章" not in other.text
    assert store.handle(USER, DAY, "song", message_id="echo").image == other.image
    assert store.handle(USER, DAY, "sign").image == other.image
    tomorrow = DAY + timedelta(days=1)
    assert store.handle(USER, tomorrow, "song").image is None
    assert store.handle(USER, tomorrow, "review", str(DAY)).image == other.image
    assert store.handle(USER, tomorrow, "review", "2027-02-30").image is None
    assert store.handle(USER, tomorrow, "review", "2027-01-04").image is None
    assert store.handle(USER, tomorrow, "review", "2027-01-01").image is None
    assert "累计 1 天" in store.handle(USER, tomorrow, "stats").text
    two = store.handle(USER, tomorrow, "sign")
    assert two.text.splitlines()[1] != other.text.splitlines()[1]
    assert "连续 2 天" in two.text
    for i in range(3, 8):
        last = store.handle(USER, DAY + timedelta(days=i), "sign")
    assert "七日回响" in last.text
    assert "🔥 连续 5 天　📅 累计 7 天" in last.text
    assert "最长 5 天" in store.handle(USER, DAY + timedelta(days=9), "stats").text
    assert "连续 0 天" in store.handle(USER, DAY + timedelta(days=9), "stats").text
    assert len(store.handle(USER, tomorrow, "history").text.splitlines()) == 9
    stats = store.handle(USER, tomorrow, "stats").text
    assert "❤️ 爱心 7" in stats and "🎨 灵感 35" in stats


def test_calendar_actual_dates(plugin):
    from nonebot_plugin_yuki_sign.awards import calendar

    expected = {
        2026: ("02-17", "04-05", "06-19", "09-25"),
        2027: ("02-06", "04-05", "06-09", "09-15"),
        2028: ("01-26", "04-04", "05-28", "10-03"),
        2029: ("02-13", "04-04", "06-16", "09-22"),
        2030: ("02-03", "04-05", "06-05", "09-12"),
        2031: ("01-23", "04-05", "06-24", "10-01"),
    }
    for year, dates in expected.items():
        events = calendar(year)
        eve, third = events["A05"]
        assert (third - eve).days == 3
        assert (
            tuple(
                d.strftime("%m-%d")
                for d in [
                    eve + timedelta(days=1),
                    events["A11"][0],
                    events["A20"][0],
                    events["A29"][0],
                ]
            )
            == dates
        )


def test_same_day_coincidences(plugin):
    store = plugin.STORE

    def get(m, d):
        return store.handle(USER, date(2028, m, d), "sign").text

    assert "窗上的倒影" in get(1, 25)
    text = get(1, 27)
    assert "愿望栏" in text and "灯笼下的生日" in text and "窗上的倒影" not in text
    assert "风经过街道" in get(10, 1)
    text = get(10, 3)
    assert "一轮半的月亮" in text and "月光下的红旗" in text and "风经过街道" not in text
    twin = get(12, 27)
    assert twin.index("左耳的黄色") < twin.index("右耳的回答")
    assert "累计 5 天" in twin


def test_years_and_voice(plugin):
    store = plugin.STORE
    first = store.handle(USER, date(2028, 1, 27), "sign").text
    assert all(word in first for word in ["窗上的倒影", "生日愿望", "灯笼下的生日"])
    second = store.handle(USER, date(2030, 1, 27), "sign").text
    assert "又见到你了" in second and "想去看水母" in second
    assert "三张水族馆的票" in store.handle(USER, date(2031, 1, 27), "sign").text
    assert "三张水族馆的票" not in store.handle(USER, date(2032, 1, 27), "sign").text
    assert "再遇" in store.handle(USER, date(2032, 1, 27), "album", "朝比奈真冬").text
    assert "愿望栏" in store.handle(USER, date(2032, 1, 27), "album", "2028").text
    assert "再签 3 天" in store.handle(USER, date(2032, 1, 27), "album").text


def test_complete_collection(plugin):
    from nonebot_plugin_yuki_sign import awards

    owned = set()
    for total in range(1, 1271):
        day = date(2027, 1, 1) + timedelta(days=total - 1)
        for a in awards.unlock(day, total, owned, True):
            assert (a.key, a.year) not in owned
            owned.add((a.key, a.year))
    assert len(awards.ALL) == 64
    assert {key for key, year in owned} == set(awards.ALL)
    assert sum(year == 0 for _, year in owned) == 27
    assert sum(year == 2027 for _, year in owned) == 37
    assert "已集齐" in awards.album(day, 1270, owned, True, "")


def test_same_year_holiday_and_multi_year_unit(plugin):
    from nonebot_plugin_yuki_sign import awards as a

    group = a.MEMBERS["nightcord"]
    missing = group - {a.MAFUYU}
    one = {(a.MAFUYU, year) for year in range(2023, 2027)}
    assert a.progress(one, 2027)["nightcord"] == (1, 4)
    all_but = one | {(k, 2025) for k in missing}
    assert "nightcord" in {v.key for v in a.unlock(DAY, 10, all_but, False)}
    old = {(k, 2026) for k in a.HOLIDAYS if k != "A30"}
    day = date(2027, 10, 1)
    assert "seven" not in {v.key for v in a.unlock(day, 10, old, False)}
    current = {(k, 2027) for k, _ in old}
    assert "seven" in {v.key for v in a.unlock(day, 10, current, False)}
    assert "seven" not in {v.key for v in a.unlock(day, 10, current | {("seven", 0)}, False)}


def test_settings_and_missing_art(plugin, monkeypatch, tmp_path):
    from nonebot_plugin_yuki_sign import cards
    from nonebot_plugin_yuki_sign.awards import available

    assert "A09" not in available(date(2027, 3, 8), False)
    assert "A09" in available(date(2027, 3, 8), True)
    with pytest.raises(ValueError):
        plugin.Config(yuki_sign_weights=[0] * 6).check()
    cfg = plugin.Config(
        yuki_sign_reroll=False,
        yuki_sign_hearts=3,
        yuki_sign_inspiration=9,
        yuki_sign_weights=(0, 0, 0, 0, 0, 1),
    )
    store = plugin.Store(tmp_path / "rules.sqlite3", cfg)
    with monkeypatch.context() as m:
        m.setattr(cards, "DATA", tmp_path)
        with pytest.raises(OSError):
            store.handle(USER, DAY, "sign")
    assert "还没有记录" in store.handle(USER, DAY, "stats").text
    assert "🎨 灵感 +9" in store.handle(USER, DAY, "sign").text
    assert "超大吉" in store.handle(USER, DAY, "history").text
    assert store.handle(USER, DAY, "song").image is None
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute("SELECT total,hearts,inspiration FROM member").fetchone() == (1, 3, 9)
        assert db.execute("SELECT energy,snow FROM visit_items").fetchall() == [(30, 1)]


def test_print_catalog(plugin):
    import hashlib
    import io

    from PIL import Image

    from nonebot_plugin_yuki_sign import cards

    assert len(cards.CARDS) == 24 and len(cards.SONGS) == 82
    assert len({c["optional_line"] for c in cards.CARDS.values()}) == 24
    path = cards.DATA / "prints.bin"
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 128), b""):
            digest.update(b)
    assert digest.hexdigest() == "250538cfe4f7f08254b441294936cb273e53a542078184e9fc95d490a4c4ff14"
    for key, entry in cards.CARDS.items():
        for song in cards.SONGS:
            b = cards.jpeg(key, song)
            with Image.open(io.BytesIO(b)) as im:
                assert im.format == "JPEG" and im.size == (entry["width"], entry["height"])
                im.verify()
        with Image.open(io.BytesIO(cards.jpeg(key, 66))) as sample:
            sample.load()
