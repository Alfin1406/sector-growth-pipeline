"""create silver views for arza and alfin

Revision ID: 3d9fc4a2429b
Revises: bca3fb60c5ce
Create Date: 2026-11-30 14:51:45.719642

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '3d9fc4a2429b'
down_revision: Union[str, Sequence[str], None] = 'bca3fb60c5ce'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
