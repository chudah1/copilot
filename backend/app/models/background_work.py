"""Durable work references only: no credentials, prompts or user-authored content."""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, TZDateTime, UUIDType


class BackgroundWork(Base):
    __tablename__ = "background_work"
    __table_args__ = (Index("ix_background_work_due", "status", "available_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUIDType, primary_key=True, default=uuid.uuid4)
    key: Mapped[str | None] = mapped_column(String(240), unique=True)
    kind: Mapped[str] = mapped_column(String(24))
    user_id: Mapped[uuid.UUID] = mapped_column(UUIDType, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    holding_id: Mapped[uuid.UUID | None] = mapped_column(UUIDType, ForeignKey("holdings.id", ondelete="CASCADE"))
    thesis_id: Mapped[uuid.UUID | None] = mapped_column(UUIDType, ForeignKey("theses.id", ondelete="CASCADE"))
    revision: Mapped[datetime | None] = mapped_column(DateTime(timezone=True).with_variant(TZDateTime(), "sqlite"))
    period: Mapped[str | None] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True).with_variant(TZDateTime(), "sqlite"))
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True).with_variant(TZDateTime(), "sqlite"))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    token: Mapped[str | None] = mapped_column(String(32))
