"""Each person's own API keys for the AI panel's model providers
(app/ai_settings.py), kept encrypted (EncryptedText).
"""
from __future__ import annotations

from migrations.helpers import create_table

revision = "0060_ai_keys"
down_revision = "0059_ai_panel"
branch_labels = None
depends_on = None


def upgrade() -> None:
    create_table("ai_keys")


def downgrade() -> None:
    pass
