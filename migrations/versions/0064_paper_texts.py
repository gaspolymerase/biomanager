"""The words of a paper's PDF, page by page (app/paper_files.py), so
Reading's search looks inside the papers. Filled in as PDFs are read:
those already on paper notes are read when Reading is next opened.
"""
from __future__ import annotations

from migrations.helpers import create_table

revision = "0064_paper_texts"
down_revision = "0063_ai_attachments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    create_table("paper_texts")


def downgrade() -> None:
    pass
