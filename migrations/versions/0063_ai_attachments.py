"""The files a person attached to their words in the AI panel: each one a
capture of theirs (app/captures.py), kept with the message as
[{id, name, type}] so the conversation shows them again.
"""
from __future__ import annotations

import sqlalchemy as sa

from migrations.helpers import add_column

revision = "0063_ai_attachments"
down_revision = "0062_zotero_files"
branch_labels = None
depends_on = None


def upgrade() -> None:
    add_column("ai_messages", sa.Column("attachments_json", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    pass
