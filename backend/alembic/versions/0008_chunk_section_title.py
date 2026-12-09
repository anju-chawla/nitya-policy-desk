"""chunks.section_title: the DOCX heading of a chunk's section, shown with its citation.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Added on the partitioned parent, so both partitions get it.
    op.add_column("chunks", sa.Column("section_title", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("chunks", "section_title")
