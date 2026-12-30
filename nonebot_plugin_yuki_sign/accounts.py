"""Account storage and the one-time upgrade from group-specific check-ins."""

import random
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from itertools import groupby
from operator import itemgetter
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import awards
from .config import Config

ENERGY_CAP = 100
SONG_COST = 10
REDRAW_COST = 20
_COLLECTIONS = {item["key"] for item in awards.SETS}

# A group is a message delivery context, never part of the user's identity.
_TABLES = {
    "member": """CREATE TABLE IF NOT EXISTS member(
        id INTEGER PRIMARY KEY, adapter TEXT NOT NULL, bot TEXT NOT NULL, actor TEXT NOT NULL,
        total INTEGER NOT NULL DEFAULT 0, streak INTEGER NOT NULL DEFAULT 0,
        longest INTEGER NOT NULL DEFAULT 0, hearts INTEGER NOT NULL DEFAULT 0,
        inspiration INTEGER NOT NULL DEFAULT 0, last_day TEXT, UNIQUE(adapter,bot,actor)
    )""",
    "visit": """CREATE TABLE IF NOT EXISTS visit(
        user INTEGER NOT NULL REFERENCES member(id), day TEXT NOT NULL,
        card TEXT NOT NULL, song INTEGER NOT NULL, streak INTEGER NOT NULL, total INTEGER NOT NULL,
        hearts INTEGER NOT NULL, inspiration INTEGER NOT NULL, PRIMARY KEY(user,day)
    )""",
    "visit_items": """CREATE TABLE IF NOT EXISTS visit_items(
        user INTEGER NOT NULL, day TEXT NOT NULL,
        base INTEGER NOT NULL CHECK(base >= 0),
        bonus INTEGER NOT NULL CHECK(bonus >= 0),
        daily INTEGER NOT NULL CHECK(daily >= 0),
        energy INTEGER NOT NULL CHECK(energy BETWEEN 0 AND 100),
        snow INTEGER NOT NULL CHECK(snow >= 0),
        PRIMARY KEY(user,day), FOREIGN KEY(user,day) REFERENCES visit(user,day)
    )""",
    "stamp": """CREATE TABLE IF NOT EXISTS stamp(
        user INTEGER NOT NULL REFERENCES member(id), key TEXT NOT NULL, year INTEGER NOT NULL,
        day TEXT NOT NULL, again INTEGER NOT NULL, PRIMARY KEY(user,key,year)
    )""",
    "reroll": """CREATE TABLE IF NOT EXISTS reroll(
        user INTEGER NOT NULL, day TEXT NOT NULL, room TEXT NOT NULL, message TEXT NOT NULL,
        PRIMARY KEY(user,day,room,message), FOREIGN KEY(user,day) REFERENCES visit(user,day)
    )""",
}


def _snow_for(cfg: Config, keys: set[str]) -> int:
    return sum(
        cfg.yuki_sign_snow_collection if key in _COLLECTIONS else cfg.yuki_sign_snow_stamp
        for key in keys
    )


def grant_items(
    db: sqlite3.Connection,
    cfg: Config,
    uid: int,
    day: str,
    streak: int,
    energy: int,
    keys: set[str],
) -> int:
    base = random.randint(*cfg.yuki_sign_candy_base)
    bonus = min(streak, cfg.yuki_sign_candy_streak_cap)
    gain = min(cfg.yuki_sign_energy, max(0, ENERGY_CAP - energy))
    snow = _snow_for(cfg, keys)
    db.execute(
        """INSERT INTO visit_items(user,day,base,bonus,daily,energy,snow)
           VALUES (?,?,?,?,?,?,?)""",
        (uid, day, base, bonus, cfg.yuki_sign_candy_daily, gain, snow),
    )
    return energy + gain


def energy_balance(db: sqlite3.Connection, uid: int) -> int:
    return db.execute(
        "SELECT COALESCE(SUM(energy-spent),0) FROM visit_items WHERE user=?", (uid,)
    ).fetchone()[0]


def _backfill(db: sqlite3.Connection, cfg: Config) -> None:
    # Old versions could only append visits. The last entry marks a migrated account.
    pending = db.execute(
        """SELECT id FROM member m WHERE last_day IS NOT NULL AND NOT EXISTS
           (SELECT 1 FROM visit_items WHERE user=m.id AND day=m.last_day)"""
    ).fetchall()
    for (uid,) in pending:
        energy = energy_balance(db, uid)
        missing = db.execute(
            """SELECT v.day,v.streak FROM visit v LEFT JOIN visit_items i USING (user,day)
               WHERE v.user=? AND i.user IS NULL ORDER BY v.day""",
            (uid,),
        ).fetchall()
        for day, streak in missing:
            keys = {
                row[0]
                for row in db.execute("SELECT key FROM stamp WHERE user=? AND day=?", (uid, day))
            }
            energy = grant_items(db, cfg, uid, day, streak, energy, keys)


def _backup(path: Path) -> None:
    # The caller holds the writer lock. A separate reader includes committed WAL pages.
    with NamedTemporaryFile(
        dir=path.parent, prefix=f"{path.name}.pre-1.2-", suffix=".bak", delete=False
    ) as target:
        backup = Path(target.name)
    try:
        with closing(sqlite3.connect(path)) as src, closing(sqlite3.connect(backup)) as dest:
            src.backup(dest)
            if dest.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise sqlite3.DatabaseError("签到数据库备份校验失败")
    except Exception:
        backup.unlink(missing_ok=True)
        raise


def _merge(db: sqlite3.Connection, cfg: Config, ids: list[int]) -> None:
    """Rebuild one account, keeping the earliest stored draw per Beijing date."""
    uid = ids[0]
    days: dict[str, sqlite3.Row] = {}
    stamps: dict[tuple[int, str], set[str]] = {}
    extras: set[str] = set()
    for old in ids:
        for row in db.execute(
            """SELECT v.rowid AS seq,v.*,i.base,i.bonus,i.daily,i.energy,i.snow
               FROM old_visit v LEFT JOIN old_visit_items i USING (user,day)
               WHERE v.user=?""",
            (old,),
        ):
            day = row["day"]
            if day not in days or row["seq"] < days[day]["seq"]:
                days[day] = row
        for day, key in db.execute("SELECT day,key FROM old_stamp WHERE user=?", (old,)):
            stamps.setdefault((old, day), set()).add(key)
            if key in awards.EXTRAS:
                extras.add(day)

    owned: set[tuple[str, int]] = set()
    previous = None
    streak = longest = hearts = inspiration = energy = 0
    for total, day in enumerate(sorted(days), 1):
        v = days[day]
        current = date.fromisoformat(day)
        streak = streak + 1 if previous == current - timedelta(days=1) else 1
        previous = current
        longest = max(longest, streak)
        hearts += v["hearts"]
        inspiration += v["inspiration"]
        db.execute(
            "INSERT INTO visit VALUES (?,?,?,?,?,?,?,?)",
            (uid, day, v["card"], v["song"], streak, total, v["hearts"], v["inspiration"]),
        )
        # Optional days only count if the user actually claimed them in the old data.
        new = awards.unlock(current, total, owned, day in extras)
        db.executemany(
            "INSERT INTO stamp VALUES(?,?,?,?,?)", [(uid, a.key, a.year, day, a.again) for a in new]
        )
        owned.update((a.key, a.year) for a in new)

        keys = {a.key for a in new}
        if v["base"] is None:
            # Even a mix of v1.0.x and v1.1.0 visits must consume energy in date order.
            energy = grant_items(db, cfg, uid, day, streak, energy, keys)
            continue
        bonus = v["bonus"] if streak == v["streak"] else min(streak, cfg.yuki_sign_candy_streak_cap)
        gain = min(v["energy"], ENERGY_CAP - energy)
        energy += gain
        snow = v["snow"] if keys == stamps.get((v["user"], day), set()) else _snow_for(cfg, keys)
        db.execute(
            "INSERT INTO visit_items VALUES(?,?,?,?,?,?,?)",
            (uid, day, v["base"], bonus, v["daily"], gain, snow),
        )
    db.execute(
        """UPDATE member SET total=?,streak=?,longest=?,hearts=?,inspiration=?,last_day=?
           WHERE id=?""",
        (len(days), streak, longest, hearts, inspiration, max(days, default=None), uid),
    )


def _import_groups(db: sqlite3.Connection, cfg: Config) -> None:
    users = db.execute("SELECT * FROM old_member ORDER BY adapter,bot,actor,id")
    for _, rows in groupby(users, itemgetter("adapter", "bot", "actor")):
        ids = [row["id"] for row in rows]
        db.execute(
            """INSERT INTO member SELECT id,adapter,bot,actor,total,streak,longest,hearts,
               inspiration,last_day FROM old_member WHERE id=?""",
            (ids[0],),
        )
        if len(ids) == 1:
            # No conflicts. Preserve exact historical values even if settings have changed.
            for table in ("visit", "visit_items", "stamp"):
                db.execute(
                    f"INSERT INTO {table} SELECT * FROM old_{table} WHERE user=? ORDER BY rowid",
                    (ids[0],),
                )
        else:
            _merge(db, cfg, ids)
    db.execute(
        """INSERT INTO reroll SELECT m.id,r.day,o.room,r.message FROM old_reroll r
           JOIN old_member o ON o.id=r.user
           JOIN member m ON m.adapter=o.adapter AND m.bot=o.bot AND m.actor=o.actor"""
    )


def prepare(db: sqlite3.Connection, path: Path, cfg: Config) -> None:
    """Run inside the same BEGIN IMMEDIATE as item backfill, including all DDL."""
    legacy = any(row["name"] == "room" for row in db.execute("PRAGMA table_info(member)"))
    if legacy:
        _backup(path)
        db.execute(_TABLES["visit_items"])  # Absent in v1.0.x.
        for name in _TABLES:
            db.execute(f"ALTER TABLE {name} RENAME TO old_{name}")
    for ddl in _TABLES.values():
        db.execute(ddl)
    if legacy:
        _import_groups(db, cfg)
        for name in reversed(_TABLES):
            db.execute(f"DROP TABLE old_{name}")
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise sqlite3.IntegrityError("合并后的签到数据库关联检查失败")
    # Import old rows in their original column order first. All pre-1.3 changes were free.
    if not any(row["name"] == "spent" for row in db.execute("PRAGMA table_info(visit_items)")):
        db.execute(
            """ALTER TABLE visit_items ADD COLUMN spent INTEGER NOT NULL DEFAULT 0
               CHECK(spent BETWEEN 0 AND 100)"""
        )
    db.execute("CREATE INDEX IF NOT EXISTS stamp_day ON stamp(user,day)")
    _backfill(db, cfg)
