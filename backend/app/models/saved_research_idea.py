import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, TZDateTime, UUIDType
from app.services.issuer_identity import saved_idea_cik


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
    next_check: Mapped[str | None] = mapped_column(String(240))
    created_at: Mapped[datetime] = mapped_column(
        TZDateTime(), default=lambda: datetime.now(timezone.utc), server_default=func.now()
    )
    tracks: Mapped[list["IdeaTrack"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", order_by="IdeaTrack.ticker"
    )

    @property
    def verified_tracks(self) -> list["IdeaTrack"]:
        # Older tracks could have been created after the ticker changed hands.
        return [track for track in self.tracks if track.verified_cik(self.idea)]

    @property
    def unverified_tickers(self) -> list[str] | None:
        return [track.ticker for track in self.tracks if not track.verified_cik(self.idea)] or None


class IdeaTrack(Base):
    """One filing comparison per selected company, scoped to this idea alone."""

    __tablename__ = "research_idea_tracks"

    idea_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("saved_research_ideas.id", ondelete="CASCADE"), primary_key=True
    )
    ticker: Mapped[str] = mapped_column(String(20), primary_key=True, index=True)
    cik: Mapped[str] = mapped_column(String(10))
    reviewed: Mapped[dict] = mapped_column(JSON)
    latest: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    # A successful email advances this cursor without marking anything reviewed.
    notified: Mapped[dict] = mapped_column(JSON)
    checked_at: Mapped[datetime] = mapped_column(TZDateTime())
    failed_at: Mapped[datetime | None] = mapped_column(TZDateTime())

    def verified_cik(self, idea: dict) -> str | None:
        try:
            return saved_idea_cik(idea, self.ticker, self.cik)
        except ValueError:
            return None
