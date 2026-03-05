"""Central router — registers all endpoint modules."""
from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.endpoints.auth import router as auth_router
from app.api.v1.endpoints.books import router as books_router
from app.api.v1.endpoints.recommendations import router as reco_router
from app.api.v1.endpoints.reviews import router as reviews_router

api_router = APIRouter(prefix="/api/v1")

api_router.include_router(auth_router)
api_router.include_router(books_router)
api_router.include_router(reviews_router)
api_router.include_router(reco_router)
