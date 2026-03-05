"""
Recommendation Engine.

Strategy: Hybrid Content-Based + Collaborative Filtering

1. Content-Based component:
   - Builds a TF-IDF feature matrix from book metadata
     (title + author + genre + tags + description).
   - Scores each un-borrowed book against the user's preference profile
     (genre / tag / author weights from UserPreference table).

2. Collaborative component:
   - Builds a user-item rating matrix from BorrowRecord + Review data.
   - Applies cosine similarity between users to find similar readers.
   - Suggests books borrowed/highly-rated by similar users.

3. Final ranking: weighted average of both scores (alpha controls blend).
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from app.core.logging import get_logger

logger = get_logger(__name__)

ALPHA = 0.6  # weight for content-based; 1-ALPHA for collaborative


@dataclass
class ScoredBook:
    book_id: str
    score: float
    reason: str


class RecommendationEngine:
    """
    Stateless; receives all needed data per call so it is
    trivially testable and does not hold DB references.
    """

    def recommend(
        self,
        *,
        user_id: str,
        all_books: list[dict[str, Any]],
        borrowed_book_ids: set[str],
        user_preferences: list[dict[str, Any]],
        all_borrow_records: list[dict[str, Any]],
        all_reviews: list[dict[str, Any]],
        top_k: int = 10,
    ) -> list[ScoredBook]:
        candidate_books = [b for b in all_books if b["id"] not in borrowed_book_ids]
        if not candidate_books:
            return []

        cb_scores = self._content_based_scores(
            candidate_books, user_preferences, borrowed_book_ids, all_books
        )
        cf_scores = self._collaborative_scores(
            user_id, candidate_books, all_borrow_records, all_reviews
        )

        results: list[ScoredBook] = []
        for book in candidate_books:
            bid = book["id"]
            cb = cb_scores.get(bid, 0.0)
            cf = cf_scores.get(bid, 0.0)
            final = ALPHA * cb + (1 - ALPHA) * cf

            if cb >= cf:
                reason = f"Matches your {self._top_preference_label(bid, user_preferences)}"
            else:
                reason = "Popular with readers who share your taste"

            results.append(ScoredBook(book_id=bid, score=round(final, 4), reason=reason))

        results.sort(key=lambda x: x.score, reverse=True)
        return results[:top_k]

    # ── Content-Based ──

    def _content_based_scores(
        self,
        candidates: list[dict],
        user_preferences: list[dict],
        borrowed_ids: set[str],
        all_books: list[dict],
    ) -> dict[str, float]:
        if not user_preferences:
            return {}

        # Build feature strings for all books
        def _feature(b: dict) -> str:
            parts = [
                b.get("title", ""),
                b.get("author", ""),
                b.get("genre", ""),
                b.get("tags", ""),
                (b.get("description", "") or "")[:200],
            ]
            return " ".join(filter(None, parts)).lower()

        book_features = [_feature(b) for b in candidates]
        if not any(book_features):
            return {}

        # User profile: synthesize a pseudo-document from preferences
        pref_parts: list[str] = []
        for pref in user_preferences:
            weight = pref.get("weight", 1.0)
            value = pref.get("value", "")
            pref_parts.extend([value] * max(1, int(weight * 3)))
        user_profile_text = " ".join(pref_parts).lower()

        all_texts = book_features + [user_profile_text]
        try:
            vectorizer = TfidfVectorizer(stop_words="english", max_features=5000)
            tfidf_matrix = vectorizer.fit_transform(all_texts)
            book_vecs = tfidf_matrix[:-1]
            user_vec = tfidf_matrix[-1]
            sims = cosine_similarity(user_vec, book_vecs)[0]
        except Exception as exc:
            logger.warning("tfidf_failed", error=str(exc))
            return {}

        return {candidates[i]["id"]: float(sims[i]) for i in range(len(candidates))}

    # ── Collaborative Filtering ──

    def _collaborative_scores(
        self,
        user_id: str,
        candidates: list[dict],
        borrow_records: list[dict],
        reviews: list[dict],
    ) -> dict[str, float]:
        # Build user→book rating map
        ratings: dict[str, dict[str, float]] = defaultdict(dict)

        # Implicit signal from borrow: 3.0
        for br in borrow_records:
            ratings[br["user_id"]][br["book_id"]] = max(
                ratings[br["user_id"]].get(br["book_id"], 3.0), 3.0
            )

        # Explicit signal from review overrides implicit
        for rv in reviews:
            ratings[rv["user_id"]][rv["book_id"]] = float(rv["rating"])

        if user_id not in ratings or len(ratings) < 2:
            return {}

        all_users = list(ratings.keys())
        all_books_ids = list({bid for u_ratings in ratings.values() for bid in u_ratings})
        user_idx = {u: i for i, u in enumerate(all_users)}
        book_idx = {b: i for i, b in enumerate(all_books_ids)}

        matrix = np.zeros((len(all_users), len(all_books_ids)))
        for u, u_ratings in ratings.items():
            for b, r in u_ratings.items():
                matrix[user_idx[u], book_idx[b]] = r

        # Cosine similarity between users
        user_vec = matrix[user_idx[user_id]].reshape(1, -1)
        sims = cosine_similarity(user_vec, matrix)[0]

        # Weighted average prediction for candidate books
        candidate_ids = {c["id"] for c in candidates}
        scores: dict[str, float] = {}

        for bid in candidate_ids:
            if bid not in book_idx:
                continue
            bidx = book_idx[bid]
            numerator = denominator = 0.0
            for other_uid, sim in zip(all_users, sims):
                if other_uid == user_id or sim <= 0:
                    continue
                r = matrix[user_idx[other_uid], bidx]
                if r > 0:
                    numerator += sim * r
                    denominator += abs(sim)
            if denominator > 0:
                scores[bid] = min(numerator / denominator / 5.0, 1.0)

        return scores

    # ── Helpers ──

    @staticmethod
    def _top_preference_label(book_id: str, prefs: list[dict]) -> str:
        if not prefs:
            return "interests"
        top = max(prefs, key=lambda p: p.get("weight", 0))
        return f"{top['preference_type']}: {top['value']}"
