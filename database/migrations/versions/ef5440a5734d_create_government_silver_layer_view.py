"""Create Government Silver SQL View."""

from alembic import op


# Alembic revision identifiers
revision = "ef5440a5734d"
down_revision = "e4b9c1b983fd"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """
    Create Silver Layer View for MK and DPR legislative metadata.
    """

    op.execute("""
        CREATE OR REPLACE VIEW
        public.silver_government_legislative_metadata AS

        WITH normalized AS (
            SELECT
                g.*,

                -- 1. Normalize title across MK and DPR datasets
                COALESCE(
                    NULLIF(
                        REGEXP_REPLACE(
                            BTRIM(g.document_title),
                            '[[:space:]]+',
                            ' ',
                            'g'
                        ),
                        ''
                    ),
                    NULLIF(
                        REGEXP_REPLACE(
                            BTRIM(g.law_title),
                            '[[:space:]]+',
                            ' ',
                            'g'
                        ),
                        ''
                    ),
                    NULLIF(
                        REGEXP_REPLACE(
                            BTRIM(g.bill_title),
                            '[[:space:]]+',
                            ' ',
                            'g'
                        ),
                        ''
                    )
                ) AS canonical_title,

                -- 2. Group source institutions
                CASE
                    WHEN g.source_dataset = 'mk_regulations'
                        THEN 'MK'

                    WHEN g.source_dataset IN (
                        'annual_prolegnas',
                        'prolegnas_longlist',
                        'bills_enacted_as_laws'
                    )
                        THEN 'DPR'

                    ELSE 'OTHER'
                END AS source_group,

                -- 3. Standardize document categories
                CASE
                    WHEN g.source_dataset = 'mk_regulations'
                        THEN 'MK_REGULATION'

                    WHEN g.source_dataset = 'annual_prolegnas'
                        THEN 'ANNUAL_PROLEGNAS'

                    WHEN g.source_dataset = 'prolegnas_longlist'
                        THEN 'PROLEGNAS_LONGLIST'

                    WHEN g.source_dataset = 'bills_enacted_as_laws'
                        THEN 'ENACTED_LAW'

                    ELSE 'OTHER'
                END AS document_category,

                -- 4. Count attached document links
                jsonb_array_length(
                    COALESCE(
                        g.document_links,
                        '[]'::jsonb
                    )
                ) AS document_link_count,

                -- 5. Detect available document URLs
                (
                    NULLIF(
                        BTRIM(g.primary_document_url),
                        ''
                    ) IS NOT NULL

                    OR jsonb_array_length(
                        COALESCE(
                            g.document_links,
                            '[]'::jsonb
                        )
                    ) > 0
                ) AS has_document_link

            FROM public.government_legislative_metadata AS g
        )

        SELECT
            n.*,

            -- 6. Document link availability status
            CASE
                WHEN n.has_document_link IS TRUE
                    THEN 'AVAILABLE'

                ELSE 'NOT_AVAILABLE'
            END AS document_link_status,

            -- 7. Title quality status
            CASE
                WHEN n.canonical_title IS NOT NULL
                    THEN 'VALID'

                ELSE 'NEEDS_REVIEW'
            END AS title_quality_status

        FROM normalized AS n
    """)

    # Add view documentation
    op.execute("""
        COMMENT ON VIEW
        public.silver_government_legislative_metadata IS
        'Silver layer view for standardized MK and DPR legislative metadata.'
    """)


def downgrade() -> None:
    """
    Drop Government Silver Layer View.
    """

    op.execute("""
        DROP VIEW IF EXISTS
        public.silver_government_legislative_metadata
    """)