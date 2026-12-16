import csv
import re
import time
from datetime import datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup


# =========================================================
# 1. KONFIGURASI
# =========================================================

BASE_URL = "https://magentaku.id"
LIST_URL = f"{BASE_URL}/lowongan"

PROJECT_ROOT = Path(__file__).resolve().parents[3]
OUTPUT_DIR = PROJECT_ROOT / "raw_data" / "jobportal"
OUTPUT_FILE = OUTPUT_DIR / "magenta_jobs.csv"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
    )
}

CSV_COLUMNS = [
    "job_title",
    "company",
    "sector",
    "location",
    "test_location",
    "education_level",
    "majors",
    "documents",
    "duration",
    "closing_date",
    "published_date",
    "announcement_date",
    "qualifications",
    "job_description",
    "job_url",
    "source",
]

MISSING_LABELS = {
    "job_title": "Judul lowongan tidak dicantumkan",
    "company": "Perusahaan tidak dicantumkan",
    "sector": "Other / Unclassified",
    "location": "Lokasi tidak dicantumkan",
    "test_location": "Tidak dicantumkan",
    "education_level": "Tidak dicantumkan",
    "majors": "Tidak dicantumkan",
    "documents": "Tidak dicantumkan",
    "duration": "Tidak dicantumkan",
    "closing_date": "Tidak dicantumkan",
    "published_date": "Tidak dicantumkan",
    "announcement_date": "Tidak dicantumkan",
    "qualifications": "Tidak dicantumkan",
    "job_description": "Deskripsi lowongan tidak tersedia",
    "job_url": "Tidak dicantumkan",
}

MONTHS = {
    "januari": "01", "january": "01",
    "februari": "02", "february": "02",
    "maret": "03", "march": "03",
    "april": "04",
    "mei": "05", "may": "05",
    "juni": "06", "june": "06",
    "juli": "07", "july": "07",
    "agustus": "08", "august": "08",
    "september": "09",
    "oktober": "10", "october": "10",
    "november": "11",
    "desember": "12", "december": "12",
}

session = requests.Session()
session.headers.update(HEADERS)


# =========================================================
# 2. KATEGORI PEKERJAAN
# =========================================================
#
# Taksonomi disamakan dengan scraper Jobnesia agar kedua job portal
# bisa digabung dalam satu grafik "Kategori Pekerjaan" di dashboard.
# Tambahan khusus Magenta (banyak lowongan magang BUMN):
# - "Management & Strategy" untuk perencanaan/kinerja/manajemen risiko.
# - Kata kunci "teknik ..." untuk membaca jurusan teknik.
# - Hospitality dicek sebelum Healthcare agar "Beauty/Spa Therapist"
#   tidak terbaca sebagai tenaga kesehatan.
# - Aturan kategori SAMA PERSIS dengan scraper Jobnesia. Jika mengubah
#   SECTOR_RULES, ubah juga di scraper Jobnesia.

SECTOR_RULES = [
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
COMPILED_SECTOR_RULES = [
    (
        sector,
        re.compile(r"\b(?:" + "|".join(keywords) + r")\b", re.IGNORECASE),
    )
    for sector, keywords in SECTOR_RULES
]

UNCLASSIFIED_LABEL = "Other / Unclassified"


# =========================================================
# 3. UTILITAS
# =========================================================

def clean_text(value):
    if value is None:
        return ""

    value = str(value)

    if "<" in value and ">" in value:
        value = BeautifulSoup(
            value, "html.parser"
        ).get_text(" ", strip=True)

    return re.sub(r"\s+", " ", value).strip()


def clean_lines(lines):
    cleaned = []

    for line in lines:
        line = clean_text(line)

        if line and line not in cleaned:
            cleaned.append(line)

    return " | ".join(cleaned)


def get_soup(url):
    response = session.get(url, timeout=30)
    response.raise_for_status()

    return BeautifulSoup(response.text, "html.parser")


def get_text_lines(soup):
    lines = []

    for line in soup.get_text("\n", strip=True).splitlines():
        line = clean_text(line)

        if line and (not lines or line != lines[-1]):
            lines.append(line)

    return lines


def parse_date(value):
    if not value:
        return None

    value = clean_text(value).lower().replace(",", "")

    for month, number in MONTHS.items():
        value = re.sub(rf"\b{month}\b", number, value)

    formats = (
        "%d %m %Y",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%Y-%m-%d",
    )

    for date_format in formats:
        try:
            return datetime.strptime(
                value, date_format
            ).date()
        except ValueError:
            continue

    return None


def format_date(value):
    if not value:
        return ""

    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%d")

    parsed = parse_date(value)

    return parsed.strftime("%Y-%m-%d") if parsed else ""


# =========================================================
# 4. KLASIFIKASI KATEGORI
# =========================================================

def _normalize_for_match(text):
    # Garis bawah dianggap huruf oleh regex \b, jadi diganti spasi
    # ("Mahasiswa_Perencanaan Perusahaan_SPTP" -> kata terpisah).
    # Huruf besar/kecil dipertahankan agar aturan "IT" (huruf besar)
    # bisa dibedakan dari kata bahasa Inggris "it".
    text = clean_text(text).replace("_", " ")

    # Jurusan "Semua Jurusan" / "Tidak dicantumkan" tidak informatif.
    text = re.sub(r"(?i)semua jurusan|tidak dicantumkan", " ", text)

    return text


def _match_sector(text):
    text = _normalize_for_match(text)

    if not text.strip():
        return None

    for sector, pattern in COMPILED_SECTOR_RULES:
        if pattern.search(text):
            return sector

    return None


def classify_sector(job):
    """
    Kategori pekerjaan, berurutan dari sumber paling akurat:
    1) judul lowongan, 2) jurusan yang dicari,
    3) kualifikasi + deskripsi (300 karakter awal).
    """
    return (
        _match_sector(job.get("job_title", ""))
        or _match_sector(job.get("majors", ""))
        or _match_sector(
            (
                job.get("qualifications", "") + " "
                + job.get("job_description", "")
            )[:300]
        )
        or UNCLASSIFIED_LABEL
    )


# =========================================================
# 5. PAGINATION DAN DAFTAR LOWONGAN
# =========================================================

def get_listing_pages():
    page_urls = []
    current_page = 1
    last_page = 1
    visited_pages = set()

    while current_page <= last_page:
        page_url = f"{LIST_URL}?page={current_page}"

        if current_page in visited_pages:
            break

        print(f"Memeriksa pagination halaman {current_page}...")

        soup = get_soup(page_url)

        visited_pages.add(current_page)
        page_urls.append(page_url)

        for link in soup.select("a[href]"):
            href = link.get("href", "")

            match = re.search(
                r"[?&]page=(\d+)",
                href
            )

            if match:
                page_number = int(match.group(1))
                last_page = max(last_page, page_number)

        current_page += 1

    print(f"Total halaman ditemukan: {len(page_urls)}")

    return page_urls


def get_detail_url(card, job_id):
    location_id = card.get("data-kota", "").strip()

    if not job_id or not location_id:
        return ""

    return (
        f"{LIST_URL}?posting={job_id}"
        f"&lokasi={location_id}#features"
    )


def get_job_cards(page_url):
    soup = get_soup(page_url)

    cards = soup.select(".job-posting-item[data-id]")
    jobs = []

    for card in cards:
        job_id = card.get("data-id", "").strip()

        title_element = card.select_one(".title")

        title = (
            clean_text(title_element.get_text())
            if title_element else ""
        )

        details = card.select(".content-detail")

        company = (
            clean_text(details[0].get_text())
            if len(details) > 0 else ""
        )

        location = (
            clean_text(details[1].get_text())
            if len(details) > 1 else ""
        )

        closing_date = ""
        published_date = ""

        for element in card.select(".caption"):
            caption = clean_text(element.get_text())

            if re.search("penutupan", caption, re.IGNORECASE):
                closing_date = re.sub(
                    r"(?i)^.*?penutupan\s*:?",
                    "",
                    caption
                ).strip()

            elif re.search("diterbitkan", caption, re.IGNORECASE):
                published_date = re.sub(
                    r"(?i)^.*?diterbitkan\s*:?",
                    "",
                    caption
                ).strip()

        if not job_id or not title:
            continue

        detail_url = get_detail_url(card, job_id)

        jobs.append({
            "job_id": job_id,
            "job_title": title,
            "company": company,
            "location": location,
            "closing_date": closing_date,
            "published_date": published_date,
            "detail_url": detail_url,
        })

    return jobs


# =========================================================
# 6. EKSTRAKSI INFORMASI DETAIL
# =========================================================

def find_label_index(lines, labels):
    if isinstance(labels, str):
        labels = [labels]

    labels = [
        label.lower().strip()
        for label in labels
    ]

    for index, line in enumerate(lines):
        normalized = line.lower().strip()

        for label in labels:
            if (
                normalized == label
                or normalized.startswith(label + ":")
            ):
                return index

    return -1


def value_after_label(lines, labels, stop_labels=None):
    if isinstance(labels, str):
        labels = [labels]

    stop_labels = [
        item.lower().strip()
        for item in (stop_labels or [])
    ]

    index = find_label_index(lines, labels)

    if index == -1:
        return ""

    current = lines[index]

    if ":" in current:
        value = current.split(":", 1)[1].strip()

        if value:
            return value

    for line in lines[index + 1:index + 5]:
        normalized = line.lower().strip()

        if (
            normalized in stop_labels
            or any(
                normalized.startswith(label + ":")
                for label in stop_labels
            )
        ):
            break

        if normalized not in {"", ":", "•", "-", "|"}:
            return line.strip()

    return ""


def extract_section(lines, start_labels, end_labels):
    start = find_label_index(lines, start_labels)

    if start == -1:
        return []

    start += 1
    end = len(lines)

    end_labels = [
        label.lower().strip()
        for label in end_labels
    ]

    for index in range(start, len(lines)):
        normalized = lines[index].lower().strip()

        if (
            normalized in end_labels
            or any(
                normalized.startswith(label + ":")
                for label in end_labels
            )
        ):
            end = index
            break

    return lines[start:end]


def extract_education(lines):
    section = extract_section(
        lines,
        "Pendidikan",
        [
            "Persyaratan Dokumen",
            "Tanggal penting",
            "Rincian Lowongan",
            "Tentang Perusahaan",
        ],
    )

    education_level = value_after_label(
        section,
        ["Jenjang pendidikan", "Jenjang Pendidikan"]
    )

    majors = value_after_label(section, "Jurusan")

    return education_level, majors


def extract_documents(lines):
    section = extract_section(
        lines,
        "Persyaratan Dokumen",
        [
            "Tanggal penting",
            "Rincian Lowongan",
            "Tentang Perusahaan",
        ],
    )

    return clean_lines(section)


def extract_important_dates(lines):
    section = extract_section(
        lines,
        "Tanggal penting",
        [
            "Rincian Lowongan",
            "Tentang Perusahaan",
        ],
    )

    duration = value_after_label(
        section,
        "Durasi",
        [
            "Penutupan lamaran",
            "Pengumuman lolos seleksi",
        ],
    )

    closing_date = value_after_label(
        section,
        "Penutupan lamaran",
        ["Pengumuman lolos seleksi"],
    )

    announcement_date = value_after_label(
        section,
        "Pengumuman lolos seleksi"
    )

    return duration, closing_date, announcement_date


def extract_job_details(lines):
    section = extract_section(
        lines,
        "Rincian Lowongan",
        ["Tentang Perusahaan"],
    )

    if not section:
        return "", ""

    qualification_index = find_label_index(
        section, "Kualifikasi"
    )

    description_index = find_label_index(
        section,
        ["Jobdesc", "Job Description"]
    )

    qualifications = ""
    job_description = ""

    if qualification_index != -1:
        end = (
            description_index
            if description_index > qualification_index
            else len(section)
        )

        qualification_lines = section[
            qualification_index:end
        ]

        if qualification_lines:
            qualification_lines[0] = re.sub(
                r"(?i)^kualifikasi\s*:?\s*",
                "",
                qualification_lines[0],
            )

        qualifications = clean_lines(qualification_lines)

    if description_index != -1:
        job_description = clean_lines(
            section[description_index + 1:]
        )

    return qualifications, job_description


def extract_test_location(lines):
    return value_after_label(
        lines,
        ["Lokasi Tes", "Lokasi Seleksi", "Tempat Tes"]
    )


def has_active_apply_button(soup):
    for element in soup.select("a, button"):
        label = clean_text(element.get_text()).lower()

        if "daftar sekarang" not in label:
            continue

        classes = " ".join(
            element.get("class", [])
        ).lower()

        if element.has_attr("disabled"):
            continue

        if "disabled" in classes:
            continue

        if element.get("aria-disabled", "").lower() == "true":
            continue

        return True

    return False


# =========================================================
# 7. AMBIL DETAIL LOWONGAN
# =========================================================

def get_job_detail(job):
    detail_url = job["detail_url"]

    if not detail_url:
        print("  URL detail tidak tersedia.")
        return None

    try:
        soup = get_soup(detail_url)
        lines = get_text_lines(soup)

        page_text = " ".join(lines).lower()

        if job["job_title"].lower() not in page_text:
            print(
                "  Judul lowongan tidak ditemukan "
                "di halaman detail."
            )
            return None

        education_level, majors = extract_education(lines)
        documents = extract_documents(lines)

        duration, closing_detail, announcement_date = (
            extract_important_dates(lines)
        )

        qualifications, job_description = (
            extract_job_details(lines)
        )

        test_location = extract_test_location(lines)

        closing_date = closing_detail or job["closing_date"]
        closing = parse_date(closing_date)

        apply_available = has_active_apply_button(soup)

        is_open = (
            apply_available
            and closing is not None
            and closing >= datetime.now().date()
        )

        result = {
            "job_title": job["job_title"],
            "company": job["company"],
            "sector": "",
            "location": job["location"],
            "test_location": test_location,
            "education_level": education_level,
            "majors": majors,
            "documents": documents,
            "duration": duration,
            "closing_date": closing_date,
            "published_date": job["published_date"],
            "announcement_date": announcement_date,
            "qualifications": qualifications,
            "job_description": job_description,
            "job_url": detail_url,
            "source": "Magenta",
            "_is_open": is_open,
        }

        # Klasifikasi kategori berdasarkan informasi lowongan
        result["sector"] = classify_sector(result)

        return result

    except requests.RequestException as error:
        print(f"  Gagal mengambil detail: {error}")
        return None


# =========================================================
# 8. SIMPAN CSV
# =========================================================

def save_csv(data):
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    cleaned_data = []

    for item in data:
        row = {}

        for column in CSV_COLUMNS:
            value = item.get(column, "")

            if column in {
                "closing_date",
                "published_date",
                "announcement_date",
            }:
                parsed = parse_date(value)
                value = format_date(parsed)

            else:
                value = clean_text(value)

            if not value:
                value = MISSING_LABELS.get(
                    column,
                    "Tidak dicantumkan"
                )

            row[column] = value

        row["source"] = "Magenta"

        cleaned_data.append(row)

    with open(
        OUTPUT_FILE,
        "w",
        newline="",
        encoding="utf-8-sig"
    ) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=CSV_COLUMNS,
            delimiter=";",
            extrasaction="ignore",
            quoting=csv.QUOTE_ALL,
        )

        writer.writeheader()
        writer.writerows(cleaned_data)

    print(f"\nCSV tersimpan: {OUTPUT_FILE}")
    print("Jumlah baris:", len(cleaned_data))

    return cleaned_data


# =========================================================
# 9. PROSES UTAMA
# =========================================================

def main():
    print("=" * 60)
    print("MAGENTA JOB PORTAL SCRAPER")
    print("=" * 60)

    try:
        pages = get_listing_pages()

    except requests.RequestException as error:
        print(f"Gagal mengambil halaman utama: {error}")
        return

    print("\nJumlah halaman:", len(pages))

    all_jobs = {}

    for page_number, page in enumerate(pages, start=1):
        print(f"\nMengambil halaman {page_number}: {page}")

        try:
            jobs = get_job_cards(page)

            for job in jobs:
                all_jobs[job["job_id"]] = job

            print("Lowongan ditemukan:", len(jobs))

        except requests.RequestException as error:
            print(f"Gagal mengambil halaman: {error}")

        time.sleep(1)

    print("\nTotal lowongan unik:", len(all_jobs))

    active_jobs = []
    detail_success = 0
    detail_failed = 0

    for index, job in enumerate(
        all_jobs.values(),
        start=1
    ):
        print(
            f"\n[{index}/{len(all_jobs)}] "
            f"{job['company']} - {job['job_title']}"
        )

        print("  URL detail:", job["detail_url"])

        detail = get_job_detail(job)

        if detail is None:
            detail_failed += 1
            continue

        detail_success += 1

        print("  Diterbitkan:", detail["published_date"])
        print("  Penutupan:", detail["closing_date"])
        print("  Pendidikan:", detail["education_level"])
        print("  Jurusan:", detail["majors"])
        print("  Kategori:", detail["sector"])

        print(
            "  Status:",
            "OPEN" if detail["_is_open"] else "TIDAK OPEN"
        )

        if detail["_is_open"]:
            detail.pop("_is_open")
            active_jobs.append(detail)

        time.sleep(1)

    saved_data = save_csv(active_jobs)

    print("\n" + "=" * 60)
    print("SCRAPING SELESAI")
    print("=" * 60)

    print("Total halaman:", len(pages))
    print("Total lowongan ditemukan:", len(all_jobs))
    print("Detail berhasil diambil:", detail_success)
    print("Detail gagal:", detail_failed)
    print("OPEN terverifikasi:", len(saved_data))

    print("\nDISTRIBUSI KATEGORI")

    category_counts = {}

    for row in saved_data:
        category = row["sector"]

        category_counts[category] = (
            category_counts.get(category, 0) + 1
        )

    for category, count in category_counts.items():
        print(f"{category}: {count}")

    print("\nPEMERIKSAAN NILAI KOSONG")

    for column in CSV_COLUMNS:
        missing_count = sum(
            1 for row in saved_data
            if not row.get(column)
        )

        print(f"{column}: {missing_count}")

    print("\nOutput:", OUTPUT_FILE)
    print("PROSES SCRAPING MAGENTA SELESAI.")


if __name__ == "__main__":
    main()