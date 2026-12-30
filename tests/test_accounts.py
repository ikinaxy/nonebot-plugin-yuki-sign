"""Upgrade fixtures use the on-disk column order and keys of v1.0.x and v1.1.0."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date

import pytest

DAY = date(2027, 3, 9)
USER = ("onebot.v11", "101", "new-room", "102")


def legacy(db, items: bool, extra: bool):
    db.executescript("""
    PRAGMA journal_mode=WAL;
    CREATE TABLE member(
        id INTEGER PRIMARY KEY, adapter TEXT, bot TEXT, room TEXT, actor TEXT, total INTEGER,
        streak INTEGER, longest INTEGER, hearts INTEGER, inspiration INTEGER,last_day TEXT,
        UNIQUE(adapter,bot,room,actor));
    CREATE TABLE visit(
        user INTEGER REFERENCES member(id),day TEXT,card TEXT,song INTEGER,streak INTEGER,
        total INTEGER,hearts INTEGER,inspiration INTEGER, PRIMARY KEY(user,day));
    CREATE TABLE stamp(
        user INTEGER REFERENCES member(id),key TEXT,year INTEGER,day TEXT,again INTEGER,
        PRIMARY KEY(user,key,year));
    CREATE INDEX stamp_day ON stamp(user,day);
    CREATE TABLE reroll(
        user INTEGER,day TEXT,message TEXT,PRIMARY KEY(user,day,message),
        FOREIGN KEY(user,day) REFERENCES visit(user,day));
    INSERT INTO member VALUES
        (1,'onebot.v11','101','a','102',4,1,1,8,12,'2027-03-09'),
        (2,'onebot.v11','101','b','102',4,2,2,8,12,'2027-03-09');
    INSERT INTO stamp VALUES
        (1,'D1',0,'2027-03-03',0),(2,'D1',0,'2027-03-04',0);
    """)
    if items:
        db.execute("""CREATE TABLE visit_items(
            user INTEGER,day TEXT,base INTEGER,bonus INTEGER,daily INTEGER,energy INTEGER,
            snow INTEGER, PRIMARY KEY(user,day), FOREIGN KEY(user,day) REFERENCES visit(user,day))""")
    if extra:
        db.execute("INSERT INTO stamp VALUES (2,'A09',2027,'2027-03-08',0)")
    # The last day's first draw belongs to room b, despite room a's smaller member ID.
    for i, uid in enumerate([1, 2, 1, 2, 1, 2, 2, 1]):
        day = f"2027-03-{min(3 + i, 9):02}"
        card, song = ("winter-4", 353) if uid == 1 else ("aquarium-6", 564)
        streak = 2 if i == 6 else 1
        db.execute(
            "INSERT INTO visit VALUES(?,?,?,?,?,?,?,?)",
            (uid, day, card, song, streak, i // 2 + 1, 2, 3),
        )
        if items:
            snow = int(i < 2 or (extra and i == 5))
            db.execute(
                "INSERT INTO visit_items VALUES(?,?,?,?,?,?,?)",
                (uid, day, 7, streak, 10, 30 if i < 6 else 10, snow),
            )
        if i >= 6:
            db.execute("INSERT INTO reroll VALUES(?,?,?)", (uid, day, "77"))
    db.commit()


@pytest.mark.parametrize("items", [False, True])
@pytest.mark.parametrize("extra", [False, True])
def test_concurrent_upgrade_and_wal_backup(plugin, items, extra):
    from nonebot_plugin_yuki_sign import cards

    path = plugin.STORE.path
    cfg = plugin.Config(
        yuki_sign_candy_base=(12, 12) if items else (7, 7), yuki_sign_extra_days=not extra
    )

    def access(_):
        return plugin.Store(path, cfg).handle(USER, DAY, "sign")

    with closing(sqlite3.connect(path)) as original:
        legacy(original, items, extra)
        # Keep the writer open to ensure that the backup includes uncheckpointed WAL pages.
        with ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(access, range(10)))
    first = results[0]
    assert all(result == first for result in results)
    assert first.image == cards.jpeg("aquarium-6", 564)
    assert "今天已经签到了" in first.text and "新章入册" not in first.text
    assert "🔥 连续 7 天　📅 累计 7 天" in first.text
    assert (
        f"持有　🍬 糖果 147　❤️ 爱心 14\n　　　🍜 体力 100/100　🎨 灵感 21　❄️{2 + int(extra)}"
        in first.text
    )
    s = plugin.STORE
    assert s.handle(USER, DAY, "review", "2027-03-03").image == cards.jpeg("winter-4", 353)
    assert "七日回响" in s.handle(USER, DAY, "review").text
    for room in ("a", "b"):
        assert (
            s.handle(("onebot.v11", "101", room, "102"), DAY, "song", message_id="77").image
            == first.image
        )
    assert "最长 7 天" in s.handle(USER, DAY, "stats").text
    assert "连续 8 天" in s.handle(USER, date(2027, 3, 10), "sign").text
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM member").fetchone() == (1,)
        assert db.execute("SELECT COUNT(*) FROM visit").fetchone() == (8,)
        assert db.execute("SELECT COUNT(*) FROM visit_items").fetchone() == (8,)
        assert db.execute("SELECT COUNT(*) FROM stamp WHERE key='D1'").fetchone() == (1,)
        assert db.execute("SELECT COUNT(*) FROM stamp WHERE key='A09'").fetchone() == (int(extra),)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    (backup,) = path.parent.glob(f"{path.name}.pre-1.2-*.bak")
    with closing(sqlite3.connect(backup)) as db:
        assert db.execute("SELECT room FROM member ORDER BY id").fetchall() == [("a",), ("b",)]
        assert db.execute("SELECT COUNT(*) FROM visit").fetchone() == (8,)
        assert db.execute("SELECT COUNT(*) FROM visit WHERE day='2027-03-09'").fetchone() == (2,)
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_mixed_ledger_after_version_changes(plugin):
    path = plugin.STORE.path
    with closing(sqlite3.connect(path)) as db, db:
        legacy(db, True, False)
        # Room a used v1.0.x and the last retained visit in b used v1.1.0.
        db.execute("DELETE FROM visit_items WHERE user=1")
    s = plugin.Store(path, plugin.Config(yuki_sign_candy_base=(8, 8)))
    assert (
        "持有　🍬 糖果 150　❤️ 爱心 14\n　　　🍜 体力 100/100　🎨 灵感 21　❄️2"
        in s.handle(USER, DAY, "sign").text
    )
    for day, energy in enumerate([30, 60, 90, 100, 100, 100, 100], 3):
        past = s.handle(USER, DAY, "review", f"2027-03-{day:02}")
        assert f"🍜 体力 {energy}/100" in past.text
        assert "None" not in past.text


@pytest.mark.parametrize("where", ["_backup", "_import_groups", "_backfill"])
def test_failed_upgrade_preserves_old_database(plugin, monkeypatch, where):
    from nonebot_plugin_yuki_sign import accounts

    path = plugin.STORE.path
    with closing(sqlite3.connect(path)) as db:
        legacy(db, False, True)
        before = list(db.iterdump())

    def fail(*args):
        raise sqlite3.OperationalError("simulated failure")

    with monkeypatch.context() as m:
        m.setattr(accounts, where, fail)
        with pytest.raises(sqlite3.OperationalError, match="simulated failure"):
            plugin.STORE.handle(USER, DAY, "stats")
    with closing(sqlite3.connect(path)) as db:
        assert list(db.iterdump()) == before
    assert "累计 7 天" in plugin.STORE.handle(USER, DAY, "stats").text
