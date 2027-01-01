import uuid
from datetime import datetime, timezone

from sqlalchemy import String, DateTime, ForeignKey, Text, JSON, Integer, Index, event, inspect, text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.database import Base, UUIDType

CURRENT_THESIS_STATUSES = ("draft", "active", "needs_review")
_CURRENT = text("status IN ('draft', 'active', 'needs_review') AND invalidated_at IS NULL")


class Thesis(Base):
    __tablename__ = "theses"
    __table_args__ = (
        Index("uq_current_thesis_per_holding", "holding_id", unique=True,
              sqlite_where=_CURRENT, postgresql_where=_CURRENT),
    )

    @property
    def is_current(self) -> bool:
        return self.status in CURRENT_THESIS_STATUSES and self.invalidated_at is None

    id: Mapped[uuid.UUID] = mapped_column(UUIDType, primary_key=True, default=uuid.uuid4)
    holding_id: Mapped[uuid.UUID] = mapped_column(UUIDType, ForeignKey("holdings.id"), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(UUIDType, ForeignKey("users.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="draft")
    thesis_kind: Mapped[str] = mapped_column(String(30), default="company")
    why_own_it: Mapped[str] = mapped_column(Text, nullable=False)
    must_remain_true: Mapped[str | None] = mapped_column(Text, nullable=True)
    what_would_change_my_mind: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[str] = mapped_column(String(10), default="medium")
    review_cadence_days: Mapped[int] = mapped_column(Integer, default=7)
    ai_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    interpretation: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    calculation_rules: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    source: Mapped[str] = mapped_column(String(20), default="user")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Unlike updated_at, a verdict or background health update isn't a rewrite.
    case_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invalidation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    health_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    health_label: Mapped[str | None] = mapped_column(String(10), nullable=True)
    historical_audit_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    historical_audit_results: Mapped[list | None] = mapped_column(JSON, nullable=True)

    holding = relationship("Holding", back_populates="theses")
    user = relationship("User", back_populates="theses")
    monitoring_events = relationship("MonitoringEvent", back_populates="thesis")
    reviews = relationship(
        "ThesisReview",
        back_populates="thesis",
        cascade="all, delete-orphan",
        order_by="desc(ThesisReview.created_at)",
    )
    decompositions = relationship(
        "ThesisDecomposition",
        back_populates="thesis",
        cascade="all, delete-orphan",
        order_by="desc(ThesisDecomposition.version)",
    )
    conviction_log_entries = relationship(
        "ConvictionLogEntry",
        back_populates="thesis",
        cascade="all, delete-orphan",
        order_by="desc(ConvictionLogEntry.created_at)",
    )
    quarterly_review_responses = relationship("QuarterlyReviewResponse", back_populates="thesis")
    health_snapshots = relationship(
        "ThesisHealthSnapshot",
        back_populates="thesis",
        cascade="all, delete-orphan",
        order_by="desc(ThesisHealthSnapshot.computed_at)",
    )
    monitoring_gaps = relationship("MonitoringGap", back_populates="thesis", cascade="all, delete-orphan")


@event.listens_for(Thesis, "before_insert")
@event.listens_for(Thesis, "before_update")
def _compile_written_case(mapper, connection, thesis: Thesis) -> None:
    """Compile in the same write as the case, never on verdict or health updates."""
    state = inspect(thesis)
    fields = ("why_own_it", "must_remain_true", "what_would_change_my_mind")
    if state.pending or any(state.attrs[name].history.has_changes() for name in fields):
        from app.services.calculation_rules import compile_rules

        thesis.calculation_rules = compile_rules(
            (thesis.why_own_it, thesis.must_remain_true, thesis.what_would_change_my_mind)
        )
