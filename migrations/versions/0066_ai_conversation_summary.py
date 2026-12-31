"""A long AI conversation's summary (app/ai_context.py): what was said up to
message summary_upto, written by the model, sent to it in place of those
messages. Empty and 0: none yet; the whole conversation is sent, as before.
"""
from __future__ import annotations

import sqlalchemy as sa

from migrations.helpers import add_column

revision = "0066_ai_conversation_summary"
down_revision = "0065_box_also_holds"
branch_labels = None
depends_on = None


def upgrade() -> None:
    add_column("ai_conversations", sa.Column("summary", sa.Text(), nullable=False, server_default=""))
    add_column("ai_conversations", sa.Column("summary_upto", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    pass
