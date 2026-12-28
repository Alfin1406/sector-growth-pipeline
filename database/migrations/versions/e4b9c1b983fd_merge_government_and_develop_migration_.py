"""merge government and develop migration heads

Revision ID: e4b9c1b983fd
Revises: c4a8e2f17b90, f2a6c8d9e410
Create Date: 2026-12-28 14:02:51.986037

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e4b9c1b983fd'
down_revision: Union[str, Sequence[str], None] = ('c4a8e2f17b90', 'f2a6c8d9e410')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
