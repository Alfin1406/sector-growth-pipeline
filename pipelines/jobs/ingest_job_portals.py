#!/usr/bin/env python3
"""
Full-refresh ingestion Jobnesia + Magenta + BersamaBUMN ke public.arza_job_portals.

Kebijakan:
- Setiap run mengganti data Jobnesia, Magenta, dan BersamaBUMN dengan isi CSV terbaru.
- Ketiga sumber diproses dalam SATU transaksi.
- Jika INSERT gagal, DELETE ikut di-rollback.
- Sumber lain di tabel tidak disentuh.
- Target tabel: 28 kolom (job_category ditambahkan migrasi b3e7c1d94a52).

- Scraper menulis dua kolom: `sector` (SEKTOR INDUSTRI perusahaan) dan
  `job_category` (KATEGORI PEKERJAAN). Keduanya disimpan apa adanya.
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

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pipelines.common.db import get_engine_with_retry


DEFAULT_INPUT_DIR = PROJECT_ROOT / "raw_data" / "jobportal"

# Sumber job portal yang di-refresh beserta pola nama file CSV-nya.
# BersamaBUMN dipindah dari Career Pages ke Job Portal.
SOURCE_PATTERNS = {
    "Jobnesia": "jobnesia_jobs*.csv",
    "Magenta": "magenta_jobs*.csv",
    "BersamaBUMN": "bersamabumn_jobs*.csv",
}
SOURCES = tuple(SOURCE_PATTERNS)
SOURCES_SQL = ", ".join(f"'{source}'" for source in SOURCES)

PLACEHOLDERS = {
    "", "nan", "none", "null", "tidak dicantumkan",
    "tidak tersedia", "tanggal posting tidak dicantumkan",
    # Placeholder dari BersamaBUMN.
    "lowongan perusahaan tidak menampilkan",
}


def clean_value(value: Any) -> str | None:
    if value is None:
        return None
    value = str(value).strip()
    return None if value.casefold() in PLACEHOLDERS else value


def clean_salary(value: Any) -> str | None:
    value = clean_value(value)
    if value and value.casefold() in {
        "perusahaan tidak menampilkan gaji",
        "lowongan perusahaan tidak menampilkan gaji",
        "gaji tidak dicantumkan",
    }:
        return None
    return value


def clean_description(value: Any) -> str | None:
    value = clean_value(value)
    if value and value.casefold() in {
        "deskripsi lowongan tidak tersedia",
        "deskripsi tidak tersedia",
    }:
        return None
    return value


def parse_date(value: Any) -> date | None:
    value = clean_value(value)
    if not value:
        return None

    # Mendukung ISO date dan ISO datetime dengan timezone.
    try:
        return datetime.fromisoformat(
            value.replace("Z", "+00:00")
        ).date()
    except ValueError:
        pass

    try:
        return date.fromisoformat(value)
    except ValueError:
        pass

    for fmt in (
        "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d",
        "%d %B %Y", "%d %b %Y",
    ):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue

    months = {
        "januari": 1, "februari": 2, "maret": 3,
        "april": 4, "mei": 5, "juni": 6,
        "juli": 7, "agustus": 8, "september": 9,
        "oktober": 10, "november": 11, "desember": 12,
    }
    match = re.fullmatch(
        r"(\d{1,2})\s+([a-z]+)\s+(\d{4})",
        value.casefold(),
    )
    if match:
        day, month_name, year = match.groups()
        month = months.get(month_name)
        if month:
            try:
                return date(int(year), month, int(day))
            except ValueError:
                pass

    print(f"[PERINGATAN] Tanggal tidak dikenali, diisi NULL: {value}")
    return None


def normalize_source(value: Any, csv_path: Path) -> str:
    value = clean_value(value)
    candidate = (value or csv_path.stem).casefold()
    if "jobnesia" in candidate:
        return "Jobnesia"
    if "magenta" in candidate:
        return "Magenta"
    if "bersamabumn" in candidate:
        return "BersamaBUMN"
    raise ValueError(
        f"Tidak dapat menentukan sumber untuk {csv_path.name}; "
        f"source={value!r}"
    )


def make_record_hash(row: dict[str, Any]) -> str:
    source = (row.get("source") or "").strip().casefold()
    job_url = (
        (row.get("job_url") or "").strip().rstrip("/").casefold()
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
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def resolve_csv_files(input_dir: Path) -> dict[str, Path]:
    resolved: dict[str, Path] = {}

    for source, pattern in SOURCE_PATTERNS.items():
        matches = sorted(input_dir.glob(pattern))
        if not matches:
            raise FileNotFoundError(
                f"CSV {source} tidak ditemukan (pola: {pattern})"
            )
        if len(matches) > 1:
            names = ", ".join(path.name for path in matches)
            raise ValueError(
                f"Ditemukan beberapa CSV {source}: {names}. "
                "Sisakan satu file terbaru agar tidak tercampur."
            )
        resolved[source] = matches[0]

    return resolved


def get_field(raw: dict[str, Any], *names: str) -> str | None:
    for name in names:
        value = clean_value(raw.get(name.lower()))
        if value is not None:
            return value
    return None


def read_csv_records(
    csv_path: Path,
    expected_source: str,
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []

    with csv_path.open("r", encoding="utf-8-sig", newline="") as file:
        # CSV Jobnesia, Magenta, dan BersamaBUMN memakai delimiter titik koma (;).
        # Jangan menebak delimiter dari isi data karena deskripsi dapat
        # mengandung koma sehingga deteksi otomatis bisa keliru.
        delimiter = ";"

        reader = csv.DictReader(file, delimiter=delimiter, quotechar='"')
        if not reader.fieldnames:
            raise ValueError(f"{csv_path.name}: header CSV tidak ditemukan.")

        headers = [
            str(header).strip().lower()
            for header in reader.fieldnames
            if header is not None
        ]
        if "job_title" not in headers:
            raise ValueError(
                f"{csv_path.name}: job_title tidak ditemukan. Header: {headers}"
            )

        # sector = sektor industri, job_category = kategori pekerjaan.
        if "job_category" not in headers:
            raise ValueError(
                f"{csv_path.name}: kolom job_category tidak ditemukan. "
                "Jalankan ulang scraper Jobnesia/Magenta/BersamaBUMN versi terbaru "
                "sebelum ingest."
            )

        print(f"\nFile: {csv_path.name}")
        print(f"Delimiter: {delimiter!r}")
        print(f"Header: {headers}")

        for line_number, raw_data in enumerate(reader, start=2):
            raw = {
                str(key).strip().lower(): value
                for key, value in raw_data.items()
                if key is not None
            }

            source = normalize_source(get_field(raw, "source"), csv_path)
            if source != expected_source:
                raise ValueError(
                    f"{csv_path.name} baris {line_number}: source "
                    f"{source!r} tidak sesuai dengan {expected_source!r}."
                )

            row = {
                "source": source,
                "job_title": get_field(raw, "job_title"),
                "company": get_field(raw, "company"),
                "sector": get_field(raw, "sector"),
                "job_category": get_field(raw, "job_category"),
                "location": get_field(raw, "location"),
                "salary": clean_salary(get_field(raw, "salary")),
                "employment_type": get_field(raw, "employment_type"),
                "education_level": get_field(raw, "education_level"),
                "experience": get_field(raw, "experience"),
                "skills": get_field(raw, "skills"),
                "job_description": clean_description(
                    get_field(raw, "job_description", "description")
                ),
                "published_date": parse_date(get_field(raw, "published_date")),
                "closing_date": parse_date(get_field(raw, "closing_date")),
                "job_url": get_field(raw, "job_url"),
                "work_mode": get_field(raw, "work_mode"),
                "posting_date": parse_date(get_field(raw, "posting_date")),
                "test_location": get_field(raw, "test_location"),
                "majors": get_field(raw, "majors"),
                "documents": get_field(raw, "documents"),
                "duration": get_field(raw, "duration"),
                "announcement_date": parse_date(
                    get_field(raw, "announcement_date")
                ),
                "qualifications": get_field(raw, "qualifications"),
            }

            if not row["job_title"]:
                print(
                    f"[PERINGATAN] Baris {line_number} dilewati: "
                    "job_title kosong."
                )
                continue

            row["record_hash"] = make_record_hash(row)
            records.append(row)

    if not records:
        raise ValueError(
            f"{csv_path.name}: tidak ada record valid. "
            "Refresh dibatalkan agar data lama tidak terhapus."
        )

    hashes = [record["record_hash"] for record in records]
    if len(hashes) != len(set(hashes)):
        raise ValueError(
            f"{csv_path.name}: record_hash duplikat ditemukan. "
            "Refresh dibatalkan; periksa CSV."
        )

    return records


INSERT_SQL = text("""
    INSERT INTO public.arza_job_portals (
        source, record_hash, job_title, company, sector, job_category, location,
        salary, employment_type, education_level, experience, skills,
        job_description, published_date, closing_date, job_url,
        work_mode, posting_date, test_location, majors, documents,
        duration, announcement_date, qualifications,
        scraped_at, created_at, updated_at
    )
    VALUES (
        :source, :record_hash, :job_title, :company, :sector, :job_category, :location,
        :salary, :employment_type, :education_level, :experience, :skills,
        :job_description, :published_date, :closing_date, :job_url,
        :work_mode, :posting_date, :test_location, :majors, :documents,
        :duration, :announcement_date, :qualifications,
        NOW(), NOW(), NOW()
    )
""")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Full refresh Jobnesia + Magenta + BersamaBUMN ke Neon DB."
    )
    parser.add_argument(
        "--input-dir",
        default=str(DEFAULT_INPUT_DIR),
        help="Folder CSV Jobnesia, Magenta, dan BersamaBUMN.",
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

    engine = None
    try:
        # Baca dan validasi SEMUA file sebelum DELETE apa pun.
        csv_files = resolve_csv_files(input_dir)
        all_records: list[dict[str, Any]] = []
        counts: dict[str, int] = {}

        print("=" * 70)
        print("JOB PORTALS - FULL REFRESH")
        print("=" * 70)
        print(f"Folder CSV: {input_dir}")

        for source in SOURCES:
            records = read_csv_records(csv_files[source], source)
            counts[source] = len(records)
            all_records.extend(records)
            print(f"[SIAP] {source}: {len(records)} record valid.")

        print("\nData yang akan menggantikan data lama:")
        for source in SOURCES:
            print(f"- {source}: {counts[source]}")
        print(f"- Total: {len(all_records)}")

        engine = get_engine_with_retry(max_retries=5)
        with engine.connect() as conn:
            db_user = conn.execute(
                text("SELECT current_user")
            ).scalar_one()
        print(f"\nKoneksi Neon berhasil. User: {db_user}")

        # DELETE + INSERT dalam satu transaksi.
        # Kegagalan INSERT menyebabkan DELETE ikut rollback.
        with engine.begin() as conn:
            deleted = conn.execute(text(f"""
                DELETE FROM public.arza_job_portals
                WHERE source IN ({SOURCES_SQL})
            """)).rowcount

            print(f"\nBaris lama yang diganti: {deleted}")

            conn.execute(INSERT_SQL, all_records)

            final_rows = conn.execute(text(f"""
                SELECT source, COUNT(*) AS total
                FROM public.arza_job_portals
                WHERE source IN ({SOURCES_SQL})
                GROUP BY source
            """)).all()
            final_counts = {source: total for source, total in final_rows}

            for source in SOURCES:
                actual = final_counts.get(source, 0)
                if actual != counts[source]:
                    raise RuntimeError(
                        f"Validasi {source} gagal: "
                        f"target {counts[source]}, hasil {actual}."
                    )

        print("\n" + "=" * 70)
        print("FULL REFRESH BERHASIL")
        print("=" * 70)
        for source in SOURCES:
            print(f"- {source}: {counts[source]}")
        print(f"- Total: {sum(counts.values())}")
        print("Transaksi sudah di-commit.")
        print("Sumber lain di tabel tidak diubah.")
        return 0

    except Exception as exc:
        print(f"\n[ERROR] Full refresh gagal: {exc}")
        print("Jika transaksi sudah dimulai, perubahan akan di-rollback.")
        return 1

    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())