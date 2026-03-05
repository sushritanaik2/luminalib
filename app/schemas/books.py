"""Pydantic schemas for book, review, and recommendation endpoints."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


# ── Book ──


class BookCreateRequest(BaseModel):
    title: str = Field(max_length=500)
    author: str = Field(max_length=255)
    isbn: str | None = Field(default=None, max_length=20)
    description: str | None = None
    genre: str | None = Field(default=None, max_length=100)
    tags: str | None = None          # comma-separated, e.g. "sci-fi,space,future"
    published_year: int | None = None
    total_copies: int = Field(default=1, ge=1)


class BookUpdateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=500)
    author: str | None = Field(default=None, max_length=255)
    description: str | None = None
    genre: str | None = None
    tags: str | None = None
    published_year: int | None = None
    total_copies: int | None = Field(default=None, ge=1)


class BookResponse(BaseModel):
    id: str
    title: str
    author: str
    isbn: str | None
    description: str | None
    genre: str | None
    tags: str | None
    published_year: int | None
    total_copies: int
    available_copies: int
    ai_summary: str | None
    summary_status: str
    created_at: datetime

    model_config = {"from_attributes": True}


class PaginatedBooksResponse(BaseModel):
    items: list[BookResponse]
    total: int
    page: int
    page_size: int
    pages: int


# ── BorrowRecord ──


class BorrowResponse(BaseModel):
    id: str
    book_id: str
    user_id: str
    borrowed_at: datetime
    returned_at: datetime | None
    is_active: bool

    model_config = {"from_attributes": True}


# ── Review ──


class ReviewCreateRequest(BaseModel):
    rating: int = Field(ge=1, le=5)
    content: str = Field(min_length=10, max_length=5000)


class ReviewResponse(BaseModel):
    id: str
    user_id: str
    book_id: str
    rating: int
    content: str
    sentiment_label: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


# ── Analysis ──


class BookAnalysisResponse(BaseModel):
    book_id: str
    ai_review_consensus: str | None
    review_count: int
    average_rating: float | None


# ── Recommendations ──


class RecommendationItem(BaseModel):
    book: BookResponse
    score: float
    reason: str


class RecommendationsResponse(BaseModel):
    recommendations: list[RecommendationItem]


# ── Preferences ──


class PreferenceCreateRequest(BaseModel):
    preference_type: str = Field(pattern="^(genre|tag|author)$")
    value: str = Field(max_length=255)
    weight: float = Field(default=1.0, ge=0.0, le=1.0)
