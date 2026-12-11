"""Persist immutable managed-host session scope.

Revision ID: gc1b2c3d4e5f
Revises: gb1b2c3d4e5f
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from omnigent.db.db_models import Uuid16

revision: str = "gc1b2c3d4e5f"
down_revision: str | None = "gb1b2c3d4e5f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("hosts") as batch_op:
        batch_op.add_column(sa.Column("scope_session_id", Uuid16(), nullable=True))
        batch_op.add_column(sa.Column("scope_agent_name", sa.String(63), nullable=True))
        batch_op.create_check_constraint(
            "ck_hosts_session_scope",
            "(scope_session_id IS NULL AND scope_agent_name IS NULL) OR "
            "(scope_session_id IS NOT NULL AND scope_agent_name IS NOT NULL "
            "AND sandbox_provider IS NOT NULL)",
        )


def downgrade() -> None:
    with op.batch_alter_table("hosts") as batch_op:
        batch_op.drop_constraint("ck_hosts_session_scope", type_="check")
        batch_op.drop_column("scope_agent_name")
        batch_op.drop_column("scope_session_id")
