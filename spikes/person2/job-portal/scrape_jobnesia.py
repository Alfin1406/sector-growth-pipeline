import csv
import json
import os
import re
import time
from datetime import datetime
from urllib.parse import urljoin, urlparse, parse_qs, urlencode, urlunparse

import pandas as pd
import requests
from bs4 import BeautifulSoup


# =========================================================
# 1. KONFIGURASI
# =========================================================

BASE_URL = "https://jobnesia.id"
SEARCH_URL = f"{BASE_URL}/jobs/"

KEYWORDS = [""]
LOCATION = ""

PROJECT_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..")
)

OUTPUT_DIR = os.path.join(PROJECT_ROOT, "raw_data", "jobportal")
OUTPUT_FILE = os.path.join(OUTPUT_DIR, "jobnesia_jobs.csv")

MAX_SEARCH_PAGES = 30
MAX_DETAIL_PAGES = 1000
REQUEST_DELAY = 2

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; AcademicResearch/1.0)"
}

session = requests.Session()
session.headers.update(HEADERS)


# =========================================================
# 2. LABEL DATA KOSONG
# =========================================================

MISSING_LABELS = {
    "job_title": "Judul lowongan tidak dicantumkan",
    "company": "Perusahaan tidak dicantumkan",
    "sector": "Tidak Terklasifikasi",
    "job_category": "Other / Unclassified",
    "location": "Lokasi tidak dicantumkan",
    "salary": "Perusahaan tidak menampilkan gaji",
    "employment_type": "Tidak dicantumkan",
    "work_mode": "Tidak dicantumkan",
    "posting_date": "Tanggal posting tidak dicantumkan",
    "description": "Deskripsi lowongan tidak tersedia",
}


def clean_text(value):
    if value is None:
        return ""

    if isinstance(value, list):
        value = ", ".join(str(item) for item in value)

    return re.sub(r"\s+", " ", str(value)).strip()


def fill_missing_values(df):
    for column, label in MISSING_LABELS.items():
        if column in df.columns:
            df[column] = df[column].apply(
                lambda value: (
                    label
                    if pd.isna(value) or str(value).strip() == ""
                    else value
                )
            )

    return df


# =========================================================
# 3. REQUEST HTML
# =========================================================

def get_soup(url, params=None):
    try:
        response = session.get(
            url,
            params=params,
            timeout=20
        )

        print("URL:", response.url)
        print("Status:", response.status_code)

        response.raise_for_status()

        return BeautifulSoup(response.text, "html.parser")

    except requests.RequestException as error:
        print("Gagal mengambil halaman:", error)
        return None


# =========================================================
# 4. LINK LOWONGAN DAN PAGINATION
# =========================================================

def normalize_url(url):
    parsed = urlparse(url)
    return urlunparse(parsed._replace(fragment=""))


def get_job_links(soup):
    links = []

    for tag in soup.find_all("a", href=True):
        url = normalize_url(urljoin(BASE_URL, tag["href"]))
        parsed = urlparse(url)
        path = parsed.path.rstrip("/")

        if parsed.netloc != urlparse(BASE_URL).netloc:
            continue

        if not path.startswith("/jobs/"):
            continue

        if path == "/jobs" or re.match(r"^/jobs/page/\d+$", path):
            continue

        if url not in links:
            links.append(url)

    return links


def get_next_page_url(soup, current_url, keyword):
    next_link = None

    for tag in soup.find_all("a", href=True):
        label = tag.get_text(" ", strip=True).lower()
        aria = tag.get("aria-label", "").lower()
        rel = tag.get("rel", [])

        if isinstance(rel, str):
            rel = [rel]

        if (
            "next" in rel
            or "berikutnya" in label
            or "selanjutnya" in label
            or "next" in label
            or "next" in aria
        ):
            next_link = tag
            break

    if not next_link:
        return None

    next_url = urljoin(current_url, next_link["href"])
    parsed = urlparse(next_url)

    if parsed.netloc != urlparse(BASE_URL).netloc:
        return None

    query = parse_qs(parsed.query)

    if keyword:
        query["q"] = [keyword]

    if LOCATION:
        query["location"] = [LOCATION]

    return urlunparse(
        parsed._replace(query=urlencode(query, doseq=True))
    )


def collect_all_job_links():
    jobs_by_url = {}

    print("\n=== MENGUMPULKAN SELURUH LINK LOWONGAN ===")

    visited_pages = set()
    current_url = SEARCH_URL
    params = {}

    if LOCATION:
        params["location"] = LOCATION

    for page in range(1, MAX_SEARCH_PAGES + 1):
        print(f"\n--- Halaman pencarian {page} ---")

        if current_url in visited_pages:
            print("Halaman sudah pernah dikunjungi.")
            break

        visited_pages.add(current_url)

        soup = get_soup(
            current_url,
            params=params if page == 1 else None
        )

        if soup is None:
            print("Halaman gagal diakses.")
            break

        page_links = get_job_links(soup)
        new_count = 0

        for job_url in page_links:
            if job_url not in jobs_by_url:
                jobs_by_url[job_url] = set()
                new_count += 1

        print("Link ditemukan:", len(page_links))
        print("Link unik baru:", new_count)
        print("Total link unik:", len(jobs_by_url))

        next_url = get_next_page_url(
            soup,
            current_url,
            ""
        )

        if not next_url:
            print("Halaman terakhir tercapai.")
            break

        current_url = next_url
        time.sleep(REQUEST_DELAY)

    print("\n=== PENGUMPULAN SELESAI ===")
    print("Total halaman dikunjungi:", len(visited_pages))
    print("Total link lowongan unik:", len(jobs_by_url))

    return jobs_by_url


# =========================================================
# 5. EKSTRAK DATA JSON-LD
# =========================================================

def extract_job_schema(soup):

    def find_job_posting(data):
        if isinstance(data, list):
            for item in data:
                result = find_job_posting(item)
                if result:
                    return result

        elif isinstance(data, dict):
            schema_type = data.get("@type", [])

            if isinstance(schema_type, str):
                schema_type = [schema_type]

            if "JobPosting" in schema_type:
                return data

            if "@graph" in data:
                return find_job_posting(data["@graph"])

        return {}

    for script in soup.find_all(
        "script",
        type="application/ld+json"
    ):
        try:
            data = json.loads(
                script.string or script.get_text()
            )

            result = find_job_posting(data)

            if result:
                return result

        except (json.JSONDecodeError, TypeError):
            continue

    return {}


# =========================================================
# 6. KLASIFIKASI BIDANG PEKERJAAN (KATEGORI PEKERJAAN)
# =========================================================
#
# Catatan perbaikan:
# - Sebelumnya teks yang dicek = judul + SELURUH deskripsi, dan aturan
#   pertama yang cocok langsung dipakai. Akibatnya lowongan HR yang
#   deskripsinya menyebut "database" ikut terbaca Information Technology.
# - Sekarang JUDUL dicek lebih dulu. Deskripsi (300 karakter awal) hanya
#   dipakai jika judul tidak cocok dengan aturan mana pun.
# - Kata kunci dicocokkan per kata utuh (regex \b), sehingga "hr" tidak
#   cocok dengan "three" dan "cook" tidak cocok dengan "facebook".
# - Aturan kategori SAMA PERSIS dengan scraper Magenta. Jika mengubah
#   JOB_CATEGORY_RULES, ubah juga di scraper Magenta.
# - Hasilnya disimpan di kolom job_category. Kolom sector kini berisi
#   SEKTOR INDUSTRI perusahaan (lihat bagian 6B).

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


def _match_job_category(text):
    # Huruf besar/kecil dipertahankan agar aturan "IT" (huruf besar)
    # bisa dibedakan dari kata bahasa Inggris "it". Pola lain sudah
    # tidak peka huruf besar/kecil (re.IGNORECASE).
    text = clean_text(text).replace("_", " ")

    if not text:
        return None

    for category, pattern in COMPILED_JOB_CATEGORY_RULES:
        if pattern.search(text):
            return category

    return None


def classify_job_category(job_title, description=""):
    """Kategori pekerjaan: utamakan judul, deskripsi hanya sebagai cadangan."""

    return (
        _match_job_category(job_title)
        or _match_job_category(clean_text(description)[:300])
        or "Other / Unclassified"
    )


# =========================================================
# 6B. KLASIFIKASI SEKTOR INDUSTRI PERUSAHAAN
# =========================================================
#
# Situs tidak mencantumkan bidang usaha perusahaan, jadi sektor industri
# ditebak dari:
# 1) nama perusahaan (mis. "Bank", "Hotel", "Cargo", "Farma"),
# 2) kalimat profil perusahaan di deskripsi
#    (mis. "... adalah perusahaan yang bergerak di bidang distribusi").
# Jika tidak ada petunjuk -> "Tidak Terklasifikasi".
# Aturan SAMA PERSIS dengan scraper Jobnesia/Magenta. Jika mengubah
# INDUSTRY_RULES, ubah juga di scraper satunya.

INDUSTRY_UNCLASSIFIED = "Tidak Terklasifikasi"

INDUSTRY_RULES = [
    ("Jasa SDM & Outsourcing", [
        r"outsourc\w*", r"alih daya", r"manpower", r"staffing",
        r"penyedia tenaga kerja", r"penyalur tenaga kerja", r"recruitment agency",
    ]),
    ("Perbankan & Jasa Keuangan", [
        r"bank", r"perbankan", r"bca", r"bni", r"bri", r"btn", r"finance",
        r"financial", r"multi ?finance", r"pembiayaan", r"leasing", r"kredit",
        r"credit", r"paylater", r"asuransi", r"insurance", r"sekuritas",
        r"securities", r"investama", r"pegadaian", r"gadai", r"koperasi",
        r"permodalan", r"danareksa", r"fintech", r"jasa keuangan",
    ]),
    ("Pendidikan", [
        r"edukasi", r"education\w*", r"pendidikan", r"sekolah", r"school",
        r"sma\w*", r"smk", r"politeknik", r"universitas", r"university",
        r"kampus", r"akademi", r"academy", r"bimbel", r"bimbingan belajar",
        r"kursus", r"tutoring", r"les privat", r"institut\w*", r"ruangguru",
    ]),
    ("Kesehatan & Farmasi", [
        r"medika", r"medical", r"klinik", r"clinic", r"hospital",
        r"rumah sakit", r"farma\w*", r"pharma\w*", r"apotek\w*", r"dental",
        r"kesehatan", r"healthcare", r"laboratorium klinik", r"optik",
    ]),
    ("Akomodasi & Makanan-Minuman", [
        r"hotel", r"resort", r"suites", r"villa", r"cafe", r"kafe",
        r"coffee", r"kopi", r"resto\w*", r"eatery", r"kitchen", r"bakery",
        r"catering", r"f&b", r"food and beverage", r"kuliner", r"waterpark",
    ]),
    ("Transportasi & Logistik", [
        r"cargo", r"logisti\w*", r"express", r"ekspedisi", r"transport\w*",
        r"shipping", r"maritim", r"pelabuhan", r"pelindo", r"petikemas",
        r"ferry", r"airlines?", r"kurir", r"courier", r"freight", r"forwarding",
    ]),
    ("Konstruksi & Properti", [
        r"konstruksi", r"kontruksi", r"construction", r"kontraktor",
        r"properti", r"property", r"realty", r"real estate", r"estate",
        r"arsitek\w*", r"interior", r"perumahan",
    ]),
    ("Industri Pengolahan", [
        r"industri", r"industry", r"industries", r"manufaktur\w*",
        r"manufactur\w*", r"pabrik", r"factory", r"plastik", r"textile",
        r"tekstil", r"garment", r"percetakan", r"printing", r"kemasan",
        r"packaging", r"baja", r"steel", r"chemical", r"kimia", r"furnitur\w*",
        r"parfum", r"kosmetik", r"cosmetics?",
    ]),
    ("Perdagangan & Ritel", [
        r"trading", r"perdagangan", r"store", r"shop", r"toko", r"retail",
        r"ritel", r"distribut\w*", r"supermarket", r"minimarket", r"mart",
        r"e-?commerce", r"online shop", r"penjualan", r"fashion", r"boutique", r"butik",
        r"gorden", r"elektronik", r"gadget", r"notebook", r"grosir",
    ]),
    ("Teknologi Informasi & Telekomunikasi", [
        r"telecom\w*", r"telkom\w*", r"telekomunikasi", r"teknologi",
        r"technolog\w*", r"tech", r"digital", r"software", r"internet",
        r"start-?up", r"cctv", r"it solutions?", r"sistem informasi", r"saas",
    ]),
    ("Otomotif", [
        r"toyota", r"honda", r"yamaha", r"suzuki", r"daihatsu", r"mitsubishi",
        r"otomotif", r"automotive", r"dealer", r"bengkel", r"showroom",
    ]),
    ("Media, Periklanan & Kreatif", [
        r"advertising", r"periklanan", r"media", r"film", r"studio",
        r"creative", r"kreatif", r"digital agency", r"event organi[sz]er",
        r"entertainment", r"production house", r"photo\w*",
    ]),
    ("Energi & Pertambangan", [
        r"energi", r"energy", r"pertamina", r"mining", r"tambang",
        r"pertambangan", r"batubara", r"coal", r"oil", r"gas", r"listrik",
        r"pembangkit", r"petro\w*", r"migas",
    ]),
    ("Pertanian & Pangan", [
        r"agri\w*", r"agro\w*", r"perkebunan", r"plantation", r"pangan",
        r"sawit", r"perikanan", r"peternakan", r"buah",
    ]),
    ("Jasa Hukum & Profesional", [
        r"law firm", r"lawyer", r"notaris", r"konsultan", r"consult\w*",
        r"akuntan publik", r"kantor hukum",
    ]),
    ("Jasa Lainnya", [
        r"laundry", r"cleaning service", r"salon", r"spa", r"barbershop",
    ]),
]

COMPILED_INDUSTRY_RULES = [
    (
        industry,
        re.compile(r"\b(?:" + "|".join(keywords) + r")\b", re.IGNORECASE),
    )
    for industry, keywords in INDUSTRY_RULES
]

UNKNOWN_COMPANIES = {
    "", "confidential", "pengiklan anonim", "perusahaan tidak dicantumkan",
    "tidak dicantumkan",
}

# Kalimat profil perusahaan di deskripsi, mis.
# "PT X adalah perusahaan yang bergerak di bidang distribusi alat kesehatan".
COMPANY_PROFILE_PATTERN = re.compile(
    r"(?:bergerak (?:di|dalam) bidang"
    r"|(?:adalah|merupakan) (?:sebuah |salah satu )?perusahaan"
    r"|is an? (?:leading |growing |fast[- ]growing )?(?:[\w-]+ ){0,3}company"
    r")([^.;|]{3,100})",
    re.IGNORECASE,
)


def _match_industry(text):
    text = re.sub(r"[_\s]+", " ", str(text or "")).strip()

    if not text:
        return None

    for industry, pattern in COMPILED_INDUSTRY_RULES:
        if pattern.search(text):
            return industry

    return None


def classify_industry(company, description=""):
    """Sektor industri: nama perusahaan dulu, lalu kalimat profil di deskripsi."""

    name = re.sub(r"\s+", " ", str(company or "")).strip()

    if name.lower() in UNKNOWN_COMPANIES:
        return INDUSTRY_UNCLASSIFIED

    by_name = _match_industry(name)

    if by_name:
        return by_name

    for match in COMPANY_PROFILE_PATTERN.finditer(str(description or "")):
        by_profile = _match_industry(match.group(0))

        if by_profile:
            return by_profile

    return INDUSTRY_UNCLASSIFIED


# =========================================================
# 7. EKSTRAK WORK MODE
# =========================================================

def extract_work_mode(schema, description):

    location_type = str(
        schema.get("jobLocationType", "")
    ).upper()

    if "TELECOMMUTE" in location_type:
        return "Remote"

    text = clean_text(description).lower()

    if re.search(
        r"\b(on[\s-]?site|onsite|work from office|wfo)\b",
        text
    ):
        return "On-site"

    if re.search(r"\b(hybrid|hibrid)\b", text):
        return "Hybrid"

    if re.search(
        r"\b(remote|work from home|wfh)\b",
        text
    ):
        return "Remote"

    return ""


# =========================================================
# 8. EKSTRAK GAJI
# =========================================================

def extract_salary(schema, soup):

    salary_data = schema.get("baseSalary", {})

    if isinstance(salary_data, dict):
        currency = salary_data.get("currency", "IDR")
        value = salary_data.get("value", {})

        if isinstance(value, dict):
            minimum = value.get("minValue")
            maximum = value.get("maxValue")
            amount = value.get("value")
            unit = value.get("unitText", "")

            if minimum and maximum:
                return (
                    f"{currency} {minimum} - {maximum} {unit}"
                ).strip()

            if amount:
                return f"{currency} {amount} {unit}".strip()

            if minimum:
                return f"{currency} {minimum} {unit}".strip()

        elif value:
            return f"{currency} {value}".strip()

    page_text = soup.get_text(" ", strip=True)

    salary_pattern = (
        r"(?:Rp\.?\s*|IDR\s*)"
        r"\d[\d.,]*"
        r"(?:\s*(?:-|–|sampai|hingga)\s*"
        r"(?:Rp\.?\s*|IDR\s*)?\d[\d.,]*)?"
        r"(?:\s*/\s*(?:bulan|bln|month|tahun|year))?"
    )

    salary_context = re.search(
        r"(?:gaji|salary|upah|remunerasi|kompensasi)"
        r"[^.;]{0,120}",
        page_text,
        re.IGNORECASE
    )

    if salary_context:
        amounts = re.findall(
            salary_pattern,
            salary_context.group(0),
            re.IGNORECASE
        )

        if amounts:
            return " ".join(amounts).strip()

    amounts = re.findall(
        salary_pattern,
        page_text,
        re.IGNORECASE
    )

    if amounts:
        return amounts[0].strip()

    return ""


# =========================================================
# 9. EKSTRAK DETAIL LOWONGAN
# =========================================================

def extract_job_detail(job_url, matched_keywords=None):

    soup = get_soup(job_url)

    if soup is None:
        return None

    schema = extract_job_schema(soup)

    title_tag = soup.find("h1")

    job_title = clean_text(
        schema.get("title")
        or (
            title_tag.get_text(" ", strip=True)
            if title_tag else ""
        )
    )

    company_data = schema.get("hiringOrganization", {})

    company = (
        company_data.get("name", "")
        if isinstance(company_data, dict)
        else ""
    )

    company = clean_text(company)

    location_data = schema.get("jobLocation", {})

    if isinstance(location_data, list):
        location_data = (
            location_data[0] if location_data else {}
        )

    location = ""

    if isinstance(location_data, dict):
        address = location_data.get("address", {})

        if isinstance(address, dict):
            location = ", ".join(
                str(address[field])
                for field in (
                    "addressLocality",
                    "addressRegion",
                    "addressCountry"
                )
                if address.get(field)
            )

    location = clean_text(location)

    description_html = schema.get("description", "")

    description = (
        BeautifulSoup(
            description_html,
            "html.parser"
        ).get_text(" ", strip=True)
        if description_html else ""
    )

    description = clean_text(description)

    salary = extract_salary(schema, soup)

    employment_type = schema.get("employmentType", "")

    if isinstance(employment_type, list):
        employment_type = ", ".join(employment_type)

    employment_type = clean_text(employment_type)

    posting_date = clean_text(
        schema.get("datePosted", "")
    )

    work_mode = extract_work_mode(
        schema,
        description
    )

    # sector = sektor industri perusahaan, job_category = kategori pekerjaan
    sector = classify_industry(
        company,
        description
    )

    job_category = classify_job_category(
        job_title,
        description
    )

    return {
        "job_title": job_title,
        "company": company,
        "sector": sector,
        "job_category": job_category,
        "location": location,
        "salary": salary,
        "employment_type": employment_type,
        "work_mode": work_mode,
        "posting_date": posting_date,
        "description": description,
        "job_url": job_url,
        "source": "Jobnesia",
    }


# =========================================================
# 10. TAMPILKAN HASIL DI TERMINAL
# =========================================================

def display_job_details(df):

    print("\n" + "=" * 70)
    print("             DETAIL HASIL SCRAPING JOBNESIA")
    print("=" * 70)

    for index, row in df.iterrows():

        print(f"\nLOWONGAN {index + 1}")
        print("-" * 70)

        print(f"Perusahaan      : {row.get('company', '')}")
        print(f"Posisi          : {row.get('job_title', '')}")
        print(f"Sektor industri : {row.get('sector', '')}")
        print(f"Kategori        : {row.get('job_category', '')}")
        print(f"Lokasi          : {row.get('location', '')}")
        print(f"Gaji            : {row.get('salary', '')}")
        print(f"Tipe pekerjaan  : {row.get('employment_type', '')}")
        print(f"Work mode       : {row.get('work_mode', '')}")
        print(f"Tanggal posting : {row.get('posting_date', '')}")

        description = row.get("description", "")

        print("\nDeskripsi:")

        print(
            description[:500]
            if isinstance(description, str) and description
            else "Deskripsi lowongan tidak tersedia"
        )

        if isinstance(description, str) and len(description) > 500:
            print("... (deskripsi dipotong di terminal)")

        print("\nLink lowongan:")
        print(row.get("job_url", ""))

    print("\n" + "=" * 70)
    print(f"TOTAL LOWONGAN: {len(df)}")
    print("=" * 70)


# =========================================================
# 11. SIMPAN CSV
# =========================================================

def save_results(df):

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    export_df = df.copy()

    # Rapikan spasi pada seluruh kolom teks
    for column in export_df.select_dtypes(
        include="object"
    ).columns:

        export_df[column] = export_df[column].apply(
            lambda value: clean_text(value)
        )

    # Isi nilai kosong menggunakan label standar
    export_df = fill_missing_values(export_df)

    try:
        export_df.to_csv(
            OUTPUT_FILE,
            index=False,
            sep=";",
            encoding="utf-8-sig",
            quoting=csv.QUOTE_ALL
        )

        output_path = OUTPUT_FILE

    except PermissionError:

        timestamp = datetime.now().strftime(
            "%Y%m%d_%H%M%S"
        )

        output_path = os.path.join(
            OUTPUT_DIR,
            f"jobnesia_jobs_{timestamp}.csv"
        )

        export_df.to_csv(
            output_path,
            index=False,
            sep=";",
            encoding="utf-8-sig",
            quoting=csv.QUOTE_ALL
        )

        print(
            "CSV utama sedang terkunci. "
            "Menggunakan nama file alternatif."
        )

    print("\nCSV berhasil disimpan:", output_path)

    return export_df, output_path


# =========================================================
# 12. PROSES UTAMA
# =========================================================

def main():

    print("\n=== JOBNESIA SCRAPING ===\n")

    print("Location:", LOCATION if LOCATION else "Semua lokasi")
    print("Maksimal halaman:", MAX_SEARCH_PAGES)
    print("Maksimal detail lowongan:", MAX_DETAIL_PAGES)

    print(
        "\nCatatan: proses dibatasi dan diberi jeda. "
        "Pastikan penggunaan otomatis telah diizinkan oleh situs."
    )

    jobs_by_url = collect_all_job_links()

    print("\n=== TOTAL LINK LOWONGAN ===")
    print("Total link unik:", len(jobs_by_url))

    if not jobs_by_url:
        print("Tidak ada link lowongan ditemukan.")
        return

    selected_jobs = list(jobs_by_url.items())[
        :MAX_DETAIL_PAGES
    ]

    job_data = []

    print("\n=== MENGAMBIL DETAIL LOWONGAN ===")

    for index, (job_url, matched_keywords) in enumerate(
        selected_jobs,
        start=1
    ):

        print(
            f"\nLowongan {index}/{len(selected_jobs)}"
        )

        try:
            result = extract_job_detail(
                job_url,
                matched_keywords
            )

            if result:
                job_data.append(result)

        except Exception as error:
            print("Gagal mengambil detail:", error)

        if index < len(selected_jobs):
            time.sleep(REQUEST_DELAY)

    if not job_data:
        print("\nBelum ada data yang berhasil diekstrak.")
        return

    df = pd.DataFrame(job_data)

    export_df, output_path = save_results(df)

    print("\n=== RINGKASAN HASIL SCRAPING ===")
    print("Total link unik ditemukan:", len(jobs_by_url))
    print("Total detail berhasil diambil:", len(export_df))

    print("\nDistribusi sektor industri:")
    print(
        export_df["sector"]
        .value_counts(dropna=False)
        .to_string()
    )

    print("\nDistribusi kategori pekerjaan:")
    print(
        export_df["job_category"]
        .value_counts(dropna=False)
        .to_string()
    )

    print("\nPemeriksaan data kosong:")
    for column in export_df.columns:
        missing = (
            export_df[column]
            .isna()
            .sum()
        )
        print(f"{column}: {missing}")

    print("\nFile CSV:", output_path)

    display_job_details(export_df)

    print("\nPROSES SCRAPING JOBNESIA SELESAI.")


if __name__ == "__main__":
    main()