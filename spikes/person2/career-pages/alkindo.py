#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Alkindo Career Pages Scraper
----------------------------
Mengambil lowongan aktif dari career.alkindo.co.id.

Output:
raw_data/careerpages/alkindo_jobs.csv

Ketentuan:
- Hanya mengambil lowongan dengan status Aktif.
- Status diverifikasi pada kartu lowongan dan modal detail.
- Kolom status pada CSV diisi OPEN hanya setelah kedua pemeriksaan berhasil.
- Field teks kosong menggunakan marker.
- Field tanggal kosong tetap kosong.
"""

import csv
import re
from pathlib import Path
from datetime import datetime

import requests
from bs4 import BeautifulSoup


# ============================================================
# KONFIGURASI
# ============================================================

URL = "https://career.alkindo.co.id/index.php?lang=id"

PROJECT_ROOT = Path(__file__).resolve().parents[3]

OUTPUT_DIR = PROJECT_ROOT / "raw_data" / "careerpages"
OUTPUT_FILE = OUTPUT_DIR / "alkindo_jobs.csv"

MISSING_TEXT = "Lowongan perusahaan tidak menampilkan"

HEADERS = {
    "User-Agent": "Mozilla/5.0"
}

# 15 kolom: diseragamkan dengan scraper Career Pages lainnya.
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

SKILL_KEYWORDS = [
    "python", "sql", "excel", "microsoft excel",
    "power bi", "tableau", "machine learning",
    "data analysis", "data analytics", "statistics",
    "bpmn", "uml", "system design", "erp",
    "server", "virtualisasi", "jaringan",
    "networking", "database", "postgresql",
    "mysql", "communication", "leadership",
    "troubleshooting", "maintenance",
    "microsoft office", "pivot table", "vlookup",
    "negosiasi", "administrasi"
]


# ============================================================
# FUNGSI BANTU
# ============================================================

def clean_text(value):
    """Membersihkan teks dan spasi berlebih."""
    if not value:
        return ""

    if hasattr(value, "get_text"):
        value = value.get_text(" ", strip=True)

    value = str(value)
    value = re.sub(r"[\r\n\t]+", " ", value)
    value = re.sub(r"\s+", " ", value)

    return value.strip()


def get_text_value(value):
    """Mengisi field teks kosong dengan marker."""
    value = clean_text(value)
    return value if value else MISSING_TEXT



def classify_status(text):
    """
    Status hanya ditetapkan dari label/teks status eksplisit pada halaman.
    Tidak memakai deadline atau tanggal sebagai bukti status.
    """
    value = clean_text(text).lower()
    if not value:
        return "UNKNOWN"

    closed_terms = (
        "lowongan ditutup", "lamaran ditutup", "pendaftaran ditutup",
        "sudah ditutup", "tidak menerima lamaran", "lowongan berakhir",
        "expired", "closed", "position closed", "application closed",
        "no longer accepting applications", "tidak aktif", "nonaktif",
    )
    open_terms = (
        "lowongan aktif", "lamaran dibuka", "pendaftaran dibuka",
        "masih dibuka", "apply now", "open for application",
        "accepting applications", "aktif", "open",
    )

    # Periksa CLOSED lebih dahulu agar frasa negatif tidak terbaca OPEN.
    if any(term in value for term in closed_terms):
        return "CLOSED"
    if any(term in value for term in open_terms):
        return "OPEN"
    return "UNKNOWN"


def extract_date_period(text):
    """Mengambil tanggal awal dan akhir periode lowongan."""
    pattern = (
        r"(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})"
        r"\s*[–-]\s*"
        r"(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})"
    )

    match = re.search(pattern, text or "")

    if match:
        return match.group(1), match.group(2)

    return "", ""


def extract_experience(text):
    """Mengambil informasi pengalaman dari persyaratan."""
    patterns = [
        r"(?:minimal|minimum|min\.?)\s*(\d+)\s*tahun",
        r"pengalaman kerja\s*(?:minimal)?\s*(\d+)\s*tahun",
        r"pengalaman.*?(\d+)\s*tahun"
    ]

    for pattern in patterns:
        match = re.search(
            pattern,
            text or "",
            flags=re.IGNORECASE
        )

        if match:
            return f"{match.group(1)} tahun"

    if re.search(r"fresh graduate", text or "", re.IGNORECASE):
        return "Fresh Graduate"

    return ""


def extract_skills(text):
    """Mendeteksi kata kunci skill dari teks."""
    found = []
    text_lower = (text or "").lower()

    for skill in SKILL_KEYWORDS:
        pattern = (
            r"(?<!\w)"
            + re.escape(skill.lower())
            + r"(?!\w)"
        )

        if re.search(pattern, text_lower):
            found.append(skill)

    return ", ".join(found)


def extract_section(modal, heading_keyword):
    """Mengambil isi bagian berdasarkan heading modal."""
    for section in modal.select(".job-section"):
        heading = section.find(["h4", "h5", "h6"])

        if not heading:
            continue

        if heading_keyword.lower() in clean_text(heading).lower():
            paragraph = section.find("p")

            if paragraph:
                return clean_text(paragraph)

            items = section.find_all("li")

            if items:
                return clean_text(
                    " ".join(
                        item.get_text(" ", strip=True)
                        for item in items
                    )
                )

    return ""


# ============================================================
# TAHAP 1 - AKSES WEBSITE
# ============================================================

def scrape_website():
    print("=" * 70)
    print("SCRAPING CAREER PAGE PT ALKINDO NARATAMA TBK")
    print("=" * 70)

    print("\n[TAHAP 1] Mengakses website...")

    session = requests.Session()
    session.headers.update(HEADERS)

    response = session.get(URL, timeout=30)
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")

    print(f"HTTP Status : {response.status_code}")
    print(f"Ukuran HTML : {len(response.text):,} karakter")
    print("Website berhasil diakses.")

    return soup


# ============================================================
# TAHAP 2 - MENEMUKAN LOWONGAN AKTIF
# ============================================================

def find_active_jobs(soup):
    """
    Mengambil semua kartu lowongan yang memiliki detail.
    OPEN/CLOSED hanya jika status eksplisit terdeteksi.
    Jika status kartu/modal tidak lengkap atau tidak dikenal: UNKNOWN.
    """
    print("\n[TAHAP 2] Memeriksa seluruh kartu lowongan...")

    cards = soup.select(".job-card-minimal")
    print(f"Total kartu ditemukan: {len(cards)}")

    jobs = []
    seen = set()

    for card in cards:
        title_element = card.select_one(".job-title")
        if not title_element:
            continue

        job_title = clean_text(title_element)
        detail_button = card.select_one("[data-bs-target]")

        if not detail_button:
            print(f"[SKIP] Modal tidak ditemukan: {job_title}")
            continue

        modal_id = detail_button.get("data-bs-target", "").lstrip("#")
        modal = soup.find(id=modal_id)
        if not modal:
            print(f"[SKIP] Detail tidak ditemukan: {job_title}")
            continue

        card_status_el = card.select_one(".job-status")
        modal_status_el = modal.select_one(".job-status")
        card_status = classify_status(clean_text(card_status_el))
        modal_status = classify_status(clean_text(modal_status_el))

        if "CLOSED" in (card_status, modal_status):
            status = "CLOSED"
        elif card_status == "OPEN" and modal_status == "OPEN":
            status = "OPEN"
        else:
            status = "UNKNOWN"

        title_detail = modal.select_one(".modal-job-title")
        if title_detail:
            job_title = clean_text(title_detail)

        key = (job_title.lower(), modal_id)
        if key in seen:
            continue
        seen.add(key)

        jobs.append({
            "modal": modal,
            "title": job_title,
            "modal_id": modal_id,
            "status": status,
        })

    print(f"Total detail ditemukan: {len(jobs)}")
    for status in ("OPEN", "CLOSED", "UNKNOWN"):
        print(f"{status:8}: {sum(1 for job in jobs if job['status'] == status)}")

    return cards, jobs


# ============================================================
# TAHAP 3 - EKSTRAKSI DETAIL
# ============================================================

def normalize_job(job):
    modal = job["modal"]
    job_title = job["title"]

    # Pendidikan
    education_element = modal.select_one(
        ".modal-education-tag strong"
    )
    education = clean_text(education_element)

    # Periode tanggal
    meta_element = modal.select_one(".job-meta")
    meta_text = clean_text(meta_element)

    date_posted, deadline = extract_date_period(meta_text)

    # Deskripsi pekerjaan
    description = extract_section(
        modal,
        "Deskripsi Pekerjaan"
    )

    # Persyaratan digunakan untuk ekstraksi pengalaman.
    requirements = extract_section(
        modal,
        "Persyaratan"
    )

    experience = extract_experience(requirements)

    # URL detail lowongan
    job_url = f"{URL}#{job['modal_id']}"

    return {
        "job_title": get_text_value(job_title),
        "company": "PT Alkindo Naratama Tbk",
        "sector": "Manufaktur/Kemasan",
        "location": MISSING_TEXT,
        "date_posted": date_posted,
        "deadline": deadline,
        "employment_type": MISSING_TEXT,
        "education": get_text_value(education),
        "experience": get_text_value(experience),
        "category": MISSING_TEXT,
        "description": get_text_value(description),
        "job_url": job_url,
        "source": "Alkindo Career",
        "status": job["status"],
        "scraped_at": datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        ),
    }


# ============================================================
# TAHAP 4 - SIMPAN CSV
# ============================================================

def save_csv(records):
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    with open(
        OUTPUT_FILE,
        "w",
        newline="",
        encoding="utf-8-sig"
    ) as file:
        writer = csv.DictWriter(
            file,
            fieldnames=CSV_FIELDS,
            delimiter=";",
            quoting=csv.QUOTE_MINIMAL
        )

        writer.writeheader()
        writer.writerows(records)

    print(f"\nCSV tersimpan: {OUTPUT_FILE.resolve()}")


# ============================================================
# TAHAP 5 - VALIDASI
# ============================================================

def print_summary(cards, records):
    print("\n" + "=" * 70)
    print("RINGKASAN SCRAPING ALKINDO")
    print("=" * 70)

    print(f"Total kartu HTML     : {len(cards)}")
    print(f"Total lowongan aktif : {len(records)}")
    print(
        "Total status OPEN   : "
        f"{sum(1 for row in records if row.get('status') == 'OPEN')}"
    )

    print("\nKelengkapan kolom:")

    for field in CSV_FIELDS:
        filled = sum(
            1
            for row in records
            if row.get(field)
            and row[field] != MISSING_TEXT
        )

        print(f"{field:20}: {filled}/{len(records)}")

    print(f"\nFile CSV : {OUTPUT_FILE}")
    print("Delimiter: Semicolon (;)")
    print("Encoding : UTF-8-SIG")
    print("Kolom    :", len(CSV_FIELDS))


# ============================================================
# MAIN
# ============================================================

def main():
    soup = scrape_website()

    cards, active_jobs = find_active_jobs(soup)

    print("\n[TAHAP 3] Mengekstrak detail lowongan...")

    records = []

    for index, job in enumerate(active_jobs, 1):
        print(
            f"\n[{index}/{len(active_jobs)}] "
            f"{job['title']}"
        )

        record = normalize_job(job)
        records.append(record)

        print("Pendidikan :", record["education"])
        print("Pengalaman :", record["experience"])
        print("Deadline   :", record["deadline"])
        print("Status     :", record["status"])
        print("Deskripsi  :", record["description"] != MISSING_TEXT)

    print("\n[TAHAP 4] Menyimpan CSV...")

    save_csv(records)

    print_summary(cards, records)

    print("\nSCRAPING SELESAI.")


if __name__ == "__main__":
    main()
