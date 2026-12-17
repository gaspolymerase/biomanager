"""Paper notes from Zotero bring the paper's PDF and its highlights
(app/zotero.py): whether to bring PDFs, the library version last read for
them, and the highlights already written into a note.
"""
from __future__ import annotations

import sqlalchemy as sa

from migrations.helpers import add_column

revision = "0062_zotero_files"
down_revision = "0061_ai_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    add_column("zotero_links", sa.Column("bring_pdfs", sa.Boolean(), nullable=False, server_default=sa.true()))
    # From 0: the notes already made get their PDFs and highlights too.
    add_column("zotero_links", sa.Column("files_version", sa.Integer(), nullable=False, server_default="0"))
    add_column("zotero_links", sa.Column("marked", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    pass
