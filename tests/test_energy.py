"""Paid changes must be atomic and leave the original check-in rewards alone."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta

import pytest

USER = ("onebot.v11", "101", "103", "102")
OTHER = ("onebot.v11", "101", "404", "102")
DAY = date(2027, 3, 5)
NEXT = DAY + timedelta(days=1)


def record(store):
    with closing(sqlite3.connect(store.path)) as db:
        db.row_factory = sqlite3.Row
        return dict(
            db.execute(
                """SELECT v.*, i.* FROM visit v JOIN visit_items i USING(user,day) WHERE day=?""",
                (DAY.isoformat(),),
            ).fetchone()
        )


def test_song_then_redraw_does_not_grant_a_second_checkin(plugin):
    s = plugin.STORE
    first = s.handle(USER, DAY, "sign")
    start = record(s)
    album = s.handle(USER, DAY, "album")
    song = s.handle(OTHER, DAY, "song", message_id="a")
    after_song = record(s)
    assert "🍜 体力 -10　剩余 20/100" in song.text
    assert first.image_caption == song.image_caption and first.image != song.image
    assert after_song["song"] != start["song"]
    assert after_song == dict(start, song=after_song["song"], spent=10)
    assert "体力 20/100" in s.handle(USER, DAY, "stats").text

    draw = s.handle(USER, DAY, "redraw", message_id="b")
    final = record(s)
    assert "🍜 体力 -20　剩余 0/100" in draw.text
    assert final["card"] != after_song["card"]
    assert final == dict(after_song, card=final["card"], spent=30)
    assert song.text.splitlines()[1] == draw.text.splitlines()[1]
    assert draw.image != song.image
    assert "新章入册" not in draw.text and "糖果 +" not in draw.text
    assert s.handle(OTHER, DAY, "album") == album
    assert s.handle(OTHER, DAY, "sign").image == draw.image
    assert "今日已消耗 30 点体力" in s.handle(OTHER, DAY, "sign").text
    assert "体力 0/100" in s.handle(OTHER, DAY, "stats").text

    reopened = plugin.Store(s.path, plugin.Config())
    for action, who, mid in [("song", OTHER, "a"), ("redraw", USER, "b")]:
        replay = reopened.handle(who, DAY, action, message_id=mid)
        assert "没有重复扣除" in replay.text and replay.image == draw.image
        no_energy = reopened.handle(who, DAY, action, message_id="new")
        assert "体力不足" in no_energy.text and no_energy.image is None
    assert record(s) == final
    assert "先抽一张签" in reopened.handle(USER, NEXT, "redraw").text
    assert "体力 30/100" in reopened.handle(OTHER, NEXT, "sign").text
    assert "不能修改过去" in reopened.handle(USER, DAY, "redraw").text
    past = reopened.handle(USER, NEXT, "review", str(DAY))
    assert past.image == draw.image and "当日已消耗 30 点体力" in past.text
    assert "体力 0/100" in past.text and "体力 30/100" not in past.text


@pytest.mark.parametrize("action,cost", [("redraw", 20), ("song", 10)])
def test_insufficient_disabled_and_exact_balance(plugin, action, cost):
    cfg = plugin.Config(yuki_sign_energy=cost - 1)
    s = plugin.Store(plugin.STORE.path, cfg)
    assert "先签" in s.handle(USER, DAY, action).text
    s.handle(USER, DAY, "sign")
    before = record(s)
    failed = s.handle(OTHER, DAY, action, message_id="1")
    assert "体力不足" in failed.text and f"需要 {cost} 点" in failed.text
    assert record(s) == before
    cfg.yuki_sign_energy = 1
    s.handle(USER, NEXT, "sign")
    flag = "yuki_sign_redraw" if action == "redraw" else "yuki_sign_reroll"
    setattr(cfg, flag, False)
    assert "已关闭" in s.handle(USER, NEXT, action, message_id="2").text
    setattr(cfg, flag, True)
    assert "剩余 0/100" in s.handle(USER, NEXT, action, message_id="2").text
    with closing(sqlite3.connect(s.path)) as db:
        assert db.execute("SELECT count(*) FROM reroll").fetchone() == (1,)


def test_full_energy_refills_only_the_gap(plugin):
    s = plugin.STORE
    s.config.yuki_sign_energy = 100
    s.handle(USER, DAY, "sign")
    assert "剩余 90/100" in s.handle(USER, DAY, "song").text
    assert "剩余 70/100" in s.handle(OTHER, DAY, "redraw").text
    assert "体力 +30" in s.handle(USER, NEXT, "sign").text
    assert "体力 100/100" in s.handle(OTHER, NEXT, "stats").text
    assert "体力 70/100" in s.handle(USER, NEXT, "review", str(DAY)).text


@pytest.mark.parametrize("action,cost", [("song", 10), ("redraw", 20)])
def test_art_failure_rolls_back_charge_result_and_message_id(plugin, monkeypatch, action, cost):
    from nonebot_plugin_yuki_sign import cards

    s = plugin.STORE
    s.handle(USER, DAY, "sign")
    before = record(s)

    def fail(*args):
        raise OSError("missing art")

    with monkeypatch.context() as m:
        m.setattr(cards, "jpeg", fail)
        with pytest.raises(OSError):
            s.handle(USER, DAY, action, message_id="retry")
    assert record(s) == before
    assert f"体力 -{cost}" in s.handle(USER, DAY, action, message_id="retry").text


@pytest.mark.parametrize("action,cost", [("song", 10), ("redraw", 20)])
@pytest.mark.parametrize("replay", [True, False])
def test_simultaneous_changes_and_redelivery(plugin, action, cost, replay):
    s = plugin.STORE
    s.config.yuki_sign_energy = 100
    s.handle(USER, DAY, "sign")

    def work(i):
        scope = USER if replay else ("onebot.v11", "101", str(i), "102")
        return s.handle(scope, DAY, action, message_id="42")

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(work, range(20)))
    successes = 1 if replay else 100 // cost
    assert sum(f"体力 -{cost}" in r.text for r in results) == successes
    failure = "没有重复扣除" if replay else "体力不足"
    assert sum(failure in r.text for r in results) == len(results) - successes
    assert record(s)["spent"] == successes * cost
    assert f"体力 {100 - successes * cost}/100" in s.handle(USER, DAY, "stats").text


def test_upgrading_preserves_old_free_song_changes(plugin):
    # Minimal v1.2.1 fixture with a retained song and a delivery ID that already ran.
    path = plugin.STORE.path
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE visit_items(
                user INTEGER, day TEXT, base INTEGER, bonus INTEGER, daily INTEGER,
                energy INTEGER, snow INTEGER, PRIMARY KEY(user,day)
            );
            INSERT INTO visit_items VALUES(1,'2027-03-05',7,1,10,30,1);
            CREATE TABLE visit(
                user INTEGER,day TEXT,card TEXT,song INTEGER,streak INTEGER,total INTEGER,
                hearts INTEGER,inspiration INTEGER,PRIMARY KEY(user,day)
            );
            INSERT INTO visit VALUES(1,'2027-03-05','winter-4',66,1,1,1,5);
            CREATE TABLE member(
                id INTEGER PRIMARY KEY,adapter TEXT,bot TEXT,actor TEXT,total INTEGER,
                streak INTEGER,longest INTEGER,hearts INTEGER,inspiration INTEGER,last_day TEXT,
                UNIQUE(adapter,bot,actor)
            );
            INSERT INTO member VALUES(1,'onebot.v11','101','102',1,1,1,1,5,'2027-03-05');
            CREATE TABLE reroll(user INTEGER,day TEXT,room TEXT,message TEXT,
                PRIMARY KEY(user,day,room,message));
            INSERT INTO reroll VALUES(1,'2027-03-05','103','legacy');
        """)
    s = plugin.STORE
    replay = s.handle(USER, DAY, "song", message_id="legacy")
    assert "没有重复扣除" in replay.text and "体力 30/100" in replay.text
    assert record(s)["song"] == 66 and record(s)["spent"] == 0
    s.handle(USER, DAY, "song", message_id="new")
    assert "体力 20/100" in plugin.Store(path, plugin.Config()).handle(USER, DAY, "stats").text


def test_redraw_with_single_rank_never_repeats_current_picture(plugin):
    s = plugin.STORE
    s.config.yuki_sign_weights = (0, 0, 0, 0, 0, 1)
    s.config.yuki_sign_energy = 100
    old = s.handle(USER, DAY, "sign")
    for _ in range(5):
        drawn = s.handle(USER, DAY, "redraw")
        assert drawn.image != old.image
        assert "超大吉" in drawn.image_caption
        assert drawn.text.splitlines()[1] == old.text.splitlines()[1]
        old = drawn
