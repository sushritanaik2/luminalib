"""
Celery background tasks.

Tasks run outside the async FastAPI event loop in dedicated Celery worker
processes. They use synchronous SQLAlchemy (sync engine derived from the
same DB URL) to avoid asyncio complexity in Celery workers.
"""
from __future__ import annotations

import asyncio

from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.logging import get_logger
from app.models.models import Book, Review
from app.services.llm import PromptTemplates, get_llm_backend
from app.services.storage import get_storage_backend
from app.tasks.celery_app import celery_app

logger = get_logger(__name__)
settings = get_settings()

# Synchronous engine for Celery workers
_sync_url = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql+psycopg2://", 1)

# Fallback: if psycopg2 not installed, replace the driver
try:
    _sync_engine = create_engine(_sync_url, pool_pre_ping=True)
    _SyncSession = sessionmaker(bind=_sync_engine)
except Exception:
    _sync_engine = None
    _SyncSession = None


def _get_sync_session() -> Session:
    if _SyncSession is None:
        raise RuntimeError("Sync DB session not available")
    return _SyncSession()


def _run_async(coro):
    """Run an async coroutine from a sync Celery task."""
    return asyncio.run(coro)


@celery_app.task(name="tasks.generate_book_summary", bind=True, max_retries=3)
def generate_book_summary(self, book_id: str) -> None:
    """
    1. Load book file from storage.
    2. Extract text (PDF or plain text).
    3. Send to LLM for summarisation.
    4. Persist summary back to DB.
    """
    logger.info("generating_summary", book_id=book_id)

    async def _run():
        storage = get_storage_backend()
        llm = get_llm_backend()

        with _get_sync_session() as session:
            book = session.get(Book, book_id)
            if not book or not book.file_key:
                logger.warning("book_not_found_or_no_file", book_id=book_id)
                return

            # Mark as processing
            session.execute(
                update(Book)
                .where(Book.id == book_id)
                .values(summary_status="processing")
            )
            session.commit()

        try:
            file_bytes = await storage.load(book.file_key)
            text = _extract_text(file_bytes, book.file_type or "txt")
            prompt = PromptTemplates.book_summary(text)
            summary = await llm.complete(prompt, max_tokens=300)

            with _get_sync_session() as session:
                session.execute(
                    update(Book)
                    .where(Book.id == book_id)
                    .values(ai_summary=summary, summary_status="done")
                )
                session.commit()

            logger.info("summary_generated", book_id=book_id)

        except Exception as exc:
            logger.error("summary_failed", book_id=book_id, error=str(exc))
            with _get_sync_session() as session:
                session.execute(
                    update(Book)
                    .where(Book.id == book_id)
                    .values(summary_status="failed")
                )
                session.commit()
            raise self.retry(exc=exc, countdown=30)

    _run_async(_run())


@celery_app.task(name="tasks.update_review_consensus", bind=True, max_retries=3)
def update_review_consensus(self, book_id: str) -> None:
    """
    1. Load all reviews for the book.
    2. Send to LLM for rolling consensus synthesis.
    3. Update the book's ai_review_consensus field.
    """
    logger.info("updating_consensus", book_id=book_id)

    async def _run():
        llm = get_llm_backend()

        with _get_sync_session() as session:
            reviews = session.scalars(
                select(Review).where(Review.book_id == book_id)
            ).all()

            if not reviews:
                return

            reviews_data = [{"rating": r.rating, "content": r.content} for r in reviews]
            prompt = PromptTemplates.review_consensus(reviews_data)
            consensus = await llm.complete(prompt, max_tokens=400)

            session.execute(
                update(Book)
                .where(Book.id == book_id)
                .values(ai_review_consensus=consensus)
            )
            session.commit()
            logger.info("consensus_updated", book_id=book_id, review_count=len(reviews))

    _run_async(_run())


@celery_app.task(name="tasks.analyze_review_sentiment", bind=True, max_retries=3)
def analyze_review_sentiment(self, review_id: str) -> None:
    """Classify a single review's sentiment and persist the label."""

    async def _run():
        llm = get_llm_backend()

        with _get_sync_session() as session:
            review = session.get(Review, review_id)
            if not review:
                return

            prompt = PromptTemplates.sentiment_label(review.content)
            label_raw = await llm.complete(prompt, max_tokens=5)
            label = label_raw.strip().lower()
            if label not in {"positive", "neutral", "negative"}:
                label = "neutral"

            session.execute(
                update(Review)
                .where(Review.id == review_id)
                .values(sentiment_label=label)
            )
            session.commit()

    _run_async(_run())


# ── Helpers ──


def _extract_text(file_bytes: bytes, file_type: str) -> str:
    """Extract plain text from a book file."""
    if file_type == "pdf":
        try:
            import io

            import PyPDF2

            reader = PyPDF2.PdfReader(io.BytesIO(file_bytes))
            pages = [page.extract_text() or "" for page in reader.pages[:20]]
            return "\n".join(pages)
        except Exception:
            return file_bytes.decode("utf-8", errors="replace")
    return file_bytes.decode("utf-8", errors="replace")
