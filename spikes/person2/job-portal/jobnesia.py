import csv
import json
import os
import re
import time
from datetime import datetime
from urllib.parse import urljoin, urlparse, parse_qs, urlencode, urlunparse

import requests
from bs4 import BeautifulSoup


# ---------------------------------------------------------------------------
# 1. CONFIGURATION
# ---------------------------------------------------------------------------

BASE_URL = "https://jobnesia.id"
SEARCH_URL = f"{BASE_URL}/jobs/"
KEYWORDS = [""]                 # Empty string = all listings, as in old script
LOCATION = ""                   # Empty = all locations
MAX_SEARCH_PAGES = 30
MAX_DETAIL_PAGES = 1000
REQUEST_DELAY = 2
REQUEST_TIMEOUT = 25

PROJECT_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..")
)
OUTPUT_DIR = os.path.join(PROJECT_ROOT, "raw_data", "jobportal")
OUTPUT_FILE = os.path.join(OUTPUT_DIR, "jobnesia_jobs.csv")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; AcademicResearch/1.0)"
}

session = requests.Session()
session.headers.update(HEADERS)


# ---------------------------------------------------------------------------
# 2. SHARED JOB PORTAL CSV SCHEMA
# ---------------------------------------------------------------------------
# Same ordered columns must be used by magenta.py.
# Database-generated fields (id, created_at, updated_at) are not exported.
# record_hash is left blank for the ingestion script to generate.
# scraped_at and raw_data are included for traceability.

JOBPORTAL_COLUMNS = [
    "source",
    "job_title",
    "company",
    "sector",
    "location",
    "salary",
    "employment_type",
    "education_level",
    "experience",
    "skills",
    "job_description",
    "published_date",
    "closing_date",
    "job_url",
]

MISSING_VALUE = "Lowongan perusahaan tidak menampilkan"




# ---------------------------------------------------------------------------
# 3. GENERAL HELPERS / HTTP
# ---------------------------------------------------------------------------

def clean_text(value):
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return re.sub(r"\s+", " ", str(value)).strip()


def get_soup(url, params=None):
    try:
        response = session.get(url, params=params, timeout=REQUEST_TIMEOUT)
        print("URL:", response.url)
        print("Status:", response.status_code)
        response.raise_for_status()
        return BeautifulSoup(response.text, "html.parser")
    except requests.RequestException as error:
        print("Gagal mengambil halaman:", error)
        return None


def normalize_url(url):
    parsed = urlparse(url)
    # Keep query parameters because some job detail URLs may rely on them.
    return urlunparse(parsed._replace(fragment=""))


def parse_iso_date(value):
    """Preserve ISO YYYY-MM-DD dates; never apply dayfirst to ISO strings."""
    value = clean_text(value)
    if not value:
        return ""
    try:
        # fromisoformat supports date-only and timezone-aware datetime strings.
        normalized = value.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)
        return parsed.date().isoformat()
    except ValueError:
        # If the source uses a non-ISO format, retain its raw value for audit.
        return value


def first_nonempty(*values):
    for value in values:
        cleaned = clean_text(value)
        if cleaned:
            return cleaned
    return ""




# ---------------------------------------------------------------------------
# 4. LISTING LINKS / PAGINATION
# ---------------------------------------------------------------------------

def get_job_links(soup):
    links = []
    base_netloc = urlparse(BASE_URL).netloc

    for tag in soup.find_all("a", href=True):
        url = normalize_url(urljoin(BASE_URL, tag["href"]))
        parsed = urlparse(url)
        path = parsed.path.rstrip("/")

        if parsed.netloc != base_netloc:
            continue
        if not path.startswith("/jobs/"):
            continue
        if path == "/jobs" or re.match(r"^/jobs/page/\d+$", path):
            continue
        if url not in links:
            links.append(url)

    return links


def get_next_page_url(soup, current_url, keyword=""):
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

    return urlunparse(parsed._replace(query=urlencode(query, doseq=True)))


def collect_all_job_links(keyword=""):
    jobs_by_url = {}
    visited_pages = set()
    current_url = SEARCH_URL
    params = {}

    if keyword:
        params["q"] = keyword
    if LOCATION:
        params["location"] = LOCATION

    print("\n=== MENGUMPULKAN LINK LOWONGAN ===")
    for page in range(1, MAX_SEARCH_PAGES + 1):
        print(f"\n--- Halaman pencarian {page} | keyword={keyword or '(semua)'} ---")

        if current_url in visited_pages:
            print("Halaman sudah pernah dikunjungi; pagination dihentikan.")
            break
        visited_pages.add(current_url)

        soup = get_soup(
            current_url,
            params=params if page == 1 else None,
        )
        if soup is None:
            print("Halaman gagal diakses.")
            break

        page_links = get_job_links(soup)
        new_count = 0
        for job_url in page_links:
            if job_url not in jobs_by_url:
                jobs_by_url[job_url] = keyword
                new_count += 1

        print("Link ditemukan:", len(page_links))
        print("Link unik baru:", new_count)
        print("Total link unik:", len(jobs_by_url))

        next_url = get_next_page_url(soup, current_url, keyword)
        if not next_url:
            print("Halaman terakhir tercapai.")
            break

        current_url = next_url
        time.sleep(REQUEST_DELAY)

    print("Halaman dikunjungi:", len(visited_pages))
    print("Total link unik:", len(jobs_by_url))
    return jobs_by_url


# ---------------------------------------------------------------------------
# 5. JSON-LD EXTRACTION
# ---------------------------------------------------------------------------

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

    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or script.get_text())
            result = find_job_posting(data)
            if result:
                return result
        except (json.JSONDecodeError, TypeError):
            continue
    return {}


def extract_address(location_data):
    if isinstance(location_data, list):
        parts = [extract_address(item) for item in location_data]
        return "; ".join(part for part in parts if part)

    if not isinstance(location_data, dict):
        return ""

    address = location_data.get("address", {})
    if isinstance(address, str):
        return address
    if not isinstance(address, dict):
        return ""

    return ", ".join(
        clean_text(address.get(field))
        for field in ("streetAddress", "addressLocality", "addressRegion", "postalCode", "addressCountry")
        if address.get(field)
    )


# ---------------------------------------------------------------------------
# 6. SECTOR / RELEVANCE / WORK MODE
# ---------------------------------------------------------------------------

def classify_sector(company):
    company_text = clean_text(company).lower()
    company_rules = [
        ("Insurance", ["insurance", "asuransi"]),
        ("Financial Services", ["finance", "financial", "pembiayaan"]),
        ("Banking", ["bank "]),
        ("Agribusiness", ["pt smart,tbk", "pt smart tbk", "sinar mas agribusiness"]),
        ("Food & Beverage", ["indofood", "mayora", "ultrajaya"]),
        ("Healthcare", ["rumah sakit", "healthcare", "klinik"]),
        ("Telecommunications", ["telkom", "telekomunikasi"]),
        ("Logistics", ["logistics", "logistik"]),
        ("Information Technology", ["technology", "teknologi", "software"]),
    ]
    for sector, keywords in company_rules:
        if any(keyword in company_text for keyword in keywords):
            return sector
    return ""






# ---------------------------------------------------------------------------
# 7A. CONSERVATIVE FIELD EXTRACTION FROM JOB DESCRIPTION
# ---------------------------------------------------------------------------

def find_first(patterns, text):
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE | re.MULTILINE)
        if match:
            return clean_text(match.group(1))
    return ""

def description_from_schema(schema):
    raw = schema.get("description", "")
    if not raw:
        return ""
    # Preserve line breaks and list boundaries for section extraction.
    soup = BeautifulSoup(str(raw), "html.parser")
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for li in soup.find_all("li"):
        li.insert_before("\n- ")
    return soup.get_text("\n", strip=True)


def extract_education(description, schema):
    # Prefer explicit minimum requirement over preferred/higher degrees.
    minimum_patterns = [
        (r"(?:minimum|minimal|at least)\s+(?:of\s+)?(?:a\s+)?(?:master(?:'s)?(?: degree)?|magister|postgraduate degree|S2)", "S2"),
        (r"(?:minimum|minimal|at least)\s+(?:of\s+)?(?:a\s+)?(?:bachelor(?:'s)?(?: degree)?|sarjana|S1)", "S1"),
        (r"(?:minimum|minimal|at least)\s+(?:of\s+)?(?:a\s+)?(?:diploma III|D3)", "D3"),
        (r"(?:minimum|minimal|at least)\s+(?:of\s+)?(?:a\s+)?(?:high school|SMA|SMK)", "SMA/SMK"),
    ]
    for pattern, label in minimum_patterns:
        if re.search(pattern, description, re.I):
            return label
    value = schema.get("educationRequirements", "")
    if isinstance(value, dict):
        value = first_nonempty(value.get("credentialCategory"), value.get("name"), value.get("description"))
    if isinstance(value, list):
        value = "; ".join(clean_text(x.get("credentialCategory") or x.get("name") or x) if isinstance(x, dict) else clean_text(x) for x in value)
    text = clean_text(value) + "\n" + description
    patterns = [
        (r"\b(S2|magister|master(?:'s)?(?: degree)?|M\.?Sc\.?|M\.?Eng\.?|postgraduate degree)\b", "S2"),
        (r"\b(S1|sarjana|bachelor(?:'s)?(?: degree)?|undergraduate degree)\b", "S1"),
        (r"\b(D4|diploma IV)\b", "D4"),
        (r"\b(D3|diploma III|associate degree)\b", "D3"),
        (r"\b(S3|doktor(?:al)?|doctoral degree|Ph\.?D\.?)\b", "S3"),
        (r"\b(SMA|SMK|sederajat|high school)\b", "SMA/SMK"),
    ]
    for pattern, label in patterns:
        if re.search(pattern, text, re.I):
            return label
    return ""


def extract_experience(description, schema):
    patterns = [
        r"(\\d+\\s*(?:–|-|sampai dengan)\\s*\\d+\\s*(?:tahun|thn|years?|bulan|months?))\\s*(?:pengalaman(?: kerja)?|experience)",
        r"(?:pengalaman(?: kerja)?|experience)\\s*(?:minimal|min\\.?|sekurang-kurangnya)?\\s*[:\\-]?\\s*(\\d+\\+?\\s*(?:tahun|thn|years?|bulan|months?))",
    ]
    value = find_first(patterns, description)
    if value:
        return value

    requirement = schema.get("experienceRequirements", "")
    if isinstance(requirement, dict):
        months = requirement.get("monthsOfExperience")
        if isinstance(months, (int, float)) and months > 0:
            return f"{months / 12:g} tahun" if months >= 12 else f"{months:g} bulan"
        requirement = first_nonempty(requirement.get("description"), requirement.get("name"))
    return find_first(patterns, clean_text(requirement))


def extract_employment(description, schema):
    value = schema.get("employmentType", "")
    if isinstance(value, list):
        value = ", ".join(clean_text(x) for x in value)
    if clean_text(value):
        return clean_text(value).replace("_", "-").title()
    text = description.lower()
    if re.search(r"paruh waktu|part[\s-]?time", text): return "Part-time"
    if re.search(r"penuh waktu|full[\s-]?time", text): return "Full-time"
    if re.search(r"kontrak|contract", text): return "Contract"
    if re.search(r"magang|internship|intern", text): return "Internship"
    return ""




# ---------------------------------------------------------------------------
# 7. SALARY / DESCRIPTION FIELD EXTRACTION
# ---------------------------------------------------------------------------

def extract_salary(schema, soup):
    salary_data = schema.get("baseSalary", {})
    if isinstance(salary_data, dict):
        currency = clean_text(salary_data.get("currency") or "IDR")
        value = salary_data.get("value", {})
        if isinstance(value, dict):
            minimum = value.get("minValue")
            maximum = value.get("maxValue")
            amount = value.get("value")
            unit = clean_text(value.get("unitText"))
            if minimum is not None and maximum is not None:
                return f"{currency} {minimum} - {maximum} {unit}".strip()
            if amount is not None:
                return f"{currency} {amount} {unit}".strip()
            if minimum is not None:
                return f"{currency} {minimum} {unit}".strip()
        elif value:
            return f"{currency} {value}".strip()

    page_text = soup.get_text(" ", strip=True)
    salary_pattern = (
        r"(?:Rp\.?\s*|IDR\s*)\d[\d.,]*"
        r"(?:\s*(?:-|–|sampai|hingga)\s*(?:Rp\.?\s*|IDR\s*)?\d[\d.,]*)?"
        r"(?:\s*/\s*(?:bulan|bln|month|tahun|year))?"
    )
    salary_context = re.search(
        r"(?:gaji|salary|upah|remunerasi|kompensasi)[^.;]{0,160}",
        page_text,
        re.IGNORECASE,
    )
    if salary_context:
        amounts = re.findall(salary_pattern, salary_context.group(0), re.IGNORECASE)
        if amounts:
            return " ".join(amounts).strip()

    # Do not pick arbitrary currency-like numbers elsewhere on the page.
    return ""


def extract_skills(description):
    """
    Ambil skills hanya jika ada label skills/keahlian yang eksplisit.
    Tidak menyimpulkan skills dari kalimat deskripsi atau kualifikasi.
    """
    if not description:
        return ""

    lines = [line.strip(" \t-•") for line in str(description).splitlines()]
    labels = {
        "skills", "skill", "required skills", "technical skills",
        "keahlian", "keterampilan", "kemampuan teknis",
    }
    stop_labels = {
        "requirements", "requirement", "qualifications", "qualification",
        "kualifikasi", "responsibilities", "responsibility",
        "tanggung jawab", "job description", "deskripsi pekerjaan",
    }

    for index, line in enumerate(lines):
        normalized = line.lower().strip().rstrip(":")
        if normalized in labels:
            values = []
            for next_line in lines[index + 1:]:
                candidate = next_line.strip()
                if not candidate:
                    if values:
                        break
                    continue
                if candidate.lower().strip().rstrip(":") in stop_labels:
                    break
                values.append(candidate)
            return " | ".join(values)

        # Also support inline headings such as "Skills: Python, SQL".
        match = re.match(
            r"^(?:required\s+skills|technical\s+skills|skills?|keahlian|keterampilan)\s*:\s*(.+)$",
            line,
            flags=re.IGNORECASE,
        )
        if match:
            return match.group(1).strip()

    return ""


def extract_description(schema, soup):
    description_html = schema.get("description", "")
    if description_html:
        return BeautifulSoup(str(description_html), "html.parser").get_text(" ", strip=True)

    # Fallback to common article/main containers only if JSON-LD is absent.
    for selector in ("article", ".job-description", ".entry-content", "main"):
        element = soup.select_one(selector)
        if element:
            text = element.get_text(" ", strip=True)
            if len(text) > 80:
                return text
    return ""


def extract_job_detail(job_url, matched_keyword):
    soup = get_soup(job_url)
    if soup is None:
        return None

    schema = extract_job_schema(soup)
    title_tag = soup.find("h1")
    job_title = first_nonempty(
        title_tag.get_text(" ", strip=True) if title_tag else "",
        schema.get("title"),
    )
    if not job_title:
        print("Judul tidak ditemukan; detail dilewati.")
        return None

    company_data = schema.get("hiringOrganization", {})
    company = company_data.get("name", "") if isinstance(company_data, dict) else ""
    location = extract_address(schema.get("jobLocation", {}))
    description = description_from_schema(schema) or extract_description(schema, soup)
    skills = extract_skills(description)

    employment_type = schema.get("employmentType", "")
    if isinstance(employment_type, list):
        employment_type = ", ".join(clean_text(item) for item in employment_type)

    salary = extract_salary(schema, soup)
    posting_date = parse_iso_date(schema.get("datePosted", ""))
    closing_date = parse_iso_date(schema.get("validThrough", ""))
    deadline = parse_iso_date(schema.get("validThrough", ""))

    education_level = extract_education(description, schema)
    experience = extract_experience(description, schema)
    employment = extract_employment(description, schema) or clean_text(employment_type)

    return {
        "source": "Jobnesia",
        "job_title": clean_text(job_title),
        "company": clean_text(company),
        "sector": classify_sector(company),
        "location": clean_text(location),
        "salary": clean_text(salary),
        "employment_type": clean_text(employment),
        "education_level": clean_text(education_level),
        "experience": clean_text(experience),
        "skills": clean_text(skills),
        "job_description": clean_text(description),
        "published_date": clean_text(posting_date),
        "closing_date": clean_text(closing_date),
        "job_url": clean_text(job_url),
    }


# ---------------------------------------------------------------------------
# 8. OUTPUT / TERMINAL SUMMARY
# ---------------------------------------------------------------------------

def save_results(rows):
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    output_path = OUTPUT_FILE

    # Gunakan seluruh kolom bersama agar identik dengan CSV Magenta.
    active_columns = JOBPORTAL_COLUMNS

    # Isi setiap nilai yang tidak tersedia dengan penanda yang disepakati.
    output_rows = []
    for row in rows:
        output_rows.append({
            column: clean_text(row.get(column, "")) or MISSING_VALUE
            for column in active_columns
        })

    try:
        with open(output_path, "w", newline="", encoding="utf-8-sig") as file:
            writer = csv.DictWriter(
                file,
                fieldnames=active_columns,
                delimiter=";",
                quoting=csv.QUOTE_ALL,
                extrasaction="ignore",
            )
            writer.writeheader()
            writer.writerows(output_rows)
    except PermissionError:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_path = os.path.join(OUTPUT_DIR, f"jobnesia_jobs_{timestamp}.csv")
        with open(output_path, "w", newline="", encoding="utf-8-sig") as file:
            writer = csv.DictWriter(
                file,
                fieldnames=active_columns,
                delimiter=";",
                quoting=csv.QUOTE_ALL,
                extrasaction="ignore",
            )
            writer.writeheader()
            writer.writerows(output_rows)
        print("CSV utama terkunci; disimpan dengan nama alternatif.")

    print("\\nCSV tersimpan:", output_path)
    print("Jumlah baris:", len(output_rows))
    print("Kolom yang dipertahankan:", ", ".join(active_columns))
    return output_path


def display_job_details(rows):
    print("\\n" + "=" * 70)
    print("RINGKASAN HASIL SCRAPING JOBNESIA")
    print("=" * 70)
    for index, row in enumerate(rows, start=1):
        print(f"{index}. {row.get('job_title', '')} | {row.get('company', '')}")
    print("\\nTOTAL LOWONGAN:", len(rows))


def main():
    print("\n=== JOBNESIA STANDARDIZED JOB PORTAL SCRAPER ===")
    print("Output:", OUTPUT_FILE)
    print("Maksimal halaman:", MAX_SEARCH_PAGES)
    print("Maksimal detail:", MAX_DETAIL_PAGES)
    print("Catatan: script hanya membuat CSV, tidak mengubah Neon DB.")

    all_links = {}
    for keyword in KEYWORDS:
        keyword_links = collect_all_job_links(keyword)
        for url, matched in keyword_links.items():
            all_links[url] = matched

    if not all_links:
        print("Tidak ada link lowongan ditemukan. CSV tidak ditimpa.")
        return

    selected = list(all_links.items())[:MAX_DETAIL_PAGES]
    rows = []

    for index, (job_url, matched_keyword) in enumerate(selected, start=1):
        print(f"\nMengambil detail {index}/{len(selected)}: {job_url}")
        try:
            row = extract_job_detail(job_url, matched_keyword)
            if row:
                rows.append(row)
        except Exception as error:
            print("Gagal mengambil detail:", error)

        if index < len(selected):
            time.sleep(REQUEST_DELAY)

    if not rows:
        print("Tidak ada detail berhasil diambil. CSV lama tidak ditimpa.")
        return

    output_path = save_results(rows)
    print("\n=== RINGKASAN ===")
    print("Link unik ditemukan:", len(all_links))
    print("Detail berhasil:", len(rows))



    print("File:", output_path)
    display_job_details(rows)


if __name__ == "__main__":
    main()
