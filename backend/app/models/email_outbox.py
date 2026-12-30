"""Email work is committed alongside a decision alert or digest."""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, TZDateTime, UUIDType


class EmailOutbox(Base):
    __tablename__ = "email_outbox"
    __table_args__ = (Index("ix_email_outbox_due", "status", "available_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUIDType, primary_key=True, default=uuid.uuid4)
    key: Mapped[str] = mapped_column(String(200), unique=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUIDType, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    event_id: Mapped[uuid.UUID | None] = mapped_column(UUIDType, ForeignKey("monitoring_events.id", ondelete="CASCADE"))
    digest_id: Mapped[uuid.UUID | None] = mapped_column(UUIDType, ForeignKey("digests.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True).with_variant(TZDateTime(), "sqlite"))
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True).with_variant(TZDateTime(), "sqlite"))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True).with_variant(TZDateTime(), "sqlite"))
