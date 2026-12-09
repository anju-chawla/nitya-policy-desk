"""Chunks, LIST-partitioned by is_guest. HNSW only on chunks_registered.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-09
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE SEQUENCE chunks_id_seq AS bigint")
    op.execute(
        """
        CREATE TABLE chunks (
            id bigint NOT NULL DEFAULT nextval('chunks_id_seq'),
            is_guest boolean NOT NULL,
            document_id uuid NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
            workspace_id uuid NOT NULL,
            chunk_index integer NOT NULL,
            content text NOT NULL,
            page_start integer,
            page_end integer,
            section integer,
            token_count integer NOT NULL,
            embedding vector(768) NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (id, is_guest)
        ) PARTITION BY LIST (is_guest)
        """
    )
    op.execute("ALTER SEQUENCE chunks_id_seq OWNED BY chunks.id")
    op.execute("CREATE TABLE chunks_registered PARTITION OF chunks FOR VALUES IN (false)")
    op.execute(
        "CREATE TABLE chunks_guest PARTITION OF chunks FOR VALUES IN (true) "
        "WITH (autovacuum_vacuum_scale_factor = 0.05)"
    )
    for part in ("chunks_registered", "chunks_guest"):
        op.execute(f"CREATE INDEX ix_{part}_workspace ON {part} (workspace_id)")
        op.execute(f"CREATE INDEX ix_{part}_document ON {part} (document_id)")
        op.execute(
            f"CREATE UNIQUE INDEX uq_{part}_document_chunk ON {part} (document_id, chunk_index)"
        )
    # Guests have at most a few hundred chunks each: exact search is faster there and never
    # degrades from churn, so only the registered partition gets an HNSW index.
    op.execute(
        "CREATE INDEX ix_chunks_registered_embedding ON chunks_registered "
        "USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE chunks")  # drops both partitions, their indexes and the sequence
