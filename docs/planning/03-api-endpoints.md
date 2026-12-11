# 3. API endpoints

Base URL: `https://<railway-domain>/api/v1`. JSON unless stated. CORS allows only `CORS_ORIGINS`
(the Vercel domain, plus `http://localhost:3000` in development).

Documents and chats live under a workspace in the URL: `/workspaces/{ws}/...`. Guests use the
same routes with their guest workspace id.

## Auth legend

| Label | Meaning |
|---|---|
| **Public** | no credentials |
| **User** | `Authorization: Bearer <JWT>` required |
| **Guest** | `X-Guest-Session-Id: <uuid>` of a live guest session |
| **Member** | a User who is a member of `{ws}` (any role), **or** a Guest whose guest workspace is `{ws}` |
| **Admin** | a User with role `owner` or `admin` in `{ws}`, **or** the Guest of `{ws}` (for documents) |
| **Owner** | a User with role `owner` in `{ws}` |

If both a JWT and a guest header are sent, the JWT wins. Workspaces you aren't in, and resources in
them, return **404**, not 403. Inside a workspace you're in, a role that's too low returns `403 forbidden_role`.

## Error format

```json
{ "error": { "code": "guest_question_limit", "message": "Guests can ask 20 questions per session.", "retry_after": null } }
```

| HTTP | Codes |
|---|---|
| 400 | `bad_request`, `personal_workspace_locked` (can't invite to or delete a personal workspace), `last_owner` |
| 401 | `unauthorized`, `guest_session_expired` |
| 403 | `forbidden_role`, `invite_wrong_email` (invite is locked to another email) |
| 404 | `not_found` |
| 409 | `document_not_ready`, `document_not_failed`, `already_member` |
| 410 | `invite_expired`, `invite_used`, `invite_revoked` |
| 413 | `file_too_large` |
| 415 | `unsupported_file_type`, `content_mismatch` |
| 422 | `validation_error` |
| 429 | `rate_limited` (sends `Retry-After`), `guest_file_limit`, `guest_question_limit`, `workspace_file_limit`, `workspace_member_limit`, `team_workspace_limit` |
| 503 | `llm_unavailable`, `embedding_unavailable` |

## Endpoints

### Health and app lifecycle

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| GET | `/health` | Public | – | `200 {status, db, pgvector, storage_backend}` |
| POST | `/app/open` | Public | – | `202 {}`. Starts guest cleanup in the background, skipped if one ran in the last 60 s. The frontend calls it on every app load (spec 4a). |

### Auth (fastapi-users, JWT bearer)

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| POST | `/auth/register` | Public | `{email, password, display_name?}` | `201 {id, email, display_name, personal_workspace_id}`. Creates the personal workspace in the same transaction. |
| POST | `/auth/jwt/login` | Public | form `username`, `password` | `200 {access_token, token_type:"bearer"}` |
| POST | `/auth/jwt/logout` | User | – | `204` (the frontend drops the token) |
| GET | `/users/me` | User | – | `200 {id, email, display_name, personal_workspace_id, created_at}` |
| PATCH | `/users/me` | User | `{display_name?, password?}` | `200 {user}` |
| DELETE | `/users/me` | User | – | `204`. Blocked with `last_owner` while the user owns a team workspace with other members. Otherwise deletes their personal and solely-owned workspaces (files first), then the account. |

Password reset and email verification are left out of the MVP. *Recommendation.*

### Workspaces

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| GET | `/workspaces` | User | – | `200 {items:[{id, name, kind, role, member_count, document_count}]}`; personal first |
| POST | `/workspaces` | User | `{name}` | `201 {workspace}` (kind `team`, caller becomes owner). Limit `USER_MAX_TEAM_WORKSPACES`. |
| GET | `/workspaces/{ws}` | Member | – | `200 {id, name, kind, role, usage:{files_used, files_limit, members, members_limit}}` |
| PATCH | `/workspaces/{ws}` | Admin (user) | `{name}` | `200 {workspace}` |
| DELETE | `/workspaces/{ws}` | Owner | – | `204`. Team only. Deletes files, then the workspace (cascade). |
| POST | `/workspaces/{ws}/transfer` | Owner | `{user_id}` | `200`. New owner must be a member; old owner becomes admin. |

### Members and invites (team workspaces only)

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| GET | `/workspaces/{ws}/members` | Member | – | `200 {items:[{user_id, email, display_name, role, joined_at}]}` |
| PATCH | `/workspaces/{ws}/members/{user_id}` | Admin (user) | `{role:"admin"\|"member"}` | `200 {member}`. Admins can't change the owner. |
| DELETE | `/workspaces/{ws}/members/{user_id}` | Admin (user), or yourself to leave | – | `204`. The owner can't leave without transferring first (`last_owner`). Their chats in this workspace are deleted with the membership. |
| POST | `/workspaces/{ws}/invites` | Admin (user) | `{role, email?}` | `201 {id, invite_url, role, email, expires_at}`. `invite_url` = `FRONTEND_BASE_URL/invite/<token>`; shown once. No email is sent (decision D9). |
| GET | `/workspaces/{ws}/invites` | Admin (user) | – | `200 {items:[{id, role, email, created_by, expires_at, status}]}` |
| DELETE | `/workspaces/{ws}/invites/{invite_id}` | Admin (user) | – | `204` (revokes) |
| GET | `/invites/{token}` | Public | – | `200 {workspace_name, role, inviter_name, expires_at, email_locked}` for the "You've been invited" page; unusable invites return their 410 code |
| POST | `/invites/{token}/accept` | User | – | `200 {workspace_id, role}`. Checks expiry, single use, and `email` match if set. |

### Guest sessions

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| POST | `/guest/sessions` | Public | – | `201 {guest_session_id, workspace_id, limits:{files:3, questions:20}, ttl_minutes:15}` |
| GET | `/guest/sessions/me` | Guest | – | `200 {guest_session_id, workspace_id, files_used, questions_used, limits, last_seen_at}` |
| POST | `/guest/heartbeat` | Guest | – | `204`. Returns `401 guest_session_expired` if already cleaned up; the frontend then starts a new session. |
| POST | `/guest/claim` | User **and** `X-Guest-Session-Id` | `{target_workspace_id?}` (default: personal workspace; must be Admin there) | `200 {workspace_id, documents_moved, conversations_moved}`. See decision D1. Errors: `410 guest_session_expired` (expired or already claimed), `409 claim_processing` + `Retry-After` (a file is still processing; the frontend retries), `429 workspace_file_limit`, 403/404 for the target. |

### Documents (shared within a workspace)

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| POST | `/workspaces/{ws}/documents` | Admin | `multipart/form-data` field `file` (PDF, DOCX or TXT, ≤ 10 MB) | `202 {document}` with `status:"pending"`; ingestion runs in the background |
| GET | `/workspaces/{ws}/documents` | Member | – | `200 {items:[document], usage:{files_used, files_limit}}`, newest first |
| GET | `/workspaces/{ws}/documents/{id}` | Member | – | `200 {document}`; polled every 2 s while `pending`/`processing` |
| GET | `/workspaces/{ws}/documents/{id}/file` | Member | – | `200` file stream. *Phase 7, nice to have.* |
| POST | `/workspaces/{ws}/documents/{id}/retry` | Admin | – | `202 {document}` back to `pending`; only for `failed` documents (`409 document_not_failed` otherwise). *Added in Phase 3.* |
| DELETE | `/workspaces/{ws}/documents/{id}` | Admin | – | `204`. Deletes from the document's own `storage_backend`, then the row. |

Document `error_code` values (set by ingestion, shown with `error_message`): `no_text_extracted`,
`parse_failed`, `encrypted_file`, `embedding_quota`, `embedding_unavailable`, `storage_unavailable`,
`interrupted` (a restart stopped it twice), `internal_error`. The UI offers Retry for the last five.

`document` = `{id, filename, mime_type, size_bytes, page_count, status, error_code, error_message, chunk_count, uploaded_by:{id, display_name}|null, created_at, processed_at}`.

### Chat (private to each person, inside a workspace)

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| GET | `/workspaces/{ws}/conversations` | Member | `?limit=20&cursor=` | `200 {items:[{id, title, updated_at}], next_cursor}`; **only the caller's own** |
| GET | `/workspaces/{ws}/conversations/{id}` | Member (creator only) | – | `200 {id, title, messages:[{id, role, content, citations, status, created_at}]}` |
| PATCH | `/workspaces/{ws}/conversations/{id}` | Member (creator only) | `{title}` | `200 {conversation}` |
| DELETE | `/workspaces/{ws}/conversations/{id}` | Member (creator only) | – | `204` |
| POST | `/workspaces/{ws}/chat/ask` | Member | `{question (1–2000 chars), conversation_id?, document_ids?}` | `200 text/event-stream` (below). Searches all `ready` documents in `{ws}`, or only `document_ids`. |

#### `/chat/ask` stream

Limits are checked before the stream starts and fail as normal JSON errors (`429`, `404`, `409`).
After that, every outcome arrives as an SSE event:

```
event: meta
data: {"conversation_id":"…","message_id":"…","provider":"groq","model":"openai/gpt-oss-120b"}

event: sources
data: {"sources":[{"chunk_id":12,"document_id":"…","filename":"leave-policy.pdf","page":4,"section":null,"distance":0.21}]}

event: token
data: {"text":"Employees get "}

event: done
data: {"citations":[{"filename":"leave-policy.pdf","page":4,"section":null,"chunk_id":12,"document_id":"…"}],"usage":{"prompt_tokens":2310,"completion_tokens":182},"questions_remaining":17}

event: error
data: {"code":"llm_unavailable","message":"The AI service is busy. Please try again in a minute."}
```

- Citations and sources also carry `snippet` (the first 600 characters of the chunk) so the UI can show
  what a citation points at, even in old chats. *Added in Phase 4.*
- A `: ping` comment is sent every 15 s; headers `Cache-Control: no-cache`, `X-Accel-Buffering: no`.
- With no `ready` document, the server replies with the fixed "I couldn't find this in your
  documents." text and makes no LLM call.
- The frontend reads the stream with `fetch` + `ReadableStream` (`EventSource` can't POST or send headers).

## Rate limits (in-memory, one replica)

Key: user id if logged in, else guest session id, else client IP (first `X-Forwarded-For` hop from
Railway's proxy: `X-Real-IP`, else the first `X-Forwarded-For` hop). Built as one ASGI middleware
on the `limits` library (slowapi's engine), because slowapi's decorators can't reach the
fastapi-users login/register routes. Rules live in `app/core/rate_limit.py`; `RATE_LIMIT_ENABLED=false`
turns them all off. Over the limit: `429 rate_limited`, "Slow down, try again in N seconds.", `Retry-After`.
*Phase 6 adjusted numbers (confirmed by the owner, 2026-12-10): login 30/min, sign-up 20/hour, guest uploads
6/min, because the plan's numbers blocked the browser tests run from one IP and made the 4th guest
file look rate limited instead of showing the 3-file limit.*

| Route | Guest | User | IP (public) |
|---|---|---|---|
| `POST …/chat/ask` | 5/min | 15/min | – |
| `POST …/documents` | 6/min | 10/min | – |
| `POST …/invites` | – | 20/hour | – |
| `POST /invites/{token}/accept`, `GET /invites/{token}` | – | – | 10/min |
| `POST /auth/jwt/login` | – | – | 30/min |
| `POST /auth/register` | – | – | 20/hour |
| `POST /guest/sessions` | – | – | 10/hour |
| `POST /app/open` | – | – | 10/min |
| everything else (not `/health`, not CORS preflights) | 60/min | 120/min | – (no identity: 120/min by IP) |

## Product limits (separate from rate limits)

| Limit | Value | Env var |
|---|---|---|
| Guest files per session (uploads ever) | 3 | `GUEST_MAX_FILES` |
| Guest questions per session | 20 | `GUEST_MAX_QUESTIONS` |
| Files per personal or team workspace | 50 | `WORKSPACE_MAX_FILES` |
| Members per team workspace | 100 | `WORKSPACE_MAX_MEMBERS` |
| Team workspaces a user can create | 3 | `USER_MAX_TEAM_WORKSPACES` |
| Invite lifetime | 7 days | `INVITE_TTL_HOURS` |

*The non-guest limits are a recommendation; the spec doesn't set them. They protect the free-tier quotas.*
