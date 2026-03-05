# LuminaLib — Architecture Document

## Table of Contents
1. [System Overview](#system-overview)
2. [DB Schema: User Preferences](#db-schema-user-preferences)
3. [Async LLM Strategy](#async-llm-strategy)
4. [ML Recommendation Model](#ml-recommendation-model)
5. [Storage Abstraction](#storage-abstraction)
6. [LLM Abstraction](#llm-abstraction)
7. [Security Design](#security-design)
8. [Component Swappability](#component-swappability)

---

## System Overview

```
┌─────────────┐     HTTP      ┌──────────────────┐
│   Client    │ ────────────▶ │  FastAPI  (8000)  │
└─────────────┘               └────────┬─────────┘
                                       │ async SQLAlchemy
                               ┌───────▼────────┐
                               │  PostgreSQL 16  │
                               └────────────────┘
                                       │
                               ┌───────▼────────┐
                               │     Redis       │ ◀── Celery broker
                               └───────┬────────┘
                                       │ tasks
                               ┌───────▼────────┐
                               │ Celery Worker   │
                               │  • Summarise    │
                               │  • Consensus    │
                               │  • Sentiment    │
                               └───────┬────────┘
                                       │
                    ┌──────────────────┼──────────────────┐
                    ▼                  ▼                   ▼
            ┌──────────┐      ┌───────────────┐   ┌─────────────┐
            │  Ollama  │      │ Local Storage │   │   MinIO/S3  │
            │  llama3  │      │  /app/storage │   │  (optional) │
            └──────────┘      └───────────────┘   └─────────────┘
```

---

## DB Schema: User Preferences

### Design Choice: Hybrid Explicit + Implicit Preferences

Rather than storing preferences as a simple `genres[]` array on the user row,
we use a dedicated `user_preferences` table with a typed row-per-preference design.

```sql
CREATE TABLE user_preferences (
    id              UUID PRIMARY KEY,
    user_id         UUID REFERENCES users(id),
    preference_type VARCHAR(50),   -- 'genre' | 'tag' | 'author'
    value           VARCHAR(255),  -- e.g. 'sci-fi', 'Tolkien'
    weight          FLOAT,         -- 0.0–1.0
    source          VARCHAR(20),   -- 'explicit' | 'implicit'
    updated_at      TIMESTAMPTZ
);
```

**Why this design?**

| Concern | Decision |
|---|---|
| **Explicit preferences** | Users declare genre/tag/author preferences via API. These start at `weight=1.0`. |
| **Implicit preferences** | A background task can upsert rows with `source='implicit'` derived from borrow history. Weight decays over time. |
| **Extensibility** | Adding a new preference type (e.g. `language`, `decade`) requires zero schema changes. |
| **ML input** | The recommender reads this table as a feature vector, joining it with the book feature space. |
| **Collaborative signal** | The `borrow_records` + `reviews` tables provide cross-user signals independently. |

**Alternative considered:** JSONB column on users. Rejected because it makes partial updates, indexing, and weighted queries harder.

---

## Async LLM Strategy

Three LLM-triggered operations exist in LuminaLib:

| Trigger | Task | Latency |
|---|---|---|
| Book uploaded | `generate_book_summary` | 5–30s |
| Review submitted | `update_review_consensus` | 5–30s |
| Review submitted | `analyze_review_sentiment` | 1–5s |

### Architecture: Celery + Redis

LLM calls are **never made inside the FastAPI request cycle**. The API returns immediately (HTTP 201) and dispatches a Celery task via `.delay()`.

```
POST /books  →  DB insert  →  generate_book_summary.delay(book_id)  →  200 OK
                                         │
                              [Redis queue]
                                         │
                              [Celery Worker]
                                         │
                              OllamaBackend.complete(prompt)
                                         │
                              UPDATE books SET ai_summary=...
```

**Status tracking:** The `summary_status` field on `Book` transitions through:
`pending → processing → done | failed`

This allows the client to poll `GET /books/{id}` and display a loading state.

**Retry strategy:** Celery tasks use `max_retries=3` with exponential backoff via `tenacity`, handling transient Ollama/OpenAI failures gracefully.

---

## ML Recommendation Model

### Strategy: Hybrid Content-Based + Collaborative Filtering

```
Score(book) = α × ContentScore + (1−α) × CollaborativeScore
```
Default α = 0.6 (tunable).

#### Content-Based Component

1. Build a TF-IDF feature matrix from all books using: `title + author + genre + tags + description`.
2. Build a user profile pseudo-document by repeating `UserPreference.value` proportional to `weight`.
3. Compute cosine similarity between the user profile vector and each candidate book vector.

**Why TF-IDF?** Lightweight, no training required, works well even with sparse data. Can be upgraded to sentence embeddings (e.g. `sentence-transformers`) with zero interface changes.

#### Collaborative Filtering Component

1. Build a user × book rating matrix from `BorrowRecord` (implicit signal = 3.0) and `Review` (explicit signal = rating 1–5).
2. Compute cosine similarity between the target user's vector and all other users.
3. Predict ratings for un-borrowed books as a similarity-weighted average.

**Why cosine similarity CF?** Simple, interpretable, no training required, degrades gracefully with sparse data. Can be replaced with ALS (Alternating Least Squares) via `implicit` library or a neural CF model by implementing the same `RecommendationEngine.recommend()` interface.

#### Cold Start Handling

- New users with no borrow history: α shifts to 1.0 (pure content-based using explicit preferences).
- New books: fall back to metadata-only content scoring.

---

## Storage Abstraction

The `StorageBackend` abstract class provides three methods: `save`, `load`, `delete`.

```python
# Switch from local to S3/MinIO:
STORAGE_BACKEND=s3   # in .env — zero code changes
```

Both implementations are in `app/services/storage.py`. FastAPI injects the correct one via the `get_storage_backend()` factory dependency.

---

## LLM Abstraction

The `LLMBackend` abstract class exposes a single `complete(prompt, max_tokens)` method.

```python
# Switch from mock to Ollama:
LLM_BACKEND=ollama   # in .env — zero code changes

# Switch from Ollama to OpenAI:
LLM_BACKEND=openai   # in .env — zero code changes
```

**Prompt engineering** is centralised in `PromptTemplates` (not scattered across endpoints), making it easy to A/B test prompts.

---

## Security Design

- **Passwords:** bcrypt via `passlib` (work factor 12).
- **JWT:** HS256, short-lived access tokens (60 min) + long-lived refresh tokens (7 days).
- **Token type claim:** Prevents refresh tokens from being used as access tokens.
- **Signout:** Stateless JWT doesn't support true invalidation without a denylist. Production implementation should store token JTI in Redis with TTL equal to remaining token lifetime.
- **Non-root Docker:** Both `api` and `worker` images run as non-root users.

---

## Component Swappability Matrix

| Component | Current | Swap to | Config change |
|---|---|---|---|
| File storage | Local disk | AWS S3 / MinIO | `STORAGE_BACKEND=s3` |
| LLM provider | Mock | Ollama llama3 | `LLM_BACKEND=ollama` |
| LLM provider | Mock | OpenAI | `LLM_BACKEND=openai` |
| Task queue | Celery+Redis | Any AMQP broker | `CELERY_BROKER_URL=amqp://...` |
| Recommendation | TF-IDF + CF | Neural / ALS | Implement `RecommendationEngine` |
| DB | PostgreSQL | Any SQLAlchemy async dialect | `DATABASE_URL=...` |
