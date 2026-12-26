# Frontend ↔ Backend API Contract

Base URL (local): `http://localhost:8000`
API Prefix: `/api/v1`
Interactive Swagger UI: `http://localhost:8000/docs`
Machine-readable specs: [`docs/openapi.json`](./openapi.json) · [`docs/resume-schema.json`](./resume-schema.json)

---

## 1. Conventions

- **JSON casing:** All request and response payloads use **`camelCase`** keys.
- **Stable UUIDs:** Every section item (`experience[]`, `education[]`, `projects[]`, `skills[]`, `certifications[]`) and every bullet (`bullets[]`, `highlights[]`) carries a stable UUID `id`. Always preserve these IDs when updating forms so AI diffs (`entryId`, `bulletId`) map cleanly to exact bullets in `react-diff-viewer`.
- **Errors:** Standard FastAPI JSON format `{ "detail": "Human-readable error message" }` (or Pydantic validation error array for `422`).
- **Ownership:** Every profile/resume route is strictly scoped to the authenticated user; foreign resource IDs return `404`.

---

## 2. Authentication Flow

Tokens are returned in **both** the JSON response body (`accessToken`, `refreshToken`) and an `HttpOnly` `refresh_token` cookie.

| Method | Endpoint | Body | Notes |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/auth/register` | `{ email, password, fullName }` | Returns `201` + tokens + creates initial Master Profile |
| `POST` | `/api/v1/auth/login` | `{ email, password }` | Returns `200` + tokens |
| `POST` | `/api/v1/auth/refresh` | `{ refreshToken? }` (or cookie) | Rotates refresh token; old refresh token is revoked |
| `POST` | `/api/v1/auth/logout` | `{ refreshToken? }` (or cookie) | Revokes refresh token, returns `204` |
| `GET` | `/api/v1/auth/me` | — | Requires `Authorization: Bearer <accessToken>` |

Send `Authorization: Bearer <accessToken>` on all protected routes. When a call returns `401`, call `/api/v1/auth/refresh` once and retry.

---

## 3. Master Profile & Resume Upload

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/v1/profile` | Fetch the user's Master Profile |
| `PUT` | `/api/v1/profile` | Update the user's Master Profile (see `docs/resume-schema.json`) |
| `POST` | `/api/v1/profile/upload?save=false` | `multipart/form-data` with `file` (PDF/DOCX ≤ 5 MB). Scrubs PII locally, parses into structured JSON, restores PII. Pass `save=true` to persist directly into Master Profile. |

---

## 4. Tailored Resumes, Diff Approval & PDF Export

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/v1/templates` | List available ATS templates (`classic_ats`, `modern_minimal`) |
| `GET` | `/api/v1/resumes` | List summaries of user's tailored resumes |
| `POST` | `/api/v1/resumes` | Create resume (`{ title, templateId, cloneFromMaster: true }`) |
| `GET` | `/api/v1/resumes/{id}` | Full resume document + `atsReport` + `pendingChanges` |
| `PUT` | `/api/v1/resumes/{id}` | Update `title`, `templateId`, `targetJob`, and/or `content` |
| `DELETE` | `/api/v1/resumes/{id}` | Delete resume (`204`) |
| `POST` | `/api/v1/resumes/{id}/changes/apply` | Accept/reject AI diff proposals: `{ acceptIds, rejectIds, acceptAll, rejectAll }`. Automatically recomputes `atsReport`. |
| `POST` | `/api/v1/resumes/{id}/preview-html?templateId=...` | Returns canonical rendered HTML (`text/html`) matching the PDF layout |
| `POST` | `/api/v1/resumes/{id}/export/pdf?templateId=...` | Returns print-ready, selectable-text `application/pdf` binary |

### Downloading PDF in React

```ts
const res = await fetch(`${API_BASE}/api/v1/resumes/${resumeId}/export/pdf`, {
  method: "POST",
  headers: { Authorization: `Bearer ${accessToken}` },
});
const blob = await res.blob();
const url = URL.createObjectURL(blob);
const a = document.createElement("a");
a.href = url;
a.download = "resume.pdf";
a.click();
URL.revokeObjectURL(url);
```

---

## 5. AI & ATS Endpoints

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `POST` | `/api/v1/ai/enhance-bullet` | Rewrite one bullet into 2–3 STAR/XYZ variants with metric placeholders |
| `POST` | `/api/v1/ai/tailor-jd` | Extract JD keywords, compute hybrid ATS report, and save diff proposals on the resume |
| `POST` | `/api/v1/ai/ats-score` | Fast ATS score recalculation as the user edits |
| `POST` | `/api/v1/ai/auto-improve` | **SSE stream** (`text/event-stream`) auditing & rewriting a saved resume |
| `POST` | `/api/v1/ai/auto-improve/upload` | **SSE stream** (`multipart/form-data`: `file`, `title?`, `job_description?`) — uploads a PDF/DOCX, creates a resume, and streams autonomous improvements |

### SSE Event Format (`/ai/auto-improve` & `/ai/auto-improve/upload`)

Events emitted in order:
1. `event: stage` — `{ "stage": "scrubbing_pii" | "analyzing_ats" | "auditing_and_rewriting" | "finalizing", "progress": 15..95, "message": "..." }`
2. `event: ats_snapshot` — `{ "atsReport": { ... } }`
3. `event: change` — emitted once per proposed diff:
   ```json
   {
     "changeId": "uuid",
     "section": "experience",
     "entryId": "exp-uuid",
     "bulletId": "bullet-uuid",
     "before": "Worked on backend APIs",
     "after": "Engineered backend APIs leveraging FastAPI, reducing latency by [X%]...",
     "reason": "Replaced passive phrasing and aligned with target keyword 'FastAPI'.",
     "category": "ats_keyword",
     "status": "pending"
   }
   ```
4. `event: complete` — `{ "resumeId": "...", "progress": 100, "auditFindings": [...], "atsReport": {...}, "pendingChanges": [...] }`

Because `POST` requests with `Authorization` headers cannot use browser `EventSource` directly, consume SSE with `fetch` + `ReadableStream` (or `@microsoft/fetch-event-source`):

```ts
const res = await fetch(`${API_BASE}/api/v1/ai/auto-improve`, {
  method: "POST",
  headers: {
    "Content-Type": "application/json",
    Authorization: `Bearer ${accessToken}`,
  },
  body: JSON.stringify({ resumeId, targetJobDescription }),
});

const reader = res.body!.getReader();
const decoder = new TextDecoder();
let buffer = "";

while (true) {
  const { value, done } = await reader.read();
  if (done) break;
  buffer += decoder.decode(value, { stream: true });
  const frames = buffer.split("\n\n");
  buffer = frames.pop() ?? "";
  for (const frame of frames) {
    const eventLine = frame.match(/^event:\s*(.+)$/m)?.[1];
    const dataLine = frame.match(/^data:\s*(.+)$/m)?.[1];
    if (eventLine && dataLine) {
      handleSseEvent(eventLine, JSON.parse(dataLine));
    }
  }
}
```
