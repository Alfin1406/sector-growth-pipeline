import sqlalchemy as sa
from alembic import op


def upgrade() -> None:
    # 1. BI SEKI Kredit Sektor (buang baris total '6.%' & pisah segmen B2B vs Konsumsi)
    op.execute(sa.text(r"""
        CREATE OR REPLACE VIEW public.silver_bi_seki_kredit AS
        SELECT
            id,
            MAKE_DATE(tahun, bulan, 1) AS periode_date,
            tahun,
            bulan,
            kelompok_bank AS kelompok_bank_raw,
            TRIM(REGEXP_REPLACE(TRIM(kelompok_bank), '^[0-9]+\.\s*', '')) AS kelompok_bank_clean,
            kategori_pinjaman,
            CASE
                WHEN kategori_pinjaman ILIKE '%Bukan Lapangan Usaha%'
                    THEN 'Konsumsi Rumah Tangga'
                ELSE 'Lapangan Usaha (B2B)'
            END AS segmen_kredit,
            TRIM(sektor_kbli) AS sektor_kbli,
            nilai_kredit_miliar_rp,
            sheet_asal,
            created_at
        FROM public.seki_kredit_sektor
        WHERE TRIM(kelompok_bank) NOT LIKE '6.%';
    """))

    # 2. IDX Financial Statements (konversi USD -> IDR, pecah sektor/subsektor, proteksi DER)
    op.execute(sa.text(r"""
        CREATE OR REPLACE VIEW public.silver_idx_financials_idr AS
        WITH base AS (
            SELECT
                id,
                kode_emiten,
                nama_perusahaan,
                tahun,
                kuartal,
                tanggal_laporan,
                sektor AS sektor_raw,
                CASE
                    WHEN sektor LIKE '%. %' THEN TRIM(SPLIT_PART(sektor, '. ', 1))
                    ELSE NULL
                END AS sektor_kode,
                CASE
                    WHEN sektor LIKE '%. %' THEN TRIM(SUBSTRING(sektor FROM POSITION('. ' IN sektor) + 2))
                    ELSE TRIM(sektor)
                END AS sektor_nama,
                subsektor AS subsektor_raw,
                CASE
                    WHEN subsektor LIKE '%. %' THEN TRIM(SPLIT_PART(subsektor, '. ', 1))
                    ELSE NULL
                END AS subsektor_kode,
                CASE
                    WHEN subsektor LIKE '%. %' THEN TRIM(SUBSTRING(subsektor FROM POSITION('. ' IN subsektor) + 2))
                    ELSE TRIM(subsektor)
                END AS subsektor_nama,
                industri,
                subindustri,
                mata_uang,
                CASE
                    WHEN UPPER(COALESCE(mata_uang, '')) LIKE '%USD%' THEN
                        CASE tanggal_laporan
                            WHEN DATE '2026-03-31' THEN 16993.0::numeric
                            WHEN DATE '2026-06-30' THEN 17708.0::numeric
                            ELSE 16993.0::numeric
                        END
                    ELSE 1.0::numeric
                END AS kurs_konversi_idr,
                cash_current,
                cash_prior,
                total_asset_current,
                total_asset_prior,
                total_liabilitas_current,
                total_liabilitas_prior,
                total_ekuitas_current,
                total_ekuitas_prior,
                link_sumber,
                created_at
            FROM public.idx_financial_statements
        )
        SELECT
            id,
            kode_emiten,
            nama_perusahaan,
            tahun,
            kuartal,
            tanggal_laporan,
            sektor_raw,
            sektor_kode,
            sektor_nama,
            subsektor_raw,
            subsektor_kode,
            subsektor_nama,
            industri,
            subindustri,
            mata_uang,
            kurs_konversi_idr,
            (cash_current * kurs_konversi_idr) AS cash_current_idr,
            (cash_prior * kurs_konversi_idr) AS cash_prior_idr,
            (total_asset_current * kurs_konversi_idr) AS total_asset_current_idr,
            (total_asset_prior * kurs_konversi_idr) AS total_asset_prior_idr,
            (total_liabilitas_current * kurs_konversi_idr) AS total_liabilitas_current_idr,
            (total_liabilitas_prior * kurs_konversi_idr) AS total_liabilitas_prior_idr,
            (total_ekuitas_current * kurs_konversi_idr) AS total_ekuitas_current_idr,
            (total_ekuitas_prior * kurs_konversi_idr) AS total_ekuitas_prior_idr,
            ROUND((((cash_current - cash_prior) / NULLIF(ABS(cash_prior), 0)) * 100.0)::numeric, 2) AS cash_growth_pct,
            CASE
                WHEN total_ekuitas_current > 0
                    THEN ROUND((total_liabilitas_current / total_ekuitas_current)::numeric, 2)
                ELSE NULL
            END AS der_ratio,
            CASE
                WHEN total_ekuitas_current <= 0 THEN 'Defisiensi Modal (High Risk)'
                WHEN (total_liabilitas_current / NULLIF(total_ekuitas_current, 0)) > 2.0 THEN 'High Leverage (DER > 2)'
                ELSE 'Sehat'
            END AS financial_health_flag,
            link_sumber,
            created_at
        FROM base;
    """))

    # 3. IDX Corporate Actions (tetap 1:1; LEFT JOIN ke Financials dilakukan saat query/Streamlit)
    op.execute(sa.text(r"""
        CREATE OR REPLACE VIEW public.silver_idx_corporate_actions AS
        SELECT
            id,
            kode_emiten,
            tanggal_pencatatan,
            jenis_tindakan,
            CASE
                WHEN jenis_tindakan IN (
                    'Warrant',
                    'Preemptive Rights',
                    'Non-Preemptive Rights',
                    'Mandatory Convertible Bond'
                ) THEN 'Sinyal Ekspansi / Pendanaan'
                WHEN jenis_tindakan IN ('Delisting', 'Partial Delisting')
                    THEN 'Risiko Tinggi (Delisting)'
                WHEN jenis_tindakan = 'Stock Split'
                    THEN 'Aksi Likuiditas Pasar'
                ELSE 'Lainnya'
            END AS kategori_sinyal,
            jumlah_saham,
            jumlah_saham_setelah_tindakan,
            created_at
        FROM public.idx_corporate_actions;
    """))

    # 4. OJK Pengumuman (regex tagging otomatis 100% tertag + simpan tautan dokumen)
    op.execute(sa.text(r"""
        CREATE OR REPLACE VIEW public.silver_ojk_pengumuman AS
        SELECT
            id,
            tanggal_rilis,
            judul,
            CASE
                WHEN judul ~* '(cabut izin|sanksi administratif|perintah tindakan tertentu|pembubaran|penolakan permohonan)'
                    THEN 'Red Flag (Sanksi / Cabut Izin / Tutup)'
                WHEN judul ~* '(perubahan nama|pemberlakuk?an izin|penetapan penggunaan izin)'
                    THEN 'Update Entitas (Rebranding)'
                WHEN judul ~* '(pemberian izin usaha|pengesahan pembentukan)'
                    THEN 'Prospek Baru (Izin Usaha Baru)'
                ELSE 'Lainnya'
            END AS kategori_pengumuman,
            link_halaman,
            link_lampiran,
            isi_teks,
            created_at
        FROM public.ojk_pengumuman;
    """))

    # 5. OJK Rancangan Regulasi (mapping satker -> target industri B2B + simpan tautan dokumen)
    op.execute(sa.text(r"""
        CREATE OR REPLACE VIEW public.silver_ojk_rancangan_regulasi AS
        SELECT
            id,
            tanggal_rilis,
            TRIM(satker) AS satker,
            CASE TRIM(satker)
                WHEN 'PPDP' THEN 'Asuransi, Penjaminan & Dana Pensiun'
                WHEN 'PVML' THEN 'Pembiayaan, Modal Ventura, Pergadaian & LKM'
                WHEN 'Pasar Modal' THEN 'Emiten, Manajer Investasi & Sekuritas'
                WHEN 'Perbankan' THEN 'Bank Umum & BPR/BPRS'
                WHEN 'ITSK' THEN 'Fintech, Inovasi Teknologi & Aset Kripto'
                WHEN 'EPK' THEN 'Edukasi & Pelindungan Konsumen'
                ELSE 'Lintas Sektor / Konglomerasi Keuangan'
            END AS target_industri,
            judul,
            link_halaman,
            link_lampiran,
            isi_teks,
            created_at
        FROM public.ojk_rancangan_regulasi;
    """))


def downgrade() -> None:
    op.execute(sa.text("DROP VIEW IF EXISTS public.silver_ojk_rancangan_regulasi;"))
    op.execute(sa.text("DROP VIEW IF EXISTS public.silver_ojk_pengumuman;"))
    op.execute(sa.text("DROP VIEW IF EXISTS public.silver_idx_corporate_actions;"))
    op.execute(sa.text("DROP VIEW IF EXISTS public.silver_idx_financials_idr;"))
    op.execute(sa.text("DROP VIEW IF EXISTS public.silver_bi_seki_kredit;"))