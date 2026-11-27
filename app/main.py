"""FastAPI 入口与路由。"""

from __future__ import annotations

from typing import Any

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app import services
from app.database import SessionLocal, init_db
from app.schemas import (
    EndCreate,
    EndOut,
    MeasurementCorrection,
    MessageOut,
    ReviewCreate,
    ReviewOut,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="冰壶单局复核 API",
    version="1.0.0",
    description=(
        "录入一局的原比分与营垒内壶的测距闭区间；校验原分可重现，"
        "并对指定争议壶给出移除后可能比分、改分见证距离与确认/退回结论。"
    ),
    lifespan=lifespan,
)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@app.exception_handler(services.ServiceError)
async def service_error_handler(
    request: Request, exc: services.ServiceError
) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.post(
    "/ends",
    response_model=EndOut,
    status_code=201,
    responses={422: {"model": MessageOut}},
    summary="录入一局（原分无法重现则整单退回 422）",
)
def create_end(payload: EndCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    end = services.create_end(db, payload)
    return services.end_detail(db, end.id)


@app.get("/ends/{end_id}", response_model=EndOut, summary="查询该局与原分重现测距")
def get_end(end_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    return services.end_detail(db, end_id)


@app.patch(
    "/ends/{end_id}/measurements",
    response_model=EndOut,
    summary="更正测距并升版本；挂起的旧版移除请求自动退回",
)
def correct_measurements(
    end_id: int,
    payload: MeasurementCorrection,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    end = services.correct_measurements(db, end_id, payload)
    return services.end_detail(db, end.id)


@app.post(
    "/ends/{end_id}/removal-reviews",
    response_model=ReviewOut,
    status_code=201,
    summary="对争议壶提交移除复核，返回所有可能比分与改分见证",
)
def create_review(
    end_id: int, payload: ReviewCreate, db: Session = Depends(get_db)
) -> dict[str, Any]:
    review = services.create_review(db, end_id, payload.disputed_stone_no)
    return services.review_detail(db, review.id)


@app.get(
    "/removal-reviews/{review_id}",
    response_model=ReviewOut,
    summary="查询移除请求；若测距已更新，附当前版本的新结论",
)
def get_review(review_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    return services.review_detail(db, review_id)


@app.post(
    "/removal-reviews/{review_id}/confirm",
    response_model=ReviewOut,
    summary="确认移除（仅当全部可能比分都等于原分）；旧版请求退回",
)
def confirm_review(
    review_id: int, db: Session = Depends(get_db)
) -> dict[str, Any]:
    return services.confirm_review(db, review_id)


@app.get("/health", summary="健康检查")
def health() -> dict[str, str]:
    return {"status": "ok"}
