"""
LLM abstraction layer.

Interface: LLMBackend
Implementations:
  - OllamaBackend   (local Llama 3 via Ollama)
  - OpenAIBackend   (OpenAI-compatible API)
  - MockBackend     (deterministic responses for testing / demo without GPU)

Swapping providers requires only changing LLM_BACKEND in .env.
Prompt templates are managed centrally in this module for reusability.
"""
from __future__ import annotations

import abc
import textwrap

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from app.core.config import get_settings
from app.core.exceptions import LLMError
from app.core.logging import get_logger

logger = get_logger(__name__)
settings = get_settings()


# ── Prompt Templates ──


class PromptTemplates:
    """Centralised, structured prompt engineering."""

    @staticmethod
    def book_summary(text: str) -> str:
        preview = text[:4000]  # stay within context window
        return textwrap.dedent(f"""
            You are a professional librarian and literary critic.

            Below is an excerpt from a book. Write a concise summary (3-5 sentences)
            that captures the main themes, plot, and tone. Be factual and neutral.

            BOOK CONTENT:
            ---
            {preview}
            ---

            SUMMARY:
        """).strip()

    @staticmethod
    def review_consensus(reviews: list[dict]) -> str:
        formatted = "\n".join(
            f"- Rating {r['rating']}/5: {r['content'][:300]}" for r in reviews[:20]
        )
        return textwrap.dedent(f"""
            You are a book review analyst.

            Below are reader reviews for a book. Synthesize them into a single
            balanced consensus paragraph (4-6 sentences). Mention common praise,
            common criticism, and overall sentiment.

            REVIEWS:
            ---
            {formatted}
            ---

            CONSENSUS SUMMARY:
        """).strip()

    @staticmethod
    def sentiment_label(review_text: str) -> str:
        return textwrap.dedent(f"""
            Classify the sentiment of the following book review.
            Respond with exactly one word: positive, neutral, or negative.

            REVIEW: {review_text[:500]}

            SENTIMENT:
        """).strip()


# ── Interface ──


class LLMBackend(abc.ABC):
    """Abstract LLM interface."""

    @abc.abstractmethod
    async def complete(self, prompt: str, max_tokens: int = 512) -> str:
        """Return the model's text completion for *prompt*."""


# ── Ollama Implementation ──


class OllamaBackend(LLMBackend):
    def __init__(self) -> None:
        self._base_url = settings.OLLAMA_BASE_URL
        self._model = settings.OLLAMA_MODEL

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    async def complete(self, prompt: str, max_tokens: int = 512) -> str:
        async with httpx.AsyncClient(timeout=120.0) as client:
            try:
                resp = await client.post(
                    f"{self._base_url}/api/generate",
                    json={
                        "model": self._model,
                        "prompt": prompt,
                        "stream": False,
                        "options": {"num_predict": max_tokens},
                    },
                )
                resp.raise_for_status()
                return resp.json()["response"].strip()
            except httpx.HTTPError as exc:
                raise LLMError(f"Ollama request failed: {exc}") from exc


# ── OpenAI Implementation ──


class OpenAIBackend(LLMBackend):
    def __init__(self) -> None:
        self._api_key = settings.OPENAI_API_KEY
        self._model = settings.OPENAI_MODEL

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    async def complete(self, prompt: str, max_tokens: int = 512) -> str:
        async with httpx.AsyncClient(timeout=60.0) as client:
            try:
                resp = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json={
                        "model": self._model,
                        "messages": [{"role": "user", "content": prompt}],
                        "max_tokens": max_tokens,
                    },
                )
                resp.raise_for_status()
                return resp.json()["choices"][0]["message"]["content"].strip()
            except httpx.HTTPError as exc:
                raise LLMError(f"OpenAI request failed: {exc}") from exc


# ── Mock Implementation ──


class MockLLMBackend(LLMBackend):
    """Returns deterministic placeholder text — no GPU required."""

    async def complete(self, prompt: str, max_tokens: int = 512) -> str:
        if "summary" in prompt.lower() or "BOOK CONTENT" in prompt:
            return (
                "This book presents a compelling narrative exploring themes of identity, "
                "discovery, and human resilience. The author weaves together multiple "
                "perspectives to create a rich tapestry of interconnected stories. "
                "The writing style is accessible yet thoughtful, making it suitable "
                "for a wide audience. Overall, it is a memorable and rewarding read."
            )
        if "consensus" in prompt.lower() or "REVIEWS" in prompt:
            return (
                "Readers generally respond positively to this book, praising its "
                "engaging narrative and well-developed characters. Common themes in "
                "reviews include appreciation for the author's prose style and the "
                "emotional depth of the story. Some readers found certain sections "
                "slow-paced, but the majority agree it is a worthwhile read."
            )
        if "sentiment" in prompt.lower() or "SENTIMENT" in prompt:
            return "positive"
        return "This is a generated response from the mock LLM backend."


# ── Factory ──


def get_llm_backend() -> LLMBackend:
    """
    FastAPI / Celery dependency.
    Returns the configured LLM backend; swap by changing LLM_BACKEND in .env.
    """
    backend = settings.LLM_BACKEND
    if backend == "ollama":
        return OllamaBackend()
    if backend == "openai":
        return OpenAIBackend()
    return MockLLMBackend()
