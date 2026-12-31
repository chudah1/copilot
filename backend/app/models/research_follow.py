import uuid
from datetime import datetime

from sqlalchemy import JSON, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, TZDateTime, UUIDType
from app.services.issuer_identity import filing_cik


def figures_cik(figures: list[dict]) -> str | None:
    """Every input to every figure must be a filing for one and the same issuer."""
    issuer = None
    for figure in figures:
        if not isinstance(figure, dict) or not figure.get("sources"):
            return None
        for source in figure["sources"]:
            cik = filing_cik(source.get("url")) if isinstance(source, dict) else None
            if not cik or (issuer and issuer != cik):
                return None
            issuer = cik
    return issuer


class ResearchFollow(Base):
    """A research subscription, never a position or a thesis."""
    __tablename__ = "research_follows"

    user_id: Mapped[uuid.UUID] = mapped_column(UUIDType, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    ticker: Mapped[str] = mapped_column(String(20), primary_key=True)
    company_name: Mapped[str] = mapped_column(String(255))
    next_check: Mapped[str | None] = mapped_column(String(240))
    questions: Mapped[list] = mapped_column(JSON)
    reviewed: Mapped[list] = mapped_column(JSON)
    latest: Mapped[list] = mapped_column(JSON)
    # Per-question email cursor, independent of the user's in-app review.
    notified: Mapped[list | None] = mapped_column(JSON, nullable=True)
    checked_at: Mapped[datetime] = mapped_column(TZDateTime(), server_default=func.now())
    failed_at: Mapped[datetime | None] = mapped_column(TZDateTime())
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), server_default=func.now())

    @property
    def issuer_cik(self) -> str | None:
        # Original questions include the server-verified SEC filings even for
        # legacy follows. A ticker's current owner is not a safe backfill.
        return figures_cik(self.questions)

    @property
    def verified_latest(self) -> list[dict | None]:
        """Quarantine comparisons already mixed by an older refresh, including in digests."""
        issuer = self.issuer_cik
        figures = [*self.reviewed, *(item for item in self.latest if item is not None)]
        if issuer and figures_cik(figures) == issuer:
            return self.latest
        return [None] * len(self.questions)

    def mark_notified(self):
        """Unavailable figures must not erase a previous delivery or review."""
        self.notified = [
            new or sent or old for new, sent, old in
            zip(self.verified_latest, self.notified or self.reviewed, self.reviewed, strict=True)
        ]
