# 2. Database schema

Postgres 16 with the `pgvector` extension (Railway). SQLAlchemy 2.0 (async, asyncpg) with Alembic
migrations. Status values are stored as `text` with `CHECK` constraints rather than Postgres enums,
because they are easier to change in a migration. *Recommendation.*

## The model in one paragraph

All data lives in a **workspace**. Documents belong to a workspace and are shared by everyone in
it, so HR uploads a policy once and every member can ask about it. Chats are **private to the person
who started them**, even inside a shared workspace. There are three kinds of workspace:

| Kind | Created | Members | Typical use |
|---|---|---|---|
| `personal` | automatically when someone registers | just that user (owner) | portfolio demo: "upload my own docs" |
| `team` | by a user, who becomes its owner | invited users with roles | a company pilot: HR uploads, employees ask |
| `guest` | automatically when a guest session starts | nobody (the guest session acts as owner) | try-it-now visitors; deleted after 15 min idle |

**Guest churn is kept away from real data:** every content row carries an `is_guest` flag, and the
two biggest tables (`chunks`, `messages`) are **partitioned** on it. Guest rows live in their own
physical tables with their own indexes. Constant guest inserts and deletes never bloat the tables
or wear down the vector index that registered workspaces search.

## Relationships

```mermaid
erDiagram
    users ||--o{ workspace_members : "is member via"
    workspaces ||--o{ workspace_members : has
    workspaces ||--o{ workspace_invites : has
    workspaces ||--o| guest_sessions : "guest workspace of"
    workspaces ||--o{ documents : contains
    documents ||--o{ chunks : "split into"
    workspaces ||--o{ conversations : contains
    users ||--o{ conversations : starts
    conversations ||--o{ messages : contains
```

How to read it: `||--o{` is "one to zero or more", and `||--o|` is "one to zero or one".
- A user joins many workspaces, and a workspace has many members. `workspace_members` is the link
  table that also stores the role.
- A workspace has many documents. Each document is split into many chunks.
- A workspace has many conversations. Each conversation is started by one user (or the guest) and
  holds many messages.
- A guest workspace has exactly one guest session. Deleting the workspace removes everything in it.

## Roles

| Action | owner | admin | member | guest (own guest workspace) |
|---|---|---|---|---|
| List documents, ask questions, own chat history | ✓ | ✓ | ✓ | ✓ |
| Upload and delete documents | ✓ | ✓ | – | ✓ |
| Invite, remove members, change roles | ✓ | ✓ (not the owner) | – | – |
| Rename workspace | ✓ | ✓ | – | – |
| Delete workspace, transfer ownership | ✓ | – | – | – |

Personal workspaces can't have other members and can't be deleted (they go when the account does).

## Tables

### `users` (fastapi-users, `SQLAlchemyBaseUserTableUUID`)

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| email | varchar(320) UNIQUE NOT NULL | lower-cased |
| hashed_password | varchar(1024) NOT NULL | |
| is_active, is_superuser, is_verified | bool NOT NULL | fastapi-users defaults; email verification is out of MVP scope |
| display_name | text NULL | shown in member lists |
| created_at | timestamptz NOT NULL default now() | |

### `workspaces`

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| kind | text NOT NULL CHECK in ('personal','team','guest') | never changes after creation |
| name | text NOT NULL | "Dana's workspace", "Nitya HR Policies", "Guest" |
| created_by_user_id | uuid FK → users.id ON DELETE SET NULL, NULL | NULL for guest workspaces |
| created_at, updated_at | timestamptz NOT NULL | |

Indexes: `uq_workspaces_personal UNIQUE (created_by_user_id) WHERE kind = 'personal'` (one personal
workspace per user); `ix_workspaces_kind (kind)`.

### `workspace_members`

| Column | Type | Notes |
|---|---|---|
| workspace_id | uuid FK → workspaces.id ON DELETE CASCADE | |
| user_id | uuid FK → users.id ON DELETE CASCADE | |
| role | text NOT NULL CHECK in ('owner','admin','member') | |
| created_at | timestamptz NOT NULL | |

PK `(workspace_id, user_id)`. Indexes: `ix_members_user (user_id)` for "my workspaces";
`uq_members_one_owner UNIQUE (workspace_id) WHERE role = 'owner'` (exactly one owner per workspace;
"at least one" is enforced in the service layer).

### `workspace_invites`

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| workspace_id | uuid FK → workspaces.id ON DELETE CASCADE NOT NULL | team workspaces only |
| email | text NULL | if set, only a user with this email can accept |
| role | text NOT NULL CHECK in ('admin','member') | |
| token_hash | char(64) UNIQUE NOT NULL | sha256 of the token; the plain token only appears once, in the invite link |
| created_by_user_id | uuid FK → users.id ON DELETE SET NULL | |
| expires_at | timestamptz NOT NULL | default 7 days |
| accepted_at | timestamptz NULL | single use |
| accepted_by_user_id | uuid FK → users.id ON DELETE SET NULL, NULL | |
| revoked_at | timestamptz NULL | |
| created_at | timestamptz NOT NULL | |

Index: `ix_invites_workspace (workspace_id)`.

### `guest_sessions`

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | issued by the server, stored by the browser in `sessionStorage` |
| workspace_id | uuid FK → workspaces.id ON DELETE CASCADE, UNIQUE NOT NULL | its guest workspace |
| created_at | timestamptz NOT NULL | |
| last_seen_at | timestamptz NOT NULL | updated by heartbeat and every guest request |
| upload_count | int NOT NULL default 0 | uploads ever made, so delete-and-re-upload can't bypass the limit of 3 |
| question_count | int NOT NULL default 0 | limit 20 |

Index: `ix_guest_sessions_last_seen_at (last_seen_at)` for the cleanup query.

### `documents`

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | also the storage file name, so files never move when a guest's documents are claimed |
| workspace_id | uuid FK → workspaces.id ON DELETE CASCADE NOT NULL | |
| is_guest | bool NOT NULL | copied from the workspace kind; flipped only by a claim |
| uploaded_by_user_id | uuid FK → users.id ON DELETE SET NULL, NULL | NULL for guest uploads |
| filename | text NOT NULL | original name, sanitised, shown in citations |
| mime_type | text NOT NULL | detected from content |
| size_bytes | int NOT NULL | ≤ 10 MB |
| sha256 | char(64) NOT NULL | duplicate warnings, integrity checks |
| page_count | int NULL | PDFs only |
| storage_backend | text NOT NULL CHECK in ('gdrive','railway') | backend the file was saved to |
| storage_key | text NOT NULL | Drive file id, or relative path on the volume |
| status | text NOT NULL CHECK in ('pending','processing','ready','failed') | |
| error_code, error_message | text NULL | user-safe |
| chunk_count | int NOT NULL default 0 | |
| created_at, updated_at | timestamptz NOT NULL | |
| processed_at | timestamptz NULL | |

Indexes: `ix_documents_workspace_created (workspace_id, created_at DESC)`;
`ix_documents_in_flight (status) WHERE status IN ('pending','processing')`.

> **ON DELETE CASCADE removes rows, not files.** Cleanup, workspace deletion and account deletion
> must delete stored files first (using `storage_backend` + `storage_key`), then the rows.

### `chunks`: partitioned by `is_guest`

```sql
CREATE TABLE chunks (...) PARTITION BY LIST (is_guest);
CREATE TABLE chunks_registered PARTITION OF chunks FOR VALUES IN (false);
CREATE TABLE chunks_guest      PARTITION OF chunks FOR VALUES IN (true);
```

| Column | Type | Notes |
|---|---|---|
| id | bigint NOT NULL default nextval('chunks_id_seq') | |
| is_guest | bool NOT NULL | partition key; copied from the document |
| document_id | uuid FK → documents.id ON DELETE CASCADE NOT NULL | |
| workspace_id | uuid NOT NULL | copied from the document so search filters without a join |
| chunk_index | int NOT NULL | order within the document |
| content | text NOT NULL | |
| page_start, page_end | int NULL | pages covered (PDF only) |
| section | int NULL | section number for DOCX/TXT, cited as `[filename, §N]` (D2) |
| token_count | int NOT NULL | |
| embedding | vector(768) NOT NULL | gemini-embedding-2 at outputDimensionality=768 (was 001 in the spec) |
| created_at | timestamptz NOT NULL | |

PK `(id, is_guest)` (Postgres requires the partition key in the primary key).

| Index | `chunks_registered` | `chunks_guest` |
|---|---|---|
| `(workspace_id)` | ✓ | ✓ |
| `UNIQUE (document_id, chunk_index)` | ✓ | ✓ |
| HNSW `(embedding vector_cosine_ops) WITH (m=16, ef_construction=64)` | ✓ | **none**: a guest has at most 3 files (a few hundred chunks), so an exact search over their workspace is faster and never degrades from churn |

Autovacuum on `chunks_guest` is tuned to run more often (`autovacuum_vacuum_scale_factor = 0.05`).

Search query (the `is_guest` condition lets Postgres read only one partition):

```sql
SET LOCAL hnsw.iterative_scan = relaxed_order;   -- pgvector ≥ 0.8, registered partition only
SELECT c.id, c.content, c.page_start, c.page_end, d.filename, c.embedding <=> :q AS distance
FROM chunks c JOIN documents d ON d.id = c.document_id
WHERE c.is_guest = :is_guest
  AND c.workspace_id = :workspace_id
  AND d.status = 'ready'
ORDER BY c.embedding <=> :q
LIMIT 5;
```

### `conversations`

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| workspace_id | uuid FK → workspaces.id ON DELETE CASCADE NOT NULL | |
| user_id | uuid FK → users.id ON DELETE CASCADE, NULL | who started it; NULL only in guest workspaces |
| is_guest | bool NOT NULL | |
| title | text NOT NULL | first question, cut to 80 characters |
| created_at, updated_at | timestamptz NOT NULL | |

Constraint: `ck_conversations_guest CHECK (is_guest OR user_id IS NOT NULL)`.
Index: `ix_conversations_ws_user_updated (workspace_id, user_id, updated_at DESC)`.

### `messages`: partitioned by `is_guest`

Partitions `messages_registered` (false) and `messages_guest` (true), same pattern as `chunks`.

| Column | Type | Notes |
|---|---|---|
| id | uuid NOT NULL | |
| is_guest | bool NOT NULL | partition key; copied from the conversation |
| conversation_id | uuid FK → conversations.id ON DELETE CASCADE NOT NULL | |
| role | text NOT NULL CHECK in ('user','assistant') | |
| content | text NOT NULL | |
| citations | jsonb NOT NULL default '[]' | `[{document_id, chunk_id, filename, page, section}]`; filename is copied so old answers still read correctly after a document is deleted (no FK on purpose) |
| status | text NOT NULL CHECK in ('complete','partial','error') | `partial` if the stream broke midway |
| provider, model | text NULL | |
| prompt_tokens, completion_tokens, latency_ms | int NULL | |
| created_at | timestamptz NOT NULL | |

PK `(id, is_guest)`. Index on each partition: `(conversation_id, created_at)`.

**Why only `chunks` and `messages` are partitioned:** they hold almost all the rows and the only
vector index, so they're where guest churn hurts. `documents` and `conversations` are a handful of
small rows per guest; partitioning them too would force composite foreign keys everywhere for little gain.
*Recommendation.*

## Access rules (enforced in `app/api/deps.py`)

Every request resolves a `WorkspaceContext(workspace_id, is_guest, user_id | None, guest_session_id | None, role)`:
- Logged-in user: the `workspace_id` in the URL must have a `workspace_members` row for them.
- Guest: the `X-Guest-Session-Id` header must be live, and the URL's `workspace_id` must be its guest workspace.
- Anything else returns **404**, so ids can't be probed.

Every query on documents and chunks filters by `workspace_id` (and `is_guest`). Conversations and
messages also filter by `user_id`, so members never see each other's chats.

## Guest lifecycle in the database

- **Start:** create a `guest` workspace + `guest_sessions` row in one transaction.
- **Cleanup** (idle > 15 min): delete the files from storage, then `DELETE FROM workspaces WHERE id = :guest_ws`.
  The cascade removes the session, documents, chunks (guest partition), conversations and messages (guest partition).
- **Claim on login** (decision D1): in one transaction, move documents and conversations to the
  target workspace and set `is_guest = false`. Updating the partition key makes Postgres move those
  `chunks` and `messages` rows into the registered partitions. Then delete the guest workspace.
  Files stay where they are in storage.

## Migration order

1. `0001_enable_pgvector`
2. `0002_users_workspaces_members` (+ `guest_sessions`)
3. `0003_documents`
4. `0004_chunks_partitioned` (partitions + per-partition indexes, HNSW on registered only)
5. `0005_conversations_messages_partitioned`
6. `0009_workspace_invites` (built in Phase 5; 0006–0008 went to Phase 4)

Changing `EMBEDDING_DIM` later means a new migration **and** re-embedding every chunk.

## Scaling notes: suggested, not adopted yet

Discussed on 2026-12-08 and parked until there's real load:
- Merge guests into `users` (`is_guest` user rows) for a single owner model.
- `halfvec(768)` to halve vector storage.
- Exact per-workspace search on the registered partition too, instead of HNSW.
- UUIDv7 primary keys; a daily usage table for limits; monthly partitions for `messages`;
  PgBouncer; storing identical files once by sha256.
- **Railway volume storage:** `RailwayVolumeStorage` and `scripts/migrate_storage.py` are built
  and tested, but production uses Google Drive only (decided 2026-12-09). Switch on when Drive
  quotas or latency become a problem: attach a volume at `STORAGE_PATH`, set
  `STORAGE_BACKEND=railway` and `RAILWAY_RUN_UID=0`.
- **Auth for a company pilot:** put frontend and API under one custom domain
  (`app.<domain>` / `api.<domain>`) and switch fastapi-users from JWT in `localStorage` to
  httpOnly cookie sessions stored in the database (revocable, not readable by scripts). Then add
  Google / company SSO sign-in. Middle option: short-lived JWT + refresh token in an httpOnly cookie.
  This would add a `sessions` (access tokens) table. JWT stays for the MVP.
