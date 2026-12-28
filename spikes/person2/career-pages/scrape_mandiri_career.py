"""
Scraper Career Page Bank Mandiri.
Output: raw_data/careerpages/mandiri_jobs.csv
Kolom sector & job_category disamakan dengan job portal.
"""

import requests
import csv
import re
from bs4 import BeautifulSoup, Comment
from pathlib import Path
from datetime import datetime

# ==========================================================
# KONFIGURASI
# ==========================================================

URL = "https://www.bankmandiri.co.id/mandiri-career"

PROJECT_ROOT = Path(__file__).resolve().parents[3]
OUTPUT_DIR = PROJECT_ROOT / "raw_data" / "careerpages"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

OUTPUT_FILE = OUTPUT_DIR / "mandiri_jobs.csv"

HEADERS = {"User-Agent": "Mozilla/5.0"}

SECTOR = "Perbankan & Jasa Keuangan"  # label standar (sebelumnya "Perbankan")
SOURCE = "Bank Mandiri Career"

# Tab ini berisi DIVISI, bukan lokasi. Lokasinya diisi "Head Office",
# dan divisinya dipakai untuk menentukan job_category.
DIVISION_TABS = {"tab3-1", "tab3-2", "tab3-3", "tab3-4", "tab3-5", "tab4-2"}

# Divisi -> kategori pekerjaan (dipakai jika judul tidak cocok aturan).
DIVISION_JOB_CATEGORY = {
    "Corporate Banking": "Financial Services",
    "Information Technology": "Information Technology",
    "IT": "Information Technology",
    "Keuangan dan Strategi": "Financial Services",
    "Hubungan Kelembagaan": "Sales & Marketing",
    "Jaringan & Retail Banking": "Financial Services",
}

# Jalur rekrutmen -> kategori pekerjaan. Program umum (ODP, CPDK,
# Kriya Mandiri, Internship) tidak dipetakan karena posisinya beragam.
PROGRAM_JOB_CATEGORY = {
    "Banking Staff": "Financial Services",
}

PANEL_CATEGORY = {
    "karir-faq-1": "Officer Development Program",
    "karir-faq-2": "Banking Staff",
    "karir-faq-3": "Experienced Hire",
    "karir-faq-4": "Kriya Mandiri",
    "karir-faq-5": "Job at Bank Mandiri Subsidiaries",
    "karir-faq-6": "CPDK",
    "karir-faq-7": "Mandiri Internship Program",
}

TAB_LOCATION = {
    "tab2-1": "Head Office",
    "tab2-2": "Sumatera",
    "tab2-3": "Jabodetabek",
    "tab2-4": "Jawa",
    "tab2-5": "Kalimantan",
    "tab2-6": "Sulawesi & Maluku",
    "tab2-7": "Bali & Nusa Tenggara",
    "tab2-8": "Papua",
    "tab3-1": "Corporate Banking",
    "tab3-2": "Information Technology",
    "tab3-3": "Keuangan dan Strategi",
    "tab3-4": "Hubungan Kelembagaan",
    "tab3-5": "Jaringan & Retail Banking",
    "tab4-1": "Nasional",
    "tab4-2": "IT",
    "tab4-3": "Sumatera",
    "tab4-4": "Jabodetabek",
    "tab4-5": "Jawa",
    "tab4-6": "Kalimantan",
    "tab4-7": "Sulawesi & Maluku",
    "tab4-8": "Bali & Nusa Tenggara",
    "tab4-9": "Papua",
    "tab5-1": "Mandiri Tunas Finance",
    "tab6-1": "Nasional",
    "tab7-1": "Nasional",
}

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


# ==========================================================
# TAHAP 1 - AKSES HALAMAN
# ==========================================================

print("=" * 65)
print("SCRAPING CAREER PAGE BANK MANDIRI")
print("=" * 65)

print("\n[TAHAP 1] Mengakses halaman...")

response = requests.get(
    URL,
    headers=HEADERS,
    timeout=30
)
response.raise_for_status()

soup = BeautifulSoup(response.text, "html.parser")

print(f"HTTP Status : {response.status_code}")
print("Halaman berhasil diakses.")

# ==========================================================
# TAHAP 2 - EKSTRAKSI KARTU LOWONGAN
# ==========================================================

print("\n[TAHAP 2] Mengekstrak kartu lowongan...")

# Hanya mengambil kartu yang benar-benar berada
# di dalam daftar pekerjaan.
cards = soup.select(".ag-job-list .ag-card")

print(f"Kartu lowongan ditemukan: {len(cards)}")

records = []
seen = set()

for index, card in enumerate(cards, 1):

    title_element = card.select_one(".ag-card__title")
    status_element = card.select_one(".ag-card__status")

    if not title_element:
        continue

    job_title = title_element.get_text(" ", strip=True)

    status = (
        status_element.get_text(" ", strip=True)
        if status_element else ""
    )

    # Cari kategori dari panel induk
    panel = card.find_parent(
        "div",
        class_="ag-panel-collapse"
    )

    panel_id = panel.get("id", "") if panel else ""

    category = PANEL_CATEGORY.get(panel_id, "")

    # Cari tab lokasi atau subkategori
    tab = card.find_parent("div", class_="tab-pane")
    tab_id = tab.get("id", "") if tab else ""

    location = TAB_LOCATION.get(tab_id, "")
    division = ""

    if tab_id in DIVISION_TABS:
        division = location
        location = "Head Office"

    # Koreksi struktur HTML Mandiri Internship
    if panel_id == "karir-faq-7":
        category = "Mandiri Internship Program"
        location = "Nasional"

    # Koreksi kategori anak perusahaan
    company = (
        "Mandiri Tunas Finance"
        if panel_id == "karir-faq-5"
        else "Bank Mandiri"
    )

    # Ambil deskripsi program dari panel
    description = ""

    if panel:
        description_element = panel.find("p")

        if description_element:
            description = squash_text(
                description_element.get_text(" ", strip=True)
            )

    # Ambil URL dari komentar HTML
    application_url = ""

    for item in card.descendants:
        if isinstance(item, Comment):
            match = re.search(
                r'href=["\'](https?://[^"\']+)["\']',
                str(item)
            )

            if match:
                application_url = match.group(1)
                break

    # Hilangkan duplikasi berdasarkan posisi, kategori,
    # lokasi dan perusahaan.
    key = (
        job_title.lower(),
        category.lower(),
        location.lower(),
        company.lower()
    )

    if key in seen:
        continue

    seen.add(key)

    # Judul Mandiri sering berupa nama region (mis. "Region 1/Sumatera 1"),
    # jadi urutannya: judul -> divisi -> jalur rekrutmen -> deskripsi.
    job_category = (
        _match_job_category(job_title)
        or DIVISION_JOB_CATEGORY.get(division)
        or PROGRAM_JOB_CATEGORY.get(category)
        or _match_job_category(description[:300])
        or JOB_CATEGORY_UNCLASSIFIED
    )

    records.append({
        "job_title": job_title,
        "company": company,
        "sector": SECTOR,
        "job_category": job_category,
        "location": location,
        "date_posted": "",
        "skills": "",
        "description": description,
        "employment_type": "",
        "education": "",
        "experience": "",
        "deadline": "",
        "category": category,
        "status": squash_text(status).upper(),
        "application_url": application_url,
        "job_url": URL,
        "source": SOURCE,
        "scraped_at": datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )
    })

    print(
        f"[{len(records)}] {job_title} | "
        f"{category} | {location} | {status} | {job_category}"
    )

# ==========================================================
# TAHAP 3 - SIMPAN CSV
# ==========================================================

print("\n[TAHAP 3] Menyimpan CSV...")

save_career_csv(records, OUTPUT_FILE)

# ==========================================================
# TAHAP 4 - VALIDASI DATA
# ==========================================================

print("\n[TAHAP 4] Validasi kelengkapan kolom...")

print("\nKelengkapan setiap kolom:")

for field in CSV_COLUMNS:
    filled = sum(
        1 for row in records
        if str(row.get(field, "")).strip()
    )

    print(
        f"{field:20} : {filled}/{len(records)}"
    )

closed = sum(
    1 for row in records
    if row["status"].upper() == "CLOSED"
)

print("\n" + "=" * 65)
print("RINGKASAN SCRAPING BANK MANDIRI")
print("=" * 65)

print(f"Jumlah kartu HTML : {len(cards)}")
print(f"Data unik         : {len(records)}")
print(f"Status CLOSED    : {closed}")
print(f"Status lainnya   : {len(records) - closed}")
print(
    "URL pendaftaran  :",
    sum(bool(row["application_url"]) for row in records)
)
print(f"Output            : {OUTPUT_FILE}")

print("\nScraping selesai.")