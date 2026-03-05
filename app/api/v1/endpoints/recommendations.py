"""
Recommendations endpoint — wires DB data into the ML engine.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.ml.recommender import RecommendationEngine
from app.models.models import Book, BorrowRecord, Review, UserPreference
from app.schemas.books import BookResponse, RecommendationItem, RecommendationsResponse

router = APIRouter(tags=["Recommendations"])
_engine = RecommendationEngine()


@router.get("/recommendations", response_model=RecommendationsResponse)
async def get_recommendations(
    db: DbSession,
    current_user: CurrentUser,
    top_k: int = 10,
) -> dict:
    # Load all non-deleted books
    all_books_orm = (
        await db.scalars(select(Book).where(Book.is_deleted.is_(False)))
    ).all()
    all_books = [
        {
            "id": b.id,
            "title": b.title,
            "author": b.author,
            "genre": b.genre or "",
            "tags": b.tags or "",
            "description": b.description or "",
        }
        for b in all_books_orm
    ]

    # Books this user has already borrowed
    user_borrows = (
        await db.scalars(
            select(BorrowRecord).where(BorrowRecord.user_id == current_user.id)
        )
    ).all()
    borrowed_ids = {br.book_id for br in user_borrows}

    # User preferences
    prefs_orm = (
        await db.scalars(
            select(UserPreference).where(UserPreference.user_id == current_user.id)
        )
    ).all()
    user_prefs = [
        {
            "preference_type": p.preference_type,
            "value": p.value,
            "weight": p.weight,
        }
        for p in prefs_orm
    ]

    # All borrow records and reviews (for collaborative)
    all_borrows_orm = (await db.scalars(select(BorrowRecord))).all()
    all_borrows = [{"user_id": b.user_id, "book_id": b.book_id} for b in all_borrows_orm]

    all_reviews_orm = (await db.scalars(select(Review))).all()
    all_reviews_data = [
        {"user_id": r.user_id, "book_id": r.book_id, "rating": r.rating}
        for r in all_reviews_orm
    ]

    scored = _engine.recommend(
        user_id=current_user.id,
        all_books=all_books,
        borrowed_book_ids=borrowed_ids,
        user_preferences=user_prefs,
        all_borrow_records=all_borrows,
        all_reviews=all_reviews_data,
        top_k=top_k,
    )

    book_map = {b.id: b for b in all_books_orm}
    recommendations = []
    for item in scored:
        book_orm = book_map.get(item.book_id)
        if book_orm:
            recommendations.append(
                RecommendationItem(
                    book=BookResponse.model_validate(book_orm),
                    score=item.score,
                    reason=item.reason,
                )
            )

    return {"recommendations": recommendations}


@router.post("/preferences", status_code=201)
async def add_preference(
    payload: dict,
    db: DbSession,
    current_user: CurrentUser,
) -> dict:
    """Add an explicit user preference (genre / tag / author)."""
    from app.models.models import UserPreference

    pref = UserPreference(
        user_id=current_user.id,
        preference_type=payload.get("preference_type"),
        value=payload.get("value"),
        weight=float(payload.get("weight", 1.0)),
        source="explicit",
    )
    db.add(pref)
    await db.flush()
    return {"id": pref.id, "message": "Preference added"}
