from pathlib import Path

from pydantic import BaseModel, Field


class Config(BaseModel):
    yuki_sign_db: Path | None = None
    yuki_sign_extra_days: bool = False
    yuki_sign_bare: bool = True
    yuki_sign_reroll: bool = True
    yuki_sign_redraw: bool = True
    yuki_sign_hearts: int = Field(default=1, ge=0, le=100000)
    yuki_sign_inspiration: int = Field(default=5, ge=0, le=100000)
    yuki_sign_candy_base: tuple[int, int] = (5, 15)
    yuki_sign_candy_streak_cap: int = Field(default=30, ge=0, le=100000)
    yuki_sign_candy_daily: int = Field(default=10, ge=0, le=100000)
    yuki_sign_energy: int = Field(default=30, ge=0, le=100)
    yuki_sign_snow_stamp: int = Field(default=1, ge=0, le=100000)
    yuki_sign_snow_collection: int = Field(default=5, ge=0, le=100000)
    yuki_sign_weights: tuple[int, int, int, int, int, int] = (5, 15, 30, 28, 20, 2)

    def check(self) -> None:
        if min(self.yuki_sign_weights) < 0 or not any(self.yuki_sign_weights):
            raise ValueError("YUKI_SIGN_WEIGHTS 需要六个非负权重，至少一项大于零")
        low, high = self.yuki_sign_candy_base
        if not 0 <= low <= high <= 100000:
            raise ValueError("YUKI_SIGN_CANDY_BASE 需要从小到大的两个整数，范围为 0 至 100000")
