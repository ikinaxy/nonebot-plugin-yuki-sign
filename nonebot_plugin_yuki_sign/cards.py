"""Read preprinted cards without decoding, drawing or holding a large cache."""

import json
import random
from pathlib import Path

DATA = Path(__file__).with_name("data")
_catalog = json.loads((DATA / "catalog.json").read_text(encoding="utf-8"))
CARDS = _catalog["cards"]
SONGS = {s["id"]: s for s in _catalog["songs"]}
STYLES = ("chibi", "winter", "watercolor", "aquarium")


def pick_card(weights: tuple[int, ...], previous: str | None = None) -> str:
    rank = random.choices(range(1, 7), weights=weights, k=1)[0]
    # Keep the rank distribution intact, even when only one rank has nonzero weight.
    choices = [f"{style}-{rank}" for style in STYLES]
    return random.choice([key for key in choices if key != previous])


def pick_song(previous: int | None) -> int:
    return random.choice([key for key in SONGS if key != previous])


def jpeg(card: str, song: int) -> bytes:
    try:
        entry = CARDS[card]
        ranges = (entry["header"], entry["tails"][str(song)])
    except KeyError as error:
        raise OSError("找不到已保存的卡片或歌曲") from error
    parts = []
    with (DATA / "prints.bin").open("rb") as images:
        for offset, size in ranges:
            images.seek(offset)
            part = images.read(size)
            if len(part) != size:
                raise OSError("签卡资源不完整")
            parts.append(part)
    return b"".join(parts)
