import uuid
from datetime import datetime

from sqlalchemy import JSON, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, TZDateTime, UUIDType


class ResearchFollow(Base):
    """A research subscription, never a position or a thesis."""
    __tablename__ = "research_follows"

    user_id: Mapped[uuid.UUID] = mapped_column(UUIDType, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    ticker: Mapped[str] = mapped_column(String(20), primary_key=True)
    company_name: Mapped[str] = mapped_column(String(255))
    questions: Mapped[list] = mapped_column(JSON)
    reviewed: Mapped[list] = mapped_column(JSON)
    latest: Mapped[list] = mapped_column(JSON)
    # Per-question email cursor, independent of the user's in-app review.
    notified: Mapped[list | None] = mapped_column(JSON, nullable=True)
    checked_at: Mapped[datetime] = mapped_column(TZDateTime(), server_default=func.now())
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), server_default=func.now())
