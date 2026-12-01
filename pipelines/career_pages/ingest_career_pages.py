#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Career Pages ingestion ke public.arza_career_pages.
HANYA 15 kolom standar CSV yang ditulis ke database.

Mode default: validasi dan tampilkan jumlah data (dry-run).
Gunakan --replace untuk mengganti seluruh isi tabel dengan isi 3 CSV.
"""

import argparse
import re
import sys
from datetime import date, datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import text

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pipelines.common.db import get_engine_with_retry


CSV_FIELDS = [
    "job_title",
    "company",
    "sector",
    "location",
    "date_posted",
    "deadline",
    "employment_type",
    "education",
    "experience",
    "category",
    "description",
    "job_url",
    "source",
    "status",
    "scraped_at",
]

EXPECTED_FILES = {
    "Alkindo": "alkindo_jobs*.csv",
    "BCA": "bca_jobs*.csv",
    "BersamaBUMN": "bersamabumn_jobs*.csv",
}

TABLE = "public.arza_career_pages"


def clean(value):
    if value is None:
        return None
    value = str(value).strip()
    if not value or value.lower() in {
        "nan", "none", "null", "n/a", "na", "-", 
        "lowongan perusahaan tidak menampilkan",
    }:
        return None
    return value


def parse_date(value, field_name, file_name, row_number):
    value = clean(value)
    if value is None:
        return None

    # Normalisasi nama bulan Indonesia secara langsung (tanpa regex \b).
    month_map = {
        "januari": "January",
        "februari": "February",
        "maret": "March",
        "april": "April",
        "mei": "May",
        "juni": "June",
        "juli": "July",
        "agustus": "August",
        "september": "September",
        "oktober": "October",
        "november": "November",
        "desember": "December",
    }
    normalized = value
    for indo, english in month_map.items():
        normalized = re.sub(indo, english, normalized, flags=re.IGNORECASE)

    parsed = pd.to_datetime(normalized, errors="coerce", dayfirst=True)
    if pd.isna(parsed):
        raise ValueError(
            f"{file_name} baris {row_number}: tanggal {field_name} "
            f"tidak valid: {value!r}"
        )
    return parsed.date()


def parse_datetime(value, file_name, row_number):
    value = clean(value)
    if value is None:
        return None
    parsed = pd.to_datetime(value, errors="coerce", utc=True)
    if pd.isna(parsed):
        raise ValueError(
            f"{file_name} baris {row_number}: scraped_at tidak valid: {value!r}"
        )
    return parsed.to_pydatetime()


def find_exactly_one(folder, pattern, source_label):
    matches = sorted(p for p in folder.glob(pattern) if p.is_file())
    if len(matches) != 1:
        names = "\n".join(f"  - {p.name}" for p in matches) or "  (tidak ada)"
        raise RuntimeError(
            f"File untuk {source_label} harus tepat 1, ditemukan {len(matches)}:\n"
            f"{names}\n"
            "Pastikan hanya ada satu CSV terbaru untuk setiap sumber."
        )
    return matches[0]


def load_one_csv(path, source_label):
    df = pd.read_csv(
        path,
        sep=None,
        engine="python",
        encoding="utf-8-sig",
        dtype=str,
        keep_default_na=False,
    )
    df.columns = [str(c).replace("\ufeff", "").strip() for c in df.columns]

    if len(df.columns) != 15:
        raise ValueError(
            f"{path.name}: seharusnya tepat 15 kolom, ditemukan {len(df.columns)}.\n"
            f"Kolom ditemukan: {df.columns.tolist()}"
        )

    missing = [c for c in CSV_FIELDS if c not in df.columns]
    if missing:
        raise ValueError(f"{path.name}: kolom wajib tidak ada: {missing}")

    rows = []
    for idx, raw in enumerate(df.to_dict(orient="records"), start=2):
        row = {field: clean(raw.get(field)) for field in CSV_FIELDS}

        if not row["job_title"]:
            raise ValueError(f"{path.name} baris {idx}: job_title kosong.")
        if not row["job_url"]:
            raise ValueError(f"{path.name} baris {idx}: job_url kosong.")

        # Status dibatasi pada tiga nilai standar. Nilai kosong/tidak dikenal
        # disimpan sebagai UNKNOWN, bukan dibuang.
        status = (row["status"] or "UNKNOWN").upper()
        if status not in {"OPEN", "CLOSED", "UNKNOWN"}:
            status = "UNKNOWN"
        row["status"] = status

        row["source"] = row["source"] or source_label
        row["date_posted"] = parse_date(
            row["date_posted"], "date_posted", path.name, idx
        )
        row["deadline"] = parse_date(
            row["deadline"], "deadline", path.name, idx
        )
        row["scraped_at"] = parse_datetime(row["scraped_at"], path.name, idx)
        rows.append(row)

    # Duplikasi URL dalam file yang sama tidak dihitung dua kali.
    unique = {}
    for row in rows:
        key = (row["source"].strip().lower(), row["job_url"].strip().rstrip("/").lower())
        unique[key] = row

    if len(unique) != len(rows):
        print(f"[INFO] {path.name}: {len(rows) - len(unique)} URL duplikat dihapus.")

    return list(unique.values())


def main():
    parser = argparse.ArgumentParser(
        description="Ingest Career Pages dengan tepat 15 kolom."
    )
    parser.add_argument(
        "--input-dir",
        default=str(PROJECT_ROOT / "raw_data" / "careerpages"),
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Hapus seluruh isi tabel lalu masukkan ulang data dari ketiga CSV.",
    )
    args = parser.parse_args()

    folder = Path(args.input_dir).resolve()
    if not folder.is_dir():
        raise FileNotFoundError(f"Folder CSV tidak ditemukan: {folder}")

    files = [
        (label, find_exactly_one(folder, pattern, label))
        for label, pattern in EXPECTED_FILES.items()
    ]

    print("=" * 68)
    print("CAREER PAGES INGESTION - STRICT 15 COLUMNS")
    print("=" * 68)
    print(f"Folder: {folder}")
    print(f"Tabel : {TABLE}")
    print("Kolom :", len(CSV_FIELDS))
    print("Mode  :", "REPLACE (hapus lalu isi ulang)" if args.replace else "DRY-RUN (tidak mengubah DB)")
    print("\nCSV yang akan diproses:")

    all_rows = []
    for label, path in files:
        rows = load_one_csv(path, label)
        all_rows.extend(rows)
        print(f" - {path.name}: {len(rows)} baris valid, 15 kolom")

    # Cegah URL yang sama dari sumber yang sama terulang antar-file.
    deduped = {}
    for row in all_rows:
        key = (row["source"].strip().lower(), row["job_url"].strip().rstrip("/").lower())
        deduped[key] = row
    if len(deduped) != len(all_rows):
        print(f"[INFO] Duplikat lintas file: {len(all_rows) - len(deduped)}")
    records = list(deduped.values())

    print("\nRINGKASAN CSV")
    print(f"Total baris valid : {len(records)}")
    for status in ("OPEN", "CLOSED", "UNKNOWN"):
        count = sum(r["status"] == status for r in records)
        print(f"{status:8}: {count}")

    if not args.replace:
        print("\nDRY-RUN selesai. Database belum diubah.")
        print("Jika jumlah CSV sudah benar, jalankan ulang dengan --replace.")
        return

    if not records:
        raise RuntimeError("Tidak ada data. Tabel tidak jadi dikosongkan.")

    # Hanya 15 kolom ini yang ditulis. Tidak ada record_hash/raw_data/
    # created_at/updated_at atau kolom internal lain.
    columns_sql = ", ".join(f'"{c}"' for c in CSV_FIELDS)
    values_sql = ", ".join(f":{c}" for c in CSV_FIELDS)
    insert_sql = text(
        f"INSERT INTO {TABLE} ({columns_sql}) VALUES ({values_sql})"
    )

    engine = get_engine_with_retry()
    try:
        with engine.begin() as conn:
            # Pastikan tabel memiliki kolom standar dan tidak ada kolom wajib
            # tambahan tanpa default yang akan menggagalkan INSERT.
            db_cols = conn.execute(text("""
                SELECT column_name, is_nullable, column_default, is_identity
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = 'arza_career_pages'
                ORDER BY ordinal_position
            """)).mappings().all()

            db_names = [c["column_name"] for c in db_cols]
            missing_db = [c for c in CSV_FIELDS if c not in db_names]
            if missing_db:
                raise RuntimeError(
                    f"Kolom standar belum ada di tabel Neon: {missing_db}"
                )

            extra_required = [
                c["column_name"] for c in db_cols
                if c["column_name"] not in CSV_FIELDS
                and c["is_nullable"] == "NO"
                and c["column_default"] is None
                and c["is_identity"] == "NO"
            ]
            if extra_required:
                raise RuntimeError(
                    "Tabel masih memiliki kolom tambahan wajib tanpa default: "
                    f"{extra_required}. Script berhenti agar tidak mengubah schema."
                )

            conn.execute(text(f"DELETE FROM {TABLE}"))
            conn.execute(insert_sql, records)

        print("\nINGESTION BERHASIL")
        print(f"Total baris dimasukkan: {len(records)}")
        print(f"Kolom yang ditulis    : {len(CSV_FIELDS)}")
        print("Kolom tambahan        : tidak ada")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
