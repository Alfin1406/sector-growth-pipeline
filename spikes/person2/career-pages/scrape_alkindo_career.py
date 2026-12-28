"""
Scraper Career Page PT Alkindo Naratama Tbk.
Output: raw_data/careerpages/alkindo_jobs.csv
Kolom sector & job_category disamakan dengan job portal.
"""

import requests
import csv
import re
from bs4 import BeautifulSoup
from pathlib import Path
from datetime import datetime
from urllib.parse import urljoin

# ==========================================================
# KONFIGURASI
# ==========================================================

URL = "https://career.alkindo.co.id/index.php?lang=id"

PROJECT_ROOT = Path(__file__).resolve().parents[3]
OUTPUT_DIR = PROJECT_ROOT / "raw_data" / "careerpages"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

OUTPUT_FILE = OUTPUT_DIR / "alkindo_jobs.csv"

HEADERS = {
    "User-Agent": "Mozilla/5.0"
}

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

COMPANY = "PT Alkindo Naratama Tbk"
SECTOR = "Industri Pengolahan"  # label standar (sebelumnya "Manufaktur/Kemasan")
SOURCE = "Alkindo Career"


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
# FUNGSI BANTU
# ==========================================================

def clean_text(value):
    """
    Membersihkan teks agar tidak memiliki baris baru,
    tab, atau spasi berlebihan.
    """

    if not value:
        return ""

    if hasattr(value, "get_text"):
        value = value.get_text(" ", strip=True)

    value = str(value)

    value = re.sub(r"[\r\n\t]+", " ", value)
    value = re.sub(r"\s+", " ", value)

    return value.strip()


def extract_date_period(text):

    pattern = (
        r"(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})"
        r"\s*[–-]\s*"
        r"(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})"
    )

    match = re.search(pattern, text)

    if match:
        return match.group(1), match.group(2)

    return "", ""


def extract_experience(text):

    patterns = [
        r"(?:minimal|minimum|min\.?)\s*(\d+)\s*tahun",
        r"pengalaman kerja\s*(?:minimal)?\s*(\d+)\s*tahun",
        r"pengalaman.*?(\d+)\s*tahun"
    ]

    for pattern in patterns:

        match = re.search(
            pattern,
            text,
            flags=re.IGNORECASE
        )

        if match:
            return f"{match.group(1)} tahun"

    if re.search(r"fresh graduate", text, re.IGNORECASE):
        return "Fresh Graduate"

    return ""


def extract_skills(text):

    found = []
    text_lower = text.lower()

    for skill in SKILL_KEYWORDS:

        # Mencegah pencocokan singkatan di dalam kata lain
        pattern = (
            r"(?<!\w)"
            + re.escape(skill.lower())
            + r"(?!\w)"
        )

        if re.search(pattern, text_lower):
            found.append(skill)

    return ", ".join(found)


def extract_section(modal, heading_keyword):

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


# ==========================================================
# TAHAP 1 - AKSES WEBSITE
# ==========================================================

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


# ==========================================================
# TAHAP 2 - MENEMUKAN LOWONGAN AKTIF
# ==========================================================

print("\n[TAHAP 2] Memeriksa daftar lowongan...")

cards = soup.select(".job-card-minimal")

print(f"Total kartu ditemukan : {len(cards)}")

active_jobs = []
seen = set()

for card in cards:

    status_element = card.select_one(".job-status")
    title_element = card.select_one(".job-title")

    if not status_element or not title_element:
        continue

    status = clean_text(status_element)

    # Hanya menyimpan lowongan dengan status Aktif
    if status.lower() != "aktif":
        continue

    job_title = clean_text(title_element)

    detail_button = card.select_one("[data-bs-target]")

    if not detail_button:
        print(f"[SKIP] Modal tidak ditemukan: {job_title}")
        continue

    modal_id = detail_button.get(
        "data-bs-target", ""
    ).lstrip("#")

    modal = soup.find(id=modal_id)

    if not modal:
        print(f"[SKIP] Detail tidak ditemukan: {job_title}")
        continue

    # Verifikasi ulang status dari modal
    modal_status = modal.select_one(".job-status")

    if not modal_status:
        print(f"[SKIP] Status detail kosong: {job_title}")
        continue

    if clean_text(modal_status).lower() != "aktif":
        continue

    title_detail = modal.select_one(".modal-job-title")

    if title_detail:
        job_title = clean_text(title_detail)

    key = (job_title.lower(), modal_id)

    if key in seen:
        continue

    seen.add(key)

    active_jobs.append({
        "card": card,
        "modal": modal,
        "title": job_title,
        "modal_id": modal_id
    })

print(f"Total lowongan aktif : {len(active_jobs)}")


# ==========================================================
# TAHAP 3 - EKSTRAKSI DETAIL
# ==========================================================

print("\n[TAHAP 3] Mengekstrak detail lowongan...")

records = []

for index, job in enumerate(active_jobs, 1):

    modal = job["modal"]
    job_title = job["title"]

    print(
        f"\n[{index}/{len(active_jobs)}] {job_title}"
    )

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

    # Persyaratan
    requirements = extract_section(
        modal,
        "Persyaratan"
    )

    # Skills berdasarkan kata kunci
    combined_text = f"{description} {requirements}"
    skills = extract_skills(combined_text)

    # Pengalaman
    experience = extract_experience(requirements)

    # URL pendaftaran
    apply_button = modal.select_one(
        ".btn-apply-modal[href]"
    )

    application_url = ""

    if apply_button:
        application_url = urljoin(
            URL,
            apply_button.get("href", "")
        )

    record = {
        "job_title": clean_text(job_title),
        "company": COMPANY,
        "sector": SECTOR,
        "job_category": classify_job_category(
            job_title,
            description=description,
        ),
        "location": "",
        "date_posted": to_iso_date(date_posted),
        "skills": clean_text(skills),
        "description": clean_text(description),
        "employment_type": "",
        "education": clean_text(education),
        "experience": clean_text(experience),
        "deadline": to_iso_date(deadline),
        "category": "",
        "requirements": clean_text(requirements),
        # Scraper hanya mengambil lowongan berstatus "Aktif".
        "status": "OPEN",
        "application_url": clean_text(application_url),
        "job_url": URL + "#" + job["modal_id"],
        "source": SOURCE,
        "scraped_at": datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )
    }

    records.append(record)

    print(f"  Kategori   : {record['job_category']}")
    print(f"  Pendidikan : {education or '-'}")
    print(f"  Deadline   : {deadline or '-'}")
    print(f"  Skills     : {skills or '-'}")
    print(f"  Deskripsi  : {'Ada' if description else 'Tidak ada'}")
    print(f"  Persyaratan: {'Ada' if requirements else 'Tidak ada'}")


# ==========================================================
# TAHAP 4 - VALIDASI DAN MEMBERSIHKAN DATA
# ==========================================================

print("\n[TAHAP 4] Membersihkan dan memvalidasi data...")

for record in records:

    for field, value in record.items():

        if isinstance(value, str):
            record[field] = clean_text(value)

print("Pembersihan teks selesai.")
print("Baris baru dan spasi berlebih telah dibersihkan.")


# ==========================================================
# TAHAP 5 - MENYIMPAN CSV
# ==========================================================

print("\n[TAHAP 5] Menyimpan data ke CSV...")

save_career_csv(records, OUTPUT_FILE)


# ==========================================================
# TAHAP 6 - VALIDASI KELENGKAPAN
# ==========================================================

print("\n[TAHAP 6] Validasi kelengkapan data...")

print("\nKelengkapan kolom:")

for field in CSV_COLUMNS:

    filled = sum(
        1 for row in records
        if str(row.get(field, "")).strip()
    )

    print(
        f"{field:20} : {filled}/{len(records)}"
    )


# ==========================================================
# RINGKASAN
# ==========================================================

print("\n" + "=" * 70)
print("RINGKASAN SCRAPING ALKINDO")
print("=" * 70)

print(f"Total kartu HTML     : {len(cards)}")
print(f"Total lowongan aktif : {len(records)}")

print(
    "Memiliki deskripsi  :",
    sum(bool(r["description"]) for r in records)
)

print(
    "Memiliki persyaratan:",
    sum(bool(r["requirements"]) for r in records)
)

print(
    "Memiliki deadline   :",
    sum(bool(r["deadline"]) for r in records)
)

print(f"\nFile CSV : {OUTPUT_FILE}")
print("Delimiter: Semicolon (;), semua nilai dikutip")
print("Encoding : UTF-8-SIG")
print("Format   : Satu lowongan per baris")

print("\nSCRAPING SELESAI.")