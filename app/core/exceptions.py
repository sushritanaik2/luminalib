"""
Domain-specific exceptions used across the application.
"""
from __future__ import annotations


class LuminaLibError(Exception):
    """Base application error."""


class NotFoundError(LuminaLibError):
    """Resource not found."""


class ConflictError(LuminaLibError):
    """Resource already exists / conflicting state."""


class ForbiddenError(LuminaLibError):
    """Action not permitted for the current user."""


class UnauthorizedError(LuminaLibError):
    """Authentication required or failed."""


class ValidationError(LuminaLibError):
    """Business-rule validation failure."""


class StorageError(LuminaLibError):
    """File storage operation failed."""


class LLMError(LuminaLibError):
    """LLM provider error."""
