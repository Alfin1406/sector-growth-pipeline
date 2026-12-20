"""
BersamaBUMN Job Portal Scraper
------------------------------
Mengambil lowongan publik dari BersamaBUMN.com menggunakan requests + BeautifulSoup.
Hasil disimpan ke raw_data/jobportal/bersamabumn_jobs.csv

Sejak versi ini BersamaBUMN masuk kelompok JOB PORTAL (sama seperti
Jobnesia dan Magenta), bukan Career Pages lagi.

Kolom penting:
- sector       = SEKTOR INDUSTRI perusahaan (mis. "Perbankan & Jasa Keuangan")
- job_category = KATEGORI PEKERJAAN (mis. "Administration", "Engineering")

Format CSV sama dengan Jobnesia/Magenta: delimiter titik koma (;),
semua nilai diberi tanda kutip, encoding utf-8-sig.

Catatan:
- Portal ini merupakan agregator independen, bukan portal resmi FHCI/RBB.
- Gunakan permintaan secara wajar dan patuhi ketentuan situs.
- Script hanya mengambil informasi lowongan publik, bukan data pelamar.
"""

import csv
import json
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup


# =========================================================
# 1. KONFIGURASI
# =========================================================

BASE_URL = "https://www.bersamabumn.com"
START_URL = f"{BASE_URL}/lowongan/"

# File ini disimpan di folder yang SAMA dengan jobnesia_scraping.py
# dan magenta_scraping.py, sehingga root project = 3 folder di atasnya.
PROJECT_ROOT = Path(__file__).resolve().parents[3]
OUTPUT_DIR = PROJECT_ROOT / "raw_data" / "jobportal"
OUTPUT_FILE = OUTPUT_DIR / "bersamabumn_jobs.csv"

REQUEST_DELAY = 1.5
TIMEOUT = 30
MAX_LISTING_PAGES = 30  # Batas pengaman; naikkan jika memang diperlukan.

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )
}

# Nama kolom mengikuti tabel public.arza_job_portals agar langsung
# terbaca oleh ingest_job_portals.py.
CSV_FIELDS = [
    "job_title",
    "company",
    "sector",
    "job_category",
    "location",
    "employment_type",
    "education_level",
    "experience",
    "published_date",
    "closing_date",
    "description",
    "job_url",
    "source",
]

MISSING_LABELS = {
    "job_title": "Judul lowongan tidak dicantumkan",
    "company": "Perusahaan tidak dicantumkan",
    "sector": "Tidak Terklasifikasi",
    "job_category": "Other / Unclassified",
    "location": "Lokasi tidak dicantumkan",
    "employment_type": "Tidak dicantumkan",
    "education_level": "Tidak dicantumkan",
    "experience": "Tidak dicantumkan",
    "published_date": "Tidak dicantumkan",
    "closing_date": "Tidak dicantumkan",
    "description": "Deskripsi lowongan tidak tersedia",
}

session = requests.Session()
session.headers.update(HEADERS)


def clean_text(value):
    if value is None:
        return ""

    if isinstance(value, list):
        value = ", ".join(str(item) for item in value)

    return re.sub(r"\s+", " ", str(value)).strip()


# =========================================================
# 2. KLASIFIKASI KATEGORI PEKERJAAN (job_category)
# =========================================================
#
# Aturan SAMA PERSIS dengan scraper Jobnesia & Magenta.
# Jika mengubah JOB_CATEGORY_RULES, ubah juga di kedua scraper itu.
# Urutan pengecekan untuk BersamaBUMN:
# 1) judul lowongan,
# 2) bagian "Deskripsi Lowongan" (300 karakter awal, tanpa Kualifikasi),
# 3) kategori bawaan situs (occupationalCategory, mis. "Admin").
# Awal deskripsi BersamaBUMN berisi profil perusahaan, jadi tidak dipakai
# untuk menebak kategori pekerjaan.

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
    text = clean_text(text).replace("_", " ")

    if not text:
        return None

    for category, pattern in COMPILED_JOB_CATEGORY_RULES:
        if pattern.search(text):
            return category

    return None


# Kalimat pembuka iklan, mis. "Rekrutmen PT X untuk posisi Y bulan
# November 2026". Kata "Rekrutmen" di sini bukan tanda lowongan HR,
# jadi kalimat ini dibuang sebelum deskripsi dicek.
RECRUITMENT_INTRO_PATTERN = re.compile(
    r"Rekrutmen .{0,200}?bulan \w+ \d{4}",
    re.IGNORECASE,
)


def _job_section(description):
    """
    Ambil isi bagian 'Deskripsi Lowongan' saja (sampai sebelum 'Kualifikasi').
    Bagian Kualifikasi tidak dipakai karena isinya syarat umum
    (mis. "tidak dalam proses hukum") yang bisa salah terbaca Legal.
    """
    match = re.search(
        r"Deskripsi Lowongan\s*(.*?)(?:\bKualifikasi\b|$)",
        clean_text(description),
        re.IGNORECASE,
    )
    if not match:
        return ""
    text = RECRUITMENT_INTRO_PATTERN.sub(" ", match.group(1))
    return text.strip()[:300]


def classify_job_category(job_title, site_category="", description=""):
    """
    Urutan: judul -> deskripsi lowongan -> kategori bawaan situs.
    Kategori bawaan situs ditaruh terakhir karena sering kurang tepat
    (mis. "Fundamental Analyst" diberi label "IT & Teknologi").
    """
    return (
        _match_job_category(job_title)
        or _match_job_category(_job_section(description))
        or _match_job_category(site_category)
        or JOB_CATEGORY_UNCLASSIFIED
    )


# =========================================================
# 3. KLASIFIKASI SEKTOR INDUSTRI PERUSAHAAN (sector)
# =========================================================
#
# INDUSTRY_RULES SAMA PERSIS dengan scraper Jobnesia & Magenta.
# Karena BersamaBUMN berisi perusahaan BUMN, ditambah BUMN_INDUSTRY_RULES
# (nama BUMN & anak usahanya) yang dicek LEBIH DULU. Aturan tambahan ini
# hanya ada di file ini, jadi tidak mengubah hasil Jobnesia/Magenta.
# Urutan: aturan BUMN -> aturan umum (nama perusahaan) -> kalimat profil
# perusahaan di deskripsi -> "Tidak Terklasifikasi".

INDUSTRY_UNCLASSIFIED = "Tidak Terklasifikasi"

BUMN_INDUSTRY_RULES = [
    ("Perbankan & Jasa Keuangan", [
        r"mandiri", r"bank rakyat", r"bank negara", r"tabungan negara",
        r"bank syariah indonesia", r"bsi", r"taspen", r"asabri", r"jasa raharja",
        r"askrindo", r"jamkrindo", r"jasindo", r"bpjs\w*", r"pnm",
        r"permodalan nasional madani", r"sarana multi\w*", r"bahana",
        r"indonesia financial group", r"ifg", r"reasuransi", r"bri\w*",
    ]),
    ("Energi & Pertambangan", [
        r"pln", r"perusahaan listrik negara", r"pgn", r"perusahaan gas negara",
        r"antam", r"aneka tambang", r"timah", r"bukit asam", r"inalum",
        r"mind id", r"freeport", r"elnusa", r"patra niaga", r"pertagas",
        r"indonesia power", r"nusantara power", r"geothermal",
    ]),
    ("Konstruksi & Properti", [
        r"wijaya karya", r"wika\w*", r"waskita\w*", r"hutama karya",
        r"adhi karya", r"adhi persada", r"pembangunan perumahan", r"pp presisi",
        r"brantas abipraya", r"nindya karya", r"amarta karya", r"perumnas",
        r"jasa marga", r"semen indonesia", r"semen padang", r"semen tonasa",
        r"semen gresik", r"sbi",
    ]),
    ("Transportasi & Logistik", [
        r"kereta api", r"kai\w*", r"garuda", r"citilink", r"pelni",
        r"asdp", r"angkasa pura", r"injourney", r"airnav", r"damri",
        r"pos indonesia", r"pos logistik", r"djakarta lloyd", r"pelayaran",
        r"trans kontinental", r"shipping", r"mrt", r"lrt",
    ]),
    ("Teknologi Informasi & Telekomunikasi", [
        r"telkom\w*", r"telekomunikasi", r"mitratel", r"infomedia",
        r"sigma cipta", r"lintasarta", r"len industri", r"inti",
    ]),
    ("Industri Pengolahan", [
        r"pupuk\w*", r"petrokimia", r"krakatau\w*", r"pindad", r"dirgantara",
        r"pal indonesia", r"dahana", r"barata", r"boma bisma", r"peruri",
        r"percetakan uang", r"industri kereta api", r"inka", r"biofarma",
        r"bio farma",
    ]),
    ("Kesehatan & Farmasi", [
        r"kimia farma", r"indofarma", r"phapros", r"pertamedika",
        r"rumah sakit bumn", r"ihc",
    ]),
    ("Pertanian & Pangan", [
        r"perkebunan nusantara", r"ptpn", r"perhutani", r"id food",
        r"rajawali nusantara", r"bulog", r"sang hyang seri", r"berdikari",
        r"garam", r"perikanan indonesia", r"sinergi gula", r"sugar co",
    ]),
    ("Perdagangan & Ritel", [
        r"perusahaan perdagangan indonesia", r"ppi", r"sarinah",
    ]),
    ("Akomodasi & Makanan-Minuman", [
        r"hotel indonesia natour", r"inna", r"aviasi pariwisata",
    ]),
    ("Media, Periklanan & Kreatif", [
        r"balai pustaka", r"produksi film negara", r"pfn",
    ]),
]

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


COMPILED_BUMN_INDUSTRY_RULES = [
    (
        industry,
        re.compile(r"\b(?:" + "|".join(keywords) + r")\b", re.IGNORECASE),
    )
    for industry, keywords in BUMN_INDUSTRY_RULES
]

UNKNOWN_COMPANIES = {
    "", "confidential", "pengiklan anonim", "perusahaan tidak dicantumkan",
    "tidak dicantumkan",
}

# Kalimat profil perusahaan di deskripsi. Selain pola Jobnesia/Magenta,
# BersamaBUMN sering memakai "adalah anak usaha ... yang menyediakan ...".
COMPANY_PROFILE_PATTERN = re.compile(
    r"(?:bergerak (?:di|dalam) bidang"
    r"|(?:adalah|merupakan) (?:sebuah |salah satu )?perusahaan"
    r"|(?:adalah|merupakan) (?:sebuah |salah satu )?anak (?:usaha|perusahaan)"
    r"|yang menyediakan"
    r"|is an? (?:leading |growing |fast[- ]growing )?(?:[\w-]+ ){0,3}company"
    r")([^.;|]{3,100})",
    re.IGNORECASE,
)


def _match_rules(text, compiled_rules):
    text = re.sub(r"[_\s]+", " ", str(text or "")).strip()

    if not text:
        return None

    for industry, pattern in compiled_rules:
        if pattern.search(text):
            return industry

    return None


def classify_industry(company, description=""):
    """Sektor industri: aturan BUMN, nama perusahaan, lalu profil di deskripsi."""

    name = re.sub(r"\s+", " ", str(company or "")).strip()

    if name.lower() in UNKNOWN_COMPANIES:
        return INDUSTRY_UNCLASSIFIED

    by_name = (
        _match_rules(name, COMPILED_BUMN_INDUSTRY_RULES)
        or _match_rules(name, COMPILED_INDUSTRY_RULES)
    )

    if by_name:
        return by_name

    for match in COMPANY_PROFILE_PATTERN.finditer(str(description or "")):
        by_profile = (
            _match_rules(match.group(0), COMPILED_BUMN_INDUSTRY_RULES)
            or _match_rules(match.group(0), COMPILED_INDUSTRY_RULES)
        )

        if by_profile:
            return by_profile

    return INDUSTRY_UNCLASSIFIED


# =========================================================
# 4. REQUEST & PARSING HTML
# =========================================================

def get_soup(url):
    """Mengambil halaman dan mengembalikan BeautifulSoup."""
    try:
        response = session.get(url, timeout=TIMEOUT)
        response.raise_for_status()
        return BeautifulSoup(response.text, "html.parser")
    except requests.RequestException as exc:
        print(f"[ERROR] Gagal mengakses {url}: {exc}")
        return None


def is_job_detail_url(url):
    """
    URL detail lowongan memiliki pola:
    /lowongan/nama-posisi/ID/
    """
    parsed = urlparse(url)
    path = parsed.path.rstrip("/")
    if not path.startswith("/lowongan/"):
        return False

    excluded_parts = (
        "/posisi/",
        "/lokasi/",
        "/status/",
        "/pendidikan/",
        "/page/",
    )
    if any(part in path for part in excluded_parts):
        return False

    return bool(re.search(r"/\d+$", path))


def get_listing_links(soup):
    """Mengambil URL detail lowongan dari satu halaman arsip."""
    links = set()

    for anchor in soup.find_all("a", href=True):
        href = urljoin(BASE_URL, anchor["href"])
        if urlparse(href).netloc.endswith("bersamabumn.com"):
            if is_job_detail_url(href):
                links.add(href.split("#")[0])

    return links


def get_next_page(soup, current_url):
    """Mencari tautan pagination berikutnya dari HTML."""
    next_anchor = soup.find("a", rel=lambda value: value and "next" in value)
    if next_anchor and next_anchor.get("href"):
        return urljoin(current_url, next_anchor["href"])

    for anchor in soup.find_all("a", href=True):
        label = anchor.get_text(" ", strip=True).lower()
        if "berikutnya" in label or label in {"next", "next page", "→"}:
            return urljoin(current_url, anchor["href"])

    return None


def walk_jsonld(value):
    """Menelusuri objek JSON-LD, termasuk @graph dan list."""
    if isinstance(value, list):
        for item in value:
            yield from walk_jsonld(item)
    elif isinstance(value, dict):
        yield value
        graph = value.get("@graph")
        if graph:
            yield from walk_jsonld(graph)


def extract_jobposting_objects(soup):
    """Mengambil seluruh objek bertipe JobPosting dari JSON-LD."""
    jobs = []

    for script in soup.find_all("script", type="application/ld+json"):
        raw = script.string or script.get_text()
        if not raw.strip():
            continue

        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue

        for item in walk_jsonld(data):
            item_type = item.get("@type", [])
            if isinstance(item_type, str):
                item_type = [item_type]

            if "JobPosting" in item_type:
                jobs.append(item)

    return jobs


def clean_html(value):
    """Mengubah deskripsi HTML menjadi teks biasa."""
    if not value:
        return ""

    soup = BeautifulSoup(str(value), "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()

    return re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()


def get_name(value):
    """Mengambil nama dari field yang dapat berupa string atau object."""
    if isinstance(value, str):
        return value.strip()

    if isinstance(value, dict):
        return str(value.get("name") or value.get("value") or "").strip()

    if isinstance(value, list):
        values = [get_name(item) for item in value]
        return "; ".join(item for item in values if item)

    return ""


def extract_location(job):
    """Mengambil lokasi dari jobLocation JSON-LD."""
    locations = job.get("jobLocation", [])
    if isinstance(locations, dict):
        locations = [locations]

    results = []
    for location in locations or []:
        if not isinstance(location, dict):
            continue

        address = location.get("address", {})
        if isinstance(address, str):
            results.append(address)
            continue

        if isinstance(address, dict):
            parts = [
                address.get("streetAddress"),
                address.get("addressLocality"),
                address.get("addressRegion"),
                address.get("addressCountry"),
            ]
            text = ", ".join(str(part).strip() for part in parts if part)
            if text:
                results.append(text)

    return "; ".join(dict.fromkeys(results))


def extract_education(job):
    value = job.get("educationRequirements")
    if isinstance(value, dict):
        return (
            value.get("credentialCategory")
            or value.get("name")
            or value.get("description")
            or ""
        )
    return get_name(value)


def extract_experience(job):
    value = job.get("experienceRequirements")

    if isinstance(value, dict):
        months = value.get("monthsOfExperience")
        if months is not None:
            try:
                years = float(months) / 12
                if years.is_integer():
                    return f"{int(years)} tahun"
                return f"{years:g} tahun"
            except (TypeError, ValueError):
                pass

        return (
            value.get("description")
            or value.get("monthsOfExperience")
            or ""
        )

    return get_name(value)


def normalize_job(job, page_url):
    organization = job.get("hiringOrganization", {})
    if not isinstance(organization, dict):
        organization = {}

    job_url = job.get("url") or page_url
    if isinstance(job_url, list):
        job_url = job_url[0] if job_url else page_url
    job_url = urljoin(BASE_URL, str(job_url))

    title = clean_text(job.get("title"))
    company = get_name(organization)
    description = clean_html(job.get("description"))
    site_category = get_name(job.get("occupationalCategory"))

    return {
        "job_title": title,
        "company": company,
        "sector": classify_industry(company, description),
        "job_category": classify_job_category(title, site_category, description),
        "location": extract_location(job),
        "employment_type": get_name(job.get("employmentType")),
        "education_level": extract_education(job),
        "experience": extract_experience(job),
        "published_date": job.get("datePosted", ""),
        "closing_date": job.get("validThrough", ""),
        "description": description,
        "job_url": job_url,
        "source": "BersamaBUMN",
    }


# =========================================================
# 5. CRAWLING
# =========================================================

def crawl_listing_pages():
    """Mengumpulkan URL detail dari semua halaman daftar lowongan."""
    all_links = set()
    visited_pages = set()
    current_url = START_URL

    print("\n========== TAHAP 1: DAFTAR LOWONGAN ==========")

    for page_number in range(1, MAX_LISTING_PAGES + 1):
        if not current_url or current_url in visited_pages:
            break

        visited_pages.add(current_url)
        print(f"\n[LISTING] Halaman {page_number}: {current_url}")

        soup = get_soup(current_url)
        if soup is None:
            break

        links = get_listing_links(soup)
        before = len(all_links)
        all_links.update(links)
        added = len(all_links) - before

        print(f"  Link detail ditemukan: {len(links)}")
        print(f"  Link baru: {added}")
        print(f"  Total unik sementara: {len(all_links)}")

        next_url = get_next_page(soup, current_url)
        if not next_url or next_url in visited_pages:
            print("[INFO] Tidak ditemukan halaman berikutnya.")
            break

        current_url = next_url
        time.sleep(REQUEST_DELAY)

    return sorted(all_links)


def scrape_detail_pages(detail_urls):
    """Mengambil seluruh JobPosting dari setiap halaman detail."""
    print("\n========== TAHAP 2: DETAIL LOWONGAN ==========")

    all_jobs = {}
    total_urls = len(detail_urls)

    for index, url in enumerate(detail_urls, start=1):
        print(f"\n[DETAIL {index}/{total_urls}] {url}")

        soup = get_soup(url)
        if soup is None:
            continue

        job_objects = extract_jobposting_objects(soup)
        print(f"  Objek JobPosting ditemukan: {len(job_objects)}")

        for job_object in job_objects:
            row = normalize_job(job_object, url)
            key = row["job_url"] or (
                row["job_title"].lower(),
                row["company"].lower(),
            )

            if isinstance(key, str):
                key = key.rstrip("/").lower()

            if row["job_title"]:
                all_jobs[key] = row

        time.sleep(REQUEST_DELAY)

    return list(all_jobs.values())


# =========================================================
# 6. SIMPAN CSV
# =========================================================

def fill_missing(row):
    cleaned = {}
    for field in CSV_FIELDS:
        value = clean_text(row.get(field))
        cleaned[field] = value or MISSING_LABELS.get(field, "")
    return cleaned


def save_csv(rows):
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    rows = [fill_missing(row) for row in rows]

    output_path = OUTPUT_FILE
    try:
        file = output_path.open("w", newline="", encoding="utf-8-sig")
    except PermissionError:
        # File sedang dibuka (mis. di Excel) -> simpan dengan nama lain.
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_path = OUTPUT_DIR / f"bersamabumn_jobs_{timestamp}.csv"
        file = output_path.open("w", newline="", encoding="utf-8-sig")
        print("CSV utama sedang terkunci. Menggunakan nama file alternatif.")

    with file:
        writer = csv.DictWriter(
            file,
            fieldnames=CSV_FIELDS,
            delimiter=";",
            quoting=csv.QUOTE_ALL,
        )
        writer.writeheader()
        writer.writerows(rows)

    print(f"\n[SELESAI] CSV tersimpan: {output_path.resolve()}")
    return rows


def print_distribution(rows, column):
    counts = {}
    for row in rows:
        counts[row[column]] = counts.get(row[column], 0) + 1

    print(f"\nDistribusi {column}:")
    for label, total in sorted(counts.items(), key=lambda x: (-x[1], x[0])):
        print(f"  {label:<40} {total}")


# =========================================================
# 7. PROSES UTAMA
# =========================================================

def main():
    print("==============================================")
    print(" SCRAPER BERSAMABUMN - JOB PORTAL")
    print("==============================================")
    print(f"URL awal : {START_URL}")
    print(f"Output   : {OUTPUT_FILE}")

    listing_urls = crawl_listing_pages()
    print(f"\n[HASIL] Total URL detail unik: {len(listing_urls)}")

    if not listing_urls:
        print(
            "[PERINGATAN] Tidak ada URL detail yang ditemukan. "
            "Periksa kembali pola URL halaman daftar."
        )
        return

    jobs = scrape_detail_pages(listing_urls)

    jobs.sort(
        key=lambda row: row.get("published_date") or "",
        reverse=True,
    )

    rows = save_csv(jobs)

    classified = sum(
        row["sector"] != INDUSTRY_UNCLASSIFIED for row in rows
    )

    print("\n========== RINGKASAN ==========")
    print(f"Total halaman detail : {len(listing_urls)}")
    print(f"Total lowongan unik  : {len(rows)}")
    print(f"Sektor terklasifikasi: {classified}/{len(rows)}")
    print_distribution(rows, "sector")
    print_distribution(rows, "job_category")
    print(f"\nFile CSV             : {OUTPUT_FILE}")


if __name__ == "__main__":
    main()