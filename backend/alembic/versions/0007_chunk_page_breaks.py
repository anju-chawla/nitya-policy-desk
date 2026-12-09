"""chunks.page_breaks: where each new page starts inside a chunk that spans pages.

A list of [character offset, page] pairs, NULL for single-page and non-PDF chunks. Lets the
answer prompt mark page changes inside a chunk, so citations name the page the text is on.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Added on the partitioned parent, so both partitions get it.
    op.add_column("chunks", sa.Column("page_breaks", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("chunks", "page_breaks")
