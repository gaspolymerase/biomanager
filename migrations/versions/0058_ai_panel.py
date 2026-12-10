"""The AI panel, in preview (app/ai_*.py): its conversations, their messages
and the feed of what the AI is doing, and the kind of token the panel
makes for one turn (api_tokens.kind).
"""
from __future__ import annotations

import sqlalchemy as sa

from migrations.helpers import add_column, create_index, create_table

revision = "0058_ai_panel"
down_revision = "0057_audit_log_record_index"
branch_labels = None
depends_on = None


def upgrade() -> None:
    add_column("api_tokens", sa.Column("kind", sa.String(20), nullable=False, server_default=""))
    create_table("ai_conversations")
    create_table("ai_messages")
    create_table("ai_events")
    create_index("ai_events", "ix_ai_events_conversation", ["conversation_id_fk", "id"])


def downgrade() -> None:
    pass
