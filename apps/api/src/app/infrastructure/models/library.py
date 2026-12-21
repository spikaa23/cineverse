from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.infrastructure.database import Base
from app.infrastructure.models.base import TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.infrastructure.models.movie import Movie
    from app.infrastructure.models.user import User


class MediaStatus(StrEnum):
    """Enum representing the status of a media entry in a user's library"""

    WATCHLIST = "watchlist"
    WATCHED = "watched"


class UserMovieEntry(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """UserMovieEntry model representing a user's movie entry in their library"""

    __tablename__ = "user_movie_entries"
    __table_args__ = (
        UniqueConstraint("user_id", "movie_id", name="user_movie"),
        CheckConstraint(
            "status IN ('watchlist', 'watched')",
            name="valid_status",
        ),
        CheckConstraint(
            "personal_rating IS NULL OR (personal_rating >= 1 AND personal_rating <= 10)",
            name="rating_range",
        ),
        CheckConstraint(
            "personal_rating IS NULL OR status = 'watched'",
            name="rating_requires_watched",
        ),
        Index("ix_user_movie_status", "user_id", "status"),
    )

    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    movie_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("movies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default=MediaStatus.WATCHLIST.value,
    )
    is_favorite: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    personal_rating: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    watched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    user: Mapped[User] = relationship(back_populates="library_entries", lazy="raise")
    movie: Mapped[Movie] = relationship(back_populates="library_entries", lazy="raise")
