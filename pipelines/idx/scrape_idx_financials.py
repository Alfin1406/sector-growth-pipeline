import io
import random
import re
import time
import warnings
from typing import Callable
from urllib.parse import quote, unquote

import pandas as pd
from curl_cffi import requests

warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")

IDX_REFERER_URL = (
    "https://www.idx.co.id/en/listed-companies/financial-statements-and-annual-report/"
)
IDX_API_URL = "https://www.idx.co.id/primary/ListedCompany/GetFinancialReport"

PERIODE_TO_KUARTAL = {
    "TW1": "Q1",
    "TW2": "Q2",
    "TW3": "Q3",
    "audit": "FY",
}

MULTIPLIER = {
    "Satuan Penuh / Full Amount": 1,
    "Ribuan / In Thousand": 1_000,
    "Jutaan / In Million": 1_000_000,
    "Miliaran / In Billion": 1_000_000_000,
}

METRIC_KEYS = [
    "Kas_CurrentYear",
    "Kas_PriorYear",
    "TotalAset_CurrentYear",
    "TotalAset_PriorYear",
    "TotalLiabilitas_CurrentYear",
    "TotalLiabilitas_PriorYear",
    "TotalEkuitas_CurrentYear",
    "TotalEkuitas_PriorYear",
]

# Fokus korporasi non-keuangan:
# - 1xxxxxx : Korporasi Umum (General)
# - 1xxxxxxm: Pertambangan & Energi (Mining)
# - 2xxxxxx : Properti, Real Estat & Konstruksi
# Sektor perbankan/asuransi/pembiayaan sengaja tidak dimasukkan karena struktur DER-nya berbeda.
GENERAL_INFO_SHEETS = ["1000000", "1000000m"]

BALANCE_SHEET_SHEETS = [
    "1210000",
    "1220000",
    "1210000m",
    "1220000m",
    "2210000",
    "2220000",
]

# Prioritaskan sheet Laba Rugi standar (13xxxxx), lalu tambang (13xxxxxm) & properti (23xxxxx)
PROFIT_LOSS_SHEETS = [
    "1321000",
    "1311000",
    "1322000",
    "1312000",
    "1321000m",
    "1311000m",
    "1322000m",
    "1312000m",
    "2321000",
    "2311000",
    "2322000",
    "2312000",
]

REVENUE_LABELS = [
    "Penjualan dan pendapatan usaha",
    "Pendapatan usaha",
    "Penjualan neto",
    "Penjualan bersih",
    "Pendapatan",
]

PROFIT_LABELS = [
    "Jumlah laba (rugi)",
    "Jumlah laba (rugi) dari operasi yang dilanjutkan",
    "Laba (rugi) periode berjalan",
    "Laba (rugi) tahun berjalan",
]

# Jangan hardcode User-Agent agar tetap cocok dengan profil TLS impersonate curl_cffi
API_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9,id;q=0.8",
    "Origin": "https://www.idx.co.id",
    "Referer": IDX_REFERER_URL,
}

EXCEL_HEADERS = {
    "Accept": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet, application/octet-stream, */*",
    "Accept-Language": "en-US,en;q=0.9,id;q=0.8",
    "Referer": IDX_REFERER_URL,
}


def _create_warm_session() -> requests.Session:
    """Buat session curl_cffi dengan profil Chrome terbaru dan warmup cookie ke halaman IDX."""
    for profile in ("chrome", "chrome131", "chrome124"):
        try:
            sess = requests.Session(impersonate=profile)
            sess.get(
                IDX_REFERER_URL,
                headers={
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Accept-Language": "en-US,en;q=0.9,id;q=0.8",
                },
                timeout=30,
            )
            return sess
        except Exception:
            continue
    return requests.Session(impersonate="chrome124")


def _build_clean_idx_url(file_path: str) -> str:
    clean_path = re.sub(r"/+", "/", unquote(file_path).replace("\\", "/"))
    if not clean_path.startswith("/"):
        clean_path = "/" + clean_path
    return f"https://www.idx.co.id{quote(clean_path, safe='/:-_.~()')}"


def fetch_financial_report_links(
    year: int = 2026,
    periode: str = "TW1",
    session: requests.Session | None = None,
) -> list[dict]:
    """Tahap 1 (in-memory): Ambil daftar URL Excel (.xlsx) laporan keuangan dari API IDX."""
    kuartal = PERIODE_TO_KUARTAL.get(periode, periode)
    params = {
        "periode": periode,
        "year": str(year),
        "indexFrom": 1,
        "pageSize": 2000,
        "reportType": "rdf",
        "kodeEmiten": "",
    }

    sess = session or _create_warm_session()
    print(f"[*] Mengambil daftar tautan Excel IDX ({year} - {periode}/{kuartal})...")

    resp = None
    for attempt in range(1, 4):
        resp = sess.get(
            IDX_API_URL,
            params=params,
            headers=API_HEADERS,
            timeout=30,
        )
        if resp.status_code == 200:
            break
        print(f"    [WARN] API IDX HTTP {resp.status_code}, retry {attempt}/3...")
        time.sleep(random.uniform(5.0, 9.0))
        if attempt < 3:
            sess = _create_warm_session()

    resp.raise_for_status()
    data = resp.json()
    results = data.get("Results", data.get("data", []))

    excel_links: list[dict] = []
    seen_emiten: set[str] = set()

    for item in results:
        kode = (item.get("KodeEmiten") or "").strip()
        if not kode or kode in seen_emiten:
            continue

        for att in item.get("Attachments", []):
            file_path = att.get("File_Path", "")
            if file_path.lower().endswith(".xlsx"):
                seen_emiten.add(kode)
                excel_links.append(
                    {
                        "KodeEmiten": kode,
                        "Tahun": int(year),
                        "Periode": kuartal,
                        "Excel_Link": _build_clean_idx_url(file_path),
                    }
                )
                break

    print(f"[*] Ditemukan {len(excel_links)} tautan Excel emiten unik.")
    return excel_links


def _to_float(val) -> float | None:
    if val is None or pd.isna(val):
        return None
    num = pd.to_numeric(val, errors="coerce")
    return None if pd.isna(num) else float(num)


def _extract_row_pair(df: pd.DataFrame, labels: list[str]) -> tuple[float | None, float | None]:
    if df.shape[1] < 3:
        return None, None
    col0 = df[0].astype(str).str.strip()
    for lbl in labels:
        matches = df[col0 == lbl]
        for _, r in matches.iterrows():
            cur = _to_float(r.iloc[1])
            pri = _to_float(r.iloc[2])
            if cur is not None or pri is not None:
                return cur, pri
    return None, None


def _extract_balance_sheet(xls: pd.ExcelFile) -> dict[str, float] | None:
    """Ekstrak 8 metrik Neraca dari sheet 12xxxxx (Umum/Tambang) atau 22xxxxx (Properti/Konstruksi)."""
    candidate_sheets = [s for s in BALANCE_SHEET_SHEETS if s in xls.sheet_names]
    for sheet in candidate_sheets:
        df_neraca = pd.read_excel(xls, sheet_name=sheet, header=None)
        kas_cur, kas_pri = _extract_row_pair(df_neraca, ["Kas dan setara kas"])
        aset_cur, aset_pri = _extract_row_pair(df_neraca, ["Jumlah aset", "Total aset"])
        liab_cur, liab_pri = _extract_row_pair(df_neraca, ["Jumlah liabilitas", "Total liabilitas"])
        ekui_cur, ekui_pri = _extract_row_pair(df_neraca, ["Jumlah ekuitas", "Total ekuitas"])

        raw_metrics = {
            "Kas_CurrentYear": kas_cur,
            "Kas_PriorYear": kas_pri,
            "TotalAset_CurrentYear": aset_cur,
            "TotalAset_PriorYear": aset_pri,
            "TotalLiabilitas_CurrentYear": liab_cur,
            "TotalLiabilitas_PriorYear": liab_pri,
            "TotalEkuitas_CurrentYear": ekui_cur,
            "TotalEkuitas_PriorYear": ekui_pri,
        }
        if all(raw_metrics[k] is not None for k in METRIC_KEYS):
            return raw_metrics
    return None


def _extract_profit_loss(
    xls: pd.ExcelFile,
) -> tuple[float | None, float | None, float | None, float | None]:
    """Ekstrak Revenue & Profit (current & prior) dari sheet Laba Rugi (13xxxxx, 13xxxxxm, 23xxxxx)."""
    candidate_sheets = [s for s in PROFIT_LOSS_SHEETS if s in xls.sheet_names]
    for s in xls.sheet_names:
        if s.startswith(("13", "23")) and s not in candidate_sheets:
            candidate_sheets.append(s)

    for sheet in candidate_sheets:
        df_pl = pd.read_excel(xls, sheet_name=sheet, header=None)
        rev_cur, rev_pri = _extract_row_pair(df_pl, REVENUE_LABELS)
        prof_cur, prof_pri = _extract_row_pair(df_pl, PROFIT_LABELS)
        if any(v is not None for v in (rev_cur, rev_pri, prof_cur, prof_pri)):
            return rev_cur, rev_pri, prof_cur, prof_pri

    return None, None, None, None


def parse_and_normalize_excel(
    content: bytes, kode: str, tahun: int, kuartal: str, url_excel: str
) -> dict | None:
    """Tahap 2 & 3 (in-memory): Ekstrak profil, Neraca & Laba Rugi (Umum/Tambang/Properti) lalu normalisasi."""
    if b"PK" not in content[:4]:
        return None

    xls = pd.ExcelFile(io.BytesIO(content), engine="openpyxl")
    umum_sheet = next((s for s in GENERAL_INFO_SHEETS if s in xls.sheet_names), None)
    if umum_sheet is None:
        return None

    raw_metrics = _extract_balance_sheet(xls)
    if raw_metrics is None:
        return None

    df_umum = pd.read_excel(xls, sheet_name=umum_sheet, header=None)
    col0_umum = df_umum[0].astype(str).str.strip()

    def get_umum(label: str):
        row = df_umum[col0_umum == label]
        return row.iloc[0, 1] if not row.empty else None

    pembulatan_row = df_umum[
        col0_umum.str.contains("pembulatan|rounding", na=False, case=False)
    ]
    pembulatan = pembulatan_row.iloc[0, 1] if not pembulatan_row.empty else None
    pengali = MULTIPLIER.get(str(pembulatan).strip(), 1)

    normalized_metrics = {k: v * pengali for k, v in raw_metrics.items()}

    rev_cur, rev_pri, prof_cur, prof_pri = _extract_profit_loss(xls)
    pl_metrics = {
        "Revenue_CurrentYear": rev_cur * pengali if rev_cur is not None else None,
        "Revenue_PriorYear": rev_pri * pengali if rev_pri is not None else None,
        "Profit_CurrentYear": prof_cur * pengali if prof_cur is not None else None,
        "Profit_PriorYear": prof_pri * pengali if prof_pri is not None else None,
    }

    return {
        "KodeEmiten": kode,
        "Nama_Entitas": get_umum("Nama entitas"),
        "Sektor": get_umum("Sektor"),
        "Subsektor": get_umum("Subsektor"),
        "Industri": get_umum("Industri"),
        "Subindustri": get_umum("Subindustri"),
        "Tanggal_Laporan": get_umum("Tanggal akhir periode berjalan"),
        "Tahun": tahun,
        "Periode": kuartal,
        "Mata_Uang": get_umum("Mata uang pelaporan"),
        **normalized_metrics,
        **pl_metrics,
        "Link_Sumber": url_excel,
    }


def scrape_idx_financials(
    year: int = 2026,
    periode: str = "TW1",
    existing_emiten: set[str] | None = None,
    limit: int | None = None,
    batch_size: int = 25,
    on_batch: Callable[[list[dict]], None] | None = None,
    prebuilt_links: list[dict] | None = None,
) -> list[dict]:
    """
    Menarik, mengekstrak, dan menormalisasi laporan keuangan IDX secara in-memory.
    Jika prebuilt_links diberikan (mis. dari link_sumber di DB), langsung unduh Excel tanpa memanggil API list.
    """
    existing_emiten = existing_emiten or set()
    session = _create_warm_session()

    if prebuilt_links is not None:
        all_links = prebuilt_links
        print(f"[*] Menggunakan {len(all_links)} tautan Excel dari database (skip API IDX).")
    else:
        all_links = fetch_financial_report_links(year=year, periode=periode, session=session)

    pending = [row for row in all_links if row["KodeEmiten"] not in existing_emiten]

    print(
        f"[*] Target pending: {len(pending)} emiten "
        f"({len(all_links) - len(pending)} dilewati karena sudah lengkap di DB)."
    )
    if limit is not None:
        pending = pending[:limit]
        print(f"[*] Mode dibatasi: memproses maksimal {len(pending)} emiten.")

    all_records: list[dict] = []
    batch_buffer: list[dict] = []

    for idx, row in enumerate(pending, start=1):
        kode = row["KodeEmiten"]
        url_excel = row["Excel_Link"]
        print(f"[{idx}/{len(pending)}] Memproses {kode}...")

        content = None
        for attempt in range(1, 4):
            try:
                time.sleep(random.uniform(3.5, 6.5))
                resp = session.get(
                    url_excel,
                    headers=EXCEL_HEADERS,
                    timeout=45,
                )
                if resp.status_code == 200 and b"PK" in resp.content[:4]:
                    content = resp.content
                    break
                if resp.status_code == 403:
                    print(f"    [WARN] {kode} 403 Cloudflare, refresh session & retry {attempt}/3...")
                    time.sleep(random.uniform(8.0, 12.0))
                    session = _create_warm_session()
                else:
                    print(f"    [WARN] {kode} HTTP {resp.status_code}, retry {attempt}/3...")
            except Exception as e:
                print(f"    [WARN] {kode} gagal koneksi: {e}")

        if not content:
            print(f"    [SKIP] {kode} gagal diunduh.")
            continue

        try:
            parsed = parse_and_normalize_excel(
                content=content,
                kode=kode,
                tahun=row["Tahun"],
                kuartal=row["Periode"],
                url_excel=url_excel,
            )
            if parsed is None:
                print(f"    [SKIP] {kode} sheet/metrik tidak lengkap.")
                continue

            all_records.append(parsed)
            batch_buffer.append(parsed)
            pl_status = "Rev/Prof OK" if parsed["Revenue_CurrentYear"] is not None else "Rev/Prof NULL"
            print(f"    [OK] {kode} ({parsed['Mata_Uang']}) bersih & ternormalisasi [{pl_status}].")

            if on_batch and len(batch_buffer) >= batch_size:
                on_batch(batch_buffer)
                batch_buffer = []
        except Exception as e:
            print(f"    [ERROR] {kode} gagal parsing Excel: {e}")

    if on_batch and batch_buffer:
        on_batch(batch_buffer)

    return all_records


if __name__ == "__main__":
    sample = scrape_idx_financials(year=2026, periode="TW1", limit=2)
    print(f"\nRingkasan tes -> berhasil ekstrak {len(sample)} emiten.")