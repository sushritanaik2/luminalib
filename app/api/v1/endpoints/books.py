"""
Books endpoints: CRUD, file upload, borrow/return.
"""
from __future__ import annotations

import math

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DbSession, StorageDep
from app.models.models import Book, BorrowRecord
from app.schemas.books import (
    BookCreateRequest,
    BookResponse,
    BookUpdateRequest,
    BorrowResponse,
    PaginatedBooksResponse,
)
from app.tasks.book_tasks import generate_book_summary

router = APIRouter(prefix="/books", tags=["Books"])

_ALLOWED_TYPES = {"application/pdf", "text/plain"}
_MAX_FILE_MB = 20


@router.post("", response_model=BookResponse, status_code=status.HTTP_201_CREATED)
async def create_book(
    # Multipart form fields
    title: str = Form(...),
    author: str = Form(...),
    isbn: str | None = Form(default=None),
    description: str | None = Form(default=None),
    genre: str | None = Form(default=None),
    tags: str | None = Form(default=None),
    published_year: int | None = Form(default=None),
    total_copies: int = Form(default=1),
    file: UploadFile = File(...),
    db: DbSession = None,
    storage: StorageDep = None,
    current_user: CurrentUser = None,
) -> Book:
    # Validate file
    if file.content_type not in _ALLOWED_TYPES:
        raise HTTPException(400, f"File type not supported. Use: {_ALLOWED_TYPES}")

    file_bytes = await file.read()
    if len(file_bytes) > _MAX_FILE_MB * 1024 * 1024:
        raise HTTPException(400, f"File exceeds {_MAX_FILE_MB}MB limit")

    file_key = await storage.save(file_bytes, file.filename or "book.txt")
    file_type = "pdf" if "pdf" in (file.content_type or "") else "txt"

    book = Book(
        title=title,
        author=author,
        isbn=isbn,
        description=description,
        genre=genre,
        tags=tags,
        published_year=published_year,
        total_copies=total_copies,
        available_copies=total_copies,
        file_key=file_key,
        file_type=file_type,
        summary_status="pending",
    )
    db.add(book)
    await db.flush()

    # Dispatch async summary generation
    generate_book_summary.delay(book.id)

    return book


@router.get("", response_model=PaginatedBooksResponse)
async def list_books(
    db: DbSession,
    current_user: CurrentUser,
    page: int = 1,
    page_size: int = 20,
    genre: str | None = None,
    search: str | None = None,
) -> dict:
    query = select(Book).where(Book.is_deleted.is_(False))

    if genre:
        query = query.where(Book.genre.ilike(f"%{genre}%"))
    if search:
        query = query.where(
            Book.title.ilike(f"%{search}%") | Book.author.ilike(f"%{search}%")
        )

    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    books = (
        await db.scalars(
            query.offset((page - 1) * page_size).limit(page_size).order_by(Book.created_at.desc())
        )
    ).all()

    return {
        "items": books,
        "total": total or 0,
        "page": page,
        "page_size": page_size,
        "pages": math.ceil((total or 0) / page_size),
    }


@router.put("/{book_id}", response_model=BookResponse)
async def update_book(
    book_id: str,
    payload: BookUpdateRequest,
    db: DbSession,
    current_user: CurrentUser,
) -> Book:
    book = await _get_book_or_404(db, book_id)
    update_data = payload.model_dump(exclude_none=True)
    for field, value in update_data.items():
        setattr(book, field, value)
    await db.flush()
    return book


@router.delete("/{book_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_book(
    book_id: str,
    db: DbSession,
    current_user: CurrentUser,
    storage: StorageDep,
) -> None:
    book = await _get_book_or_404(db, book_id)
    if book.file_key:
        await storage.delete(book.file_key)
    book.is_deleted = True
    await db.flush()


@router.post("/{book_id}/borrow", response_model=BorrowResponse, status_code=status.HTTP_201_CREATED)
async def borrow_book(
    book_id: str,
    db: DbSession,
    current_user: CurrentUser,
) -> BorrowRecord:
    book = await _get_book_or_404(db, book_id)

    # Check already borrowed
    existing = await db.scalar(
        select(BorrowRecord).where(
            BorrowRecord.user_id == current_user.id,
            BorrowRecord.book_id == book_id,
            BorrowRecord.is_active.is_(True),
        )
    )
    if existing:
        raise HTTPException(400, "You already have this book borrowed")

    if book.available_copies < 1:
        raise HTTPException(409, "No copies available")

    record = BorrowRecord(user_id=current_user.id, book_id=book_id)
    book.available_copies -= 1
    db.add(record)
    await db.flush()
    return record


@router.post("/{book_id}/return", response_model=BorrowResponse)
async def return_book(
    book_id: str,
    db: DbSession,
    current_user: CurrentUser,
) -> BorrowRecord:
    from datetime import datetime, timezone

    record = await db.scalar(
        select(BorrowRecord).where(
            BorrowRecord.user_id == current_user.id,
            BorrowRecord.book_id == book_id,
            BorrowRecord.is_active.is_(True),
        )
    )
    if not record:
        raise HTTPException(404, "No active borrow record found")

    book = await _get_book_or_404(db, book_id)
    record.returned_at = datetime.now(timezone.utc)
    record.is_active = False
    book.available_copies += 1
    await db.flush()
    return record


# ── Helper ──


async def _get_book_or_404(db, book_id: str) -> Book:
    book = await db.get(Book, book_id)
    if not book or book.is_deleted:
        raise HTTPException(status_code=404, detail="Book not found")
    return book
