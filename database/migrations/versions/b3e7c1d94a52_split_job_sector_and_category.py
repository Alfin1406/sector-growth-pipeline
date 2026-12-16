"""split job sector and category

Pisahkan sektor industri dan kategori pekerjaan di job portals:
- Tambah kolom public.arza_job_portals.job_category (kategori pekerjaan / role,
  mis. Sales & Marketing, Information Technology).
- Kolom sector kini berisi SEKTOR INDUSTRI perusahaan
  (mis. Perbankan & Jasa Keuangan, Pendidikan).
- Perbarui view public.silver_arza_job_portals: definisi sama dengan revisi
  0514a609c38b, ditambah 'tidak terklasifikasi' -> NULL pada sector dan
  kolom baru job_category di urutan paling akhir.

Revision ID: b3e7c1d94a52
Revises: 0514a609c38b
Create Date: 2026-12-16
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "b3e7c1d94a52"
down_revision: Union[str, Sequence[str], None] = "0514a609c38b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Kolom view harus tetap sama urutannya dengan revisi 0514a609c38b.
# CREATE OR REPLACE VIEW hanya boleh MENAMBAH kolom di akhir.
SILVER_JOB_PORTALS_TEMPLATE = """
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
                {sector_nulls}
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
        NULLIF(TRIM(qualifications), '') AS qualifications{extra_columns}

    FROM public.arza_job_portals;
"""

NEW_SILVER_JOB_PORTALS = SILVER_JOB_PORTALS_TEMPLATE.format(
    sector_nulls="'', 'tidak dicantumkan', 'tidak terklasifikasi'",
    extra_columns=""",

        CASE
            WHEN LOWER(TRIM(job_category)) IN (
                '', 'tidak dicantumkan', 'other / unclassified'
            ) THEN NULL
            ELSE TRIM(job_category)
        END AS job_category""",
)

# Definisi persis seperti revisi 0514a609c38b (untuk downgrade).
OLD_SILVER_JOB_PORTALS = SILVER_JOB_PORTALS_TEMPLATE.format(
    sector_nulls="'', 'tidak dicantumkan'",
    extra_columns="",
)


def upgrade() -> None:
    # Tabel arza_job_portals dimiliki role owner, bukan pipeline_app.
    # Kolom job_category ditambahkan manual oleh owner di Neon:
    #   ALTER TABLE public.arza_job_portals ADD COLUMN IF NOT EXISTS job_category TEXT;
    # Migrasi ini hanya menambah kolom jika belum ada (mis. di DB lokal).
    conn = op.get_bind()
    has_column = conn.execute(sa.text("""
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'arza_job_portals'
          AND column_name = 'job_category'
    """)).first()
    if not has_column:
        op.add_column(
            "arza_job_portals",
            sa.Column("job_category", sa.Text(), nullable=True),
            schema="public",
        )

    op.execute(NEW_SILVER_JOB_PORTALS)


def downgrade() -> None:
    # Kolom job_category harus keluar dari view dulu; CREATE OR REPLACE
    # tidak bisa menghapus kolom, jadi view di-drop lalu dibuat ulang.
    op.execute("DROP VIEW IF EXISTS public.silver_arza_job_portals;")
    op.execute(OLD_SILVER_JOB_PORTALS)

    # Kolom job_category di tabel tidak dihapus (berisi data; tabel milik owner).