"""Beijing civil dates. Annual stamps carry a year, permanent stamps use zero."""

import json
from datetime import date, timedelta
from functools import lru_cache
from typing import NamedTuple

from lunar_python import Lunar, Solar

from .cards import DATA

_book = json.loads((DATA / "awards.json").read_text(encoding="utf-8"))
ANNUAL = _book["annual"]
MILESTONES = _book["milestones"]
SETS = _book["collections"]
ALL = {item["key"]: item for item in ANNUAL + MILESTONES + SETS}
EXTRAS = {a["key"] for a in ANNUAL if "可选" in a["group"]}
HOLIDAYS = {a["key"] for a in ANNUAL if a["group"] == "全民节日"}
UNITS = dict(
    zip(
        ("leo", "mmj", "vbs", "wxs", "nightcord", "vs"),
        (
            "Leo/need",
            "MORE MORE JUMP!",
            "Vivid BAD SQUAD",
            "Wonderlands×Showtime",
            "25时",
            "虚拟歌手",
        ),
        strict=True,
    )
)
MEMBERS = {k: {a["key"] for a in ANNUAL if a["group"] == u} for k, u in UNITS.items()}
CAST = set().union(*MEMBERS.values())
MAFUYU = next(a["key"] for a in ANNUAL if a["who"] == "朝比奈真冬")


class Award(NamedTuple):
    key: str
    year: int
    again: bool

    def caption(self) -> str:
        item = ALL[self.key]
        line = item["again" if self.again else "first"] if self.year else item["line"]
        return f"「{item['name']}」{line}"


@lru_cache(maxsize=16)
def calendar(year: int) -> dict[str, tuple[date, date]]:
    def lunar(month: int, day: int) -> date:
        return date.fromisoformat(Lunar.fromYmd(year, month, day).getSolar().toYmd())

    jan1 = lunar(1, 1)
    qingming = Solar.fromYmd(year, 5, 1).getLunar().getJieQiTable()["清明"]
    moving = {
        "清明节": date.fromisoformat(qingming.toYmd()),
        "端午节": lunar(5, 5),
        "中秋节": lunar(8, 15),
    }
    windows = {}
    for item in ANNUAL:
        key, who = item["key"], item["who"]
        if who == "春节":
            windows[key] = (jan1 - timedelta(days=1), jan1 + timedelta(days=2))
        elif who in moving:
            windows[key] = (moving[who], moving[who])
        else:
            windows[key] = (
                date.fromisoformat(f"{year}-{item['start']}"),
                date.fromisoformat(f"{year}-{item['end']}"),
            )
    return windows


def available(day: date, extra: bool) -> list[str]:
    return [
        k
        for k, (start, end) in calendar(day.year).items()
        if start <= day <= end and (extra or k not in EXTRAS)
    ]


def progress(owned: set[tuple[str, int]], year: int) -> dict[str, tuple[int, int]]:
    keys = {k for k, _ in owned}
    groups = {**MEMBERS, "cast": CAST}
    birthdays = sum(1 for k, _ in owned if k == MAFUYU)
    return {
        **{k: (len(g & keys), len(g)) for k, g in groups.items()},
        "seven": (sum((k, year) in owned for k in HOLIDAYS), 7),
        "two": (min(2, birthdays), 2),
        "three": (min(3, birthdays), 3),
    }


def unlock(day: date, total: int, owned: set[tuple[str, int]], extra: bool) -> list[Award]:
    active = available(day, extra)
    seen = {k for k, y in owned if 0 < y < day.year}
    new = [Award(k, day.year, k in seen) for k in active if (k, day.year) not in owned]
    new.extend(
        Award(i["key"], 0, False)
        for i in MILESTONES
        if total >= i["days"] and (i["key"], 0) not in owned
    )
    after = owned | {(a.key, a.year) for a in new}
    targets = progress(after, day.year)
    earned = {k for k, (count, limit) in targets.items() if count >= limit}
    # Coincidence depends on calendar windows even if a multi-day stamp was claimed earlier.
    today = {ALL[k]["who"] for k in active}
    if {"春节", "朝比奈真冬"} <= today:
        earned.add("lantern")
    if {"中秋节", "国庆节"} <= today:
        earned.add("moon")
    new.extend(
        Award(c["key"], 0, False) for c in SETS if c["key"] in earned and (c["key"], 0) not in owned
    )
    return new


def album(day: date, total: int, owned: set[tuple[str, int]], extra: bool, section: str) -> str:
    if section == "累计":
        return (
            "累计签到 · "
            + str(total)
            + " 天\n"
            + "\n".join(
                f"{'✓' if (m['key'], 0) in owned else '○'} {m['days']} 天　{m['name']}"
                for m in MILESTONES
            )
        )
    if section == "收藏":
        counts = progress(owned, day.year)
        lines = ["特别收藏 · 七枚书签按当年计算"]
        for c in SETS:
            k = c["key"]
            if (k, 0) in owned:
                lines.append("✓ " + c["name"])
            else:
                hint = "/".join(map(str, counts[k])) if k in counts else "待遇见"
                lines.append(f"○ {c['name']}　{hint} · {c['condition']}")
        return "\n".join(lines)
    if section.isdecimal() and len(section) == 4:
        y = int(section)
        names = [f"{a['who']} · {a['name']}" for a in ANNUAL if (a["key"], y) in owned]
        return f"{y} 年的纪念章 · {len(names)} 枚\n" + ("\n".join(names) or "这一页还是空的。")
    if section:
        for key, item in ALL.items():
            if section in (item["name"], item.get("who")):
                years = sorted(y for k, y in owned if k == key)
                if not years:
                    return f"「{item['name']}」还未获得。"
                if years == [0]:
                    return Award(key, 0, False).caption()
                lines = [f"「{item['name']}」" + "、".join(map(str, years)) + " 年", item["first"]]
                if len(years) > 1:
                    lines.append("再遇　" + item["again"])
                return "\n".join(lines)
        return "可查看「成就 年份」「成就 累计」「成就 收藏」或「成就 章名」。"
    due = next((m for m in MILESTONES if m["days"] > total), None)
    annual = sum(y > 0 for k, y in owned)
    lines = [
        f"真冬的纪念册 · 累计 {total} 天",
        f"历年纪念章 {annual} 枚　永久成就 {len(owned) - annual}/{len(SETS) + len(MILESTONES)}",
    ]
    if due:
        lines.append(f"再签 {due['days'] - total} 天，解锁「{due['name']}」。")
    else:
        lines.append("累计章已集齐。")
    month = []
    for k, (start, end) in sorted(calendar(day.year).items(), key=lambda x: x[1][0]):
        if not start.month <= day.month <= end.month:
            continue
        if (k, day.year) in owned or (not extra and k in EXTRAS):
            continue
        if start.month != end.month:
            when = f"{start.month}月{start.day}日–{end.month}月{end.day}日"
        else:
            when = f"{start.day}日" if start == end else f"{start.day}–{end.day}日"
        month.append(f"{when} {ALL[k]['who']}" + ("（已过）" if end < day else ""))
    lines.extend(["本月未收录　" + (" · ".join(month) or "无"), "成就 累计 / 收藏 / 年份 / 章名"])
    return "\n".join(lines)
