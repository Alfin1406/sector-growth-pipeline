
"""create arza silver layer views

Revision ID: 0514a609c38b
Revises: 8c631ccd1f54
"""

from typing import Sequence, Union

from alembic import op


revision: str = "0514a609c38b"
down_revision: Union[str, Sequence[str], None] = "8c631ccd1f54"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:

    # =====================================================
    # 1. SILVER JOB PORTALS
    # =====================================================

    op.execute("""
        CREATE OR REPLACE VIEW public.silver_arza_job_portals AS
        SELECT
            id,
            NULLIF(TRIM(source), '') AS source,
            record_hash,

            CASE
                WHEN LOWER(TRIM(job_title)) IN (
                    '', 'tidak dicantumkan',
                    'judul lowongan tidak dicantumkan'
                ) THEN NULL
                ELSE TRIM(job_title)
            END AS job_title,

            CASE
                WHEN LOWER(TRIM(company)) IN (
                    '', 'tidak dicantumkan',
                    'perusahaan tidak dicantumkan'
                ) THEN NULL
                ELSE TRIM(company)
            END AS company,

            CASE
                WHEN LOWER(TRIM(sector)) IN (
                    '', 'tidak dicantumkan'
                ) THEN NULL
                ELSE TRIM(sector)
            END AS sector,

            CASE
                WHEN LOWER(TRIM(location)) IN (
                    '', 'tidak dicantumkan',
                    'lokasi tidak dicantumkan'
                ) THEN NULL
                ELSE TRIM(location)
            END AS location,

            CASE
                WHEN LOWER(TRIM(salary)) IN (
                    '', 'tidak dicantumkan',
                    'perusahaan tidak menampilkan gaji',
                    'lowongan perusahaan tidak menampilkan gaji'
                ) THEN NULL
                ELSE TRIM(salary)
            END AS salary,

            NULLIF(TRIM(employment_type), '') AS employment_type,
            NULLIF(TRIM(education_level), '') AS education_level,
            NULLIF(TRIM(experience), '') AS experience,
            NULLIF(TRIM(skills), '') AS skills,

            CASE
                WHEN LOWER(TRIM(job_description)) IN (
                    '', 'tidak dicantumkan',
                    'deskripsi lowongan tidak tersedia'
                ) THEN NULL
                ELSE TRIM(job_description)
            END AS job_description,

            published_date,
            closing_date,
            NULLIF(TRIM(job_url), '') AS job_url,
            scraped_at,
            created_at,
            updated_at,

            NULLIF(TRIM(work_mode), '') AS work_mode,
            posting_date,
            NULLIF(TRIM(test_location), '') AS test_location,
            NULLIF(TRIM(majors), '') AS majors,
            NULLIF(TRIM(documents), '') AS documents,
            NULLIF(TRIM(duration), '') AS duration,
            announcement_date,
            NULLIF(TRIM(qualifications), '') AS qualifications

        FROM public.arza_job_portals;
    """)

    # =====================================================
    # 2. SILVER CAREER PAGES
    # =====================================================

    op.execute("""
        CREATE OR REPLACE VIEW public.silver_arza_career_pages AS
        SELECT
            TRIM(source) AS source,
            NULLIF(TRIM(job_title), '') AS job_title,
            NULLIF(TRIM(company), '') AS company,
            NULLIF(TRIM(sector), '') AS sector,
            NULLIF(TRIM(location), '') AS location,
            NULLIF(TRIM(employment_type), '') AS employment_type,
            NULLIF(TRIM(category), '') AS category,
            NULLIF(TRIM(education), '') AS education,
            NULLIF(TRIM(experience), '') AS experience,
            NULLIF(TRIM(description), '') AS description,
            date_posted,
            deadline,
            NULLIF(TRIM(job_url), '') AS job_url,

            CASE
                WHEN UPPER(TRIM(status)) = 'OPEN' THEN 'OPEN'
                WHEN UPPER(TRIM(status)) = 'CLOSED' THEN 'CLOSED'
                ELSE 'UNKNOWN'
            END AS status_clean,

            scraped_at

        FROM public.arza_career_pages;
    """)

    # =====================================================
    # 3. SILVER BPS EXIM MONTHLY
    # =====================================================

    op.execute("""
        CREATE OR REPLACE VIEW public.silver_arza_bps_exim_monthly AS
        SELECT
            id,
            MAKE_DATE(tahun, bulan, 1) AS periode_date,
            tahun,
            bulan,
            nilai_ekspor_usd,
            berat_ekspor_kg,
            nilai_impor_usd,
            berat_impor_kg,

            CASE
                WHEN nilai_ekspor_usd IS NOT NULL
                 AND nilai_impor_usd IS NOT NULL
                THEN nilai_ekspor_usd + nilai_impor_usd
                ELSE NULL
            END AS total_perdagangan_usd,

            CASE
                WHEN nilai_ekspor_usd IS NOT NULL
                 AND nilai_impor_usd IS NOT NULL
                THEN nilai_ekspor_usd - nilai_impor_usd
                ELSE NULL
            END AS neraca_perdagangan_usd,

            NULLIF(TRIM(source_file), '') AS source_file,
            created_at

        FROM public.arza_bps_exim_monthly;
    """)

    # =====================================================
    # 4. SILVER BPS EXIM HS2
    # =====================================================

    op.execute("""
        CREATE OR REPLACE VIEW public.silver_arza_bps_exim_hs2 AS
        SELECT
            id,
            MAKE_DATE(tahun, bulan, 1) AS periode_date,
            tahun,
            bulan,
            NULLIF(TRIM(kode_hs), '') AS kode_hs,
            NULLIF(TRIM(deskripsi_hs), '') AS deskripsi_hs,
            nilai_ekspor_usd,
            berat_ekspor_kg,
            nilai_impor_usd,
            berat_impor_kg,

            CASE
                WHEN nilai_ekspor_usd IS NOT NULL
                 AND nilai_impor_usd IS NOT NULL
                THEN nilai_ekspor_usd + nilai_impor_usd
                ELSE NULL
            END AS total_perdagangan_usd,

            CASE
                WHEN nilai_ekspor_usd IS NOT NULL
                 AND nilai_impor_usd IS NOT NULL
                THEN nilai_ekspor_usd - nilai_impor_usd
                ELSE NULL
            END AS neraca_perdagangan_usd,

            NULLIF(TRIM(source_file), '') AS source_file,
            created_at

        FROM public.arza_bps_exim_hs2;
    """)


def downgrade() -> None:

    op.execute("""
        DROP VIEW IF EXISTS public.silver_arza_bps_exim_hs2;
    """)

    op.execute("""
        DROP VIEW IF EXISTS public.silver_arza_bps_exim_monthly;
    """)

    op.execute("""
        DROP VIEW IF EXISTS public.silver_arza_career_pages;
    """)

    op.execute("""
        DROP VIEW IF EXISTS public.silver_arza_job_portals;
    """)
