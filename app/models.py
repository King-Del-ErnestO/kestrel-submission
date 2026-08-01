from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

# JSON works on Postgres + SQLite; on Postgres this maps cleanly for the take-home.
# Prefer JSONB in production Postgres via migration if you need GIN indexes.


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    store_code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255))
    banner: Mapped[str] = mapped_column(String(128), default="")
    city: Mapped[str] = mapped_column(String(128), default="")
    state: Mapped[str] = mapped_column(String(32), default="")

    audits: Mapped[list["ShelfAudit"]] = relationship(back_populates="account")


class SkuReference(Base):
    """Brand's expected SKU catalog for matching + OOS detection."""

    __tablename__ = "sku_references"

    id: Mapped[int] = mapped_column(primary_key=True)
    sku_code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    brand: Mapped[str] = mapped_column(String(128))
    product_name: Mapped[str] = mapped_column(String(255))
    size: Mapped[str] = mapped_column(String(64), default="")
    category: Mapped[str] = mapped_column(String(128), default="snack")
    is_ours: Mapped[bool] = mapped_column(default=True)


class VisitSession(Base):
    """Holds partial state across interrupted multi-zone captures."""

    __tablename__ = "visit_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="in_progress")  # in_progress | completed | interrupted
    agent_state: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    guidance: Mapped[list[Any]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    account: Mapped[Account | None] = relationship()
    clips: Mapped[list["CaptureClip"]] = relationship(back_populates="session")
    audit: Mapped["ShelfAudit | None"] = relationship(back_populates="session", uselist=False)


class CaptureClip(Base):
    __tablename__ = "capture_clips"

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("visit_sessions.id"))
    zone: Mapped[str] = mapped_column(String(64))  # aisle | endcap | cooler | back_stock
    video_path: Mapped[str] = mapped_column(Text)
    frame_paths: Mapped[list[Any]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    session: Mapped[VisitSession] = relationship(back_populates="clips")


class ShelfAudit(Base):
    __tablename__ = "shelf_audits"

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("visit_sessions.id"), unique=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    record: Mapped[dict[str, Any]] = mapped_column(JSON)
    source_video_paths: Mapped[list[Any]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    session: Mapped[VisitSession] = relationship(back_populates="audit")
    account: Mapped[Account] = relationship(back_populates="audits")