import uuid
from datetime import datetime

from sqlalchemy import String, DateTime, JSON, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.database import Base, TZDateTime, UUIDType


class GoogleIdentity(Base):
    __tablename__ = "google_identities"

    subject: Mapped[str] = mapped_column(String(255), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUIDType, ForeignKey("users.id", ondelete="CASCADE"), unique=True)


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUIDType, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    preferences: Mapped[dict] = mapped_column(
        JSON,
        default=lambda: {
            "digest_frequency": "weekly",
            "notification_sensitivity": "all",
            "portfolio_currency": "GBP",
        },
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    onboarding_completed_at: Mapped[datetime | None] = mapped_column(
        TZDateTime(), nullable=True, default=None
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    # One operational timestamp to suppress reminders; no browsing history.
    last_foreground_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)

    broker_connections = relationship("BrokerConnection", back_populates="user")
    holdings = relationship("Holding", back_populates="user")
    theses = relationship("Thesis", back_populates="user")
    digests = relationship("Digest", back_populates="user")
    conviction_log_entries = relationship("ConvictionLogEntry", back_populates="user")
    open_loop_dismissals = relationship("OpenLoopDismissal", back_populates="user", cascade="all, delete-orphan")
    notifications = relationship("UserNotification", back_populates="user", cascade="all, delete-orphan")
    quarterly_reviews = relationship(
        "QuarterlyReview",
        back_populates="user",
        cascade="all, delete-orphan",
        order_by="desc(QuarterlyReview.created_at)",
    )
