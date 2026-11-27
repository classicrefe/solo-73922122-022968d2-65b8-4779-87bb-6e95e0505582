"""业务服务层：把计分引擎、测距版本与复核流程串起来。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import scoring
from app.database import EndRecord, ReviewRecord, StoneRecord
from app.schemas import EndCreate, MeasurementCorrection


class ServiceError(Exception):
    """带 HTTP 状态码的业务错误。"""

    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(detail)


def _to_stones(records: list[StoneRecord]) -> list[scoring.Stone]:
    return [
        scoring.Stone(
            id=r.stone_no,
            color=r.color,
            lower=r.lower_mm,
            upper=r.upper_mm,
        )
        for r in records
    ]


def _score_out(t: tuple[int, int]) -> dict:
    return {"red": t[0], "yellow": t[1]}


def compute_conclusion(
    stones: list[scoring.Stone],
    original: tuple[int, int],
    disputed_no: str,
    version: int,
) -> dict:
    """计算某版本下移除争议壶的完整复核结论。"""
    original_feasible = scoring.find_feasible(stones, original)
    if original_feasible is None:
        # 正常流程中创建/更正环节已拦截，这里仍给出防御性结论
        return {
            "measurement_version": version,
            "disputed_stone_no": disputed_no,
            "original_score": _score_out(original),
            "original_reproducible": False,
            "original_witness_distances_mm": None,
            "possible_scores_after_removal": [],
            "can_change_score": False,
            "change_witness": None,
            "all_equal_original": False,
            "confirmation_allowed": False,
        }

    # 只在“能重现原分的完整测距”上移除争议壶：其余壶距离照用，
    # 因此重叠区间下不会再把无法重现原分的赋值误报为改分可能。
    outcomes = scoring.enumerate_removal_outcomes(
        stones, disputed_no, original
    )
    possible = [_score_out(sc) for sc, _ in outcomes]
    change = next(
        (
            {
                "score": _score_out(sc),
                # 见证包含争议壶：保留全部壶可复算原分，删去争议壶即得新分
                "witness_distances_mm": assignment.distances,
            }
            for sc, assignment in outcomes
            if sc != original
        ),
        None,
    )
    # 原分可重现时至少存在一组完整赋值，移除后比分集合必非空；
    # 空集合只作为防御，按不可确认处理。
    all_equal = bool(outcomes) and all(
        sc == original for sc, _ in outcomes
    )

    return {
        "measurement_version": version,
        "disputed_stone_no": disputed_no,
        "original_score": _score_out(original),
        "original_reproducible": True,
        "original_witness_distances_mm": original_feasible.distances,
        "possible_scores_after_removal": possible,
        "can_change_score": change is not None,
        "change_witness": change,
        "all_equal_original": all_equal,
        # 只有全部可能比分都等于原分，裁判才能确认移除
        "confirmation_allowed": all_equal,
    }


def create_end(db: Session, payload: EndCreate) -> EndRecord:
    stones = [
        scoring.Stone(s.stone_no, s.color, s.lower_mm, s.upper_mm)
        for s in payload.stones
    ]
    target = (payload.original_red, payload.original_yellow)
    feasible = scoring.find_feasible(stones, target)
    if feasible is None:
        raise ServiceError(
            422,
            "整单退回：当前测距闭区间不存在任何整数距离组合能重现原比分",
        )

    end = EndRecord(
        original_red=payload.original_red,
        original_yellow=payload.original_yellow,
        measurement_version=1,
    )
    db.add(end)
    db.flush()
    for s in payload.stones:
        db.add(
            StoneRecord(
                end_id=end.id,
                stone_no=s.stone_no,
                color=s.color,
                lower_mm=s.lower_mm,
                upper_mm=s.upper_mm,
            )
        )
    db.commit()
    db.refresh(end)
    return end


def get_end_or_404(db: Session, end_id: int) -> EndRecord:
    end = db.get(EndRecord, end_id)
    if end is None:
        raise ServiceError(404, f"该局 id={end_id} 不存在")
    return end


def end_detail(db: Session, end_id: int) -> dict:
    end = get_end_or_404(db, end_id)
    stones = _to_stones(end.stones)
    target = (end.original_red, end.original_yellow)
    feasible = scoring.find_feasible(stones, target)
    return {
        "id": end.id,
        "original_red": end.original_red,
        "original_yellow": end.original_yellow,
        "measurement_version": end.measurement_version,
        "stones": [
            {
                "stone_no": r.stone_no,
                "color": r.color,
                "lower_mm": r.lower_mm,
                "upper_mm": r.upper_mm,
            }
            for r in end.stones
        ],
        "original_reproducible": feasible is not None,
        "original_witness_distances_mm": (
            feasible.distances if feasible is not None else None
        ),
    }


def correct_measurements(
    db: Session, end_id: int, payload: MeasurementCorrection
) -> EndRecord:
    end = get_end_or_404(db, end_id)
    by_no = {r.stone_no: r for r in end.stones}
    unknown = [p.stone_no for p in payload.stones if p.stone_no not in by_no]
    if unknown:
        raise ServiceError(404, f"壶编号不存在：{', '.join(unknown)}")

    # 在内存中先应用更正，校验新区间并确认原分仍可重现
    new_intervals: dict[str, tuple[int, int]] = {
        no: (rec.lower_mm, rec.upper_mm) for no, rec in by_no.items()
    }
    for patch in payload.stones:
        lo, hi = new_intervals[patch.stone_no]
        lo = patch.lower_mm if patch.lower_mm is not None else lo
        hi = patch.upper_mm if patch.upper_mm is not None else hi
        if hi < lo:
            raise ServiceError(
                422,
                f"壶 {patch.stone_no} 更正后 upper_mm({hi}) < lower_mm({lo})",
            )
        new_intervals[patch.stone_no] = (lo, hi)

    candidate_stones = [
        scoring.Stone(no, rec.color, new_intervals[no][0], new_intervals[no][1])
        for no, rec in by_no.items()
    ]
    target = (end.original_red, end.original_yellow)
    if scoring.find_feasible(candidate_stones, target) is None:
        raise ServiceError(
            422, "更正被退回：新测距下不存在能重现原比分的距离组合"
        )

    # 落库并升版本
    for patch in payload.stones:
        rec = by_no[patch.stone_no]
        lo, hi = new_intervals[patch.stone_no]
        rec.lower_mm, rec.upper_mm = lo, hi
    end.measurement_version += 1

    # 所有挂起的旧版移除请求立即失效
    stale_reviews = db.scalars(
        select(ReviewRecord).where(
            ReviewRecord.end_id == end.id,
            ReviewRecord.status == "PENDING",
            ReviewRecord.requested_version < end.measurement_version,
        )
    ).all()
    for review in stale_reviews:
        review.status = "STALE"
        review.decided_at = datetime.now(timezone.utc).isoformat()

    db.commit()
    db.refresh(end)
    return end


def create_review(
    db: Session, end_id: int, disputed_no: str
) -> ReviewRecord:
    end = get_end_or_404(db, end_id)
    if not any(r.stone_no == disputed_no for r in end.stones):
        raise ServiceError(
            404, f"争议壶 {disputed_no} 不在该局营垒壶清单中"
        )

    existing = db.scalars(
        select(ReviewRecord).where(
            ReviewRecord.end_id == end_id,
            ReviewRecord.disputed_stone_no == disputed_no,
            ReviewRecord.status == "PENDING",
        )
    ).first()
    if existing is not None:
        raise ServiceError(
            409, f"该争议壶已有挂起的移除请求 id={existing.id}"
        )

    stones = _to_stones(end.stones)
    target = (end.original_red, end.original_yellow)
    if scoring.find_feasible(stones, target) is None:
        raise ServiceError(
            422, "当前测距无法重现原比分，不能提交移除请求"
        )

    conclusion = compute_conclusion(
        stones, target, disputed_no, end.measurement_version
    )
    review = ReviewRecord(
        end_id=end.id,
        disputed_stone_no=disputed_no,
        requested_version=end.measurement_version,
        status="PENDING",
        conclusion=conclusion,
    )
    db.add(review)
    db.commit()
    db.refresh(review)
    return review


def _refresh_latest_conclusion(
    db: Session, end: EndRecord, review: ReviewRecord
) -> Optional[dict]:
    stones = _to_stones(end.stones)
    target = (end.original_red, end.original_yellow)
    if scoring.find_feasible(stones, target) is None:
        return None
    return compute_conclusion(
        stones, target, review.disputed_stone_no, end.measurement_version
    )


def review_detail(db: Session, review_id: int) -> dict:
    review = db.get(ReviewRecord, review_id)
    if review is None:
        raise ServiceError(404, f"移除请求 id={review_id} 不存在")
    end = get_end_or_404(db, review.end_id)
    latest = None
    if review.requested_version != end.measurement_version:
        # 过期请求：历史快照 conclusion 原样保留，另附现版修正结论
        latest = _refresh_latest_conclusion(db, end, review)
    elif review.status == "PENDING":
        # 同版待确认请求：修复前入库的结论可能是旧引擎的错误快照，
        # 查询即用修正后的引擎重算，并把修正结论持久化（仅 PENDING 可改）。
        corrected = _refresh_latest_conclusion(db, end, review)
        if corrected is not None:
            review.conclusion = corrected
            db.commit()
            db.refresh(review)
    return {
        "id": review.id,
        "end_id": review.end_id,
        "disputed_stone_no": review.disputed_stone_no,
        "requested_version": review.requested_version,
        "current_version": end.measurement_version,
        "status": review.status,
        "conclusion": review.conclusion,
        "latest_conclusion": latest,
    }


def confirm_review(db: Session, review_id: int) -> dict:
    review = db.get(ReviewRecord, review_id)
    if review is None:
        raise ServiceError(404, f"移除请求 id={review_id} 不存在")
    end = get_end_or_404(db, review.end_id)

    if review.status == "CONFIRMED":
        raise ServiceError(409, "该移除请求已确认，不能重复操作")
    if review.status in ("REJECTED", "STALE"):
        raise ServiceError(
            409,
            f"该移除请求状态为 {review.status}（测距已更正，按旧版提交的请求"
            "须退回）；请按当前测距版本重新提交，旧请求的新结论见 GET 接口",
        )

    # 待确认期间测距被更正：按旧版提交的请求退回
    if review.requested_version != end.measurement_version:
        review.status = "STALE"
        review.decided_at = datetime.now(timezone.utc).isoformat()
        db.commit()
        raise ServiceError(
            409,
            "测距已更新到新版本，按旧版提交的移除请求退回；"
            "可在 GET 接口的 latest_conclusion 中查询新结论",
        )

    # 版本一致，重新按当前测距核算，确保结论不是历史脏数据
    stones = _to_stones(end.stones)
    target = (end.original_red, end.original_yellow)
    conclusion = compute_conclusion(
        stones, target, review.disputed_stone_no, end.measurement_version
    )
    if not conclusion["confirmation_allowed"]:
        review.status = "REJECTED"
        review.decided_at = datetime.now(timezone.utc).isoformat()
        review.conclusion = conclusion
        db.commit()
        raise ServiceError(
            409,
            "确认被拒：存在能改分的距离组合，不能按当前测距版本确认移除",
        )

    review.status = "CONFIRMED"
    review.decided_at = datetime.now(timezone.utc).isoformat()
    review.conclusion = conclusion
    db.commit()
    db.refresh(review)
    return review_detail(db, review_id)
