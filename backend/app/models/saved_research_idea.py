import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, TZDateTime, UUIDType


class SavedResearchIdea(Base):
    """A private snapshot, independent of positions and research subscriptions."""

    __tablename__ = "saved_research_ideas"
    __table_args__ = (
        UniqueConstraint("user_id", "question_key", name="uq_saved_research_ideas_user_question"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUIDType, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUIDType, ForeignKey("users.id", ondelete="CASCADE"))
    question_key: Mapped[str] = mapped_column(String(64))
    idea: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        TZDateTime(), default=lambda: datetime.now(timezone.utc), server_default=func.now()
    )
