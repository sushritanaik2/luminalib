"""
Storage abstraction layer.

Interface: StorageBackend
Implementations:
  - LocalStorageBackend  (default — stores files on disk)
  - S3StorageBackend     (AWS S3 or MinIO)

Swapping backends requires only changing STORAGE_BACKEND in .env.
"""
from __future__ import annotations

import abc
import os
import uuid
from pathlib import Path

import aiofiles

from app.core.config import get_settings
from app.core.exceptions import StorageError
from app.core.logging import get_logger

logger = get_logger(__name__)
settings = get_settings()


# ── Interface ──


class StorageBackend(abc.ABC):
    """Abstract file storage interface."""

    @abc.abstractmethod
    async def save(self, file_bytes: bytes, filename: str) -> str:
        """Persist *file_bytes* and return an opaque storage key."""

    @abc.abstractmethod
    async def load(self, key: str) -> bytes:
        """Load and return file content by *key*."""

    @abc.abstractmethod
    async def delete(self, key: str) -> None:
        """Delete file identified by *key*."""

    @abc.abstractmethod
    def public_url(self, key: str) -> str:
        """Return a URL / path string for the stored file."""


# ── Local Implementation ──


class LocalStorageBackend(StorageBackend):
    def __init__(self, base_path: str) -> None:
        self._base = Path(base_path)
        self._base.mkdir(parents=True, exist_ok=True)

    def _key_to_path(self, key: str) -> Path:
        return self._base / key

    async def save(self, file_bytes: bytes, filename: str) -> str:
        ext = Path(filename).suffix
        key = f"{uuid.uuid4()}{ext}"
        path = self._key_to_path(key)
        try:
            async with aiofiles.open(path, "wb") as f:
                await f.write(file_bytes)
            logger.info("file_saved", key=key, size=len(file_bytes))
            return key
        except OSError as exc:
            raise StorageError(f"Failed to save file: {exc}") from exc

    async def load(self, key: str) -> bytes:
        path = self._key_to_path(key)
        try:
            async with aiofiles.open(path, "rb") as f:
                return await f.read()
        except FileNotFoundError as exc:
            raise StorageError(f"File not found: {key}") from exc

    async def delete(self, key: str) -> None:
        path = self._key_to_path(key)
        try:
            os.remove(path)
        except FileNotFoundError:
            pass  # idempotent

    def public_url(self, key: str) -> str:
        return str(self._key_to_path(key))


# ── S3 / MinIO Implementation ──


class S3StorageBackend(StorageBackend):
    """Works with AWS S3 and MinIO (same API)."""

    def __init__(self) -> None:
        import boto3  # lazy import — not required unless backend=s3

        self._bucket = settings.S3_BUCKET_NAME
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.S3_ENDPOINT_URL,
            aws_access_key_id=settings.S3_ACCESS_KEY_ID,
            aws_secret_access_key=settings.S3_SECRET_ACCESS_KEY,
            region_name=settings.S3_REGION,
        )
        self._ensure_bucket()

    def _ensure_bucket(self) -> None:
        try:
            self._client.head_bucket(Bucket=self._bucket)
        except Exception:
            self._client.create_bucket(Bucket=self._bucket)

    async def save(self, file_bytes: bytes, filename: str) -> str:
        import asyncio

        ext = Path(filename).suffix
        key = f"{uuid.uuid4()}{ext}"
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(
            None,
            lambda: self._client.put_object(
                Bucket=self._bucket, Key=key, Body=file_bytes
            ),
        )
        logger.info("s3_file_saved", key=key, bucket=self._bucket)
        return key

    async def load(self, key: str) -> bytes:
        import asyncio

        loop = asyncio.get_event_loop()
        try:
            resp = await loop.run_in_executor(
                None,
                lambda: self._client.get_object(Bucket=self._bucket, Key=key),
            )
            return resp["Body"].read()
        except Exception as exc:
            raise StorageError(f"S3 load failed for {key}: {exc}") from exc

    async def delete(self, key: str) -> None:
        import asyncio

        loop = asyncio.get_event_loop()
        await loop.run_in_executor(
            None,
            lambda: self._client.delete_object(Bucket=self._bucket, Key=key),
        )

    def public_url(self, key: str) -> str:
        base = settings.S3_ENDPOINT_URL or f"https://s3.{settings.S3_REGION}.amazonaws.com"
        return f"{base}/{self._bucket}/{key}"


# ── Factory ──


def get_storage_backend() -> StorageBackend:
    """
    FastAPI dependency.
    Returns the configured backend; swap by changing STORAGE_BACKEND in .env.
    """
    if settings.STORAGE_BACKEND == "s3":
        return S3StorageBackend()
    return LocalStorageBackend(settings.LOCAL_STORAGE_PATH)
