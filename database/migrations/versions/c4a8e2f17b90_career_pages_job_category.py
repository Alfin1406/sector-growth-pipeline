"""career pages job category

Samakan career pages dengan job portal dan pindahkan BersamaBUMN:
- Tambah kolom public.arza_career_pages.job_category (kategori pekerjaan,
  mis. Information Technology, Financial Services).
- Kolom sector career pages kini berisi label sektor industri standar
  (mis. Perbankan & Jasa Keuangan, Industri Pengolahan).
- Perbarui view public.silver_arza_career_pages:
  * BersamaBUMN TIDAK ditampilkan lagi, karena sekarang masuk job portal
    (public.arza_job_portals). Data lama di tabel bronze tetap utuh.
  * Placeholder ("Tidak dicantumkan", "Lowongan perusahaan tidak
    menampilkan", "Tidak Terklasifikasi") dijadikan NULL.
  * Kolom baru job_category di urutan paling akhir.

Revision ID: c4a8e2f17b90
Revises: b3e7c1d94a52
Create Date: 2026-12-20
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "c4a8e2f17b90"
down_revision: Union[str, Sequence[str], None] = "b3e7c1d94a52"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Nilai yang dianggap kosong (dibandingkan dalam huruf kecil).
PLACEHOLDERS = (
    "''",
    "'tidak dicantumkan'",
    "'lowongan perusahaan tidak menampilkan'",
)


def clean_text(column: str, extra_nulls: tuple[str, ...] = ()) -> str:
    """TRIM kolom teks; placeholder -> NULL."""
    nulls = ", ".join(PLACEHOLDERS + extra_nulls)
    return (
        f"CASE WHEN LOWER(TRIM({column})) IN ({nulls}) THEN NULL "
        f"ELSE TRIM({column}) END"
    )


# Urutan & nama kolom HARUS sama dengan revisi 0514a609c38b.
# CREATE OR REPLACE VIEW hanya boleh MENAMBAH kolom baru di akhir.
NEW_SILVER_CAREER_PAGES = f"""
    CREATE OR REPLACE VIEW public.silver_arza_career_pages AS
    SELECT
        TRIM(source) AS source,
        {clean_text("job_title")} AS job_title,
        {clean_text("company")} AS company,
        {clean_text("sector", ("'tidak terklasifikasi'",))} AS sector,
        {clean_text("location")} AS location,
        {clean_text("employment_type")} AS employment_type,
        {clean_text("category")} AS category,
        {clean_text("education")} AS education,
        {clean_text("experience")} AS experience,
        {clean_text("description")} AS description,
        date_posted,
        deadline,
        NULLIF(TRIM(job_url), '') AS job_url,

        CASE
            WHEN UPPER(TRIM(status)) = 'OPEN' THEN 'OPEN'
            WHEN UPPER(TRIM(status)) = 'CLOSED' THEN 'CLOSED'
            ELSE 'UNKNOWN'
        END AS status_clean,

        scraped_at,

        {clean_text("job_category", ("'other / unclassified'",))} AS job_category

    FROM public.arza_career_pages
    -- BersamaBUMN sudah pindah ke job portal (arza_job_portals).
    WHERE LOWER(TRIM(COALESCE(source, ''))) <> 'bersamabumn';
"""

# Definisi lama, sama persis dengan revisi 0514a609c38b (untuk downgrade).
OLD_SILVER_CAREER_PAGES = """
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
"""


def _has_job_category_column() -> bool:
    bind = op.get_bind()
    return bool(bind.execute(sa.text("""
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'arza_career_pages'
          AND column_name = 'job_category'
    """)).scalar())


def upgrade() -> None:
    # Kolom job_category idealnya sudah ditambahkan pemilik tabel
    # (sector_growth_owner) secara manual, karena user aplikasi bukan
    # pemilik tabel. Jika belum ada, coba tambahkan di sini.
    if not _has_job_category_column():
        op.execute("""
            ALTER TABLE public.arza_career_pages
            ADD COLUMN job_category TEXT;
        """)

    op.execute(NEW_SILVER_CAREER_PAGES)


def downgrade() -> None:
    # View harus di-DROP dulu karena kolom job_category akan hilang
    # dari view (CREATE OR REPLACE tidak bisa menghapus kolom).
    # Kolom job_category di tabel bronze sengaja dibiarkan agar data aman.
    op.execute("DROP VIEW IF EXISTS public.silver_arza_career_pages;")
    op.execute(OLD_SILVER_CAREER_PAGES)