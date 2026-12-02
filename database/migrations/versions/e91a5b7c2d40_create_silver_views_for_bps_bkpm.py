
"""Create Silver SQL Views for BPS and BKPM."""

from alembic import op


revision = "e91a5b7c2d40"
down_revision = "3d9fc4a2429b"
branch_labels = None
depends_on = None


def upgrade() -> None:

    # ========================================================
    # 1. BPS OBSERVATIONS
    # ========================================================

    op.execute("""
        CREATE OR REPLACE VIEW public.silver_bps_observations AS
        SELECT
            b.*,
            CASE
                WHEN LOWER(BTRIM(b.frequency)) = 'annual'
                     AND b.quarter IS NULL
                    THEN 'ANNUAL'
                WHEN LOWER(BTRIM(b.frequency)) = 'quarterly'
                     AND UPPER(BTRIM(b.quarter))
                         IN ('Q1', 'Q2', 'Q3', 'Q4')
                    THEN 'QUARTERLY'
                ELSE 'NEEDS_REVIEW'
            END AS quarter_status,
            (b.value = 0) AS zero_value_flag
        FROM public.bps_observations AS b;
    """)

    # ========================================================
    # 2. BPS SECTOR TIME SERIES
    # ========================================================

    op.execute("""
        CREATE OR REPLACE VIEW public.silver_bps_sector_timeseries AS
        SELECT
            b.*,
            CASE
                WHEN LOWER(BTRIM(b.frequency)) = 'annual'
                     AND b.quarter IS NULL
                    THEN 'ANNUAL'
                WHEN LOWER(BTRIM(b.frequency)) = 'quarterly'
                     AND UPPER(BTRIM(b.quarter))
                         IN ('Q1', 'Q2', 'Q3', 'Q4')
                    THEN 'QUARTERLY'
                ELSE 'NEEDS_REVIEW'
            END AS quarter_status,
            (b.value = 0) AS zero_value_flag
        FROM public.bps_sector_timeseries AS b;
    """)

    # ========================================================
    # 3. BPS PDRB RECONCILIATION
    # ========================================================

    op.execute("""
        CREATE OR REPLACE VIEW public.silver_bps_pdrb_reconciliation AS
        SELECT
            b.*,
            ABS(b.difference_total_minus_industries)
                AS absolute_difference,
            CASE
                WHEN ABS(b.difference_total_minus_industries)
                         <= b.review_tolerance_miliar
                     AND b.within_review_tolerance IS TRUE
                    THEN 'WITHIN_TOLERANCE'

                WHEN ABS(b.difference_total_minus_industries)
                         > b.review_tolerance_miliar
                     AND b.within_review_tolerance IS FALSE
                    THEN 'OUTSIDE_TOLERANCE'

                ELSE 'SOURCE_FLAG_MISMATCH'
            END AS reconciliation_status
        FROM public.bps_pdrb_reconciliation AS b;
    """)

    # ========================================================
    # 4. BKPM INVESTMENTS
    # ========================================================

    op.execute("""
        CREATE OR REPLACE VIEW public.silver_bkpm_investments AS
        SELECT
            b.id,
            b.periode,
            b.status_penanaman_modal,
            b.regional,
            BTRIM(b.negara) AS negara,
            b.sektor_utama,

            REGEXP_REPLACE(
                BTRIM(b.nama_sektor),
                '[[:space:]]+',
                ' ',
                'g'
            ) AS nama_sektor,

            BTRIM(b.deskripsi_kbli_2digit)
                AS deskripsi_kbli_2digit,

            b.provinsi,
            BTRIM(b.kabupaten_kota) AS kabupaten_kota,
            b.jawa_luar_jawa,
            b.pulau,

            b.investasi_rp_juta,
            b.investasi_us_ribu,
            b.tki,
            b.created_at,

            CASE
                WHEN b.periode ~ '^[0-9]{4} - Triwulan [1-4]$'
                THEN SUBSTRING(
                    b.periode FROM '^([0-9]{4})'
                )::INTEGER
                ELSE NULL
            END AS year,

            CASE
                WHEN b.periode ~ '^[0-9]{4} - Triwulan [1-4]$'
                THEN SUBSTRING(
                    b.periode FROM 'Triwulan ([1-4])$'
                )::INTEGER
                ELSE NULL
            END AS quarter,

            CASE
                WHEN b.periode ~ '^[0-9]{4} - Triwulan [1-4]$'
                THEN
                    SUBSTRING(b.periode FROM '^([0-9]{4})')
                    || '_TW'
                    || SUBSTRING(
                        b.periode FROM 'Triwulan ([1-4])$'
                    )
                ELSE NULL
            END AS source_quarter,

            CASE
                WHEN b.periode ~ '^[0-9]{4} - Triwulan [1-4]$'
                    THEN 'VALID'
                ELSE 'NEEDS_REVIEW'
            END AS period_status,

            (
                b.investasi_rp_juta = 0
                AND b.investasi_us_ribu = 0
            ) AS zero_investment_flag,

            (b.tki < 0) AS negative_tki_flag,

            (
                b.investasi_rp_juta < 0
                OR b.investasi_us_ribu < 0
            ) AS negative_investment_flag

        FROM public.bkpm_investments AS b;
    """)


def downgrade() -> None:

    op.execute(
        "DROP VIEW IF EXISTS public.silver_bkpm_investments;"
    )

    op.execute(
        "DROP VIEW IF EXISTS public.silver_bps_pdrb_reconciliation;"
    )

    op.execute(
        "DROP VIEW IF EXISTS public.silver_bps_sector_timeseries;"
    )

    op.execute(
        "DROP VIEW IF EXISTS public.silver_bps_observations;" 
    )
