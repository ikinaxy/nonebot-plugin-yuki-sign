"""One short SQLite transaction per request, run off the NoneBot event loop."""

import sqlite3
import time
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from threading import Lock
from typing import NamedTuple

from . import awards, cards
from .config import Config


class Scope(NamedTuple):
    adapter: str
    bot: str
    group: str
    member: str


class Reply(NamedTuple):
    text: str
    image: bytes | None = None
    image_caption: str = ""


_INIT_LOCK = Lock()
_SCHEMA = """
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS member(
  id INTEGER PRIMARY KEY, adapter TEXT NOT NULL, bot TEXT NOT NULL,
  room TEXT NOT NULL, actor TEXT NOT NULL,
  total INTEGER NOT NULL DEFAULT 0, streak INTEGER NOT NULL DEFAULT 0,
  longest INTEGER NOT NULL DEFAULT 0, hearts INTEGER NOT NULL DEFAULT 0,
  inspiration INTEGER NOT NULL DEFAULT 0, last_day TEXT,
  UNIQUE(adapter,bot,room,actor)
);
CREATE TABLE IF NOT EXISTS visit(
  user INTEGER NOT NULL REFERENCES member(id), day TEXT NOT NULL,
  card TEXT NOT NULL, song INTEGER NOT NULL, streak INTEGER NOT NULL, total INTEGER NOT NULL,
  hearts INTEGER NOT NULL, inspiration INTEGER NOT NULL,
  PRIMARY KEY(user,day)
);
CREATE TABLE IF NOT EXISTS stamp(
  user INTEGER NOT NULL REFERENCES member(id), key TEXT NOT NULL, year INTEGER NOT NULL,
  day TEXT NOT NULL, again INTEGER NOT NULL, PRIMARY KEY(user,key,year)
);
CREATE INDEX IF NOT EXISTS stamp_day ON stamp(user,day);
CREATE TABLE IF NOT EXISTS reroll(
  user INTEGER NOT NULL, day TEXT NOT NULL, message TEXT NOT NULL,
  PRIMARY KEY(user,day,message), FOREIGN KEY(user,day) REFERENCES visit(user,day)
);
COMMIT;
"""


def _earned(db: sqlite3.Connection, uid: int) -> set[tuple[str, int]]:
    return {
        (row[0], row[1]) for row in db.execute("SELECT key,year FROM stamp WHERE user=?", (uid,))
    }


def _days(streak: int, total: int) -> str:
    return f"🔥 连续 {streak} 天　📅 累计 {total} 天"


def _rewards(row: sqlite3.Row, *, credited: bool = False) -> str:
    # Only the message that actually credited the account gets plus signs.
    sign = "+" if credited else ""
    return f"💜 爱心 {sign}{row['hearts']}　💡 灵感 {sign}{row['inspiration']}"


def _render(v: sqlite3.Row, status: str, new: list[awards.Award]) -> Reply:
    key, song = v["card"], v["song"]
    image = cards.jpeg(key, song)
    card = cards.CARDS[key]
    lines = [f"Yuki　{card['optional_line']}", f"♪ {cards.SONGS[song]['title']}"]
    if status == "reroll":
        lines.append("换了一首。今天的签，还是这一张。")
    else:
        if status == "review":
            lines.append(f"{v['day']} · 当日奖励已领")
        elif status == "repeat":
            lines.append("今天签过了，奖励已领。")
        lines.append(_days(v["streak"], v["total"]))
        lines.append(_rewards(v, credited=status == "new"))
    if new:
        lines.append("🏅 当日纪念" if status == "review" else "🏅 新章入册")
        lines.extend(a.caption() for a in new)
    return Reply("\n".join(lines), image, f"{card['fortune']} · {card['advice']}")


class Store:
    def __init__(self, path: Path, config: Config):
        config.check()
        self.path = path
        self.config = config
        self._ready = False

    def _prepare(self) -> None:
        if self._ready:
            return
        with _INIT_LOCK:
            if self._ready:
                return
            self.path.parent.mkdir(parents=True, exist_ok=True)
            deadline = time.monotonic() + 8
            delay = 0.01
            while True:
                try:
                    with closing(sqlite3.connect(self.path, timeout=0.5)) as db:
                        db.execute("PRAGMA journal_mode=WAL").fetchone()
                        db.executescript(_SCHEMA)
                    self._ready = True
                    return
                except sqlite3.OperationalError as exc:
                    # Concurrent processes switching to WAL can get SQLITE_BUSY immediately.
                    if "locked" not in str(exc).lower() or time.monotonic() >= deadline:
                        raise
                    time.sleep(delay)
                    delay = min(delay * 2, 0.25)

    def handle(
        self, scope: Scope, day: date, action: str, arg: str = "", message_id: str = ""
    ) -> Reply:
        self._prepare()
        writable = action in {"sign", "song"}
        with closing(sqlite3.connect(self.path, timeout=8)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if writable else "BEGIN")
            if action == "sign":
                db.execute(
                    "INSERT OR IGNORE INTO member(adapter,bot,room,actor) VALUES (?,?,?,?)", scope
                )
            user = db.execute(
                "SELECT * FROM member WHERE adapter=? AND bot=? AND room=? AND actor=?", scope
            ).fetchone()
            if action == "album":
                return Reply(
                    awards.album(
                        day,
                        user["total"] if user else 0,
                        _earned(db, user["id"]) if user else set(),
                        self.config.yuki_sign_extra_days,
                        arg,
                    )
                )
            if user is None:
                return Reply("……还没有记录。先签个到吧。")
            uid = user["id"]
            if action == "stats":
                active = user["last_day"] >= (day - timedelta(days=1)).isoformat()
                streak = user["streak"] if active else 0
                return Reply(
                    f"签到记录 · 本群\n{_days(streak, user['total'])}\n"
                    f"{_rewards(user)}\n🏆 最长 {user['longest']} 天\n最近签到　{user['last_day']}"
                )
            if action == "history":
                rows = db.execute(
                    "SELECT * FROM visit WHERE user=? ORDER BY day DESC LIMIT 7", (uid,)
                )
                lines = ["最近的七张签"]
                for row in rows:
                    lines.append(
                        f"{row['day']}　{cards.CARDS[row['card']]['fortune']} · {cards.SONGS[row['song']]['title']}"
                    )
                return Reply("\n".join([*lines, "签到回看 YYYY-MM-DD 可取回原图。"]))
            selected = day.isoformat()
            if action == "review" and arg:
                try:
                    requested = date.fromisoformat(arg)
                    if requested.isoformat() != arg or requested > day:
                        raise ValueError
                    selected = requested.isoformat()
                except ValueError:
                    return Reply("请填写今天或更早的日期，例如「签到回看 2026-01-27」。")
            key = (uid, selected)
            old = db.execute("SELECT * FROM visit WHERE user=? AND day=?", key).fetchone()
            if action == "review":
                if old is None:
                    return Reply("那一页是空的。回看不能补签。")
                items = db.execute(
                    "SELECT key,year,again FROM stamp WHERE user=? AND day=? ORDER BY rowid", key
                )
                return _render(old, "review", [awards.Award(*r) for r in items])
            if action == "song":
                if not self.config.yuki_sign_reroll:
                    return Reply("换歌功能已关闭。")
                if old is None:
                    return Reply("今天还没签到。先抽一张签吧。")
                if message_id:
                    inserted = db.execute(
                        "INSERT OR IGNORE INTO reroll VALUES(?,?,?)", (*key, message_id)
                    )
                    if inserted.rowcount == 0:
                        return _render(old, "reroll", [])
                new_song = cards.pick_song(old["song"])
                db.execute("UPDATE visit SET song=? WHERE user=? AND day=?", (new_song, *key))
                changed = db.execute("SELECT * FROM visit WHERE user=? AND day=?", key).fetchone()
                return _render(changed, "reroll", [])
            if action != "sign":
                raise ValueError("Unknown action")
            if old:
                return _render(old, "repeat", [])
            if user["last_day"] and user["last_day"] > selected:
                return Reply("日期已切换，未补签。请重新发送签到。")
            return self._sign(db, user, day)

    def _sign(self, db: sqlite3.Connection, user: sqlite3.Row, day: date) -> Reply:
        uid = user["id"]
        previous = db.execute(
            "SELECT song FROM visit WHERE user=? ORDER BY day DESC LIMIT 1", (uid,)
        ).fetchone()
        card = cards.pick_card(self.config.yuki_sign_weights)
        song = cards.pick_song(previous[0] if previous else None)
        consecutive = user["last_day"] == (day - timedelta(days=1)).isoformat()
        streak = user["streak"] + 1 if consecutive else 1
        total = user["total"] + 1
        hearts = self.config.yuki_sign_hearts
        inspiration = self.config.yuki_sign_inspiration
        stamp = day.isoformat()
        db.execute(
            "INSERT INTO visit VALUES (?,?,?,?,?,?,?,?)",
            (uid, stamp, card, song, streak, total, hearts, inspiration),
        )
        db.execute(
            """UPDATE member SET total=?, streak=?, longest=max(longest,?),
            hearts=hearts+?, inspiration=inspiration+?, last_day=? WHERE id=?""",
            (total, streak, streak, hearts, inspiration, stamp, uid),
        )
        new = awards.unlock(day, total, _earned(db, uid), self.config.yuki_sign_extra_days)
        db.executemany(
            "INSERT INTO stamp VALUES(?,?,?,?,?)",
            [(uid, a.key, a.year, stamp, a.again) for a in new],
        )
        record = db.execute("SELECT * FROM visit WHERE user=? AND day=?", (uid, stamp)).fetchone()
        # A missing card raises before commit so neither a visit nor a reward is lost.
        return _render(record, "new", new)
