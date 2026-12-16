"""Projects and their folders, and what is kept in them.

A project holds folders the lab names as it likes, folders hold folders,
and an experiment is in one of them (app/projects.py): its animals,
readings, notebook pages and analyses go with it. An order can be filed
in one too, so a folder's page adds up what its work cost. Neither link
has a foreign key: deleting a folder moves what was in it up a level.
"""
from __future__ import annotations

import sqlalchemy as sa

from migrations.helpers import add_column, create_index, create_table

revision = "0058_project_folders"
down_revision = "0057_audit_log_record_index"
branch_labels = None
depends_on = None


def upgrade() -> None:
    create_table("project_folders")
    for table in ("experiments", "inventory_items"):
        add_column(table, sa.Column("folder_id", sa.Integer(), nullable=True))
        create_index(table, f"ix_{table}_folder_id", ["folder_id"])


def downgrade() -> None:
    pass
