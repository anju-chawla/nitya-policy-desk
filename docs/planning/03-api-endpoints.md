# 3. API endpoints

Base URL: `https://<railway-domain>/api/v1`. JSON unless stated. CORS allows only `CORS_ORIGINS`
(the Vercel domain, plus `http://localhost:3000` in development).

## Auth legend

| Label | Meaning |
|---|---|
| **Public** | no credentials |
| **User** | `Authorization: Bearer <JWT>` required |
| **Owner** | either a valid JWT **or** `X-Guest-Session-Id: <uuid>` of a live guest session. If both are sent, the JWT wins. |

Resources that belong to someone else return **404**, not 403, so ids can't be probed.

## Error format

```json
{ "error": { "code": "guest_question_limit", "message": "Guests can ask 20 questions per session.", "retry_after": null } }
```

| HTTP | Codes |
|---|---|
| 400 | `bad_request` |
| 401 | `unauthorized`, `guest_session_expired` |
| 404 | `not_found` |
| 409 | `document_not_ready` |
| 413 | `file_too_large` |
| 415 | `unsupported_file_type`, `content_mismatch` |
| 422 | `validation_error` |
| 429 | `rate_limited` (slowapi, sends `Retry-After`), `guest_file_limit`, `guest_question_limit`, `user_file_limit` |
| 503 | `llm_unavailable` (primary and fallback both failed), `embedding_unavailable` |

## Endpoints

### Health and app lifecycle

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| GET | `/health` | Public | – | `200 {status:"ok", db:"ok", pgvector:"0.8.x", storage_backend:"gdrive"}` |
| POST | `/app/open` | Public | header `X-Guest-Session-Id` optional | `202 {}`. Starts guest cleanup in the background, skipped if one ran in the last 60 s. The frontend calls this once on every app load (spec 4a). |

### Auth (fastapi-users, JWT bearer)

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| POST | `/auth/register` | Public | `{email, password}` | `201 {id, email, is_active, is_verified, created_at}` |
| POST | `/auth/jwt/login` | Public | form `username`, `password` | `200 {access_token, token_type:"bearer"}` |
| POST | `/auth/jwt/logout` | User | – | `204` (the frontend drops the token; JWTs are stateless) |
| GET | `/users/me` | User | – | `200 {id, email, created_at, usage:{files, files_limit}}` |
| DELETE | `/users/me` | User | – | `204`. Deletes files from storage, then all rows. *Recommendation: include, it's cheap and good practice.* |

Password reset and email verification are left out of the MVP. *Recommendation.*

### Guest sessions

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| POST | `/guest/sessions` | Public | – | `201 {guest_session_id, limits:{files:3, questions:20}, ttl_minutes:15}` |
| GET | `/guest/sessions/me` | Owner (guest) | – | `200 {guest_session_id, files_used, questions_used, limits, last_seen_at}` |
| POST | `/guest/heartbeat` | Owner (guest) | – | `204`. Sets `last_seen_at = now()`. Returns `401 guest_session_expired` if it was already cleaned up, and the frontend then starts a new session. |
| POST | `/guest/claim` | User **and** `X-Guest-Session-Id` | – | `200 {documents_moved, conversations_moved}`. Moves the guest's documents, chunks and conversations to the user, then deletes the guest session. See decision D1. |

### Documents

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| POST | `/documents` | Owner | `multipart/form-data` field `file` (PDF, DOCX or TXT, ≤ 10 MB) | `202 {document}` with `status:"pending"`. Parsing, chunking and embedding run in a background task. |
| GET | `/documents` | Owner | – | `200 {items:[document], usage:{files_used, files_limit}}`, newest first |
| GET | `/documents/{id}` | Owner | – | `200 {document}`. The frontend polls this every 2 s while the status is `pending` or `processing`. |
| GET | `/documents/{id}/file` | Owner | – | `200` file stream with the stored `mime_type`, so users can check the original wording. *Recommendation: Phase 6, nice to have.* |
| DELETE | `/documents/{id}` | Owner | – | `204`. Deletes from the document's own `storage_backend`, then the row (chunks cascade). |

`document` = `{id, filename, mime_type, size_bytes, page_count, status, error_code, error_message, chunk_count, storage_backend, created_at, processed_at}`.

### Chat

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| GET | `/conversations` | Owner | `?limit=20&cursor=` | `200 {items:[{id, title, updated_at}], next_cursor}` |
| GET | `/conversations/{id}` | Owner | – | `200 {id, title, messages:[{id, role, content, citations, status, created_at}]}` |
| PATCH | `/conversations/{id}` | Owner | `{title}` | `200 {conversation}` |
| DELETE | `/conversations/{id}` | Owner | – | `204` |
| POST | `/chat/ask` | Owner | `{question (1–2000 chars), conversation_id?: uuid, document_ids?: uuid[]}` | `200 text/event-stream` (below). Creates the conversation when `conversation_id` is missing. |

#### `/chat/ask` stream

Before the stream starts, the server checks the limits and returns a normal JSON error (`429`,
`404`, `409`) if they fail. After that, every outcome arrives as an SSE event:

```
event: meta
data: {"conversation_id":"…","message_id":"…","provider":"groq","model":"openai/gpt-oss-120b"}

event: sources
data: {"sources":[{"chunk_id":12,"document_id":"…","filename":"leave-policy.pdf","page":4,"distance":0.21}]}

event: token
data: {"text":"Employees get "}

… more token events …

event: done
data: {"citations":[{"filename":"leave-policy.pdf","page":4,"chunk_id":12,"document_id":"…"}],"usage":{"prompt_tokens":2310,"completion_tokens":182},"questions_remaining":17}

event: error
data: {"code":"llm_unavailable","message":"The AI service is busy. Please try again in a minute."}
```

- A `: ping` comment is sent every 15 s so proxies keep the connection open.
- Response headers: `Cache-Control: no-cache`, `X-Accel-Buffering: no`.
- If no document is `ready`, the server replies with the fixed "I couldn't find this in your
  documents." text and makes no LLM call.
- The frontend reads the stream with `fetch` + `ReadableStream`, because `EventSource` can't send a
  POST body or an `Authorization` header.

## Rate limits (slowapi, in-memory, one replica)

Key function: user id if logged in, else guest session id, else client IP (first `X-Forwarded-For`
hop set by Railway's proxy). *Numbers are a recommendation, all set in config.*

| Route | Guest | User | IP (public) |
|---|---|---|---|
| `POST /chat/ask` | 5/min | 15/min | – |
| `POST /documents` | 3/min | 10/min | – |
| `POST /auth/jwt/login` | – | – | 5/min |
| `POST /auth/register` | – | – | 3/hour |
| `POST /guest/sessions` | – | – | 10/hour |
| `POST /app/open` | – | – | 10/min |
| everything else | 60/min | 120/min | – |

Product limits, separate from rate limits: guests get **3 files** and **20 questions** per session.
Logged-in users get **25 files** (`USER_MAX_FILES`). *That user limit is a recommendation; the spec doesn't set one.*
