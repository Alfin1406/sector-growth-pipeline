"""
Scraper Career Page PT Bank Central Asia Tbk.
Output: raw_data/careerpages/bca_jobs.csv
Kolom sector & job_category disamakan dengan job portal.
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

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "text/html,application/xhtml+xml",
    "Referer": LIST_URL
}

COMPANY = "PT Bank Central Asia Tbk"
SECTOR = "Perbankan & Jasa Keuangan"  # label standar (sebelumnya "Perbankan")
SOURCE = "BCA Career"

SECTION_NAMES = [
    "Tentang Pekerjaan",
    "Persyaratan",
    "Tahapan Seleksi",
    "Lokasi Tes",
    "Lokasi Penempatan",
    "Informasi Tambahan"
]

MONTHS = (
    "Januari|Februari|Maret|April|Mei|Juni|Juli|Agustus|"
    "September|Oktober|November|Desember"
)

DATE_PATTERN = (
    rf"\d{{1,2}}\s+(?:{MONTHS})\s+\d{{4}}"
    r"|\d{1,2}[-/]\d{1,2}[-/]\d{4}"
)


# ==========================================================
# STANDAR KOLOM (DISAMAKAN DENGAN JOB PORTAL)
# ==========================================================
#
# - sector       = SEKTOR INDUSTRI perusahaan, label sama dengan job portal
#                  (mis. "Perbankan & Jasa Keuangan", "Industri Pengolahan").
# - job_category = KATEGORI PEKERJAAN, aturan sama dengan scraper
#                  Jobnesia, Magenta, dan BersamaBUMN.
# - category     = kategori/jalur asli dari situs (mis. "Fresh Graduate",
#                  "Kriya Mandiri"). Disimpan apa adanya sebagai info.
# - Tanggal (date_posted, deadline) disimpan format ISO: YYYY-MM-DD.
# - Kolom yang KOSONG DI SEMUA BARIS tidak ditulis ke CSV.
#   Kolom yang hanya kosong di sebagian baris diisi "Tidak dicantumkan".
# - Format CSV sama dengan job portal: delimiter ";", semua nilai
#   diberi tanda kutip, encoding utf-8-sig.

CSV_COLUMNS = [
    "job_title",
    "company",
    "sector",
    "job_category",
    "location",
    "test_location",
    "employment_type",
    "education",
    "experience",
    "skills",
    "date_posted",
    "deadline",
    "category",
    "description",
    "requirements",
    "application_url",
    "job_url",
    "source",
    "status",
    "scraped_at",
]

# Kolom wajib: selalu ditulis walaupun kosong.
REQUIRED_COLUMNS = {
    "job_title", "company", "sector", "job_category",
    "job_url", "source", "status", "scraped_at",
}

MISSING_LABELS = {
    "sector": "Tidak Terklasifikasi",
    "job_category": "Other / Unclassified",
    "status": "UNKNOWN",
}
DEFAULT_MISSING_LABEL = "Tidak dicantumkan"

MONTH_NUMBERS = {
    "januari": 1, "jan": 1, "january": 1,
    "februari": 2, "feb": 2, "february": 2,
    "maret": 3, "mar": 3, "march": 3,
    "april": 4, "apr": 4,
    "mei": 5, "may": 5,
    "juni": 6, "jun": 6, "june": 6,
    "juli": 7, "jul": 7, "july": 7,
    "agustus": 8, "agu": 8, "agt": 8, "aug": 8, "august": 8,
    "september": 9, "sep": 9, "sept": 9,
    "oktober": 10, "okt": 10, "oct": 10, "october": 10,
    "november": 11, "nov": 11, "nop": 11,
    "desember": 12, "des": 12, "dec": 12, "december": 12,
}


def squash_text(value):
    """Rapikan spasi, tab, dan baris baru."""
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def to_iso_date(value):
    """'31 Desember 2026' / '11 Nov 2026' / '31-12-2026' -> '2026-12-31'."""
    value = squash_text(value)
    if not value:
        return ""

    match = re.fullmatch(r"(\d{1,2})\s+([A-Za-z]+)\.?\s+(\d{4})", value)
    if match:
        day, month_name, year = match.groups()
        month = MONTH_NUMBERS.get(month_name.lower())
        if month:
            try:
                return datetime(int(year), month, int(day)).strftime("%Y-%m-%d")
            except ValueError:
                return value

    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue

    return value


def status_from_deadline(deadline_iso):
    """OPEN jika deadline belum lewat, CLOSED jika sudah lewat."""
    try:
        deadline = datetime.strptime(deadline_iso, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return "UNKNOWN"
    return "OPEN" if deadline >= datetime.now().date() else "CLOSED"


# ==========================================================
# KLASIFIKASI KATEGORI PEKERJAAN (job_category)
# ==========================================================
#
# Aturan SAMA PERSIS dengan scraper Jobnesia, Magenta, dan BersamaBUMN.
# Jika mengubah JOB_CATEGORY_RULES, ubah juga di scraper lainnya.
# Urutan pengecekan: judul -> petunjuk tambahan (divisi/kategori situs)
# -> deskripsi (300 karakter awal).

JOB_CATEGORY_RULES = [
    (
        "Human Resources",
        [
            r"human resources?", r"hrd?", r"hrbp", r"recruit\w*",
            r"rekrutmen", r"talent acquisition", r"personalia",
            r"sdm", r"people development", r"corporate culture",
            r"budaya perusahaan",
        ],
    ),
    (
        "Information Technology",
        [
            # "IT" hanya dihitung jika ditulis huruf besar, agar kata
            # bahasa Inggris "it" di deskripsi tidak terbaca sebagai IT.
            r"(?-i:IT)", r"it support", r"information technology",
            r"teknologi informasi", r"data (?:analyst|engineer|scientist)",
            r"business intelligence", r"software", r"programmer",
            r"developer", r"web", r"full ?stack", r"front ?end",
            r"back ?end", r"devops", r"system analyst", r"network",
            r"jaringan", r"cyber security", r"database", r"ui ?/? ?ux",
            r"informatika", r"sistem informasi",
        ],
    ),
    (
        "Financial Services",
        [
            r"accounting", r"accountant", r"akuntan\w*", r"finance",
            r"keuangan", r"pajak", r"perpajakan", r"tax", r"auditor",
            r"audit", r"treasury", r"investasi", r"bookkeeper",
            r"kasir", r"cashier",
        ],
    ),
    (
        "Sales & Marketing",
        [
            r"sales", r"marketing", r"pemasaran", r"telesales",
            r"telemarketing", r"business development",
            r"account executive", r"relationship (?:officer|manager)",
            r"so[cs]ial media", r"content creator", r"brand",
            r"canvasser", r"spg", r"spb",
        ],
    ),
    (
        "Education",
        [
            r"guru", r"teacher", r"dosen", r"lecturer", r"tutor",
            r"pengajar", r"kepala sekolah",
        ],
    ),
    (
        "Hospitality & Tourism",
        [
            r"hotel", r"resort", r"spa", r"beauty", r"waiter",
            r"waitress", r"housekeeping", r"chef", r"cook", r"barista",
            r"pramusaji", r"front office", r"receptionist", r"f&b",
        ],
    ),
    (
        "Healthcare",
        [
            r"dokter", r"doctor", r"perawat", r"keperawatan", r"nurse",
            r"ners", r"bidan", r"kebidanan", r"apoteker", r"farmasi",
            r"pharmacist", r"medis", r"medical", r"mcu", r"terapis",
            r"therapist",
        ],
    ),
    (
        "Design & Creative",
        [
            r"designer", r"desain\w*", r"illustrator", r"video editor",
            r"photographer", r"fotografer", r"multimedia", r"editor",
        ],
    ),
    (
        "Legal",
        [
            r"legal", r"lawyer", r"hukum", r"compliance", r"paralegal",
            r"notaris",
        ],
    ),
    (
        "Engineering",
        [
            r"engineer\w*", r"teknisi", r"technician", r"maintenance",
            r"mekanik", r"electrical", r"mechanical", r"drafter",
            r"quality (?:control|assurance)", r"qc", r"qa",
            r"teknik \w+", r"perkapalan",
        ],
    ),
    (
        "Logistics & Supply Chain",
        [
            r"logisti\w*", r"warehouse", r"gudang", r"supply chain",
            r"procurement", r"purchasing", r"pengadaan", r"inventory",
            r"driver", r"sopir", r"kurir", r"courier", r"ekspedisi",
        ],
    ),
    (
        "Administration",
        [
            r"admin\w*", r"administrasi", r"data entry", r"secretary",
            r"sekretaris", r"sekretariat", r"office assistant",
            r"document control", r"business support", r"perkantoran",
        ],
    ),
    (
        "Operations",
        [
            r"operator", r"operasional", r"operasi", r"operation\w*",
            r"produksi", r"production", r"supervisor",
            r"project (?:officer|coordinator|manager)", r"staff toko",
            r"crew", r"k3l?", r"hse", r"keselamatan",
        ],
    ),
    (
        "Management & Strategy",
        [
            r"perencanaan perusahaan", r"corporate planning",
            r"kinerja perusahaan", r"manajemen risiko", r"risk management",
            r"strategi\w*", r"strategic planning", r"management trainee",
            r"management development", r"management support",
            r"project management",
        ],
    ),
]

# Kompilasi sekali di awal agar proses klasifikasi lebih cepat.
COMPILED_JOB_CATEGORY_RULES = [
    (
        category,
        re.compile(r"\b(?:" + "|".join(keywords) + r")\b", re.IGNORECASE),
    )
    for category, keywords in JOB_CATEGORY_RULES
]


JOB_CATEGORY_UNCLASSIFIED = "Other / Unclassified"


def _match_job_category(text):
    text = squash_text(text).replace("_", " ")

    if not text:
        return None

    for category, pattern in COMPILED_JOB_CATEGORY_RULES:
        if pattern.search(text):
            return category

    return None


def classify_job_category(job_title, *hints, description=""):
    for text in (job_title, *hints, squash_text(description)[:300]):
        category = _match_job_category(text)
        if category:
            return category
    return JOB_CATEGORY_UNCLASSIFIED


# ==========================================================
# SIMPAN CSV
# ==========================================================

def save_career_csv(records, output_file):
    """
    Tulis CSV dengan kolom standar. Kolom opsional yang kosong di
    semua baris dibuang; sisa nilai kosong diberi label standar.
    """
    output_file = Path(output_file)
    output_file.parent.mkdir(parents=True, exist_ok=True)

    rows = [
        {column: squash_text(record.get(column)) for column in CSV_COLUMNS}
        for record in records
    ]

    columns = [
        column for column in CSV_COLUMNS
        if column in REQUIRED_COLUMNS or any(row[column] for row in rows)
    ]
    dropped = [column for column in CSV_COLUMNS if column not in columns]

    for row in rows:
        for column in columns:
            if not row[column]:
                row[column] = MISSING_LABELS.get(column, DEFAULT_MISSING_LABEL)

    with output_file.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=columns,
            delimiter=";",
            quoting=csv.QUOTE_ALL,
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(rows)

    print(f"\nCSV tersimpan : {output_file}")
    print(f"Kolom ditulis : {len(columns)} -> {', '.join(columns)}")
    print(f"Kolom dibuang (kosong semua): {', '.join(dropped) or '-'}")

    for column in ("sector", "job_category", "status"):
        counts = {}
        for row in rows:
            counts[row[column]] = counts.get(row[column], 0) + 1
        print(f"\nDistribusi {column}:")
        for label, total in sorted(counts.items(), key=lambda x: (-x[1], x[0])):
            print(f"  {label:<40} {total}")

    return rows


# ============================================================
# FUNGSI BANTU
# ============================================================

def clean_text(text):
    return re.sub(r"\s+", " ", text or "").strip()


def get_page(session, url):
    response = session.get(url, timeout=30)
    response.raise_for_status()
    return BeautifulSoup(response.text, "html.parser")


def get_lines(soup):
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    return [
        clean_text(line)
        for line in soup.get_text("\n").splitlines()
        if clean_text(line)
    ]


def extract_title(soup):
    for tag in ["h1", "h2"]:
        element = soup.find(tag)
        if element:
            return clean_text(element.get_text(" ", strip=True))
    return ""


def extract_section(lines, section_name):
    target = section_name.lower()
    start = None

    for i, line in enumerate(lines):
        if line.lower().strip() == target:
            start = i + 1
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
# EKSTRAKSI METADATA BAGIAN ATAS HALAMAN
# ============================================================

def extract_header_metadata(lines, title):
    category = ""
    employment_type = ""
    application_period = ""

    title_index = None

    for i, line in enumerate(lines):
        if line.lower() == title.lower():
            title_index = i
            break

    if title_index is None:
        return category, employment_type, application_period

    # Informasi metadata berada setelah judul
    # dan sebelum bagian Tentang Pekerjaan.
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
            "experienced"
        ]:
            category = normalized

        # Jenis pekerjaan
        elif normalized.lower() in [
            "program trainee",
            "permanent",
            "contract",
            "internship",
            "full time",
            "part time"
        ]:
            employment_type = normalized

    # Cari periode berdasarkan rentang tanggal
    for line in metadata_lines:
        dates = re.findall(
            DATE_PATTERN,
            line,
            re.IGNORECASE
        )

        if len(dates) >= 2:
            application_period = f"{dates[0]} - {dates[1]}"
            break

    return category, employment_type, application_period


def extract_skills(text):
    keywords = [
        "communication",
        "analytical thinking",
        "problem solving",
        "leadership",
        "teamwork",
        "interpersonal",
        "english",
        "microsoft excel",
        "microsoft office",
        "python",
        "sql",
        "data analysis",
        "programming",
        "critical thinking"
    ]

    found = []

    for keyword in keywords:
        if re.search(re.escape(keyword), text, re.IGNORECASE):
            found.append(keyword.title())

    return ", ".join(found)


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
        url = urljoin(BASE_URL, anchor["href"]).split("#")[0]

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
    lines = get_lines(soup)

    title = extract_title(soup)

    description = extract_section(
        lines, "Tentang Pekerjaan"
    )

    requirements = extract_section(
        lines, "Persyaratan"
    )

    selection = extract_section(
        lines, "Tahapan Seleksi"
    )

    test_location = extract_section(
        lines, "Lokasi Tes"
    )

    placement = extract_section(
        lines, "Lokasi Penempatan"
    )

    additional = extract_section(
        lines, "Informasi Tambahan"
    )

    category, employment_type, application_period = (
        extract_header_metadata(lines, title)
    )

    # Deadline diambil dari tanggal akhir periode.
    deadline = ""

    if application_period:
        dates = re.findall(
            DATE_PATTERN,
            application_period,
            re.IGNORECASE
        )

        if len(dates) >= 2:
            deadline = dates[-1]

    # Tidak ditemukan tanggal publikasi pada
    # struktur halaman yang telah diperiksa.
    date_posted = ""

    combined_text = description + " " + requirements
    deadline_iso = to_iso_date(deadline)

    # Kolom selection_stages, additional_information, dan
    # application_period tidak ada di tabel career pages, jadi
    # tidak disimpan. Lokasi penempatan masuk ke kolom location.
    return {
        "job_title": title,
        "company": COMPANY,
        "sector": SECTOR,
        "job_category": classify_job_category(
            title,
            description=description,
        ),
        "location": placement,
        "test_location": test_location,
        "date_posted": to_iso_date(date_posted),
        "deadline": deadline_iso,
        "employment_type": employment_type,
        "category": category,
        "description": description,
        "requirements": requirements,
        "skills": extract_skills(combined_text),
        # Situs BCA tidak menampilkan status, jadi status ditentukan
        # dari deadline: belum lewat = OPEN, sudah lewat = CLOSED.
        "status": status_from_deadline(deadline_iso),
        "job_url": url,
        "source": SOURCE,
        "scraped_at": datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )
    }


# ============================================================
# TAHAP 3 - VALIDASI DAN SIMPAN CSV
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
    skipped_closed = 0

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

                # Hanya lowongan yang MASIH DIBUKA yang disimpan
                # (deadline sudah lewat = CLOSED, dilewati).
                if data["status"] == "CLOSED":
                    skipped_closed += 1
                    print("SKIP CLOSED     :", data["job_title"], "| deadline", data["deadline"])
                    time.sleep(DELAY)
                    continue

                results.append(data)

                print("Judul           :", data["job_title"])
                print("Kategori situs  :", data["category"] or "(tidak ditemukan)")
                print("Job category    :", data["job_category"])
                print("Status          :", data["status"])
                print("Jenis pekerjaan :", data["employment_type"] or "(tidak ditemukan)")
                print("Deadline        :", data["deadline"] or "(tidak ditemukan)")
                print("Deskripsi       :", bool(data["description"]))
                print("Persyaratan     :", bool(data["requirements"]))

            except Exception as error:
                failed.append((url, str(error)))
                print("GAGAL:", error)

            time.sleep(DELAY)

        # Simpan CSV
        save_career_csv(results, OUTPUT_FILE)

        # Validasi jumlah kolom
        print("\n" + "=" * 75)
        print("TAHAP 3 - KELENGKAPAN DATA")
        print("=" * 75)

        print("Lowongan ditemukan :", len(links))
        print("Dilewati (CLOSED)  :", skipped_closed)
        print("Detail tersimpan   :", len(results))
        print("Gagal              :", len(failed))

        for field in CSV_COLUMNS:
            filled = sum(
                1 for row in results if row.get(field)
            )

            print(f"{field:25}: {filled}/{len(results)}")

        print("\nCSV:", OUTPUT_FILE)
        print("=" * 75)
        print("SCRAPING SELESAI")

    except requests.RequestException as error:
        print("Gagal mengakses halaman:", error)


if __name__ == "__main__":
    main()