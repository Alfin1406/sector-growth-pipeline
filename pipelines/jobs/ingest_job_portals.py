
#!/usr/bin/env python3
"""
Ingest Jobnesia + Magenta CSV ke public.arza_job_portals.

Target tabel: 19 kolom.
Koneksi: pipelines.common.db
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import text

# Root project
PROJECT_ROOT = Path(__file__).resolve().parents[2]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pipelines.common.db import get_engine_with_retry, upsert_records


MISSING_MARKER = "Lowongan perusahaan tidak menampilkan"

CSV_COLUMNS = [
    "source",
    "job_title",
    "company",
    "sector",
    "location",
    "salary",
    "employment_type",
    "education_level",
    "experience",
    "skills",
    "job_description",
    "published_date",
    "closing_date",
    "job_url",
]


UPSERT_SQL = """
INSERT INTO public.arza_job_portals (
    source,
    record_hash,
    job_title,
    company,
    sector,
    location,
    salary,
    employment_type,
    education_level,
    experience,
    skills,
    job_description,
    published_date,
    closing_date,
    job_url,
    scraped_at,
    created_at,
    updated_at
)
VALUES (
    :source,
    :record_hash,
    :job_title,
    :company,
    :sector,
    :location,
    :salary,
    :employment_type,
    :education_level,
    :experience,
    :skills,
    :job_description,
    :published_date,
    :closing_date,
    :job_url,
    NOW(),
    NOW(),
    NOW()
)
ON CONFLICT (source, record_hash)
DO UPDATE SET
    job_title = EXCLUDED.job_title,
    company = EXCLUDED.company,
    sector = EXCLUDED.sector,
    location = EXCLUDED.location,
    salary = EXCLUDED.salary,
    employment_type = EXCLUDED.employment_type,
    education_level = EXCLUDED.education_level,
    experience = EXCLUDED.experience,
    skills = EXCLUDED.skills,
    job_description = EXCLUDED.job_description,
    published_date = EXCLUDED.published_date,
    closing_date = EXCLUDED.closing_date,
    job_url = EXCLUDED.job_url,
    scraped_at = NOW(),
    updated_at = NOW()
"""


def clean_value(value: Any) -> str | None:
    if value is None:
        return None

    value = str(value).strip()

    if not value or value.casefold() in {"nan", "none", "null"}:
        return None

    # Marker dipertahankan sebagai teks.
    return value


def parse_date(value: Any) -> date | None:
    value = clean_value(value)

    if not value:
        return None

    # Marker tidak dapat disimpan dalam kolom DATE.
    if value.casefold() == MISSING_MARKER.casefold():
        return None

    # Format ISO: YYYY-MM-DD
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            print(f"[PERINGATAN] Tanggal tidak valid: {value}")
            return None

    # Format tanggal umum
    formats = (
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%Y/%m/%d",
        "%d %B %Y",
        "%d %b %Y",
    )

    for fmt in formats:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue

    # Nama bulan dalam bahasa Indonesia
    months = {
        "januari": 1,
        "februari": 2,
        "maret": 3,
        "april": 4,
        "mei": 5,
        "juni": 6,
        "juli": 7,
        "agustus": 8,
        "september": 9,
        "oktober": 10,
        "november": 11,
        "desember": 12,
    }

    match = re.fullmatch(
        r"(\d{1,2})\s+([a-z]+)\s+(\d{4})",
        value.casefold()
    )

    if match:
        day, month_name, year = match.groups()
        month = months.get(month_name)

        if month:
            try:
                return date(int(year), month, int(day))
            except ValueError:
                pass

    print(f"[PERINGATAN] Format tanggal tidak dikenali: {value}")
    return None


def make_record_hash(row: dict[str, Any]) -> str:
    source = (row.get("source") or "").strip().casefold()

    job_url = (
        (row.get("job_url") or "")
        .strip()
        .rstrip("/")
        .casefold()
    )

    if job_url:
        identity = f"{source}|{job_url}"
    else:
        identity = "|".join([
            source,
            (row.get("job_title") or "").strip().casefold(),
            (row.get("company") or "").strip().casefold(),
            (row.get("location") or "").strip().casefold(),
            str(row.get("published_date") or ""),
        ])

    return hashlib.sha256(
        identity.encode("utf-8")
    ).hexdigest()


def resolve_csv_files(input_dir: Path) -> list[Path]:
    patterns = (
        "jobnesia_jobs*.csv",
        "magenta_jobs*.csv",
    )

    files = []

    for pattern in patterns:
        files.extend(sorted(input_dir.glob(pattern)))

    return list(dict.fromkeys(files))


def read_csv_records(
    csv_path: Path,
) -> tuple[list[dict[str, Any]], int]:

    records = []
    skipped = 0

    with csv_path.open(
        "r",
        encoding="utf-8-sig",
        newline=""
    ) as file:

        reader = csv.DictReader(
            file,
            delimiter=";",
            quotechar='"'
        )

        headers = reader.fieldnames or []

        missing_columns = [
            col for col in CSV_COLUMNS
            if col not in headers
        ]

        if missing_columns:
            raise ValueError(
                f"{csv_path.name}: kolom CSV tidak lengkap: "
                f"{missing_columns}. Kolom ditemukan: {headers}"
            )

        for raw in reader:

            row = {
                col: clean_value(raw.get(col))
                for col in CSV_COLUMNS
            }

            if not row["source"]:
                row["source"] = (
                    csv_path.stem.split("_jobs")[0].upper()
                )

            if not row["job_title"]:
                skipped += 1
                continue

            row["published_date"] = parse_date(
                row["published_date"]
            )

            row["closing_date"] = parse_date(
                row["closing_date"]
            )

            row["record_hash"] = make_record_hash(row)

            records.append(row)

    return records, skipped


def main() -> int:

    parser = argparse.ArgumentParser(
        description="Ingest Jobnesia dan Magenta ke Neon DB."
    )

    parser.add_argument(
        "--input-dir",
        default=str(
            PROJECT_ROOT / "raw_data" / "jobportal"
        ),
        help="Folder CSV Jobnesia dan Magenta",
    )

    args = parser.parse_args()

    input_dir = Path(args.input_dir).expanduser()

    if not input_dir.is_absolute():
        input_dir = (PROJECT_ROOT / input_dir).resolve()
    else:
        input_dir = input_dir.resolve()

    if not input_dir.is_dir():
        print(f"[ERROR] Folder CSV tidak ditemukan: {input_dir}")
        return 1

    csv_files = resolve_csv_files(input_dir)

    if not csv_files:
        print("[ERROR] File Jobnesia atau Magenta tidak ditemukan.")
        return 1

    print("=" * 65)
    print("INGEST JOB PORTALS - JOBNESIA + MAGENTA")
    print("=" * 65)

    print(f"Folder CSV: {input_dir}")

    for csv_path in csv_files:
        print(f" - {csv_path.name}")

    engine = None

    try:
        print("\nMencoba koneksi ke Neon DB...")

        engine = get_engine_with_retry(max_retries=5)

        with engine.connect() as conn:
            user_db = conn.execute(
                text("SELECT current_user")
            ).scalar()

        print(f"User database: {user_db}")
        print("Koneksi Neon berhasil!")

        total_processed = 0
        total_skipped = 0
        total_upserted = 0

        for csv_path in csv_files:

            print(f"\nMembaca {csv_path}...")

            records, skipped = read_csv_records(csv_path)

            if records:
                upserted = upsert_records(
                    engine,
                    UPSERT_SQL,
                    records
                )
            else:
                upserted = 0

            total_processed += len(records)
            total_skipped += skipped
            total_upserted += upserted

            print(
                f"{csv_path.name}: "
                f"{len(records)} dibaca, "
                f"{upserted} UPSERT, "
                f"{skipped} dilewati."
            )

        with engine.connect() as connection:
            totals = connection.execute(
                text("""
                    SELECT
                        source,
                        COUNT(*) AS total
                    FROM public.arza_job_portals
                    GROUP BY source
                    ORDER BY source
                """)
            ).fetchall()

        print("\n" + "=" * 65)
        print("HASIL INGESTION")
        print("=" * 65)

        print(f"Total dibaca       : {total_processed}")
        print(f"Total UPSERT       : {total_upserted}")
        print(f"Total dilewati     : {total_skipped}")

        print("\nJumlah data di Neon:")

        for source, count in totals:
            print(f"- {source}: {count}")

        print("=" * 65)
        print("INGESTION SELESAI!")

        return 0

    except Exception as exc:
        print(f"\n[ERROR] Ingestion gagal: {exc}")
        return 1

    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
