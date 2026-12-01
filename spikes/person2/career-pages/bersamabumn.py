#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
BersamaBUMN Career Pages Scraper
Mengambil lowongan dari listing dan halaman detail.
Output CSV: tepat 15 kolom standar Career Pages.
"""

import csv
import json
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse, urldefrag

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://www.bersamabumn.com"
START_URL = f"{BASE_URL}/lowongan/"
PROJECT_ROOT = Path(__file__).resolve().parents[3]
OUTPUT_DIR = PROJECT_ROOT / "raw_data" / "careerpages"
OUTPUT_FILE = OUTPUT_DIR / "bersamabumn_jobs.csv"

REQUEST_DELAY = 1.0
TIMEOUT = 30
MAX_LISTING_PAGES = 100

CSV_FIELDS = [
    "job_title", "company", "sector", "location", "date_posted",
    "deadline", "employment_type", "education", "experience", "category",
    "description", "job_url", "source", "status", "scraped_at",
]
MISSING_TEXT = "Lowongan perusahaan tidak menampilkan"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
}
session = requests.Session()
session.headers.update(HEADERS)


def clean(value):
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def value_or_missing(value):
    return clean(value) or MISSING_TEXT


def fetch_soup(url):
    try:
        response = session.get(url, timeout=TIMEOUT)
        response.raise_for_status()
        return BeautifulSoup(response.text, "html.parser")
    except requests.RequestException as exc:
        print(f"[ERROR] {url}: {exc}")
        return None


def canonical_url(url):
    url, _ = urldefrag(url)
    parsed = urlparse(url)
    return parsed._replace(query="", fragment="").geturl().rstrip("/") + "/"


def is_listing_page(url):
    path = urlparse(url).path.rstrip("/")
    return path == "/lowongan" or bool(re.search(r"^/lowongan/page/\d+$", path))


def is_job_detail_url(url):
    parsed = urlparse(url)
    if not parsed.netloc.endswith("bersamabumn.com"):
        return False
    path = parsed.path.rstrip("/")
    if not path.startswith("/lowongan/") or is_listing_page(url):
        return False
    excluded = ("/posisi/", "/lokasi/", "/status/", "/pendidikan/", "/page/")
    if any(part in path + "/" for part in excluded):
        return False
    return len([part for part in path.split("/") if part]) >= 2


def listing_links(soup):
    found = set()
    for a in soup.select("a[href]"):
        href = canonical_url(urljoin(BASE_URL, a.get("href", "")))
        if is_job_detail_url(href):
            found.add(href)
    return found


def pagination_links(soup, current_url):
    pages = set()
    # Link rel=next / tombol next
    for a in soup.select('a[rel~="next"], a.next, .next a, a[aria-label*="Next"]'):
        href = a.get("href")
        if href:
            pages.add(canonical_url(urljoin(current_url, href)))

    # Ambil semua nomor halaman pagination yang benar-benar ditemukan di HTML
    for a in soup.select("a[href]"):
        href = canonical_url(urljoin(current_url, a.get("href", "")))
        if is_listing_page(href):
            pages.add(href)

    return {u for u in pages if is_listing_page(u)}


def crawl_listing():
    queue = [START_URL]
    visited = set()
    all_jobs = set()

    print("\n========== CRAWL LISTING ==========")
    while queue and len(visited) < MAX_LISTING_PAGES:
        current = queue.pop(0)
        current = canonical_url(current)
        if current in visited:
            continue
        visited.add(current)

        print(f"\n[LISTING {len(visited)}] {current}")
        soup = fetch_soup(current)
        if soup is None:
            continue

        links = listing_links(soup)
        before = len(all_jobs)
        all_jobs.update(links)
        print(f"Link detail di halaman : {len(links)}")
        print(f"Link detail baru      : {len(all_jobs) - before}")
        print(f"Total URL unik        : {len(all_jobs)}")

        for next_page in sorted(pagination_links(soup, current)):
            if next_page not in visited and next_page not in queue:
                queue.append(next_page)

        time.sleep(REQUEST_DELAY)

    if queue:
        print(f"[WARNING] Batas {MAX_LISTING_PAGES} halaman tercapai; masih ada {len(queue)} halaman dalam antrean.")
    print(f"\nTotal halaman listing dikunjungi: {len(visited)}")
    print(f"Total URL detail unik: {len(all_jobs)}")
    return sorted(all_jobs)


def walk_jsonld(value):
    if isinstance(value, list):
        for item in value:
            yield from walk_jsonld(item)
    elif isinstance(value, dict):
        yield value
        if "@graph" in value:
            yield from walk_jsonld(value["@graph"])


def extract_jobposting(soup):
    jobs = []
    for script in soup.select('script[type="application/ld+json"]'):
        raw = script.string or script.get_text()
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            continue
        for obj in walk_jsonld(data):
            types = obj.get("@type", [])
            if isinstance(types, str):
                types = [types]
            if "JobPosting" in types:
                jobs.append(obj)
    return jobs


def get_name(value):
    if isinstance(value, str):
        return clean(value)
    if isinstance(value, dict):
        return clean(value.get("name") or value.get("value") or value.get("description"))
    if isinstance(value, list):
        return "; ".join(filter(None, (get_name(x) for x in value)))
    return ""


def clean_html(value):
    if not value:
        return ""
    soup = BeautifulSoup(str(value), "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    return clean(soup.get_text(" ", strip=True))


def get_location(job):
    locations = job.get("jobLocation", [])
    if isinstance(locations, dict):
        locations = [locations]
    output = []
    for loc in locations or []:
        if not isinstance(loc, dict):
            continue
        address = loc.get("address", {})
        if isinstance(address, str):
            output.append(address)
        elif isinstance(address, dict):
            parts = [
                address.get("streetAddress"), address.get("addressLocality"),
                address.get("addressRegion"), get_name(address.get("addressCountry")),
            ]
            output.append(", ".join(clean(x) for x in parts if x))
    return "; ".join(dict.fromkeys(x for x in output if x))


def status_from_page(text):
    t = clean(text).lower()
    closed = (
        "lowongan ditutup", "lamaran ditutup", "pendaftaran ditutup",
        "sudah ditutup", "tidak menerima lamaran", "lowongan berakhir",
        "expired", "closed", "position closed", "application closed",
        "no longer accepting applications", "tidak aktif", "nonaktif",
    )
    opened = (
        "lowongan aktif", "lamaran dibuka", "pendaftaran dibuka",
        "masih dibuka", "apply now", "open for application",
        "accepting applications",
    )
    if any(term in t for term in closed):
        return "CLOSED"
    # Hindari kata "open" umum yang bisa muncul dalam konteks lain.
    if any(term in t for term in opened):
        return "OPEN"
    return "UNKNOWN"


def first_text(soup, selectors):
    for selector in selectors:
        node = soup.select_one(selector)
        if node:
            text = clean(node.get_text(" ", strip=True))
            if text:
                return text
    return ""


def fallback_extract(soup, page_url):
    # Fallback untuk halaman yang tidak menyediakan JSON-LD JobPosting.
    title = first_text(soup, [
        "h1.entry-title", "h1.post-title", "article h1", "main h1", "h1"
    ])
    company = first_text(soup, [
        ".company-name", ".job-company", ".entry-meta .company",
        '[itemprop="hiringOrganization"]', ".post-meta"
    ])
    description_node = (
        soup.select_one(".entry-content") or soup.select_one("article")
        or soup.select_one("main")
    )
    description = clean(description_node.get_text(" ", strip=True)) if description_node else ""

    # Ambil informasi sederhana dari label yang tampil di halaman.
    page_text = clean(soup.get_text(" ", strip=True))
    def after_label(labels):
        for label in labels:
            match = re.search(rf"{label}\s*[:\-]\s*([^|•\n\r]+)", page_text, re.I)
            if match:
                return clean(match.group(1))
        return ""

    return {
        "job_title": title,
        "company": company,
        "sector": "",
        "location": after_label(["Lokasi", "Penempatan", "Location"]),
        "date_posted": after_label(["Tanggal Posting", "Diposting", "Date Posted"]),
        "deadline": after_label(["Deadline", "Batas Lamaran", "Tanggal Penutupan"]),
        "employment_type": after_label(["Tipe Pekerjaan", "Jenis Pekerjaan", "Employment Type"]),
        "education": after_label(["Pendidikan", "Minimal Pendidikan"]),
        "experience": after_label(["Pengalaman", "Pengalaman Kerja"]),
        "category": "",
        "description": description,
        "job_url": page_url,
        "source": "BersamaBUMN",
        "status": status_from_page(page_text),
        "scraped_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def normalize_jsonld(job, page_url, page_status):
    org = job.get("hiringOrganization", {})
    if not isinstance(org, dict):
        org = {}
    url = job.get("url") or page_url
    if isinstance(url, list):
        url = url[0] if url else page_url
    url = urljoin(BASE_URL, str(url))

    education = job.get("educationRequirements")
    if isinstance(education, dict):
        education = education.get("credentialCategory") or education.get("name") or education.get("description")
    experience = job.get("experienceRequirements")
    if isinstance(experience, dict):
        months = experience.get("monthsOfExperience")
        if months is not None:
            try:
                years = float(months) / 12
                experience = f"{years:g} tahun"
            except (TypeError, ValueError):
                experience = experience.get("description") or months
        else:
            experience = experience.get("description", "")

    return {
        "job_title": clean(job.get("title")),
        "company": get_name(org),
        "sector": get_name(job.get("industry") or job.get("sector")),
        "location": get_location(job),
        "date_posted": clean(job.get("datePosted")),
        "deadline": clean(job.get("validThrough")),
        "employment_type": get_name(job.get("employmentType")),
        "education": get_name(education),
        "experience": get_name(experience),
        "category": get_name(job.get("occupationalCategory")),
        "description": clean_html(job.get("description")),
        "job_url": url,
        "source": "BersamaBUMN",
        "status": page_status,
        "scraped_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def scrape_details(urls):
    rows_by_url = {}
    failed = 0
    no_title = 0

    print("\n========== SCRAPE DETAIL ==========")
    for i, url in enumerate(urls, start=1):
        print(f"\n[DETAIL {i}/{len(urls)}] {url}")
        soup = fetch_soup(url)
        if soup is None:
            failed += 1
            continue

        page_text = soup.get_text(" ", strip=True)
        page_status = status_from_page(page_text)
        jobs = extract_jobposting(soup)

        if jobs:
            candidates = [normalize_jsonld(job, url, page_status) for job in jobs]
            print(f"JSON-LD JobPosting: {len(jobs)}")
        else:
            candidates = [fallback_extract(soup, url)]
            print("JSON-LD tidak ada; memakai ekstraksi HTML")

        saved = 0
        for row in candidates:
            row["job_url"] = canonical_url(row.get("job_url") or url)
            row["job_title"] = clean(row.get("job_title"))
            if not row["job_title"]:
                no_title += 1
                continue

            # Isi field kosong dengan marker, tanpa mengubah struktur 15 kolom.
            for field in CSV_FIELDS:
                if field not in row:
                    row[field] = ""
                row[field] = clean(row[field])
            for field in CSV_FIELDS:
                if not row[field]:
                    row[field] = MISSING_TEXT

            rows_by_url[row["job_url"].lower()] = {f: row[f] for f in CSV_FIELDS}
            saved += 1

        print(f"Baris disimpan dari halaman: {saved}")
        time.sleep(REQUEST_DELAY)

    print(f"\nDetail gagal diakses : {failed}")
    print(f"Detail tanpa judul   : {no_title}")
    print(f"Total lowongan unik  : {len(rows_by_url)}")
    return list(rows_by_url.values())


def save_csv(rows):
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    with OUTPUT_FILE.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    print(f"\nCSV tersimpan: {OUTPUT_FILE.resolve()}")


def main():
    print("=" * 72)
    print("BERSAMABUMN SCRAPER - STANDARD 15 COLUMNS")
    print("=" * 72)
    print(f"URL listing : {START_URL}")
    print(f"Output      : {OUTPUT_FILE}")
    print(f"Kolom CSV   : {len(CSV_FIELDS)}")

    urls = crawl_listing()
    if not urls:
        print("[STOP] Tidak ada URL detail ditemukan. CSV lama tidak ditimpa.")
        return

    rows = scrape_details(urls)
    if not rows:
        print("[STOP] Tidak ada detail valid. CSV lama tidak ditimpa.")
        return

    rows.sort(key=lambda x: x.get("date_posted", ""), reverse=True)
    save_csv(rows)

    print("\n========== RINGKASAN ==========")
    print(f"URL detail ditemukan : {len(urls)}")
    print(f"Lowongan tersimpan   : {len(rows)}")
    print(f"Jumlah kolom         : {len(CSV_FIELDS)}")
    for status in ("OPEN", "CLOSED", "UNKNOWN"):
        print(f"{status:10}: {sum(r['status'] == status for r in rows)}")
    print("\nPastikan total lowongan dibandingkan dengan listing website pada waktu scraping.")


if __name__ == "__main__":
    main()
