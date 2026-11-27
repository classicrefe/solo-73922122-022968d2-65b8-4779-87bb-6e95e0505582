"""Pydantic 请求/响应模型与输入校验。"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

from app.scoring import COLORS

Color = Literal["red", "yellow"]
MAX_STONES = 8


class StoneIn(BaseModel):
    stone_no: str = Field(..., min_length=1, max_length=32, description="壶编号")
    color: Color
    lower_mm: int = Field(..., ge=0, description="到圆心距离下界（整数毫米，含）")
    upper_mm: int = Field(..., ge=0, description="到圆心距离上界（整数毫米，含）")

    @model_validator(mode="after")
    def _check_interval(self) -> "StoneIn":
        if self.upper_mm < self.lower_mm:
            raise ValueError("upper_mm 不能小于 lower_mm")
        return self


class EndCreate(BaseModel):
    original_red: int = Field(..., ge=0, description="原比分：红队得分")
    original_yellow: int = Field(..., ge=0, description="原比分：黄队得分")
    stones: list[StoneIn] = Field(..., max_length=MAX_STONES)

    @model_validator(mode="after")
    def _check_shape(self) -> "EndCreate":
        if self.original_red > 0 and self.original_yellow > 0:
            raise ValueError(" curling 规则下比分不能两队同时为正")
        nos = [s.stone_no for s in self.stones]
        if len(set(nos)) != len(nos):
            raise ValueError("壶编号必须唯一")
        for s in self.stones:
            if s.color not in COLORS:
                raise ValueError("color 只能是 red 或 yellow")
        return self


class StonePatch(BaseModel):
    lower_mm: Optional[int] = Field(None, ge=0)
    upper_mm: Optional[int] = Field(None, ge=0)


class MeasurementCorrection(BaseModel):
    """更正测距：按壶编号给新的闭区间（只传需要改的壶）。"""

    stones: list[StonePatchWithNo] = Field(..., min_length=1)


class StonePatchWithNo(StonePatch):
    stone_no: str = Field(..., min_length=1, max_length=32)

    @model_validator(mode="after")
    def _require_one(self) -> "StonePatchWithNo":
        if self.lower_mm is None and self.upper_mm is None:
            raise ValueError("每枚壶至少要提供 lower_mm 或 upper_mm 之一")
        return self


class ReviewCreate(BaseModel):
    disputed_stone_no: str = Field(..., min_length=1, max_length=32)


class ScoreOut(BaseModel):
    red: int
    yellow: int


class StoneOut(BaseModel):
    stone_no: str
    color: Color
    lower_mm: int
    upper_mm: int


class WitnessOut(BaseModel):
    """一组可重现指定比分的具体测距。"""

    score: ScoreOut
    distances_mm: dict[str, int]


class RemovalOutcomeOut(BaseModel):
    score: ScoreOut
    witness_distances_mm: dict[str, int]


class ReviewConclusionOut(BaseModel):
    measurement_version: int
    disputed_stone_no: str
    original_score: ScoreOut
    original_reproducible: bool
    original_witness_distances_mm: Optional[dict[str, int]]
    possible_scores_after_removal: list[ScoreOut]
    can_change_score: bool
    change_witness: Optional[RemovalOutcomeOut]
    all_equal_original: bool
    confirmation_allowed: bool


class EndOut(BaseModel):
    id: int
    original_red: int
    original_yellow: int
    measurement_version: int
    stones: list[StoneOut]
    original_reproducible: bool
    original_witness_distances_mm: Optional[dict[str, int]]


class ReviewOut(BaseModel):
    id: int
    end_id: int
    disputed_stone_no: str
    requested_version: int
    current_version: int
    status: str
    conclusion: ReviewConclusionOut
    latest_conclusion: Optional[ReviewConclusionOut] = None


class MessageOut(BaseModel):
    detail: str
