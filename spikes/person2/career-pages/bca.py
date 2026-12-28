
"""
BCA Career Pages Scraper
------------------------
Mengambil lowongan publik dari karir.bca.co.id.

Output:
raw_data/careerpages/bca_jobs.csv

Standar output:
15 kolom yang diseragamkan dengan scraper Career Pages lainnya.
Status hanya OPEN/CLOSED jika ada bukti eksplisit di halaman; selain itu UNKNOWN.
"""

import csv
import re
import time
from pathlib import Path
from datetime import datetime
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup


# ============================================================
# KONFIGURASI
# ============================================================

BASE_URL = "https://karir.bca.co.id"
LIST_URL = f"{BASE_URL}/candidate/id/career"

PROJECT_ROOT = Path(__file__).resolve().parents[3]

OUTPUT_DIR = PROJECT_ROOT / "raw_data" / "careerpages"
OUTPUT_FILE = OUTPUT_DIR / "bca_jobs.csv"

DELAY = 1.5
TIMEOUT = 30

MISSING_TEXT = "Lowongan perusahaan tidak menampilkan"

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

SECTION_NAMES = [
    "Tentang Pekerjaan",
    "Persyaratan",
    "Tahapan Seleksi",
    "Lokasi Tes",
    "Lokasi Penempatan",
    "Informasi Tambahan",
]

MONTHS = (
    "Januari|Februari|Maret|April|Mei|Juni|Juli|Agustus|"
    "September|Oktober|November|Desember"
)

DATE_PATTERN = (
    rf"\d{{1,2}}\s+(?:{MONTHS})\s+\d{{4}}"
    r"|\d{1,2}[-/]\d{1,2}[-/]\d{4}"
)

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "text/html,application/xhtml+xml",
    "Referer": LIST_URL,
}


# ============================================================
# FUNGSI BANTU
# ============================================================

def clean_text(text):
    """Membersihkan teks dan spasi berlebih."""
    return re.sub(r"\s+", " ", text or "").strip()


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


def get_page(session, url):
    """Mengambil halaman website."""
    response = session.get(url, timeout=TIMEOUT)
    response.raise_for_status()

    return BeautifulSoup(response.text, "html.parser")


def get_lines(soup):
    """Mengambil teks halaman per baris."""

    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    return [
        clean_text(line)
        for line in soup.get_text("\n").splitlines()
        if clean_text(line)
    ]


def extract_title(soup):
    """Mengambil judul lowongan."""

    for tag in ["h1", "h2"]:

        element = soup.find(tag)

        if element:
            return clean_text(
                element.get_text(" ", strip=True)
            )

    return ""


def extract_section(lines, section_name):
    """Mengambil isi berdasarkan nama bagian."""

    target = section_name.lower()
    start = None

    for index, line in enumerate(lines):

        if line.lower().strip() == target:
            start = index + 1
            break

    if start is None:
        return ""

    result = []

    for line in lines[start:]:

        if line.lower().strip() in [
            name.lower() for name in SECTION_NAMES
        ]:
            break

        result.append(line)

    return " | ".join(result)


# ============================================================
# EKSTRAKSI METADATA HALAMAN
# ============================================================

def extract_header_metadata(lines, title):
    """Mengambil kategori, jenis pekerjaan, dan periode."""

    category = ""
    employment_type = ""
    application_period = ""

    title_index = None

    for index, line in enumerate(lines):

        if line.lower() == title.lower():
            title_index = index
            break

    if title_index is None:
        return category, employment_type, application_period

    metadata_lines = []

    for line in lines[title_index + 1:]:

        if line.lower().strip() in [
            name.lower() for name in SECTION_NAMES
        ]:
            break

        if line not in ["•", "-", "|", "Share", "Daftar"]:
            metadata_lines.append(line)

    for line in metadata_lines:

        normalized = line.strip()

        # Kategori
        if normalized.lower() in [
            "fresh graduate",
            "experienced",
        ]:
            category = normalized

        # Jenis pekerjaan
        elif normalized.lower() in [
            "program trainee",
            "permanent",
            "contract",
            "internship",
            "full time",
            "part time",
        ]:
            employment_type = normalized

    # Mengambil periode pendaftaran
    for line in metadata_lines:

        dates = re.findall(
            DATE_PATTERN,
            line,
            re.IGNORECASE,
        )

        if len(dates) >= 2:
            application_period = f"{dates[0]} - {dates[1]}"
            break

    return category, employment_type, application_period


# ============================================================
# TAHAP 1 - SCRAPING DAFTAR LOWONGAN
# ============================================================

def scrape_job_links(session):

    print("\n" + "=" * 75)
    print("TAHAP 1 - MENGAMBIL DAFTAR LOWONGAN")
    print("=" * 75)

    soup = get_page(session, LIST_URL)

    links = []

    for anchor in soup.find_all("a", href=True):

        url = urljoin(
            BASE_URL,
            anchor["href"]
        ).split("#")[0]

        if "/candidate/id/career/" not in url:
            continue

        if url.rstrip("/") == LIST_URL.rstrip("/"):
            continue

        if url not in links:
            links.append(url)

    print("Halaman sumber :", LIST_URL)
    print("Link unik      :", len(links))

    return links


# ============================================================
# TAHAP 2 - SCRAPING DETAIL LOWONGAN
# ============================================================

def scrape_job_detail(session, url):

    soup = get_page(session, url)

    # Ambil judul sebelum membersihkan elemen halaman.
    title = extract_title(soup)

    lines = get_lines(soup)
    page_status = classify_status(" ".join(lines))

    description = extract_section(
        lines,
        "Tentang Pekerjaan",
    )

    # Metadata khusus BCA yang masih digunakan
    # untuk mendapatkan periode dan deadline.
    category, employment_type, application_period = (
        extract_header_metadata(lines, title)
    )

    # Deadline berasal dari tanggal akhir periode.
    deadline = ""

    if application_period:

        dates = re.findall(
            DATE_PATTERN,
            application_period,
            re.IGNORECASE,
        )

        if len(dates) >= 2:
            deadline = dates[-1]

    # Website tidak menyediakan tanggal publikasi
    # pada struktur halaman yang diperiksa.
    date_posted = ""

    # Lokasi menggunakan lokasi penempatan.
    placement = extract_section(
        lines,
        "Lokasi Penempatan",
    )

    return {
        "job_title": get_text_value(title),
        "company": "PT Bank Central Asia Tbk",
        "sector": "Perbankan",
        "location": get_text_value(placement),
        "date_posted": date_posted,
        "deadline": deadline,
        "employment_type": get_text_value(employment_type),
        "education": MISSING_TEXT,
        "experience": MISSING_TEXT,
        "category": get_text_value(category),
        "description": get_text_value(description),
        "job_url": get_text_value(url),
        "source": "BCA Career",
        "status": page_status,
        "scraped_at": datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        ),
    }


# ============================================================
# TAHAP 3 - VALIDASI DAN SIMPAN CSV
# ============================================================

def save_csv(results):

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    with open(
        OUTPUT_FILE,
        "w",
        newline="",
        encoding="utf-8-sig",
    ) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=CSV_FIELDS,
            delimiter=";",
        )

        writer.writeheader()
        writer.writerows(results)

    print(f"\nCSV tersimpan: {OUTPUT_FILE.resolve()}")


# ============================================================
# TAHAP 4 - RINGKASAN
# ============================================================

def print_summary(results, links, failed):

    print("\n" + "=" * 75)
    print("RINGKASAN SCRAPING BCA CAREER")
    print("=" * 75)

    print("Lowongan ditemukan :", len(links))
    print("Detail tersimpan   :", len(results))
    print("Gagal              :", len(failed))

    print("\nDistribusi status:")
    for status in ("OPEN", "CLOSED", "UNKNOWN"):
        print(f"{status:10}: {sum(1 for row in results if row.get('status') == status)}")

    print("\nKelengkapan kolom:")

    for field in CSV_FIELDS:

        filled = sum(
            1
            for row in results
            if row.get(field)
            and row[field] != MISSING_TEXT
        )

        print(f"{field:20}: {filled}/{len(results)}")

    print(f"\nFile CSV: {OUTPUT_FILE}")


# ============================================================
# MAIN
# ============================================================

def main():

    print("=" * 75)
    print("BCA CAREER SCRAPER")
    print("=" * 75)

    print("Project root :", PROJECT_ROOT)
    print("Output       :", OUTPUT_FILE)
    print("Delimiter    : ';'")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    session = requests.Session()
    session.headers.update(HEADERS)

    results = []
    failed = []

    try:

        links = scrape_job_links(session)

        if not links:
            print("Tidak ditemukan lowongan.")
            return

        print("\n" + "=" * 75)
        print("TAHAP 2 - SCRAPING DETAIL LOWONGAN")
        print("=" * 75)

        for index, url in enumerate(links, 1):

            print(f"\n[{index}/{len(links)}] {url}")

            try:

                data = scrape_job_detail(session, url)
                results.append(data)

                print("Judul           :", data["job_title"])
                print("Kategori        :", data["category"])
                print("Jenis pekerjaan :", data["employment_type"])
                print("Lokasi          :", data["location"])
                print("Deadline        :", data["deadline"])
                print("Status          :", data["status"])

            except Exception as error:

                failed.append((url, str(error)))
                print("GAGAL:", error)

            time.sleep(DELAY)

        save_csv(results)

        print_summary(
            results,
            links,
            failed,
        )

        print("\nSCRAPING SELESAI.")

    except requests.RequestException as error:

        print("Gagal mengakses halaman:", error)


if __name__ == "__main__":
    main()
