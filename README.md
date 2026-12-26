# AI Resume Generator

Monorepo for the **AI Resume Generator** — ATS-optimized resume builder with Master Profile management, JD tailoring, STAR/XYZ bullet enhancement, SSE-streamed autonomous resume auditing with side-by-side diffs, PII protection, and WeasyPrint PDF export.

## Repository Structure

```text
ai_resume_generator/
├── backend/              # Unified Python (FastAPI) backend + MongoDB + WeasyPrint
├── frontend/             # Reserved for React / Next.js frontend
├── docs/
│   ├── api-contract.md   # REST + SSE contract & frontend integration snippets
│   ├── resume-schema.json# Canonical JSON Schema for MongoDB / Zod alignment
│   └── openapi.json      # Generated OpenAPI 3.1 specification
└── docker-compose.yml    # One-command local MongoDB + Backend stack
```

## Quick Start (Docker — Recommended for Frontend & Full-Stack Dev)

```bash
docker compose up --build
```

- API base URL: `http://localhost:8000`
- Live Swagger UI: `http://localhost:8000/docs`
- Health check: `http://localhost:8000/health`

By default, `LLM_PROVIDER=mock` runs offline so the entire API (including PDF/DOCX parsing, JD tailoring, ATS scoring, and SSE auto-improve diffs) works without paid LLM API keys.

### Switching to Gemini or OpenAI

Create `backend/.env` from `backend/.env.example` and configure either provider:

```env
# Google Gemini
LLM_PROVIDER=gemini
GEMINI_API_KEY=your-gemini-api-key
GEMINI_MODEL=gemini-2.5-flash

# Or OpenAI
LLM_PROVIDER=openai
OPENAI_API_KEY=your-openai-api-key
OPENAI_MODEL=gpt-4o-mini
```

## Local Backend Setup (Without Docker)

Requires Python 3.11+ and WeasyPrint system libraries (`libcairo2`, `libpango-1.0-0`, `libpangocairo-1.0-0`, `libgdk-pixbuf-2.0-0`) plus a MongoDB instance (local or MongoDB Atlas):

```bash
cd backend
cp .env.example .env
uv venv .venv && source .venv/bin/activate
uv pip install -e ".[dev]"
uvicorn app.main:app --reload
```

## Running Tests & Linting

Tests use `mongomock-motor` and the offline `mock` LLM provider, so no external MongoDB or API key is required:

```bash
cd backend
.venv/bin/pytest -v
.venv/bin/ruff check app tests
```

## Core Backend Features

- **Auth & Security:** Argon2id password hashing, short-lived JWT access tokens (15m), rotating SHA-256-hashed refresh tokens (7d, both JSON + HttpOnly cookie), per-user rate limiting, strict MongoDB ownership checks, and NoSQL injection sanitization.
- **Two-Layer PII Protection:** `personalInfo` is stripped completely before LLM tailoring/auditing calls; raw PDF/DOCX uploads run through a local regex PII scrubber (`[EMAIL_1]`, `[PHONE_1]`, etc.) before parsing and are restored locally.
- **Document Parsing:** Validates extension, MIME type, 5 MB limit, and magic bytes (`%PDF-` / `PK\x03\x04` DOCX archive), then extracts text via `PyMuPDF` and `python-docx`.
- **Hybrid ATS Scoring:** Deterministic keyword & section quality rubric combined with structured LLM audit findings.
- **ATS-Friendly PDF Export:** Renders `classic_ats` and `modern_minimal` single-column HTML/CSS templates into selectable-text PDFs with WeasyPrint.
