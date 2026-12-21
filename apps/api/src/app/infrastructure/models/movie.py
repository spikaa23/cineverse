from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    Date,
    ForeignKey,
    Integer,
    Numeric,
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
    from app.infrastructure.models.library import UserMovieEntry


class Movie(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Movie model representing movies in the application"""

    __tablename__ = "movies"
    __table_args__ = (
        UniqueConstraint("provider_name", "external_id", name="provider_external_id"),
    )

    provider_name: Mapped[str] = mapped_column(String(32), nullable=False, server_default="tmdb")
    external_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)

    title: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    overview: Mapped[str | None] = mapped_column(Text, nullable=True)
    release_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    runtime: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    poster_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    backdrop_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    original_language: Mapped[str | None] = mapped_column(String(10), nullable=True)

    tmdb_vote_average: Mapped[Decimal | None] = mapped_column(Numeric(3, 1), nullable=True)
    tmdb_popularity: Mapped[Decimal | None] = mapped_column(Numeric(10, 3), nullable=True)

    genres: Mapped[list[Genre]] = relationship(
        secondary="movie_genres",
        back_populates="movies",
        lazy="raise",
    )
    library_entries: Mapped[list[UserMovieEntry]] = relationship(
        back_populates="movie",
        cascade="all, delete-orphan",
        lazy="raise",
    )


class Genre(Base):
    """Genre model representing movie genres"""

    __tablename__ = "genres"

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=True)
    external_id: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)

    movies: Mapped[list[Movie]] = relationship(
        secondary="movie_genres",
        back_populates="genres",
        lazy="raise",
    )


class MovieGenre(Base):
    """Junction table for many-to-many relationship between movies and genres"""

    __tablename__ = "movie_genres"

    movie_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("movies.id", ondelete="CASCADE"),
        primary_key=True,
    )
    genre_id: Mapped[int] = mapped_column(
        SmallInteger,
        ForeignKey("genres.id", ondelete="CASCADE"),
        primary_key=True,
    )
