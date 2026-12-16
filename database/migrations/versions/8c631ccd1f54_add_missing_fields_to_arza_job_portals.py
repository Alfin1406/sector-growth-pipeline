
"""add missing fields to arza job portals

Revision ID: 8c631ccd1f54
Revises: f4a9c2e18b70
"""

from typing import Sequence, Union

revision: str = "8c631ccd1f54"
down_revision: Union[str, Sequence[str], None] = "f4a9c2e18b70"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Kolom sudah ditambahkan manual di Neon.
    pass


def downgrade() -> None:
    # Tidak menghapus kolom yang sudah berisi data.
    pass
