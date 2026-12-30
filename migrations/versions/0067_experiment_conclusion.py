"""What came of an experiment, in a few lines (app/experiments.py): written
when it is done, by hand or from the AI's draft, and read back whenever
someone, or the AI, plans the next one (app/assistant_compute.py
experiment_archive). Empty: none written, as before.
"""
from __future__ import annotations

import sqlalchemy as sa

from migrations.helpers import add_column

revision = "0067_experiment_conclusion"
down_revision = "0066_ai_conversation_summary"
branch_labels = None
depends_on = None


def upgrade() -> None:
    add_column("experiments", sa.Column("conclusion", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    pass
