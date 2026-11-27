"""SQLAlchemy 持久层（SQLite）。"""

from __future__ import annotations

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    mapped_column,
    relationship,
    sessionmaker,
)

from app.config import DATABASE_URL

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
    future=True,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, future=True)


class Base(DeclarativeBase):
    pass


class EndRecord(Base):
    """一局冰壶：原比分 + 当前测距版本。"""

    __tablename__ = "ends"

    id: Mapped[int] = mapped_column(primary_key=True)
    original_red: Mapped[int] = mapped_column(Integer, nullable=False)
    original_yellow: Mapped[int] = mapped_column(Integer, nullable=False)
    measurement_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    stones: Mapped[list["StoneRecord"]] = relationship(
        back_populates="end",
        cascade="all, delete-orphan",
        order_by="StoneRecord.id",
    )
    reviews: Mapped[list["ReviewRecord"]] = relationship(
        back_populates="end", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint("original_red >= 0 AND original_yellow >= 0"),
        CheckConstraint(
            "original_red = 0 OR original_yellow = 0",
            name="ck_ends_one_side_zero",
        ),
    )


class StoneRecord(Base):
    """营垒内一枚壶的测距闭区间（随测距版本整体更新）。"""

    __tablename__ = "stones"

    id: Mapped[int] = mapped_column(primary_key=True)
    end_id: Mapped[int] = mapped_column(
        ForeignKey("ends.id", ondelete="CASCADE"), index=True
    )
    stone_no: Mapped[str] = mapped_column(String(32), nullable=False)
    color: Mapped[str] = mapped_column(String(8), nullable=False)
    lower_mm: Mapped[int] = mapped_column(Integer, nullable=False)
    upper_mm: Mapped[int] = mapped_column(Integer, nullable=False)

    end: Mapped[EndRecord] = relationship(back_populates="stones")

    __table_args__ = (
        CheckConstraint("color IN ('red', 'yellow')"),
        CheckConstraint("lower_mm >= 0 AND upper_mm >= lower_mm"),
    )


class ReviewRecord(Base):
    """针对一枚争议壶的移除复核请求。"""

    __tablename__ = "reviews"

    id: Mapped[int] = mapped_column(primary_key=True)
    end_id: Mapped[int] = mapped_column(
        ForeignKey("ends.id", ondelete="CASCADE"), index=True
    )
    disputed_stone_no: Mapped[str] = mapped_column(String(32), nullable=False)
    requested_version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="PENDING", nullable=False)
    # 提交时基于 requested_version 计算的结论快照（JSON 文本）
    conclusion: Mapped[dict] = mapped_column(JSON, nullable=False)
    decided_at: Mapped[str | None] = mapped_column(Text, nullable=True)

    end: Mapped[EndRecord] = relationship(back_populates="reviews")

    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'CONFIRMED', 'REJECTED', 'STALE')"
        ),
    )


def init_db() -> None:
    Base.metadata.create_all(engine)
