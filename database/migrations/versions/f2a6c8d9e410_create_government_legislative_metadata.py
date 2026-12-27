"""Create unified Government legislative metadata table."""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "f2a6c8d9e410"
down_revision: Union[str, Sequence[str], None] = "e91a5b7c2d40"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "government_legislative_metadata",
        sa.Column("record_id", sa.String(length=64), nullable=False),
        sa.Column("schema_version", sa.String(length=20), server_default="1.0", nullable=False),

        sa.Column("source", sa.String(length=100), nullable=False),
        sa.Column("source_institution", sa.String(length=150), nullable=True),
        sa.Column("source_dataset", sa.String(length=100), nullable=False),
        sa.Column("dataset_label", sa.String(length=150), nullable=True),

        sa.Column("document_type", sa.String(length=100), nullable=True),
        sa.Column("document_title", sa.Text(), nullable=True),
        sa.Column("about", sa.Text(), nullable=True),
        sa.Column("download_count", sa.Integer(), nullable=True),

        sa.Column("bill_title", sa.Text(), nullable=True),
        sa.Column("law_title", sa.Text(), nullable=True),
        sa.Column("proposer_or_preparer", sa.Text(), nullable=True),
        sa.Column("additional_information", sa.Text(), nullable=True),
        sa.Column("source_number", sa.String(length=50), nullable=True),

        sa.Column("primary_document_url", sa.Text(), nullable=True),
        sa.Column(
            "document_links",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("source_page_url", sa.Text(), nullable=True),
        sa.Column("source_page_number", sa.Integer(), nullable=True),
        sa.Column("source_row_index", sa.Integer(), nullable=True),

        sa.Column("scraped_at_utc", sa.DateTime(timezone=True), nullable=True),
        sa.Column("standardized_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "raw_source_record",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),

        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("record_id", name="pk_government_legislative_metadata"),
        schema="public",
    )
    op.create_index(
        "ix_gov_leg_meta_source_dataset",
        "government_legislative_metadata",
        ["source", "source_dataset"],
        unique=False,
        schema="public",
    )


def downgrade() -> None:
    op.drop_index(
        "ix_gov_leg_meta_source_dataset",
        table_name="government_legislative_metadata",
        schema="public",
    )
    op.drop_table("government_legislative_metadata", schema="public")
