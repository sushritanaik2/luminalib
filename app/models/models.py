"""
ORM models for LuminaLib.

Design decisions:
- UUIDs as PKs for distributed safety.
- UserPreference uses a hybrid approach: explicit tag-based preferences
  combined with implicit signals from borrow history (tracked via BorrowRecord).
  This allows both content-based and collaborative filtering.
- Soft-delete pattern on Book to preserve review/borrow history.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ── User ──


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), primary_key=True, default=_uuid
    )
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    username: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str | None] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_superuser: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    borrow_records: Mapped[list[BorrowRecord]] = relationship(
        "BorrowRecord", back_populates="user", lazy="select"
    )
    reviews: Mapped[list[Review]] = relationship(
        "Review", back_populates="user", lazy="select"
    )
    preferences: Mapped[list[UserPreference]] = relationship(
        "UserPreference", back_populates="user", lazy="select", cascade="all, delete-orphan"
    )


# ── Book ──


class Book(Base):
    __tablename__ = "books"

    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), primary_key=True, default=_uuid
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    author: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    isbn: Mapped[str | None] = mapped_column(String(20), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    genre: Mapped[str | None] = mapped_column(String(100), index=True)
    tags: Mapped[str | None] = mapped_column(Text)          # comma-separated tags
    published_year: Mapped[int | None] = mapped_column(Integer)
    total_copies: Mapped[int] = mapped_column(Integer, default=1)
    available_copies: Mapped[int] = mapped_column(Integer, default=1)

    # Storage reference — treated as opaque key by business logic
    file_key: Mapped[str | None] = mapped_column(String(1000))
    file_type: Mapped[str | None] = mapped_column(String(50))   # "pdf" | "txt"

    # GenAI fields
    ai_summary: Mapped[str | None] = mapped_column(Text)
    ai_review_consensus: Mapped[str | None] = mapped_column(Text)
    summary_status: Mapped[str] = mapped_column(
        String(20), default="pending"
    )  # pending | processing | done | failed

    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    borrow_records: Mapped[list[BorrowRecord]] = relationship(
        "BorrowRecord", back_populates="book", lazy="select"
    )
    reviews: Mapped[list[Review]] = relationship(
        "Review", back_populates="book", lazy="select"
    )


# ── BorrowRecord ──


class BorrowRecord(Base):
    __tablename__ = "borrow_records"

    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), primary_key=True, default=_uuid
    )
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    book_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("books.id", ondelete="CASCADE"), nullable=False
    )
    borrowed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    returned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    user: Mapped[User] = relationship("User", back_populates="borrow_records")
    book: Mapped[Book] = relationship("Book", back_populates="borrow_records")


# ── Review ──


class Review(Base):
    __tablename__ = "reviews"
    __table_args__ = (
        UniqueConstraint("user_id", "book_id", name="uq_user_book_review"),
    )

    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), primary_key=True, default=_uuid
    )
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    book_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("books.id", ondelete="CASCADE"), nullable=False
    )
    rating: Mapped[int] = mapped_column(Integer, nullable=False)   # 1–5
    content: Mapped[str] = mapped_column(Text, nullable=False)
    sentiment_label: Mapped[str | None] = mapped_column(String(20))  # positive/neutral/negative
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    user: Mapped[User] = relationship("User", back_populates="reviews")
    book: Mapped[Book] = relationship("Book", back_populates="reviews")


# ── UserPreference ──
#
# Hybrid preference model:
#   - "explicit" rows  →  user-declared genre/tag preferences with a weight
#   - "implicit" rows  →  derived from borrow/rating history (updated by ML pipeline)
#
# This table feeds the content-based recommender.  Collaborative signals are
# derived dynamically from BorrowRecord + Review at query time.


class UserPreference(Base):
    __tablename__ = "user_preferences"
    __table_args__ = (
        UniqueConstraint("user_id", "preference_type", "value", name="uq_user_pref"),
    )

    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), primary_key=True, default=_uuid
    )
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # "genre" | "tag" | "author"
    preference_type: Mapped[str] = mapped_column(String(50), nullable=False)
    value: Mapped[str] = mapped_column(String(255), nullable=False)
    # 0.0–1.0; explicit preferences start at 1.0, implicit decay/grow over time
    weight: Mapped[float] = mapped_column(Float, default=1.0)
    # "explicit" | "implicit"
    source: Mapped[str] = mapped_column(String(20), default="explicit")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    user: Mapped[User] = relationship("User", back_populates="preferences")
