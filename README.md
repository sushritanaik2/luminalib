# LuminaLib

> A next-generation, content-aware intelligent library system built with FastAPI, PostgreSQL, Celery, and a local LLM (Llama 3 via Ollama).

---

## Quick Start (One Command)

```bash
# 1. Clone the repo
git clone https://github.com/sushritanaik2/luminalib && cd luminalib

# 2. Copy env (defaults work out of the box in mock LLM mode)
cp .env.example .env

# 3. Start everything
docker-compose up --build
```

The API will be available at **http://localhost:8000**  
Interactive docs: **http://localhost:8000/docs**  
MinIO console: **http://localhost:9001** (user: `minioadmin`, pass: `minioadmin`)

---

## With GPU / Ollama (Llama 3)

```bash
# Start with the gpu profile to include the Ollama service
docker-compose --profile gpu up --build
```

Then update `.env`:
```
LLM_BACKEND=ollama
```

---

## With S3 / MinIO

```env
STORAGE_BACKEND=s3
S3_ENDPOINT_URL=http://minio:9000
S3_ACCESS_KEY_ID=minioadmin
S3_SECRET_ACCESS_KEY=minioadmin
S3_BUCKET_NAME=luminalib-books
```

---

## With OpenAI

```env
LLM_BACKEND=openai
OPENAI_API_KEY=sk-your-key
OPENAI_MODEL=gpt-4o-mini
```

---

## API Reference

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| POST | `/api/v1/auth/signup` |No | Register a new user |
| POST | `/api/v1/auth/login` | No | Get JWT tokens |
| GET | `/api/v1/auth/me` |Yes | Get own profile |
| PUT | `/api/v1/auth/me` | Yes | Update profile |
| POST | `/api/v1/auth/signout` | Yes | Signout |
| POST | `/api/v1/books` | Yes | Upload book + metadata |
| GET | `/api/v1/books` | Yes | List books (paginated) |
| PUT | `/api/v1/books/{id}` | Yes | Update book |
| DELETE | `/api/v1/books/{id}` | Yes | Delete book |
| POST | `/api/v1/books/{id}/borrow` | Yes | Borrow a book |
| POST | `/api/v1/books/{id}/return` | Yes | Return a book |
| POST | `/api/v1/books/{id}/reviews` | Yes | Submit review (must have borrowed) |
| GET | `/api/v1/books/{id}/analysis` | Yes | GenAI review consensus |
| GET | `/api/v1/recommendations` | Yes | ML-based recommendations |
| POST | `/api/v1/preferences` | Yes | Add user preference |
| GET | `/health` | No | Health check |

---

## Example Flow

```bash
# 1. Sign up
curl -X POST http://localhost:8000/api/v1/auth/signup \
  -H "Content-Type: application/json" \
  -d '{"email":"alice@example.com","username":"alice","password":"password123"}'

# 2. Login
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"alice@example.com","password":"password123"}' | jq -r .access_token)

# 3. Upload a book
curl -X POST http://localhost:8000/api/v1/books \
  -H "Authorization: Bearer $TOKEN" \
  -F "title=Dune" \
  -F "author=Frank Herbert" \
  -F "genre=sci-fi" \
  -F "tags=space,epic,politics" \
  -F "file=@/path/to/dune.txt"

# 4. Borrow the book
curl -X POST http://localhost:8000/api/v1/books/{BOOK_ID}/borrow \
  -H "Authorization: Bearer $TOKEN"

# 5. Submit a review
curl -X POST http://localhost:8000/api/v1/books/{BOOK_ID}/reviews \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"rating":5,"content":"An absolute masterpiece. The world-building is unparalleled."}'

# 6. Get AI analysis
curl http://localhost:8000/api/v1/books/{BOOK_ID}/analysis \
  -H "Authorization: Bearer $TOKEN"

# 7. Add preference and get recommendations
curl -X POST http://localhost:8000/api/v1/preferences \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"preference_type":"genre","value":"sci-fi","weight":1.0}'

curl http://localhost:8000/api/v1/recommendations \
  -H "Authorization: Bearer $TOKEN"
```

---

## Project Structure

```
luminalib/
├── app/
│   ├── api/v1/endpoints/    # Route handlers (auth, books, reviews, recommendations)
│   ├── core/                # Config, security, exceptions, logging
│   ├── db/                  # SQLAlchemy engine + session
│   ├── models/              # ORM models
│   ├── schemas/             # Pydantic request/response schemas
│   ├── services/            # Storage & LLM abstractions (swappable backends)
│   ├── tasks/               # Celery tasks (async LLM jobs)
│   ├── ml/                  # Recommendation engine
│   └── main.py              # App factory
├── alembic/                 # DB migrations
├── docker-compose.yml       # Full stack orchestration
├── Dockerfile               # API service image
├── Dockerfile.worker        # Celery worker image
├── .env.example             # Environment template
├── ARCHITECTURE.md          # Design decisions
└── README.md
```

---

## Development

```bash
# Run locally without Docker
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Start dependencies only
docker-compose up postgres redis -d

# Run API
uvicorn app.main:app --reload

# Run worker
celery -A app.tasks.celery_app:celery_app worker --loglevel=info
```

### Linting & Formatting

```bash
black app/
isort app/
flake8 app/
mypy app/
```

---

## Monitoring (Optional)

```bash
# Start with monitoring profile for Flower (Celery task monitor)
docker-compose --profile monitoring up

# Flower UI: http://localhost:5555
```
