"""What a person asked the AI panel to remember (app/ai_memory.py): one
line each, their own, sent to the model in their later conversations.
Private like their conversations: no lab copy or server backup holds them.
"""
from __future__ import annotations

from migrations.helpers import create_table

revision = "0068_ai_memories"
down_revision = "0067_experiment_conclusion"
branch_labels = None
depends_on = None


def upgrade() -> None:
    create_table("ai_memories")


def downgrade() -> None:
    pass
