from datetime import datetime

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, TZDateTime


class WorkLease(Base):
    __tablename__ = "work_leases"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    token: Mapped[str] = mapped_column(String(32), nullable=False)
    acquired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True).with_variant(TZDateTime(), "sqlite"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True).with_variant(TZDateTime(), "sqlite"), index=True)
