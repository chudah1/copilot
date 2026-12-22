"""One short-lived record per opted-in browser, never linked to an account."""
import uuid
from datetime import datetime

from sqlalchemy import DateTime
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, UUIDType


class Activation(Base):
    __tablename__ = "activations"

    visitor_id: Mapped[uuid.UUID] = mapped_column(UUIDType, primary_key=True)
    visited_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    research_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    report_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    follow_auth_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    signed_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    followed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason_saved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    returned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # NULL: no observed first follow (including follows from before this metric).
    returned_after_follow: Mapped[bool | None] = mapped_column()
    returned_after_save_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
