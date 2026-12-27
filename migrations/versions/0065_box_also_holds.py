"""A freezer box shared by several databases: the other inventories whose
entries may go in it, as a JSON list of their ids (app/inventory_service.py
rack_holders). Empty: only the database it was made in, as before.
"""
from __future__ import annotations

import sqlalchemy as sa

from migrations.helpers import add_column

revision = "0065_box_also_holds"
down_revision = "0064_paper_texts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    add_column("inventory_racks", sa.Column("also_holds", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    pass
