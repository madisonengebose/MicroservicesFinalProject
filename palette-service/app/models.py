"""palette-service is stateless except for its own usage statistics table."""
from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class EndpointStat(Base):
    """One row per (method, route template), incremented on every request."""

    __tablename__ = "endpoint_stats"
    __table_args__ = (UniqueConstraint("method", "path", name="uq_endpoint"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    method: Mapped[str] = mapped_column(String(10))
    path: Mapped[str] = mapped_column(String(200))
    calls: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[int] = mapped_column(Integer, default=0)
    total_ms: Mapped[float] = mapped_column(Float, default=0.0)
    max_ms: Mapped[float] = mapped_column(Float, default=0.0)
    first_called: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_called: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
