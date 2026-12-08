# 2. Database schema

Postgres 16 with the `pgvector` extension (Railway). SQLAlchemy 2.0 (async, asyncpg) with Alembic
migrations. Status values are stored as `text` with `CHECK` constraints rather than Postgres enums,
because they are easier to change in a migration. *Recommendation.*

## Relationships

```mermaid
erDiagram
    users ||--o{ documents : owns
    guest_sessions ||--o{ documents : owns
    users ||--o{ conversations : owns
    guest_sessions ||--o{ conversations : owns
    documents ||--o{ chunks : "split into"
    conversations ||--o{ messages : contains
```

Logged-in users and guests own the same kinds of data: documents, their chunks, conversations and
messages. The tables are shared; only the owner column differs.

| Table | Owner columns | Logged-in user's row | Guest's row |
|---|---|---|---|
| `documents` | `user_id`, `guest_session_id` | `user_id` set, `guest_session_id` NULL | `user_id` NULL, `guest_session_id` set |
| `chunks` | same (copied from the document) | same | same |
| `conversations` | same | same | same |
| `messages` | none: owned through `conversation_id` | | |

A `CHECK` constraint makes sure exactly one of the two owner columns is set. Every query goes
through an `Owner` value that adds the matching `WHERE` clause. `chunks` repeats the owner columns
only so vector search can filter by owner without a join. `messages` doesn't need them because it
always belongs to a conversation.

## Tables

### `users` (fastapi-users, `SQLAlchemyBaseUserTableUUID`)

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| email | varchar(320) UNIQUE NOT NULL | lower-cased |
| hashed_password | varchar(1024) NOT NULL | |
| is_active | bool NOT NULL default true | |
| is_superuser | bool NOT NULL default false | |
| is_verified | bool NOT NULL default false | email verification is out of MVP scope |
| created_at | timestamptz NOT NULL default now() | added by us |

### `guest_sessions`

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | issued by the server, stored by the browser in `sessionStorage` |
| created_at | timestamptz NOT NULL default now() | |
| last_seen_at | timestamptz NOT NULL default now() | updated by heartbeat and by every guest request |
| upload_count | int NOT NULL default 0 | counts uploads ever made, so delete-and-re-upload can't bypass the limit of 3 |
| question_count | int NOT NULL default 0 | limit 20 |

Indexes: `ix_guest_sessions_last_seen_at (last_seen_at)` for the cleanup query.

### `documents`

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | also used as the storage file name, so files never need renaming when the owner changes |
| user_id | uuid FK → users.id ON DELETE CASCADE, NULL | |
| guest_session_id | uuid FK → guest_sessions.id ON DELETE CASCADE, NULL | |
| filename | text NOT NULL | original name, sanitised, shown in citations |
| mime_type | text NOT NULL | detected from content, not from the extension |
| size_bytes | int NOT NULL | ≤ 10 MB |
| sha256 | char(64) NOT NULL | for duplicate warnings and integrity checks |
| page_count | int NULL | PDFs only |
| storage_backend | text NOT NULL CHECK in ('gdrive','railway') | backend the file was saved to |
| storage_key | text NOT NULL | Drive file id, or relative path on the volume |
| status | text NOT NULL CHECK in ('pending','processing','ready','failed') | |
| error_code | text NULL | e.g. `no_text_extracted`, `embedding_quota` |
| error_message | text NULL | short, user-safe |
| chunk_count | int NOT NULL default 0 | |
| created_at, updated_at | timestamptz NOT NULL | |
| processed_at | timestamptz NULL | |

Constraints and indexes:
- `ck_documents_one_owner CHECK ((user_id IS NULL) <> (guest_session_id IS NULL))`
- `ix_documents_user_created (user_id, created_at DESC)`
- `ix_documents_guest (guest_session_id)`
- `ix_documents_in_flight (status) WHERE status IN ('pending','processing')` for restart recovery

> **ON DELETE CASCADE removes rows, not files.** Cleanup and account deletion must delete the stored
> file first (using `storage_backend` + `storage_key`), then the rows.

### `chunks`

| Column | Type | Notes |
|---|---|---|
| id | bigint identity PK | |
| document_id | uuid FK → documents.id ON DELETE CASCADE NOT NULL | |
| user_id | uuid NULL | copied from the document so vector search can filter without a join |
| guest_session_id | uuid NULL | same |
| chunk_index | int NOT NULL | order within the document |
| content | text NOT NULL | |
| page_start | int NULL | first page this chunk covers (PDF) |
| page_end | int NULL | last page; usually the same as page_start |
| token_count | int NOT NULL | |
| embedding | vector(768) NOT NULL | gemini-embedding-001 at output_dimensionality=768 |
| created_at | timestamptz NOT NULL | |

Constraints and indexes:
- `ck_chunks_one_owner` (same rule as documents)
- `uq_chunks_document_index UNIQUE (document_id, chunk_index)`
- `ix_chunks_user (user_id)`, `ix_chunks_guest (guest_session_id)`
- `ix_chunks_embedding_hnsw USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)`

Search query shape (owner-scoped, ready documents only):

```sql
SET LOCAL hnsw.iterative_scan = relaxed_order;   -- pgvector ≥ 0.8: keep scanning until k rows pass the filter
SELECT c.id, c.content, c.page_start, c.page_end, d.filename, c.embedding <=> :q AS distance
FROM chunks c JOIN documents d ON d.id = c.document_id
WHERE c.user_id = :owner          -- or c.guest_session_id = :owner
  AND d.status = 'ready'
ORDER BY c.embedding <=> :q
LIMIT 5;
```

### `conversations`

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| user_id | uuid FK → users.id ON DELETE CASCADE, NULL | |
| guest_session_id | uuid FK → guest_sessions.id ON DELETE CASCADE, NULL | |
| title | text NOT NULL | first question, cut to 80 characters |
| created_at, updated_at | timestamptz NOT NULL | |

Constraints and indexes: `ck_conversations_one_owner`, `ix_conversations_user_updated (user_id, updated_at DESC)`,
`ix_conversations_guest (guest_session_id)`.

### `messages`

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| conversation_id | uuid FK → conversations.id ON DELETE CASCADE NOT NULL | |
| role | text NOT NULL CHECK in ('user','assistant') | |
| content | text NOT NULL | |
| citations | jsonb NOT NULL default '[]' | `[{document_id, chunk_id, filename, page}]`; filename is copied so history still reads correctly after a document is deleted (no FK on purpose) |
| status | text NOT NULL CHECK in ('complete','partial','error') default 'complete' | `partial` if the stream broke midway |
| provider | text NULL | `groq` / `openrouter` |
| model | text NULL | |
| prompt_tokens, completion_tokens | int NULL | from the provider's usage report |
| latency_ms | int NULL | time to last token |
| created_at | timestamptz NOT NULL | |

Index: `ix_messages_conversation_created (conversation_id, created_at)`.

## Migration order

1. `0001_enable_pgvector`: `CREATE EXTENSION IF NOT EXISTS vector;`
2. `0002_users_guest_sessions`
3. `0003_documents`
4. `0004_chunks` (with the HNSW index)
5. `0005_conversations_messages`

Changing `EMBEDDING_DIM` later means a new migration **and** re-embedding every chunk.
