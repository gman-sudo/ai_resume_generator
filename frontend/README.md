# Frontend Workspace

This folder is reserved for the **React / Next.js** frontend application.

## Connecting to the Backend Locally

1. From the repository root, start the backend and MongoDB with one command:
   ```bash
   docker compose up --build
   ```
   By default, Docker Compose runs with `LLM_PROVIDER=mock`, so every AI endpoint (including SSE streaming and diffs) works out of the box without needing Gemini or OpenAI API keys.

2. Explore the live interactive API docs:
   - Swagger UI: `http://localhost:8000/docs`
   - OpenAPI JSON: `http://localhost:8000/openapi.json`

3. Reference contracts in `../docs/`:
   - [`docs/api-contract.md`](../docs/api-contract.md) — Auth flow, REST endpoints, SSE event payloads, and error format
   - [`docs/resume-schema.json`](../docs/resume-schema.json) — Canonical JSON Schema for MongoDB documents (use to mirror Zod schemas)

4. CORS is pre-configured for `http://localhost:3000` (Next.js) and `http://localhost:5173` (Vite).
