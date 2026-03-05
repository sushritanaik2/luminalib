"""
Review submission and GenAI analysis endpoints.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DbSession
from app.models.models import Book, BorrowRecord, Review
from app.schemas.books import BookAnalysisResponse, ReviewCreateRequest, ReviewResponse
from app.tasks.book_tasks import analyze_review_sentiment, update_review_consensus

router = APIRouter(tags=["Reviews & Intelligence"])


@router.post(
    "/books/{book_id}/reviews",
    response_model=ReviewResponse,
    status_code=status.HTTP_201_CREATED,
)
async def submit_review(
    book_id: str,
    payload: ReviewCreateRequest,
    db: DbSession,
    current_user: CurrentUser,
) -> Review:
    # Book must exist
    book = await db.get(Book, book_id)
    if not book or book.is_deleted:
        raise HTTPException(404, "Book not found")

    # Must have borrowed the book (active OR returned)
    borrow = await db.scalar(
        select(BorrowRecord).where(
            BorrowRecord.user_id == current_user.id,
            BorrowRecord.book_id == book_id,
        )
    )
    if not borrow:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You must borrow this book before reviewing it",
        )

    # One review per user per book (enforced by DB unique constraint too)
    existing = await db.scalar(
        select(Review).where(
            Review.user_id == current_user.id,
            Review.book_id == book_id,
        )
    )
    if existing:
        raise HTTPException(409, "You have already reviewed this book")

    review = Review(
        user_id=current_user.id,
        book_id=book_id,
        rating=payload.rating,
        content=payload.content,
    )
    db.add(review)
    await db.flush()

    # Fire-and-forget background tasks
    analyze_review_sentiment.delay(review.id)
    update_review_consensus.delay(book_id)

    return review


@router.get("/books/{book_id}/analysis", response_model=BookAnalysisResponse)
async def get_book_analysis(
    book_id: str,
    db: DbSession,
    current_user: CurrentUser,
) -> dict:
    book = await db.get(Book, book_id)
    if not book or book.is_deleted:
        raise HTTPException(404, "Book not found")

    stats = await db.execute(
        select(func.count(Review.id), func.avg(Review.rating)).where(
            Review.book_id == book_id
        )
    )
    count, avg_rating = stats.one()

    return {
        "book_id": book_id,
        "ai_review_consensus": book.ai_review_consensus,
        "review_count": count or 0,
        "average_rating": round(float(avg_rating), 2) if avg_rating else None,
    }
