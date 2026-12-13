"""The AI panel's History (app/ai_history.py): a conversation its person keeps
is never deleted; the others go 90 days after their last message.
"""
from __future__ import annotations

import sqlalchemy as sa

from migrations.helpers import add_column

revision = "0061_ai_history"
down_revision = "0060_ai_keys"
branch_labels = None
depends_on = None


def upgrade() -> None:
    add_column("ai_conversations", sa.Column("kept", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    pass
