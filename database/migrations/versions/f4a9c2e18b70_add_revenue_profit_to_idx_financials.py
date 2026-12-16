"""add revenue and profit columns to idx financials and update silver view

Revision ID: f4a9c2e18b70
Revises: e91a5b7c2d40
Create Date: 2026-12-11 11:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "f4a9c2e18b70"
down_revision: Union[str, Sequence[str], None] = "e91a5b7c2d40"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Tambah kolom revenue & profit ke tabel Bronze dan perbarui Silver View IDX."""
    op.add_column("idx_financial_statements", sa.Column("revenue_current", sa.Numeric(), nullable=True))
    op.add_column("idx_financial_statements", sa.Column("revenue_prior", sa.Numeric(), nullable=True))
    op.add_column("idx_financial_statements", sa.Column("profit_current", sa.Numeric(), nullable=True))
    op.add_column("idx_financial_statements", sa.Column("profit_prior", sa.Numeric(), nullable=True))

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
            revenue_current,
            revenue_prior,
            profit_current,
            profit_prior,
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
        created_at,
        (revenue_current * kurs_konversi_idr) AS revenue_current_idr,
        (revenue_prior * kurs_konversi_idr) AS revenue_prior_idr,
        (profit_current * kurs_konversi_idr) AS profit_current_idr,
        (profit_prior * kurs_konversi_idr) AS profit_prior_idr,
        ROUND((((revenue_current - revenue_prior) / NULLIF(ABS(revenue_prior), 0)) * 100.0)::numeric, 2) AS revenue_growth_pct,
        ROUND((((profit_current - profit_prior) / NULLIF(ABS(profit_prior), 0)) * 100.0)::numeric, 2) AS profit_growth_pct,
        ROUND(((profit_current / NULLIF(revenue_current, 0)) * 100.0)::numeric, 2) AS net_profit_margin_pct
    FROM base;
    """))

    op.execute(sa.text("""
    GRANT SELECT ON TABLE public.silver_idx_financials_idr TO dashboard_app;
    """))


def downgrade() -> None:
    """Kembalikan Silver View IDX ke versi sebelumnya lalu hapus kolom revenue & profit."""
    op.execute(sa.text("DROP VIEW IF EXISTS public.silver_idx_financials_idr;"))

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

    op.execute(sa.text("""
    GRANT SELECT ON TABLE public.silver_idx_financials_idr TO dashboard_app;
    """))

    op.drop_column("idx_financial_statements", "profit_prior")
    op.drop_column("idx_financial_statements", "profit_current")
    op.drop_column("idx_financial_statements", "revenue_prior")
    op.drop_column("idx_financial_statements", "revenue_current")