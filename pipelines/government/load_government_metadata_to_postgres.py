#!/usr/bin/env python3
"""Load the unified MK + DPR metadata catalog into PostgreSQL/Neon.

Uses the repository-wide connection/retry and batch-upsert helper.
The table must first be created through the repository's Alembic migration.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy import text
from psycopg2.extras import Json

from pipelines.common.db import get_engine_with_retry, upsert_records


INPUT_FILE = PROJECT_ROOT / "data" / "Government" / "processed" / "government_legislative_metadata.json"
TABLE = "public.government_legislative_metadata"

DB_FIELDS = [
    "schema_version",
    "record_id",
    "source",
    "source_institution",
    "source_dataset",
    "dataset_label",
    "document_type",
    "document_title",
    "about",
    "download_count",
    "bill_title",
    "law_title",
    "proposer_or_preparer",
    "additional_information",
    "source_number",
    "primary_document_url",
    "document_links",
    "source_page_url",
    "source_page_number",
    "source_row_index",
    "scraped_at_utc",
    "standardized_at",
    "raw_source_record",
]

JSON_FIELDS = {"document_links", "raw_source_record"}
TIMESTAMP_FIELDS = {"scraped_at_utc", "standardized_at"}
REQUIRED_FIELDS = {"record_id", "source", "source_dataset", "raw_source_record"}

UPSERT_SQL = f"""
INSERT INTO {TABLE} (
    {", ".join(DB_FIELDS)}
) VALUES (
    {", ".join(f":{field}" for field in DB_FIELDS)}
)
ON CONFLICT (record_id) DO UPDATE SET
    schema_version = EXCLUDED.schema_version,
    source = EXCLUDED.source,
    source_institution = EXCLUDED.source_institution,
    source_dataset = EXCLUDED.source_dataset,
    dataset_label = EXCLUDED.dataset_label,
    document_type = EXCLUDED.document_type,
    document_title = EXCLUDED.document_title,
    about = EXCLUDED.about,
    download_count = EXCLUDED.download_count,
    bill_title = EXCLUDED.bill_title,
    law_title = EXCLUDED.law_title,
    proposer_or_preparer = EXCLUDED.proposer_or_preparer,
    additional_information = EXCLUDED.additional_information,
    source_number = EXCLUDED.source_number,
    primary_document_url = EXCLUDED.primary_document_url,
    document_links = EXCLUDED.document_links,
    source_page_url = EXCLUDED.source_page_url,
    source_page_number = EXCLUDED.source_page_number,
    source_row_index = EXCLUDED.source_row_index,
    scraped_at_utc = EXCLUDED.scraped_at_utc,
    standardized_at = EXCLUDED.standardized_at,
    raw_source_record = EXCLUDED.raw_source_record,
    updated_at = NOW();
"""


def parse_timestamp(value: Any, field: str, record_id: str) -> datetime | None:
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} harus ISO timestamp pada record {record_id}.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"Timestamp {field} tidak valid pada record {record_id}: {value}") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"Timestamp {field} tidak memiliki timezone pada record {record_id}.")
    return parsed


def load_input(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise FileNotFoundError(f"File input tidak ditemukan: {path}")

    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(payload, list) or not payload:
        raise ValueError("Katalog Government harus berupa JSON list yang tidak kosong.")

    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for position, source_record in enumerate(payload, start=1):
        if not isinstance(source_record, dict):
            raise ValueError(f"Record ke-{position} bukan JSON object.")

        missing = sorted(field for field in REQUIRED_FIELDS if source_record.get(field) in (None, ""))
        if missing:
            raise ValueError(f"Record ke-{position} tidak lengkap: {', '.join(missing)}")

        record_id = str(source_record["record_id"]).strip()
        if record_id in seen_ids:
            raise ValueError(f"record_id duplikat di input: {record_id}")
        seen_ids.add(record_id)

        dataset = source_record.get("source_dataset")
        required_title = (
            "document_title" if dataset == "mk_regulations" else
            "law_title" if dataset == "bills_enacted_as_laws" else
            "bill_title"
        )
        if not source_record.get(required_title):
            raise ValueError(
                f"Judul utama {required_title} kosong pada record {record_id}."
            )

        document_links = source_record.get("document_links") or []
        if not isinstance(document_links, list):
            raise ValueError(f"document_links bukan list pada record {record_id}.")

        for link in document_links:
            if not isinstance(link, dict):
                raise ValueError(f"Item document_links bukan object pada record {record_id}.")
            link_url = link.get("url")
            parsed_link = urlparse(link_url or "")
            if parsed_link.scheme not in {"http", "https"} or not parsed_link.netloc:
                raise ValueError(f"URL dokumen tidak valid pada record {record_id}: {link_url!r}")

        primary_url = source_record.get("primary_document_url")
        if primary_url:
            parsed_primary = urlparse(str(primary_url))
            if parsed_primary.scheme not in {"http", "https"} or not parsed_primary.netloc:
                raise ValueError(f"primary_document_url tidak valid pada record {record_id}: {primary_url!r}")

        raw_record = source_record.get("raw_source_record")
        if not isinstance(raw_record, dict):
            raise ValueError(f"raw_source_record bukan object pada record {record_id}.")

        row: dict[str, Any] = {}
        for field in DB_FIELDS:
            value = source_record.get(field)
            if field in TIMESTAMP_FIELDS:
                value = parse_timestamp(value, field, record_id)
            elif field in JSON_FIELDS:
                value = Json(value if value is not None else ([] if field == "document_links" else {}))
            elif field in {"download_count", "source_page_number", "source_row_index"}:
                value = int(value) if value is not None else None
            row[field] = value

        records.append(row)

    return records


def check_table(engine) -> None:
    with engine.connect() as conn:
        exists = conn.execute(
            text("""
                SELECT EXISTS (
                    SELECT 1
                    FROM information_schema.tables
                    WHERE table_schema = 'public'
                      AND table_name = 'government_legislative_metadata'
                )
            """)
        ).scalar_one()

        if not exists:
            raise RuntimeError(
                f"Tabel {TABLE} belum ada. Jalankan migrasi Alembic terlebih dahulu."
            )

        actual = set(conn.execute(
            text("""
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = 'government_legislative_metadata'
            """)
        ).scalars().all())

    missing = set(DB_FIELDS) - actual
    if missing:
        raise RuntimeError("Kolom tabel belum lengkap: " + ", ".join(sorted(missing)))


def print_summary(records: list[dict[str, Any]]) -> None:
    from collections import Counter

    datasets = Counter(row["source_dataset"] for row in records)
    document_link_count = sum(
        len(row["document_links"].adapted)
        for row in records
        if isinstance(row.get("document_links"), Json)
    )
    print("=" * 68)
    print("GOVERNMENT METADATA → POSTGRESQL")
    print("=" * 68)
    print(f"Rows prepared : {len(records):,}")
    print(f"Unique IDs    : {len({row['record_id'] for row in records}):,}")
    print("Dataset distribution:")
    for dataset, count in sorted(datasets.items()):
        print(f"  {dataset}: {count}")
    print(f"Document links: {document_link_count:,}")
    print("=" * 68)


def main() -> int:
    parser = argparse.ArgumentParser(description="Load unified MK + DPR metadata to PostgreSQL/Neon.")
    parser.add_argument("--input", type=Path, default=INPUT_FILE)
    parser.add_argument("--dry-run", action="store_true", help="Validasi JSON tanpa koneksi atau perubahan database.")
    parser.add_argument("--chunk-size", type=int, default=200)
    args = parser.parse_args()

    if args.chunk_size < 1:
        parser.error("--chunk-size harus lebih besar dari 0.")

    input_path = args.input if args.input.is_absolute() else PROJECT_ROOT / args.input
    records = load_input(input_path.resolve())
    print_summary(records)

    if args.dry_run:
        print("[DRY RUN] Input valid. Tidak ada koneksi atau perubahan database.")
        return 0

    engine = get_engine_with_retry()
    try:
        check_table(engine)
        loaded = upsert_records(engine, UPSERT_SQL, records, chunk_size=args.chunk_size)

        with engine.connect() as conn:
            total = conn.execute(
                text(f"SELECT COUNT(*) FROM {TABLE}")
            ).scalar_one()
            source_counts = conn.execute(
                text(f"""
                    SELECT source_dataset, COUNT(*) AS total
                    FROM {TABLE}
                    GROUP BY source_dataset
                    ORDER BY source_dataset
                """)
            ).mappings().all()
            this_catalog = conn.execute(
                text(f"""
                    SELECT COUNT(*)
                    FROM {TABLE}
                    WHERE record_id = ANY(:record_ids)
                """),
                {"record_ids": [row["record_id"] for row in records]},
            ).scalar_one()

        print("\n[LOAD SUCCESS]")
        print(f"Rows upserted this run : {loaded:,}")
        print(f"Rows in target table   : {total:,}")
        print(f"Rows matching catalog  : {this_catalog:,}")
        print("Rows by source_dataset:")
        for row in source_counts:
            print(f"  {row['source_dataset']}: {row['total']}")
    finally:
        engine.dispose()

    if this_catalog != len(records):
        raise RuntimeError(
            f"Verifikasi pasca-load tidak sesuai: {this_catalog} record ditemukan, {len(records)} diinput."
        )

    print("[DONE] Government metadata load completed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
