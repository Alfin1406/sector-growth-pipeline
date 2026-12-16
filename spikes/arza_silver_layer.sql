
-- =========================================================
-- ARZA - SILVER LAYER
-- Person 2
-- Job Portals, Career Pages, dan BPS Exim
--
-- Catatan:
-- 1. Silver Layer menggunakan VIEW dari tabel Bronze.
-- 2. Data Bronze tidak diubah atau dihapus.
-- 3. Placeholder yang tidak bermakna dinormalisasi menjadi NULL.
-- 4. Data Jobnesia dan Magenta tetap mempertahankan
--    kolom spesifik masing-masing sumber.
-- 5. Gold Layer belum dibuat.
-- 6. Job Portals (migrasi b3e7c1d94a52):
--    sector       = sektor industri perusahaan
--                   (mis. Perbankan & Jasa Keuangan, Pendidikan)
--    job_category = kategori pekerjaan
--                   (mis. Sales & Marketing, Information Technology)
-- 7. File ini dokumentasi. Perubahan view di Neon dilakukan lewat
--    migrasi Alembic di database/migrations/versions/.
-- =========================================================


-- =========================================================
-- 1. SILVER JOB PORTALS
-- Cleaning dan normalisasi data Jobnesia dan Magenta.
-- Seluruh informasi penting dari kedua sumber dipertahankan.
-- =========================================================

CREATE OR REPLACE VIEW public.silver_arza_job_portals AS
SELECT
    id,

    NULLIF(TRIM(source), '') AS source,
    record_hash,

    CASE
        WHEN LOWER(TRIM(job_title)) IN (
            '',
            'tidak dicantumkan',
            'judul lowongan tidak dicantumkan'
        ) THEN NULL
        ELSE TRIM(job_title)
    END AS job_title,

    CASE
        WHEN LOWER(TRIM(company)) IN (
            '',
            'tidak dicantumkan',
            'perusahaan tidak dicantumkan'
        ) THEN NULL
        ELSE TRIM(company)
    END AS company,

    -- Sektor industri perusahaan.
    CASE
        WHEN LOWER(TRIM(sector)) IN (
            '',
            'tidak dicantumkan',
            'tidak terklasifikasi'
        ) THEN NULL
        ELSE TRIM(sector)
    END AS sector,

    CASE
        WHEN LOWER(TRIM(location)) IN (
            '',
            'tidak dicantumkan',
            'lokasi tidak dicantumkan'
        ) THEN NULL
        ELSE TRIM(location)
    END AS location,

    CASE
        WHEN LOWER(TRIM(salary)) IN (
            '',
            'tidak dicantumkan',
            'perusahaan tidak menampilkan gaji'
        ) THEN NULL
        ELSE TRIM(salary)
    END AS salary,

    CASE
        WHEN LOWER(TRIM(employment_type)) IN (
            '',
            'tidak dicantumkan'
        ) THEN NULL
        ELSE TRIM(employment_type)
    END AS employment_type,

    CASE
        WHEN LOWER(TRIM(education_level)) IN (
            '',
            'tidak dicantumkan'
        ) THEN NULL
        ELSE TRIM(education_level)
    END AS education_level,

    CASE
        WHEN LOWER(TRIM(experience)) IN (
            '',
            'tidak dicantumkan'
        ) THEN NULL
        ELSE TRIM(experience)
    END AS experience,

    CASE
        WHEN LOWER(TRIM(skills)) IN (
            '',
            'tidak dicantumkan'
        ) THEN NULL
        ELSE TRIM(skills)
    END AS skills,

    CASE
        WHEN LOWER(TRIM(job_description)) IN (
            '',
            'tidak dicantumkan',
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

    CASE
        WHEN LOWER(TRIM(work_mode)) IN (
            '',
            'tidak dicantumkan'
        ) THEN NULL
        ELSE TRIM(work_mode)
    END AS work_mode,

    posting_date,

    CASE
        WHEN LOWER(TRIM(test_location)) IN (
            '',
            'tidak dicantumkan'
        ) THEN NULL
        ELSE TRIM(test_location)
    END AS test_location,

    CASE
        WHEN LOWER(TRIM(majors)) IN (
            '',
            'tidak dicantumkan'
        ) THEN NULL
        ELSE TRIM(majors)
    END AS majors,

    CASE
        WHEN LOWER(TRIM(documents)) IN (
            '',
            'tidak dicantumkan'
        ) THEN NULL
        ELSE TRIM(documents)
    END AS documents,

    CASE
        WHEN LOWER(TRIM(duration)) IN (
            '',
            'tidak dicantumkan'
        ) THEN NULL
        ELSE TRIM(duration)
    END AS duration,

    announcement_date,

    CASE
        WHEN LOWER(TRIM(qualifications)) IN (
            '',
            'tidak dicantumkan'
        ) THEN NULL
        ELSE TRIM(qualifications)
    END AS qualifications,

    -- Kategori pekerjaan (kolom baru, migrasi b3e7c1d94a52).
    CASE
        WHEN LOWER(TRIM(job_category)) IN (
            '',
            'tidak dicantumkan',
            'other / unclassified'
        ) THEN NULL
        ELSE TRIM(job_category)
    END AS job_category

FROM public.arza_job_portals;


-- =========================================================
-- 2. SILVER CAREER PAGES
-- Cleaning informasi lowongan dan normalisasi status
-- OPEN, CLOSED, dan UNKNOWN.
-- Data historis tetap dipertahankan.
-- =========================================================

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


-- =========================================================
-- 3. SILVER BPS EXIM MONTHLY
-- Membuat periode tanggal, menghitung total perdagangan
-- dan neraca perdagangan berdasarkan data ekspor-impor.
-- =========================================================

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


-- =========================================================
-- 4. SILVER BPS EXIM HS2
-- Cleaning kode HS dan deskripsi, membuat periode tanggal,
-- menghitung total perdagangan dan neraca perdagangan.
-- =========================================================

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


-- =========================================================
-- END OF ARZA SILVER LAYER
-- =========================================================
