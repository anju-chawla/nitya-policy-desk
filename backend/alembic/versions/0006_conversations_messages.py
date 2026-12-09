"""Conversations, and messages LIST-partitioned by is_guest.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-09
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE conversations (
            id uuid PRIMARY KEY,
            workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
            user_id uuid REFERENCES users (id) ON DELETE CASCADE,
            is_guest boolean NOT NULL,
            title text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT ck_conversations_guest CHECK (is_guest OR user_id IS NOT NULL)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_conversations_ws_user_updated "
        "ON conversations (workspace_id, user_id, updated_at DESC)"
    )
    op.execute(
        """
        CREATE TABLE messages (
            id uuid NOT NULL,
            is_guest boolean NOT NULL,
            conversation_id uuid NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
            role text NOT NULL CONSTRAINT ck_messages_role CHECK (role IN ('user', 'assistant')),
            content text NOT NULL,
            citations jsonb NOT NULL DEFAULT '[]'::jsonb,
            status text NOT NULL
                CONSTRAINT ck_messages_status CHECK (status IN ('complete', 'partial', 'error')),
            provider text,
            model text,
            prompt_tokens integer,
            completion_tokens integer,
            latency_ms integer,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (id, is_guest)
        ) PARTITION BY LIST (is_guest)
        """
    )
    op.execute("CREATE TABLE messages_registered PARTITION OF messages FOR VALUES IN (false)")
    op.execute(
        "CREATE TABLE messages_guest PARTITION OF messages FOR VALUES IN (true) "
        "WITH (autovacuum_vacuum_scale_factor = 0.05)"
    )
    for part in ("messages_registered", "messages_guest"):
        op.execute(f"CREATE INDEX ix_{part}_conversation ON {part} (conversation_id, created_at)")


def downgrade() -> None:
    op.execute("DROP TABLE messages")
    op.execute("DROP TABLE conversations")
