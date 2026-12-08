import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, Uuid, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class GuestSession(Base):
    __tablename__ = "guest_sessions"
    __table_args__ = (Index("ix_guest_sessions_last_seen_at", "last_seen_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("workspaces.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    upload_count: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    question_count: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
