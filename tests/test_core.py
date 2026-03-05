"""
Basic unit tests for the ML recommender and security utilities.
"""
from __future__ import annotations

import pytest

from app.core.security import hash_password, verify_password
from app.ml.recommender import RecommendationEngine


# ── Security ──


def test_password_hash_and_verify():
    hashed = hash_password("securepassword")
    assert verify_password("securepassword", hashed)
    assert not verify_password("wrongpassword", hashed)


def test_password_hash_is_unique():
    h1 = hash_password("same")
    h2 = hash_password("same")
    assert h1 != h2  # bcrypt salts each hash


# ── Recommender ──


@pytest.fixture
def sample_books():
    return [
        {"id": "b1", "title": "Dune", "author": "Herbert", "genre": "sci-fi", "tags": "space,epic", "description": ""},
        {"id": "b2", "title": "Foundation", "author": "Asimov", "genre": "sci-fi", "tags": "space,future", "description": ""},
        {"id": "b3", "title": "Pride and Prejudice", "author": "Austen", "genre": "romance", "tags": "classic", "description": ""},
        {"id": "b4", "title": "Neuromancer", "author": "Gibson", "genre": "cyberpunk", "tags": "tech,future", "description": ""},
    ]


def test_recommender_excludes_borrowed(sample_books):
    engine = RecommendationEngine()
    results = engine.recommend(
        user_id="u1",
        all_books=sample_books,
        borrowed_book_ids={"b1"},
        user_preferences=[{"preference_type": "genre", "value": "sci-fi", "weight": 1.0}],
        all_borrow_records=[],
        all_reviews=[],
        top_k=10,
    )
    book_ids = [r.book_id for r in results]
    assert "b1" not in book_ids


def test_recommender_returns_scores(sample_books):
    engine = RecommendationEngine()
    results = engine.recommend(
        user_id="u1",
        all_books=sample_books,
        borrowed_book_ids=set(),
        user_preferences=[{"preference_type": "genre", "value": "sci-fi", "weight": 1.0}],
        all_borrow_records=[],
        all_reviews=[],
        top_k=3,
    )
    assert len(results) <= 3
    # Scores should be descending
    scores = [r.score for r in results]
    assert scores == sorted(scores, reverse=True)


def test_recommender_empty_library():
    engine = RecommendationEngine()
    results = engine.recommend(
        user_id="u1",
        all_books=[],
        borrowed_book_ids=set(),
        user_preferences=[],
        all_borrow_records=[],
        all_reviews=[],
    )
    assert results == []


def test_collaborative_signal(sample_books):
    """User u2 has rated sci-fi books highly; u1 should get sci-fi recs."""
    engine = RecommendationEngine()
    results = engine.recommend(
        user_id="u1",
        all_books=sample_books,
        borrowed_book_ids=set(),
        user_preferences=[],
        all_borrow_records=[
            {"user_id": "u1", "book_id": "b1"},
            {"user_id": "u2", "book_id": "b1"},
            {"user_id": "u2", "book_id": "b2"},
        ],
        all_reviews=[
            {"user_id": "u2", "book_id": "b1", "rating": 5},
            {"user_id": "u2", "book_id": "b2", "rating": 5},
        ],
        top_k=5,
    )
    # b2 should surface as a CF recommendation
    book_ids = [r.book_id for r in results]
    assert "b2" in book_ids
