from __future__ import annotations
import hashlib, hmac, json, os, uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from typing import Any

import pandas as pd
import streamlit as st

from config import APP_NAME, APP_VERSION, DEFAULT_GEMINI_MODEL, DEFAULT_RULES, OCCUPANCY_DEFAULTS, DECISION_STATUSES, LIFECYCLE_STATUSES, PROJECT_STAGES, GOOGLE_SHEETS_CACHE_TTL
from core.utils import idr, pct, safe_json, parse_json, new_id, iso_now, to_float
from core.underwriting import run_underwriting
from core.liquidity import compute_liquidity
from core.lifecycle import actual_project_summary, mark_property_won
from core.project_ledger import summarize_project_ledger
from core.project_alerts import assess_project_alerts
from core.dashboard import build_dashboard_view
from core.renovation_schedule import estimate_renovation_duration
from core.project_progress import budget_payload, calculate_project_work_progress
from core.auction_dates import apply_extracted_auction_dates, derive_payment_deadline, partition_properties_by_auction_date, property_auction_date
from core.decision_engine import bid_reference_status
from core.location_intelligence import extract_owner_location_intelligence
from core.auction_outcomes import OUTCOME_STATUSES, PRICE_TYPES, SOURCE_GRADES, build_auction_outcome_record, implied_discount_vs_limit
from core.project_budget_seed import build_opening_budget_from_analysis
from core.ledger_transactions import reconcile_budget_payment_change
from core.project_form_options import ACTUAL_CATEGORIES, BUDGET_CATEGORIES, subcategory_options, scope_options
from core.onboarding import build_project_onboarding_records
from core.market_engine import assess_comparables
from core.form_state import form_state_from_input_data, build_form_state_snapshot
from core.intake_archive import build_initial_analysis_intake_record
from core.property_identity import build_auction_event_id, find_property_identity_matches
from core.editor_normalization import (
    COMPARABLE_EDITOR_COLUMNS, RISK_EDITOR_COLUMNS, RENOVATION_EDITOR_COLUMNS,
    normalize_comparable_editor_frame, normalize_risk_editor_frame, normalize_renovation_editor_frame,
)
from core.analysis_workflow import analysis_step1_missing, count_valid_comparables, persist_analysis_step_state, restore_analysis_step_state
from core.review_state import sync_review_confirmation
from core.user_boq import parse_user_boq_table
from core.renovation_engine import CATEGORIES as RENOVATION_CATEGORIES, rab_item_is_in_scope, infer_renovation_category, summarize_rab_totals, rab_row_subtotals, summarize_rab_scope_totals
from core.calculator import calculate_project
from core.feasibility import build_feasibility_scenarios
from services.gemini_parser import extract_auction_document, parse_comparable_narrative, review_investment, review_portfolio, estimate_renovation_rab, assess_market_with_ai, build_ai_feasibility_brief, file_sha256
from services.comparable_importer import parse_comparable_paste
from services.initial_analysis_parser import parse_initial_analysis_report, PARSER_SCHEMA_VERSION, initial_analysis_cache_key, has_chatgpt_structured_payload
from core.renovation_reference_rates import apply_owner_verified_reference_rates
from core.initial_analysis_mapping import build_initial_analysis_patch, apply_initial_analysis_patch
from storage.gsheets_db import GoogleSheetsDB, SCHEMA
from storage.drive_storage import upload_file_to_drive
from core.renovation_pricing import PRICE_CATALOG_VERSION, PRICE_CATALOG_BASIS, PRICE_CATALOG_REFERENCES, PRICE_CATALOG_ANCHORS
from reports.report_builder import build_analysis_markdown, build_analysis_docx, build_analysis_pdf, property_filename
from reports.portfolio_context import build_portfolio_report_context

st.set_page_config(page_title=APP_NAME, page_icon="🏠", layout="wide", initial_sidebar_state="expanded")

def jakarta_today() -> date:
    """Return local business date independent of the Streamlit server timezone."""
    return datetime.now(ZoneInfo("Asia/Jakarta")).date()


def as_date(value: Any, fallback: date | None = None) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value or "")[:10])
    except (TypeError, ValueError):
        return fallback or date.today()


def _mark_date_picker_edited(state_key: str) -> None:
    st.session_state[f"{state_key}_user_edited"] = True


def prefilled_editable_date_picker(label: str, value: Any, key: str, *, help_text: str = "") -> str:
    """Date picker prefilled from source documents, without a redundant checkbox.

    When the source date is unavailable, today's date is only a visual starting
    point and is NOT persisted until the user changes the date.
    """
    existing = str(value or "").strip()
    widget_key = f"{key}_picker"
    edited_key = f"{key}_user_edited"
    if widget_key not in st.session_state:
        st.session_state[widget_key] = as_date(existing) if existing else jakarta_today()
        st.session_state[edited_key] = False
    selected = st.date_input(
        label, key=widget_key, on_change=_mark_date_picker_edited, args=(key,), help=help_text or None
    )
    if existing or bool(st.session_state.get(edited_key)):
        return selected.isoformat() if isinstance(selected, (date, datetime)) else ""
    return ""


def optional_date_picker(label: str, value: Any, key: str) -> str:
    """Render an optional date picker; blank remains genuinely blank."""
    widget_key = f"{key}_optional_picker"
    parsed = as_date(value) if value not in (None, "") else None
    if widget_key not in st.session_state:
        st.session_state[widget_key] = parsed
    selected = st.date_input(label, value=st.session_state.get(widget_key), key=widget_key, format="DD/MM/YYYY")
    return selected.isoformat() if isinstance(selected, (date, datetime)) else ""

st.markdown("""
<style>
:root{--pfms-ink:#172B4D;--pfms-muted:#667085;--pfms-line:#E5EAF0;--pfms-brand:#0F766E;--pfms-soft:#F5F8FA}
.block-container{max-width:1480px;padding-top:1.05rem;padding-bottom:3rem}
[data-testid="stMetric"]{background:#F7FAFC;border:1px solid #E5EAF0;padding:.8rem 1rem;border-radius:14px;min-height:112px}
[data-testid="stMetricLabel"]{color:#526174;font-weight:600}
[data-testid="stMetricValue"]{color:var(--pfms-ink)}
.hero{padding:1.35rem 1.5rem;border:1px solid #DCE8E7;border-radius:18px;background:linear-gradient(115deg,#F0F8F7,#F7FAFC);margin-bottom:1rem}
.hero h1,.hero h2{color:var(--pfms-ink);margin-bottom:.3rem}
.hero p{color:#526174;margin-bottom:0}
.small-muted{font-size:.85rem;color:var(--pfms-muted)}
.stTabs [data-baseweb="tab-list"]{gap:8px;border-bottom:1px solid var(--pfms-line)}
.stTabs [data-baseweb="tab"]{height:48px;padding:0 14px;border-radius:10px 10px 0 0;font-weight:600}
div.stButton>button,div.stDownloadButton>button{border-radius:10px;min-height:2.55rem;font-weight:600}
div[data-testid="stDataFrame"]{border:1px solid var(--pfms-line);border-radius:12px;overflow:hidden}
div[data-testid="stExpander"]{border:1px solid var(--pfms-line);border-radius:12px}
[data-testid="stAlert"]{border-radius:12px}
section[data-testid="stSidebar"] {
    border-right: 1px solid rgba(255, 255, 255, 0.12);
    background: linear-gradient(160deg, #10243E 0%, #173B5B 62%, #0F766E 100%) !important;
}
section[data-testid="stSidebar"] [data-testid="stRadio"] label {
    padding: .32rem .45rem;
    border-radius: 8px;
    font-weight: 550;
    transition: background-color 0.2s ease;
}
.kayna-sidebar-brand {
    padding: 1rem .9rem;
    border-radius: 14px;
    background: rgba(255, 255, 255, 0.08);
    border: 1px solid rgba(255, 255, 255, 0.16);
    backdrop-filter: blur(8px);
    color: #FFF;
    margin: .15rem 0 .8rem;
    box-shadow: 0 8px 22px rgba(10, 22, 38, 0.18);
}
.kayna-sidebar-brand .kp-mark{display:inline-flex;align-items:center;justify-content:center;width:34px;height:34px;border:1px solid rgba(255,255,255,.45);border-radius:9px;font-weight:850;letter-spacing:.04em;margin-bottom:.6rem}
.kayna-sidebar-brand strong{display:block;color:#FFF;font-size:.92rem;letter-spacing:.035em;line-height:1.35}
.kayna-sidebar-brand small{display:block;color:#D9E5EF;margin-top:.35rem;font-size:.69rem;letter-spacing:.08em}
.kayna-pagebar{display:flex;align-items:center;justify-content:space-between;gap:.75rem;padding:.48rem .8rem;margin:0 0 .9rem;border:1px solid #E2E8F0;border-radius:10px;background:#FFFFFF;color:#526174;font-size:.76rem}
.kayna-pagebar b{color:#172B4D;letter-spacing:.08em}
.kayna-pagebar span:last-child{font-weight:650;color:#0F766E}
.kayna-dashboard-hero{position:relative;overflow:hidden;padding:2rem 2.15rem;border-radius:22px;margin:.15rem 0 1.1rem;background:linear-gradient(118deg,#10243E 0%,#173B5B 58%,#0F766E 100%);box-shadow:0 12px 30px rgba(16,36,62,.14);color:#FFFFFF}
.kayna-dashboard-hero:after{content:"";position:absolute;right:-56px;top:-110px;width:290px;height:290px;border:1px solid rgba(255,255,255,.13);border-radius:50%;box-shadow:0 0 0 34px rgba(255,255,255,.035),0 0 0 70px rgba(255,255,255,.025)}
.kayna-kicker{font-size:.76rem;letter-spacing:.19em;font-weight:800;color:#B9D8D5;margin-bottom:.65rem}
.kayna-dashboard-hero h1{font-size:2.05rem;line-height:1.15;color:#FFFFFF;margin:0 0 .45rem;font-weight:800}
.kayna-dashboard-hero p{font-size:.98rem;color:#D7E4EF;margin:0 0 .95rem;letter-spacing:.02em}
.kayna-hero-foot{font-size:.88rem;color:#F2F7FA;max-width:780px;line-height:1.55}
.kayna-summary-strip{display:flex;flex-wrap:wrap;gap:1.3rem;padding:.85rem 1rem;border:1px solid #DFE7EF;border-radius:13px;background:#F6F8FB;color:#334155;margin:.35rem 0 1.25rem;font-size:.86rem}
.kayna-summary-strip b{color:#172B4D}
</style>
""", unsafe_allow_html=True)

# ------------------------- Common helpers / access -------------------------
def secret(key: str, default: Any = "") -> Any:
    try:
        v = st.secrets.get(key, default)
        return default if v is None else v
    except Exception:
        return os.getenv(key, default)

APP_PASSWORD = str(secret("APP_PASSWORD", "") or "")
if APP_PASSWORD:
    if not st.session_state.get("authenticated", False):
        st.markdown(f"<div class='hero'><h2>🏠 {APP_NAME}</h2><p>Investment underwriting dan pengelolaan aset properti lelang.</p></div>", unsafe_allow_html=True)
        with st.form("login"):
            pw = st.text_input("Password aplikasi", type="password")
            submit = st.form_submit_button("Masuk", use_container_width=True)
        if submit:
            if hmac.compare_digest(pw, APP_PASSWORD): st.session_state.authenticated = True; st.rerun()
            else: st.error("Password tidak sesuai.")
        st.stop()
else:
    st.error("Aplikasi dikunci karena APP_PASSWORD belum dikonfigurasi. Tambahkan APP_PASSWORD di Streamlit Secrets sebelum melanjutkan.")
    st.stop()


def fmt_date(value: Any) -> str:
    if not value: return "—"
    return str(value)[:10]


def safe_int(v: Any, default: int = 0) -> int:
    try: return int(float(v)) if v not in (None, "") else default
    except (TypeError, ValueError): return default


def record_payload(row: dict[str, Any]) -> dict[str, Any]:
    return row.get("payload") if isinstance(row.get("payload"), dict) else parse_json(row.get("payload_json"), {})


def _optional_auction_date(value: Any) -> date | None:
    """Parse an auction date without silently replacing a missing date with today."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = str(value or "").strip()
    if not raw:
        return None
    for candidate in (raw[:10], raw):
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
            try:
                return datetime.strptime(candidate, fmt).date()
            except (TypeError, ValueError):
                continue
    return None


def calculate_recommendation_score(
    result: dict[str, Any],
    decision_status: str,
    rules: dict[str, Any],
    liquidity: dict[str, Any],
) -> dict[str, Any]:
    """Create a transparent 0-100 prioritisation score; it is not a profit probability."""
    at_limit = result.get("at_limit") or {}
    market = result.get("market") or {}

    minimum_roi = to_float(rules.get("minimum_roi_pct"), 20.0)
    target_roi = to_float(rules.get("mid_roi_pct"), 30.0)
    minimum_profit = max(0.0, to_float(rules.get("minimum_net_profit"), 50_000_000.0))
    target_days = max(1.0, to_float(rules.get("target_holding_days"), 90.0))
    maximum_days = max(target_days, to_float(rules.get("conditional_maximum_holding_days", 365.0)))

    roi = to_float(at_limit.get("roi_pct"), -999.0)
    profit = to_float(at_limit.get("net_profit"), -1.0)
    cash_need = to_float(at_limit.get("cash_requirement_including_reserve"), -1.0)
    cash_available = max(0.0, to_float(liquidity.get("cash_available_for_new_project")))
    cash_confirmed = bool(liquidity.get("cash_confirmed", False))
    holding_days = to_float(at_limit.get("projected_holding_days"), -1.0)

    def clamp(value: float, lower: float = 0.0, upper: float = 1.0) -> float:
        return max(lower, min(upper, value))

    # 25 points: reward ROI from the Kayna minimum hurdle toward the target;
    # an ROI at the minimum earns half credit and performance above target is not capped negatively.
    if roi < minimum_roi:
        roi_score = 0.0
    elif target_roi > minimum_roi:
        roi_progress = clamp((roi - minimum_roi) / (target_roi - minimum_roi))
        roi_score = 25.0 * (0.5 + 0.5 * roi_progress)
    else:
        roi_score = 25.0 if roi >= minimum_roi else 0.0

    # 15 points: profit is measured against the minimum and up to twice that threshold.
    if minimum_profit > 0:
        profit_score = 15.0 * clamp(profit / (2.0 * minimum_profit))
    else:
        profit_score = 15.0 if profit > 0 else 0.0

    # 20 points: the cash position must be confirmed; full credit requires a 25% buffer.
    if cash_confirmed and cash_need > 0:
        liquidity_coverage = cash_available / cash_need
        liquidity_score = 20.0 * clamp(liquidity_coverage / 1.25)
    else:
        liquidity_coverage = None
        liquidity_score = 0.0

    # 20 points: the underwriting gate remains authoritative.
    decision_score = 20.0 if decision_status == "GO" else 12.0 if decision_status == "CONDITIONAL GO" else 0.0

    # 10 points: use the market-evidence confidence already produced by underwriting.
    confidence = to_float(market.get("confidence"), -1.0)
    if confidence < 0:
        go_grade_count = max(0.0, to_float(market.get("go_grade_count")))
        confidence = min(100.0, go_grade_count / 5.0 * 100.0)
    evidence_score = 10.0 * clamp(confidence / 100.0)

    # 10 points: ideal at/below target holding days, tapering to zero at the maximum.
    if 0 < holding_days <= target_days:
        holding_score = 10.0
    elif target_days < holding_days <= maximum_days and maximum_days > target_days:
        holding_score = 10.0 * clamp((maximum_days - holding_days) / (maximum_days - target_days))
    else:
        holding_score = 0.0

    components = {
        "ROI terhadap minimum/target (25)": round(roi_score, 2),
        "Profit bersih pada limit (15)": round(profit_score, 2),
        "Kecukupan kas (20)": round(liquidity_score, 2),
        "Status underwriting (20)": round(decision_score, 2),
        "Kualitas bukti pasar (10)": round(evidence_score, 2),
        "Durasi proyek (10)": round(holding_score, 2),
    }
    total = round(sum(components.values()), 2)
    return {
        "score": total,
        "components": components,
        "cash_coverage_pct": round(liquidity_coverage * 100.0, 1) if liquidity_coverage is not None else None,
        "market_confidence_pct": round(confidence, 1),
    }


def budget_actual_table(estimate: dict[str, Any], actual_rows: list[dict[str, Any]]) -> pd.DataFrame:
    actual = {}
    for row in actual_rows:
        key = str(row.get("category", "Lainnya")).strip().lower()
        actual[key] = actual.get(key, 0.0) + to_float(row.get("amount"))
    acquisition_actual = sum(actual.get(k, 0.0) for k in ["pelunasan/akuisisi", "bea lelang", "bphtb", "bpn/legal", "bpn/legalitas"])
    renovation_actual = actual.get("renovasi", 0.0)
    holding_actual = actual.get("holding", 0.0)
    marketing_actual = actual.get("marketing", 0.0) + actual.get("lainnya", 0.0)
    possession_actual = actual.get("penguasaan/kerahiman", 0.0)
    selling_actual = sum(actual.get(k, 0.0) for k in ["selling", "penjualan", "biaya penjualan", "pajak penjualan", "komisi agen"])
    rows = [
        {"Kategori": "Acquisition + BPN/Legal", "Anggaran": to_float(estimate.get("acquisition_cost")), "Aktual": acquisition_actual},
        {"Kategori": "Possession / Kerahiman", "Anggaran": to_float(estimate.get("possession_cost")), "Aktual": possession_actual},
        {"Kategori": "Renovation + Contingency + Hidden Reserve", "Anggaran": to_float(estimate.get("renovation_cost")) + to_float(estimate.get("renovation_contingency")) + to_float(estimate.get("hidden_condition_reserve")), "Aktual": renovation_actual},
        {"Kategori": "Holding", "Anggaran": to_float(estimate.get("holding_cost")), "Aktual": holding_actual},
        {"Kategori": "Marketing + Lainnya", "Anggaran": to_float(estimate.get("other_presale_cost")), "Aktual": marketing_actual},
        {"Kategori": "Selling", "Anggaran": to_float(estimate.get("selling_cost")), "Aktual": selling_actual},
    ]
    for row in rows:
        row["Varians (Aktual - Anggaran)"] = row["Aktual"] - row["Anggaran"]
    return pd.DataFrame(rows)

# Guided risk library: defaults are conservative planning placeholders, not official tariffs.
RISK_PRESETS = {
    "Penghuni belum bersedia mengosongkan objek": {"category":"Penguasaan", "risk_description":"Penghuni belum bersedia mengosongkan objek", "probability_1_5":4, "impact_1_5":5, "cost_reserve":100_000_000, "critical":True, "mitigation":"Verifikasi penghuni dan dasar penguasaan; negosiasi sukarela terdokumentasi; konsultasi bantuan hukum sebelum bidding.", "status":"Open"},
    "Dokumen/identitas objek belum cocok": {"category":"Legalitas", "risk_description":"Dokumen atau identitas fisik objek belum cocok dengan pengumuman/sertifikat", "probability_1_5":3, "impact_1_5":5, "cost_reserve":25_000_000, "critical":True, "mitigation":"Cocokkan alamat, nomor hak, luas, peta bidang dan objek fisik; minta klarifikasi tertulis sebelum bidding.", "status":"Open"},
    "Potensi sengketa atau klaim pihak ketiga": {"category":"Legalitas", "risk_description":"Potensi sengketa, sita lain, atau klaim pihak ketiga belum terselesaikan", "probability_1_5":2, "impact_1_5":5, "cost_reserve":50_000_000, "critical":True, "mitigation":"Telusuri dokumen dan status hak; konsultasi hukum independen; jangan bidding selama klaim material belum jelas.", "status":"Open"},
    "Interior belum diperiksa": {"category":"Fisik/Renovasi", "risk_description":"Interior belum diperiksa sehingga kerusakan tersembunyi belum diketahui", "probability_1_5":4, "impact_1_5":4, "cost_reserve":30_000_000, "critical":False, "mitigation":"Lakukan inspeksi interior dan dokumentasikan atap, plafon, lantai, kamar mandi, listrik, air serta indikasi rembes.", "status":"Open"},
    "Indikasi kebocoran/kerusakan atap": {"category":"Fisik/Renovasi", "risk_description":"Terdapat indikasi kebocoran atau kerusakan atap/talang", "probability_1_5":3, "impact_1_5":4, "cost_reserve":20_000_000, "critical":False, "mitigation":"Inspeksi saat/ setelah hujan; cek genteng, nok, talang, rangka dan plafon; minta penawaran tukang.", "status":"Open"},
    "Indikasi masalah struktur": {"category":"Fisik/Renovasi", "risk_description":"Terdapat retak/indikasi masalah struktur yang perlu diperiksa tenaga kompeten", "probability_1_5":2, "impact_1_5":5, "cost_reserve":40_000_000, "critical":True, "mitigation":"Minta pemeriksaan teknis; jangan menyimpulkan struktur aman hanya dari foto; tahan keputusan sampai temuan dinilai.", "status":"Open"},
    "Banjir/genangan lingkungan": {"category":"Lingkungan", "risk_description":"Riwayat banjir atau genangan di lingkungan belum terverifikasi", "probability_1_5":3, "impact_1_5":4, "cost_reserve":20_000_000, "critical":False, "mitigation":"Tanya RT/tetangga; cek elevasi, drainase, bekas genangan dan riwayat hujan.", "status":"Open"},
    "Akses jalan/parkir membatasi pembeli": {"category":"Pasar/Lokasi", "risk_description":"Akses jalan atau parkir membatasi segmen calon pembeli", "probability_1_5":3, "impact_1_5":3, "cost_reserve":5_000_000, "critical":False, "mitigation":"Ukur lebar jalan dan uji akses kendaraan; sesuaikan comparable serta strategi/harga jual.", "status":"Open"},
    "Biaya renovasi berpotensi membengkak": {"category":"Fisik/Renovasi", "risk_description":"RAB masih indikatif dan berpotensi membengkak setelah pekerjaan dibuka", "probability_1_5":4, "impact_1_5":4, "cost_reserve":20_000_000, "critical":False, "mitigation":"Rinci volume pekerjaan; minta minimal dua penawaran; gunakan contingency terpisah dan approval sebelum pekerjaan tambah.", "status":"Open"},
    "Keterlambatan legalitas/penguasaan": {"category":"Waktu/Holding", "risk_description":"Pengurusan legalitas atau penguasaan berpotensi lebih lama dari rencana", "probability_1_5":3, "impact_1_5":4, "cost_reserve":15_000_000, "critical":False, "mitigation":"Buat checklist dokumen dan milestone; sediakan jadwal buffer; hitung ulang holding cost jika terlambat.", "status":"Open"},
    "Harga pasar/comparable kurang kuat": {"category":"Pasar/Likuiditas", "risk_description":"Comparable belum cukup setara atau harga masih berupa asking price", "probability_1_5":4, "impact_1_5":4, "cost_reserve":0, "critical":False, "hard_stop_confirmed":False, "mitigation":"Tambah listing yang setara, verifikasi status dan tanggal, cari bukti transaksi atau konfirmasi agen.", "status":"Open"},
    "Tunggakan utilitas/PBB/IPL": {"category":"Biaya/Administrasi", "risk_description":"Tunggakan listrik, air, PBB, IPL atau kewajiban lingkungan belum diketahui", "probability_1_5":3, "impact_1_5":3, "cost_reserve":10_000_000, "critical":False, "mitigation":"Minta informasi pengelola/instansi; cek rekening, PBB dan bukti pembayaran; masukkan tunggakan aktual.", "status":"Open"},
}

# ------------------------- Google Sheets connection ------------------------
@st.cache_resource(show_spinner=False)
def connect_sheets(spreadsheet_id: str, service_json: str):
    return GoogleSheetsDB(spreadsheet_id, json.loads(service_json))

@st.cache_data(ttl=GOOGLE_SHEETS_CACHE_TTL, show_spinner=False)
def cached_read(_repo, tab: str, spreadsheet_cache_key: str):
    # Include the spreadsheet ID in the cache key; _repo itself is excluded from hashing.
    return _repo.read_table(tab)

service_info = secret("google_service_account", {})
spreadsheet_id = str(secret("SPREADSHEET_ID", "") or "")
repo: GoogleSheetsDB | None = None
db_error = ""
if service_info and spreadsheet_id:
    try:
        repo = connect_sheets(spreadsheet_id, json.dumps(dict(service_info), sort_keys=True))
    except Exception as exc: db_error = str(exc)
else:
    db_error = "Google Sheets belum dikonfigurasi. Aplikasi berjalan dalam mode sesi sementara; data tidak permanen setelah sesi berakhir."

# Session fallback allows UI and tests without live credentials.
if "local_db" not in st.session_state:
    st.session_state.local_db = {k: [] for k in SCHEMA}
else:
    for _tab_name in SCHEMA:
        st.session_state.local_db.setdefault(_tab_name, [])


def read_table(tab: str, refresh: bool = False) -> list[dict[str, Any]]:
    if repo:
        if refresh: cached_read.clear()
        return cached_read(repo, tab, spreadsheet_id)
    return list(st.session_state.local_db.get(tab, []))


def append_record(tab: str, record: dict[str, Any]):
    if repo:
        repo.append_record(tab, record); cached_read.clear()
    else: st.session_state.local_db.setdefault(tab, []).append(record)


def upsert_record(tab: str, key: str, record: dict[str, Any]):
    if repo:
        repo.upsert_record(tab, key, record); cached_read.clear()
    else:
        rows = st.session_state.local_db.setdefault(tab, [])
        for i, old in enumerate(rows):
            if str(old.get(key)) == str(record.get(key)):
                rows[i] = record; break
        else: rows.append(record)


def log_event(entity: str, entity_id: str, action: str, details: dict[str, Any] | None = None):
    rec = {"history_id": new_id("LOG"), "timestamp": iso_now(), "entity": entity, "entity_id": entity_id, "action": action, "details_json": safe_json(details or {})}
    append_record("HISTORY", rec)


def seed_opening_budget_for_won_property(property_record: dict[str, Any], win_price: float) -> dict[str, Any]:
    """Seed an active-project baseline from the preserved analysis snapshot.

    Idempotent by stable item IDs. It refuses to merge automatically into
    pre-existing manual/onboarding budgets because doing so could double-count
    costs. Existing analysis history and its original decision are preserved.
    """
    pid = str(property_record.get("property_id") or "")
    payload = record_payload(property_record)
    latest = payload.get("latest_analysis") if isinstance(payload.get("latest_analysis"), dict) else None
    if not latest:
        return {"seeded": 0, "reason": "Tidak ada snapshot underwriting tersimpan; gunakan input Project Onboarding/budget manual."}
    existing_rows = [x for x in read_table("PROJECT_BUDGETS") if str(x.get("property_id")) == pid]
    existing_baseline = [
        x for x in existing_rows
        if str((x.get("payload") or {}).get("entry_source", "") if isinstance(x.get("payload"), dict) else parse_json(x.get("payload_json"), {}).get("entry_source", "")) == "PRE_BID_ANALYSIS_BASELINE"
    ]
    if existing_rows and not existing_baseline:
        return {"seeded": 0, "reason": "Sudah ada anggaran manual/onboarding. Baseline analisis tidak ditambahkan otomatis agar tidak menggandakan anggaran; lakukan rekonsiliasi manual."}

    baseline = build_opening_budget_from_analysis(latest, pid, win_price)
    if not baseline.get("rows"):
        return {"seeded": 0, "reason": baseline.get("reason", "Baseline tidak dapat dibuat.")}
    existing_ids = {str(x.get("budget_item_id")) for x in existing_rows}
    created = 0
    for row in baseline["rows"]:
        if str(row.get("budget_item_id")) in existing_ids:
            continue
        upsert_record("PROJECT_BUDGETS", "budget_item_id", row)
        created += 1
    payload["opening_budget_baseline"] = {
        "analysis_id": baseline.get("analysis_id"),
        "seeded_at": iso_now(),
        "source": "PRE_BID_ANALYSIS",
        "baseline_project_budget_total": baseline.get("seeded_project_budget_total"),
        "calculator_capital_before_sale": baseline.get("calculator_capital_before_sale"),
        "baseline_complete": baseline.get("baseline_complete"),
        "baseline_warnings": baseline.get("baseline_warnings", []),
        "pending_pricing_items": baseline.get("pending_pricing_items", []),
        "pre_bid_capital_at_limit": baseline.get("pre_bid_capital_at_limit"),
        "pre_bid_cash_need_at_limit": baseline.get("pre_bid_cash_need_at_limit"),
        "winning_price_used_for_baseline": baseline.get("winning_price"),
        "risk_reserves_not_budgeted": baseline.get("risk_reserves_not_budgeted", {}),
        "pre_bid_decision_status": baseline.get("pre_bid_decision_status"),
        "pre_bid_cash_available": baseline.get("pre_bid_cash_available"),
    }
    upsert_record("PROPERTIES", "property_id", {**property_record, "updated_at": iso_now(), "payload": payload})
    log_event("PROJECT_BUDGET", pid, "OPENING_BASELINE_SEEDED", {"analysis_id": baseline.get("analysis_id"), "created_rows": created, "baseline_complete": baseline.get("baseline_complete"), "pending_pricing_items": baseline.get("pending_pricing_items", [])})
    return {"seeded": created, **baseline}

# ----------------------------- Session defaults ----------------------------
if "rules_local" not in st.session_state: st.session_state.rules_local = dict(DEFAULT_RULES)
if "current_analysis" not in st.session_state: st.session_state.current_analysis = None
if "current_inputs" not in st.session_state: st.session_state.current_inputs = None
if "loaded_property_id" not in st.session_state: st.session_state.loaded_property_id = ""
if "parse_info" not in st.session_state: st.session_state.parse_info = None
if "ai_review" not in st.session_state: st.session_state.ai_review = None
if "ai_feasibility_brief" not in st.session_state: st.session_state.ai_feasibility_brief = None
if "owner_decision" not in st.session_state: st.session_state.owner_decision = "Belum diputuskan"
if "owner_decision_notes" not in st.session_state: st.session_state.owner_decision_notes = ""


def get_rules() -> dict[str, Any]:
    rules = {**DEFAULT_RULES, **dict(st.session_state.rules_local)}
    rows = read_table("RULES_CONFIG")
    stored_global_rules: dict[str, Any] = {}
    for row in rows:
        try:
            value = row.get("value") if "value" in row else json.loads(row.get("value_json", "null"))
            if row.get("rule_key") == "GLOBAL" and isinstance(value, dict):
                stored_global_rules = dict(value)
                rules.update(value)
            elif row.get("rule_key"): rules[row["rule_key"]] = value
        except Exception: pass
    # V1.0.25.1 policy migration: keep legacy bid ROI hurdle and user tax
    # assumptions intact; add separate investment-classification thresholds.
    if stored_global_rules.get("investment_policy_version") != "KAYNA_FLIP_POLICY_V2":
        policy_defaults = {
            "conditional_minimum_roi_pct": 15.0,
            "go_minimum_roi_pct": 25.0,
            "conditional_maximum_holding_days": 365,
            "conditional_min_comparables": 3,
            "go_min_comparables": 5,
            "conditional_market_confidence_pct": 45.0,
            "go_market_confidence_pct": 55.0,
            "renovation_contingency_min_pct": 15.0,
            "heavy_renovation_contingency_min_pct": 20.0,
            "mao_rule_of_thumb_pct": 70.0,
        }
        for key, default_value in policy_defaults.items():
            rules.setdefault(key, default_value)
        # V1.0.25 legacy default was 20%; policy V2 uses 15% as the
        # conditional-investment / Full-Cost MAO floor. Preserve non-default
        # user-configured values, but migrate the untouched legacy default.
        if to_float(rules.get("minimum_roi_pct"), 20.0) == 20.0:
            rules["minimum_roi_pct"] = 15.0
        rules.setdefault("minimum_net_profit", 50_000_000)
        rules.setdefault("target_holding_days", 90)
        rules.setdefault("maximum_holding_days", 180)
        rules["conditional_minimum_roi_pct"] = to_float(rules.get("minimum_roi_pct"), 15.0)
        rules["investment_policy_version"] = "KAYNA_FLIP_POLICY_V2"
        st.session_state.rules_local.update({**{k: rules[k] for k in policy_defaults}, "minimum_roi_pct": rules["minimum_roi_pct"], "conditional_minimum_roi_pct": rules["conditional_minimum_roi_pct"], "investment_policy_version": rules["investment_policy_version"]})
    return rules


def get_cash_data() -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    profiles = read_table("CASH_POSITION")
    profile = record_payload(profiles[-1]) if profiles else {"real_cash": 0, "reserve_pct": 20, "cash_confirmed": False}
    if profiles:
        profile.setdefault("real_cash", to_float(profiles[-1].get("real_cash")))
        profile.setdefault("reserve_pct", to_float(profiles[-1].get("reserve_pct"), 20))
    events = read_table("CASHFLOW_EVENTS")
    future = [e for e in events if str(e.get("direction", "OUT")).upper() == "OUT" and (not e.get("outflow_date") or str(e.get("outflow_date"))[:10] >= date.today().isoformat()) and str(e.get("confirmed", True)).lower() not in {"false", "0"}]
    active_property_ids = {str(p.get("property_id")) for p in read_table("PROPERTIES") if p.get("lifecycle_status") in {"WON", "ACTIVE"}}
    budget_rows = [b for b in read_table("PROJECT_BUDGETS") if str(b.get("property_id")) in active_property_ids and str(b.get("status") or "Active") not in {"Cancelled", "Archived"}]
    active_commitments = sum(max(0.0, to_float(b.get("committed_unpaid"))) for b in budget_rows)
    liquidity = compute_liquidity(to_float(profile.get("real_cash")), future, to_float(profile.get("reserve_pct", 20)), active_commitments)
    liquidity["cash_confirmed"] = bool(profile.get("cash_confirmed", False))
    liquidity["active_budget_commitment_count"] = sum(1 for b in budget_rows if to_float(b.get("committed_unpaid")) > 0)
    return profile, events, liquidity


def list_properties() -> list[dict[str, Any]]: return read_table("PROPERTIES")

def list_analyses() -> list[dict[str, Any]]: return read_table("ANALYSIS_HISTORY")


def build_memo_portfolio_context(current_property_id: str = "") -> dict[str, Any]:
    """Build a compact portfolio appendix using only cached Google Sheets reads."""
    return build_portfolio_report_context(
        list_properties(),
        read_table("COST_ACTUALS"),
        read_table("PROJECT_BUDGETS"),
        read_table("PROJECT_MILESTONES"),
        read_table("SALES_CLOSING"),
        as_of=jakarta_today().isoformat(),
    )

def save_property_record(property_id: str, input_data: dict[str, Any], decision_status: str, lifecycle_status: str = "PROSPECT", latest_analysis: dict[str, Any] | None = None):
    prop = input_data.get("property", {})
    existing = next((r for r in list_properties() if str(r.get("property_id")) == property_id), None)
    existing_payload = record_payload(existing) if existing else {}
    payload = {**existing_payload, "input_data": input_data, "latest_analysis": latest_analysis or existing_payload.get("latest_analysis")}
    rec = {
        "property_id": property_id, "created_at": existing.get("created_at", iso_now()) if existing else iso_now(), "updated_at": iso_now(),
        "lot_code": prop.get("lot_code", ""), "name": prop.get("name", ""), "address": prop.get("address", ""),
        "auction_date": prop.get("auction_date", ""), "auction_limit": prop.get("auction_limit", ""),
        "decision_status": decision_status, "lifecycle_status": lifecycle_status, "payload": payload,
    }
    upsert_record("PROPERTIES", "property_id", rec)
    log_event("PROPERTY", property_id, "UPSERT", {"decision_status": decision_status, "lifecycle_status": lifecycle_status})


def load_property_into_analysis_form(property_id: str) -> bool:
    """Restore a saved property, editable form snapshot, and linked source intake."""
    existing_props = list_properties()
    row = next((item for item in existing_props if str(item.get("property_id")) == str(property_id)), None)
    if not row:
        return False
    payload = record_payload(row)
    latest_saved = payload.get("latest_analysis") if isinstance(payload.get("latest_analysis"), dict) else {}
    data = payload.get("input_data") if isinstance(payload.get("input_data"), dict) else {
        "property": latest_saved.get("property", {}),
        "survey": latest_saved.get("survey", {}),
        "legal": latest_saved.get("legal", {}),
        "costs": latest_saved.get("costs", {}),
        "comparables": latest_saved.get("comparables", []),
        "risk_register": latest_saved.get("risk_register", []),
        "risk_reviewed": latest_saved.get("risk_reviewed", False),
        "rules": latest_saved.get("rules", {}),
    }

    # Clear all prior-object form values first. This prevents values from one
    # house leaking into another when the saved record has blank optional fields.
    for state_key in list(st.session_state.keys()):
        if str(state_key).startswith("na_"):
            del st.session_state[state_key]
    st.session_state["_na_persisted_form_state"] = {}
    st.session_state["_initial_analysis_intake_history"] = []
    st.session_state["_active_initial_analysis_intake_id"] = ""
    st.session_state["_auction_event_history"] = []
    st.session_state["na_analysis_step"] = 1

    mapping = form_state_from_input_data(data, latest_saved)
    for key, value in mapping.items():
        st.session_state[key] = value

    comparable_columns = COMPARABLE_EDITOR_COLUMNS
    risk_columns = RISK_EDITOR_COLUMNS
    renovation_columns = RENOVATION_EDITOR_COLUMNS
    loaded_comps = data.get("comparables", latest_saved.get("comparables", [])) or []
    loaded_risks = data.get("risk_register", latest_saved.get("risk_register", [])) or []
    loaded_reno = (data.get("costs") or latest_saved.get("costs") or {}).get("renovation_items", [])

    comp_frame = pd.DataFrame(loaded_comps) if loaded_comps else pd.DataFrame([{c: None for c in comparable_columns} for _ in range(5)])
    risk_frame = pd.DataFrame(loaded_risks) if loaded_risks else pd.DataFrame([{c: None for c in risk_columns}])
    reno_frame = pd.DataFrame(loaded_reno) if loaded_reno else pd.DataFrame([{c: None for c in renovation_columns} for _ in range(4)])
    st.session_state.na_comparables_editor = normalize_comparable_editor_frame(comp_frame)
    st.session_state.na_comparables_current = st.session_state.na_comparables_editor.to_dict(orient="records")
    st.session_state.na_risk_editor = normalize_risk_editor_frame(risk_frame)
    st.session_state.na_risk_current = st.session_state.na_risk_editor.to_dict(orient="records")
    st.session_state.na_renovation_items_editor = normalize_renovation_editor_frame(reno_frame)
    st.session_state.na_renovation_items_current = st.session_state.na_renovation_items_editor.to_dict(orient="records")
    st.session_state.na_rab_estimate = (data.get("costs") or latest_saved.get("costs") or {}).get("renovation_ai_estimate")
    st.session_state.na_risk_reviewed = bool(data.get("risk_reviewed", latest_saved.get("risk_reviewed", False)))

    # The exact initial-analysis narrative and full Gemini extraction are
    # restored from the immutable intake linked to the latest saved analysis.
    analysis_id = str(latest_saved.get("analysis_id") or "")
    intake_rows = [x for x in read_table("INITIAL_ANALYSIS_INTAKES") if str(x.get("property_id") or "") == str(property_id)]
    intake_rows = sorted(intake_rows, key=lambda x: str(x.get("created_at") or ""))
    intake_history = []
    for intake_row in intake_rows:
        intake_history.append({
            **{k: intake_row.get(k) for k in ("intake_id", "analysis_id", "created_at", "source_hash", "schema_version", "model", "apply_status", "apply_mode")},
            "payload": record_payload(intake_row),
        })
    st.session_state["_initial_analysis_intake_history"] = intake_history
    st.session_state["_initial_analysis_archive_missing"] = not bool(intake_history)
    linked_intake = next((x for x in intake_history if analysis_id and str(x.get("analysis_id") or "") == analysis_id), None)
    if linked_intake is None and intake_history:
        linked_intake = intake_history[-1]
    if linked_intake:
        st.session_state.na_initial_analysis_intake_version = str(linked_intake.get("intake_id") or "")
        st.session_state["_active_initial_analysis_intake_id"] = str(linked_intake.get("intake_id") or "")
        intake_payload = linked_intake.get("payload") if isinstance(linked_intake.get("payload"), dict) else {}
        source = intake_payload.get("source") if isinstance(intake_payload.get("source"), dict) else {}
        parsed = intake_payload.get("ai_extraction")
        st.session_state.na_initial_analysis_raw = str(source.get("raw_text") or "")
        if isinstance(parsed, dict):
            st.session_state.na_initial_analysis_parsed = parsed
        st.session_state.na_initial_analysis_cache_key = str(source.get("parser_cache_key") or "")
        owner_application = intake_payload.get("owner_application") if isinstance(intake_payload.get("owner_application"), dict) else {}
        if isinstance(owner_application.get("meta_snapshot"), dict):
            st.session_state.na_initial_analysis_meta = owner_application.get("meta_snapshot")
        st.session_state.na_initial_analysis_applied = bool(owner_application.get("applied", False))
        st.session_state.na_initial_analysis_applied_at = str(owner_application.get("applied_at") or "")
        st.session_state.na_initial_analysis_apply_mode = str(owner_application.get("apply_mode") or "")
        st.session_state.na_initial_analysis_apply_warnings = owner_application.get("apply_warnings") or []

    st.session_state["_auction_event_history"] = sorted(
        [row for row in read_table("AUCTION_EVENTS") if str(row.get("property_id") or "") == str(property_id)],
        key=lambda row: str(row.get("auction_date") or row.get("last_updated_at") or ""),
        reverse=True,
    )

    location_snapshot = data.get("location_intelligence_snapshot") or latest_saved.get("location_intelligence_snapshot")
    if location_snapshot:
        st.session_state.na_location_intelligence_snapshot = location_snapshot

    st.session_state.na_last_occupancy = st.session_state.get("na_survey_status", "Belum Survei")
    for date_key in ("na_auction_date", "na_deposit_deadline"):
        st.session_state.pop(f"{date_key}_picker", None)
        st.session_state[f"{date_key}_user_edited"] = False
    st.session_state.pop("na_rights_expiry_optional_picker", None)
    for widget_key in [
        "na_comparables_editor_widget", "na_comparables_editor_widget_v2",
        "na_risk_editor_widget", "na_risk_editor_widget_v103", "na_risk_editor_widget_v104",
        "na_renovation_items_widget", "na_renovation_items_widget_v103",
        "na_renovation_items_widget_v104", "na_renovation_items_widget_v105",
    ]:
        st.session_state.pop(widget_key, None)

    st.session_state.loaded_property_id = str(property_id)
    st.session_state.current_analysis = None
    st.session_state.current_inputs = None
    st.session_state.parse_info = None
    st.session_state.ai_review = None
    st.session_state.ai_feasibility_brief = None
    st.session_state.owner_decision = str(latest_saved.get("owner_decision") or "Belum diputuskan")
    st.session_state.owner_decision_notes = str(latest_saved.get("owner_decision_notes") or "")
    return True


def set_default(key: str, value: Any):
    if key not in st.session_state: st.session_state[key] = value


# Action widgets are transient controls, not form values. The step-state helper
# persists `na_*` values between steps, so explicitly keep button states out of
# that payload. Restoring a saved st.button key can raise
# StreamlitValueAssignmentNotAllowedError when the button is rendered again.
_ANALYSIS_ACTION_WIDGET_KEYS = frozenset({
    "na_go_step_2",
    "na_market_ai_review",
    "na_generate_rab",
    "na_add_risk_preset",
    "na_back_step_1",
    "na_go_step_3",
    "na_apply_market_ai",
    "na_fill_capture_dates",
    "na_confirm_url_scope",
    "na_back_step_2",
    "na_go_step_4",
    "na_back_step_3",
    "na_run_underwriting",
})


def _strip_analysis_action_widget_state() -> None:
    """Remove transient button values from the saved multi-step form payload."""
    saved = st.session_state.get("_na_persisted_form_state")
    if isinstance(saved, dict):
        for widget_key in _ANALYSIS_ACTION_WIDGET_KEYS:
            saved.pop(widget_key, None)


def _persist_and_go_analysis_step(step: int) -> None:
    """Save current step values in session state, then move to the next step.

    Survey photos are uploaded by a Step-2 widget. Streamlit may discard widget
    state when that widget is not rendered on the next rerun, so copy the files
    into a non-widget session-state payload before leaving Step 2. This keeps
    the existing Step-2 uploader intact while allowing Step 4/RAB and the save
    routine to access the same survey photos safely. Button states are excluded
    because they are transient actions and cannot be restored as form values.
    """
    if safe_int(step, 1) >= 3:
        survey_photos = st.session_state.get("na_survey_photos") or []
        if survey_photos:
            st.session_state["na_survey_photo_payloads"] = [
                {
                    "bytes": photo.getvalue(),
                    "mime_type": photo.type or "image/jpeg",
                    "name": photo.name,
                }
                for photo in survey_photos
            ]
        elif "na_survey_photo_payloads" not in st.session_state:
            st.session_state["na_survey_photo_payloads"] = []
    persist_analysis_step_state(st.session_state, step)
    _strip_analysis_action_widget_state()


def _get_survey_photo_payloads() -> list[dict[str, Any]]:
    """Return persisted survey-photo payloads without depending on Step-2 widget scope."""
    return list(st.session_state.get("na_survey_photo_payloads") or [])


def _restore_analysis_form_state() -> None:
    # Clean any action-button values left by older app sessions before the
    # generic form-state restoration gets a chance to rehydrate them.
    _strip_analysis_action_widget_state()
    restore_analysis_step_state(st.session_state)
    _strip_analysis_action_widget_state()


def _indonesian_date_label(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return "Belum dapat dihitung"
    try:
        d = date.fromisoformat(raw[:10])
        months = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"]
        return f"{d.day} {months[d.month - 1]} {d.year}"
    except ValueError:
        return raw


def comparable_date_for_editor(value: Any) -> date | None:
    """Parse stored comparable dates without confusing day/month order."""
    if value is None or pd.isna(value):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = str(value).strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def comparable_date_to_iso(value: Any) -> str | None:
    """Normalize DateColumn return values for JSON/Sheets persistence."""
    if value is None or pd.isna(value):
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    raw = str(value).strip()
    return raw or None


# ------------------------------- Sidebar -----------------------------------
st.sidebar.markdown("<div class='kayna-sidebar-brand'><span class='kp-mark'>KP</span><strong>KAYNA PROPERTY MANAGEMENT SYSTEM</strong><small>INVESTMENT · AUCTION · PROJECT CONTROL</small></div>", unsafe_allow_html=True)
st.sidebar.caption(f"Version {APP_VERSION}")
if repo: st.sidebar.success("Database terhubung")
else: st.sidebar.warning("Mode sementara · database belum terhubung" if not db_error else db_error[:180])
GEMINI_KEY = str(secret("GEMINI_API_KEY", "") or "")
GEMINI_MODEL = str(secret("GEMINI_MODEL", DEFAULT_GEMINI_MODEL) or DEFAULT_GEMINI_MODEL)
st.sidebar.caption(f"Asisten AI: {'Siap digunakan' if GEMINI_KEY else 'Belum diaktifkan'}")
page_labels = {
    "🏠 Ringkasan utama": "Executive Dashboard",
    "➕ Analisis objek lelang": "New Auction Analysis",
    "📥 Daftarkan proyek berjalan": "Project Onboarding",
    "💰 Kas & kemampuan investasi": "Investor Cashflow",
    "⚖️ Bandingkan peluang": "Portfolio Comparison",
    "📊 Explorer & hasil lelang": "Market & Auction Data",
    "🏘️ Properti aktif": "Active Properties",
    "✅ Proyek selesai & hasil": "Closed Projects & Track Record",
    "🗂️ Database & riwayat": "Database & History",
    "⚙️ Pengaturan sistem": "Settings & Rules",
}
selected_page_label = st.sidebar.radio("MENU UTAMA", list(page_labels.keys()))
page = page_labels[selected_page_label]
st.markdown(f"<div class='kayna-pagebar'><b>KAYNA PROPERTY MANAGEMENT SYSTEM</b><span>{selected_page_label}</span></div>", unsafe_allow_html=True)
if st.sidebar.button("↻ Refresh Data", use_container_width=True):
    cached_read.clear()
    st.rerun()
st.sidebar.markdown("---")
st.sidebar.caption("Analisis terukur · Risiko terlihat · Keputusan dapat diaudit")

# ============================ PAGE 1: DASHBOARD ============================
if page == "Executive Dashboard":
    st.markdown("""
    <div class='kayna-dashboard-hero'>
      <div class='kayna-kicker'>KAYNA PROPERTY MANAGEMENT SYSTEM</div>
      <h1>Portfolio Command Center</h1>
      <p>Investment intelligence · Auction pipeline · Project control · Realized performance</p>
      <div class='kayna-hero-foot'>Pusat kendali peluang lelang, kesiapan modal, pekerjaan aktif, tenggat, dan hasil investasi Kayna Property.</div>
    </div>
    """, unsafe_allow_html=True)
    properties = list_properties()
    analyses = list_analyses()
    cash_profile, events, liq = get_cash_data()
    actual_rows = read_table("COST_ACTUALS")
    budget_rows = read_table("PROJECT_BUDGETS")
    closing_rows = read_table("SALES_CLOSING")
    milestone_rows = read_table("PROJECT_MILESTONES")
    dashboard = build_dashboard_view(
        properties, analyses, actual_rows, budget_rows, closing_rows,
        today=jakarta_today(), milestone_rows=milestone_rows,
    )
    summary = dashboard["summary"]

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Kas siap investasi", idr(liq["cash_available_for_new_project"]), help="Kas aktual dikurangi pengeluaran terkonfirmasi, komitmen aktif, dan cadangan likuiditas.")
    k2.metric("Agenda lelang / jaminan 60 hari", summary["upcoming_auction_events"], help="Jumlah tenggat setor jaminan dan tanggal lelang yang akan datang.")
    k3.metric("Proyek aktif", summary["active_projects"])
    k4.metric("Profit proyek terealisasi", idr(summary["realized_profit"]), help="Akumulasi profit aktual dari proyek berstatus SOLD dengan data closing.")
    st.markdown(
        f"<div class='kayna-summary-strip'><span><b>{summary['prospects']}</b> peluang tersimpan</span>"
        f"<span><b>{summary['sold_projects']}</b> proyek selesai</span>"
        f"<span><b>{summary['analysis_count']}</b> snapshot analisis</span>"
        f"<span><b>{idr(summary['active_actual_paid'])}</b> pengeluaran aktual proyek aktif</span></div>",
        unsafe_allow_html=True,
    )

    st.markdown("### Prioritas dan agenda")
    left, right = st.columns([1.1, 1])
    with left:
        st.markdown("**Tindakan yang perlu diperhatikan**")
        if dashboard["project_alerts"]:
            for alert in dashboard["project_alerts"][:8]:
                msg = f"**{alert.get('property', 'Proyek')}** · {alert.get('title', 'Peringatan proyek')}\n\n{alert.get('action', '')}"
                if alert.get("severity") == "critical":
                    st.error(msg)
                elif alert.get("severity") == "warning":
                    st.warning(msg)
                else:
                    st.info(msg)
        else:
            st.success("Belum ada target penjualan atau anggaran proyek yang memerlukan tindakan segera berdasarkan data yang tercatat.")
    with right:
        st.markdown("**Jadwal lelang dan batas setor terdekat**")
        if dashboard["auction_events"]:
            agenda_rows = [{
                "Tanggal": fmt_date(x["date"]), "Agenda": x["event"],
                "Properti": x["property"], "Kode lot": x["lot_code"] or "—",
                "Waktu": x["urgency"],
            } for x in dashboard["auction_events"]]
            st.dataframe(pd.DataFrame(agenda_rows), use_container_width=True, hide_index=True, height=300)
        else:
            st.info("Belum ada jadwal lelang atau batas setor jaminan dalam 60 hari ke depan pada database.")

    st.markdown("### Kinerja proyek yang sedang dikelola")
    if dashboard["active_projects"]:
        project_rows = [{
            "Properti": x["property"], "Tahap": x["stage"],
            "Progres fisik (%)": round(x["progress_pct"], 1) if x.get("progress_pct") is not None else None,
            "Cakupan status (%)": round(x["progress_coverage_pct"], 1),
            "Aktual dibayar": x["actual_paid"], "Komitmen": x["commitments"],
            "Forecast tersisa": x["forecast"], "Proyeksi biaya selesai": x["projected_total"],
            "Budget proyek": x["budget_total"] or None,
            "Penggunaan budget (%)": round(x["budget_usage_pct"], 1) if x["budget_usage_pct"] is not None else None,
            "Target jual": fmt_date(x["target_sale_date"]) if x["target_sale_date"] else "Belum ditetapkan",
        } for x in dashboard["active_projects"]]
        project_df = pd.DataFrame(project_rows)
        st.dataframe(project_df, use_container_width=True, hide_index=True, column_config={
            "Aktual dibayar": st.column_config.NumberColumn(format="Rp %.0f"),
            "Komitmen": st.column_config.NumberColumn(format="Rp %.0f"),
            "Forecast tersisa": st.column_config.NumberColumn(format="Rp %.0f"),
            "Proyeksi biaya selesai": st.column_config.NumberColumn(format="Rp %.0f"),
            "Budget proyek": st.column_config.NumberColumn(format="Rp %.0f"),
            "Penggunaan budget (%)": st.column_config.NumberColumn(format="%.1f%%"),
            "Progres fisik (%)": st.column_config.NumberColumn(format="%.1f%%"),
            "Cakupan status (%)": st.column_config.NumberColumn(format="%.1f%%"),
        })
    else:
        st.info("Belum ada proyek aktif. Properti yang dimenangkan akan muncul di sini setelah dipindahkan ke lifecycle WON atau ACTIVE.")

    st.markdown("### Distribusi keputusan underwriting")
    if dashboard["decision_distribution"]:
        dist_col, detail_col = st.columns([1, 1.25])
        with dist_col:
            decision_series = pd.Series(dashboard["decision_distribution"], name="Jumlah snapshot")
            st.bar_chart(decision_series)
        with detail_col:
            dist_rows = [{"Status keputusan": key, "Jumlah": value} for key, value in sorted(dashboard["decision_distribution"].items())]
            st.dataframe(pd.DataFrame(dist_rows), use_container_width=True, hide_index=True)
    else:
        st.info("Snapshot analisis belum tersedia. Mulai dari menu Analisis Objek Lelang untuk membangun pipeline peluang.")
    st.caption("Dashboard menggunakan data Google Sheets yang sudah di-cache oleh aplikasi. Filter, tabel, dan perhitungan ringkasan tidak memanggil Gemini dan tidak menambah worksheet baru.")

# =========================== PAGE 2: NEW ANALYSIS ==========================
elif page == "New Auction Analysis":
    st.markdown("<div class='hero'><h1>Analisis Objek Lelang</h1><p>Ikuti empat langkah di bawah. Isi data yang diketahui, periksa hasil AI, lalu jalankan analisis untuk melihat kelayakan, total modal, kebutuhan kas, dan batas maksimal bidding.</p></div>", unsafe_allow_html=True)
    with st.expander("Panduan singkat untuk pengguna baru", expanded=False):
        st.markdown("""
        **Cara menggunakan halaman ini**
        1. **Data lelang & legalitas:** unggah pengumuman bila ada, periksa hasil ekstraksi, lalu lengkapi data objek.
        2. **Survei & risiko:** masukkan kondisi fisik, status penghuni, hasil pemeriksaan, dan risiko yang relevan.
        3. **Harga pasar:** masukkan listing pembanding. Tanggal terbit iklan boleh kosong; tanggal ditemukan berarti tanggal listing dikumpulkan.
        4. **Biaya & RAB:** periksa setiap komponen biaya, lalu centang konfirmasi setelah selesai meninjau.

        Gunakan tombol di bagian bawah setiap langkah untuk melanjutkan. Tombol **Analisa / Update Data** muncul pada langkah terakhir setelah seluruh data wajib terisi.
        """)
    if "na_analysis_step" not in st.session_state:
        st.session_state.na_analysis_step = 1
    st.markdown("**Alur analisis bertahap** · Selesaikan data wajib pada setiap langkah sebelum melanjutkan.")
    st.caption("Data tiap langkah dipertahankan sementara di sesi aplikasi saat Anda berpindah langkah. Penyimpanan permanen ke Google Sheets dilakukan setelah Anda menjalankan Analisa / Update Data di langkah terakhir.")
    existing_props = list_properties()
    # Keep expired auction records out of the primary correction/re-analysis
    # selector. They remain in Google Sheets and are accessible through the
    # collapsed archive selector below; no property/history is deleted.
    current_props, expired_props = partition_properties_by_auction_date(
        [{**p, "payload": record_payload(p)} for p in existing_props], today=jakarta_today()
    )
    load_options = {"Buat objek baru": ""}
    for p in current_props:
        pid_label = str(p.get("property_id") or "")
        pid_date = p.get("auction_date") or "Tanggal belum ditetapkan"
        label = f"{p.get('lot_code') or pid_label} · {p.get('name','')} [{pid_label}] [{p.get('decision_status','')}] · {fmt_date(pid_date) if pid_date != 'Tanggal belum ditetapkan' else pid_date}"
        load_options[label] = pid_label
    chosen_load = st.selectbox("Muat objek tersimpan untuk koreksi / analisis ulang", list(load_options.keys()), key="na_load_current_property")
    if st.button("Muat objek terpilih", key="na_load_current_property_button"):
        pid = load_options[chosen_load]
        if not pid:
            for state_key in list(st.session_state.keys()):
                if str(state_key).startswith("na_"):
                    del st.session_state[state_key]
            st.session_state["_na_persisted_form_state"] = {}
            st.session_state["_initial_analysis_intake_history"] = []
            st.session_state["_active_initial_analysis_intake_id"] = ""
            st.session_state["_initial_analysis_archive_missing"] = False
            st.session_state["_auction_event_history"] = []
            st.session_state["na_analysis_step"] = 1
            st.session_state.loaded_property_id = ""
            st.session_state.current_analysis = None
            st.session_state.current_inputs = None
            st.session_state.parse_info = None
            st.session_state.ai_review = None
            st.session_state.ai_feasibility_brief = None
            st.session_state.owner_decision = "Belum diputuskan"
            st.session_state.owner_decision_notes = ""
            st.success("Form dibersihkan. Siap membuat analisis objek baru.")
            st.rerun()
        if load_property_into_analysis_form(pid):
            st.success("Data objek, seluruh field form, editor, dan arsip intake terkait berhasil dimuat.")
            st.rerun()
        else:
            st.error("Objek tidak ditemukan di database. Muat ulang daftar properti dan coba lagi.")

    with st.expander(f"Arsip objek dengan tanggal lelang yang sudah lewat ({len(expired_props)})", expanded=False):
        st.caption("Objek kedaluwarsa tidak ditampilkan di daftar utama, tetapi histori tetap disimpan. Gunakan arsip ini hanya untuk melihat/memuat ulang riwayat lelang lama atau mencatat relisting sebagai event baru.")
        if expired_props:
            archive_options = {}
            for p in expired_props:
                pid_label = str(p.get("property_id") or "")
                auction_date = p.get("auction_date") or property_auction_date(p).isoformat()
                label = f"{p.get('lot_code') or pid_label} · {p.get('name','')} [{pid_label}] · Lewat {fmt_date(auction_date)}"
                archive_options[label] = pid_label
            chosen_archive = st.selectbox("Pilih objek arsip", list(archive_options.keys()), key="na_load_expired_property")
            if st.button("Muat objek arsip", key="na_load_expired_property_button"):
                if load_property_into_analysis_form(archive_options[chosen_archive]):
                    st.success("Objek arsip dimuat. Histori lama tetap dipertahankan.")
                    st.rerun()
                else:
                    st.error("Objek arsip tidak ditemukan. Muat ulang daftar properti.")
        else:
            st.caption("Belum ada properti dengan tanggal lelang yang sudah lewat.")

    _restore_analysis_form_state()
    if st.session_state.get("loaded_property_id"):
        saved_documents = [
            row for row in read_table("DOCUMENTS")
            if str(row.get("property_id") or "") == str(st.session_state.get("loaded_property_id"))
        ]
        saved_documents.sort(key=lambda row: str(row.get("uploaded_at") or ""), reverse=True)
        with st.expander(f"Dokumen dan foto sumber yang pernah diarsipkan ({len(saved_documents)})", expanded=False):
            if saved_documents:
                for document in saved_documents:
                    file_name = str(document.get("file_name") or "Dokumen tanpa nama")
                    uploaded_at = str(document.get("uploaded_at") or "waktu tidak tercatat")
                    mime_type = str(document.get("mime_type") or "jenis file tidak tercatat")
                    source_url = str(document.get("source_url") or "").strip()
                    notes = str(document.get("notes") or "")
                    st.markdown(f"**{file_name}** · {mime_type} · {uploaded_at}")
                    if source_url.startswith(("https://", "http://")):
                        st.markdown(f"[Buka file arsip]({source_url})")
                    else:
                        st.caption("Tautan file tidak tersedia. " + (notes or "Binary file mungkin belum diarsipkan."))
                    if document.get("document_hash"):
                        st.caption("SHA-256 / hash: " + str(document.get("document_hash")))
            else:
                st.caption("Belum ada dokumen atau foto yang disimpan untuk Property ID ini.")
            st.caption("Uploader file tidak diisi ulang otomatis. Daftar ini menampilkan dokumen yang tercatat; file biner hanya dapat dibuka bila berhasil diarsipkan ke Google Drive.")

        event_history = st.session_state.get("_auction_event_history") or []
        with st.expander(f"Riwayat peristiwa lelang properti ({len(event_history)} event)", expanded=False):
            if event_history:
                event_view = [{
                    "Auction Event ID": row.get("event_id"),
                    "Tanggal lelang": row.get("auction_date"),
                    "KPKNL": row.get("auction_office"),
                    "Penjual": row.get("seller"),
                    "Limit": row.get("auction_limit"),
                    "Analysis ID terakhir": row.get("latest_analysis_id"),
                } for row in event_history]
                st.dataframe(pd.DataFrame(event_view), use_container_width=True, hide_index=True)
            else:
                st.caption("Belum ada peristiwa lelang yang tersimpan untuk Property ID ini.")
            st.caption("Satu rumah fisik mempertahankan Property ID. Perubahan tanggal/waktu lelang membentuk Auction Event ID baru; setiap perhitungan ulang membentuk Analysis ID baru.")

    # Unified first-pass intake: one narrative report is parsed into the existing
    # Step 1-4 editors. This is a draft staging layer; Owner must review/apply it.
    with st.expander("⚡ Editor Analisa Awal Terpadu — isi Langkah 1–4 otomatis", expanded=bool(st.session_state.get("na_initial_analysis_parsed") or st.session_state.get("na_initial_analysis_raw"))):
        st.caption(
            "Tempel laporan hasil analisis ChatGPT yang memuat identitas lelang, lokasi/fasilitas, pembanding, risiko, kondisi bangunan, dan BoQ. "
            "Blok JSON canonical ChatGPT divalidasi langsung oleh Python ke struktur Langkah 1–4; Gemini hanya menjadi fallback untuk narasi lama tanpa blok JSON. "
            "Data tidak diterapkan otomatis sebelum Anda meninjau hasilnya. Setelah Analisa disimpan, sumber asli, ekstraksi penuh, preview, "
            "dan data hasil review Owner diarsipkan per Analysis ID."
        )
        if st.session_state.get("loaded_property_id"):
            st.caption("Properti tersimpan: " + str(st.session_state.get("loaded_property_id")) + " · Arsip preview dapat dipilih per Analysis ID.")
            if st.session_state.get("_initial_analysis_archive_missing"):
                st.warning("Analisis historis ini belum memiliki arsip sumber/Preview terpadu. Data terstruktur yang tersimpan tetap dapat dimuat, tetapi teks asli yang dahulu ditempel tidak dapat dipulihkan bila belum pernah diarsipkan.")
        intake_history = st.session_state.get("_initial_analysis_intake_history") or []
        if intake_history:
            intake_labels_by_id = {}
            for item in intake_history:
                intake_id = str(item.get("intake_id") or "")
                stamp = str(item.get("created_at") or "waktu tidak tercatat")
                analysis_label = str(item.get("analysis_id") or "tanpa Analysis ID")
                status_label = str(item.get("apply_status") or "UNKNOWN")
                event_label = str(item.get("auction_event_id") or "tanpa Auction Event ID")
                intake_labels_by_id[intake_id] = f"{stamp} · {analysis_label} · {event_label} · {status_label}"
            intake_ids = list(intake_labels_by_id)
            active_intake_id = str(st.session_state.get("_active_initial_analysis_intake_id") or st.session_state.get("na_initial_analysis_intake_version") or "")
            if active_intake_id not in intake_ids:
                active_intake_id = intake_ids[-1] if intake_ids else ""
            current_index = intake_ids.index(active_intake_id) if active_intake_id in intake_ids else 0
            st.selectbox(
                "Arsip Preview Analisa Awal tersimpan",
                intake_ids,
                index=current_index,
                format_func=lambda value: intake_labels_by_id.get(str(value), str(value)),
                key="na_initial_analysis_intake_version",
            )
            selected_intake_id = str(st.session_state.get("na_initial_analysis_intake_version") or "")
            if selected_intake_id and selected_intake_id != active_intake_id:
                selected_intake = next((item for item in intake_history if str(item.get("intake_id") or "") == selected_intake_id), None)
                if selected_intake:
                    selected_payload = selected_intake.get("payload") if isinstance(selected_intake.get("payload"), dict) else {}
                    selected_source = selected_payload.get("source") if isinstance(selected_payload.get("source"), dict) else {}
                    selected_owner = selected_payload.get("owner_application") if isinstance(selected_payload.get("owner_application"), dict) else {}
                    selected_parsed = selected_payload.get("ai_extraction")
                    st.session_state.na_initial_analysis_raw = str(selected_source.get("raw_text") or "")
                    st.session_state.na_initial_analysis_parsed = selected_parsed if isinstance(selected_parsed, dict) else None
                    st.session_state.na_initial_analysis_cache_key = str(selected_source.get("parser_cache_key") or "")
                    if isinstance(selected_owner.get("meta_snapshot"), dict):
                        st.session_state.na_initial_analysis_meta = selected_owner.get("meta_snapshot")
                    st.session_state.na_initial_analysis_applied = bool(selected_owner.get("applied", False))
                    st.session_state.na_initial_analysis_applied_at = str(selected_owner.get("applied_at") or "")
                    st.session_state.na_initial_analysis_apply_mode = str(selected_owner.get("apply_mode") or "")
                    st.session_state.na_initial_analysis_apply_warnings = selected_owner.get("apply_warnings") or []
                    st.session_state["_active_initial_analysis_intake_id"] = selected_intake_id
                    st.rerun()
            st.caption("Memilih versi arsip hanya memuat sumber dan preview. Data operasional Langkah 1–4 tidak berubah sampai Anda menekan tombol Terapkan hasil parsing.")
        st.text_area(
            "Laporan analisa awal objek (narasi lengkap)",
            key="na_initial_analysis_raw",
            height=300,
            placeholder=(
                "Tempel laporan lengkap di sini: identitas dan data lelang; klasifikasi kawasan; akses dan fasilitas; "
                "pembanding harga; risiko lingkungan/penguasaan/legal; buyer persona; temuan fasad/interior; dan tabel BoQ."
            ),
        )
        intake_col1, intake_col2 = st.columns([1, 2])
        with intake_col1:
            parse_initial_clicked = st.button(
                "🧠 Parse laporan → Langkah 1–4",
                type="primary",
                disabled=len(str(st.session_state.get("na_initial_analysis_raw") or "").strip()) < 150,
                use_container_width=True,
                key="na_parse_initial_analysis",
            )
        with intake_col2:
            st.caption("Blok JSON ChatGPT V1.0.30.5 divalidasi langsung oleh Python tanpa panggilan Gemini. Narasi tanpa blok JSON masih memakai Gemini fallback; input identik disimpan dalam cache sesuai schema.")
        report_text_preview = str(st.session_state.get("na_initial_analysis_raw") or "").strip()
        direct_chatgpt_payload = has_chatgpt_structured_payload(report_text_preview)
        if not GEMINI_KEY and not direct_chatgpt_payload:
            st.info("GEMINI_API_KEY belum tersedia. Tempelkan output ChatGPT yang memuat blok data PFMS V1.0.30.5 agar dapat divalidasi langsung tanpa Gemini, atau gunakan editor manual.")
        if parse_initial_clicked:
            report_text = str(st.session_state.get("na_initial_analysis_raw") or "").strip()
            cache_key = initial_analysis_cache_key(report_text, GEMINI_MODEL)
            parse_cache = st.session_state.setdefault("na_initial_analysis_parse_cache", {})
            parser_label = "CHATGPT_STRUCTURED_V1.0.30.5" if has_chatgpt_structured_payload(report_text) else GEMINI_MODEL
            expected_note = f"PFMS_INITIAL_ANALYSIS::{PARSER_SCHEMA_VERSION}::{parser_label}"
            parsed_result = parse_cache.get(cache_key)
            cache_hit_this_run = parsed_result is not None
            if parsed_result is None:
                try:
                    cached_document = next((
                        d for d in read_table("DOCUMENTS")
                        if str(d.get("document_hash") or "") == cache_key
                        and str(d.get("notes") or "") == expected_note
                        and d.get("extraction_json")
                    ), None)
                    cached_result = parse_json(cached_document.get("extraction_json"), {}) if cached_document else {}
                    if cached_result.get("schema_version") == PARSER_SCHEMA_VERSION:
                        parsed_result = cached_result
                        cache_hit_this_run = True
                        st.info("Laporan identik ditemukan di cache dokumen PFMS. Gemini tidak dipanggil ulang.")
                except Exception:
                    # A temporary Sheets/cache read issue must not block a user-initiated parse.
                    parsed_result = None
            if parsed_result is None:
                try:
                    spinner_text = (
                        "Python memvalidasi blok data ChatGPT dan memetakan field PFMS..."
                        if has_chatgpt_structured_payload(report_text)
                        else "Gemini fallback mengekstrak narasi ke schema PFMS..."
                    )
                    with st.spinner(spinner_text):
                        parsed_result = parse_initial_analysis_report(GEMINI_KEY, report_text, GEMINI_MODEL)
                    cache_hit_this_run = False
                    try:
                        existing_cache = next((d for d in read_table("DOCUMENTS") if str(d.get("document_hash") or "") == cache_key and str(d.get("notes") or "") == expected_note), None)
                        if not existing_cache:
                            append_record("DOCUMENTS", {
                                "document_id": f"IA-{cache_key[:16]}",
                                "property_id": str(st.session_state.get("loaded_property_id") or ""),
                                "file_name": "Initial analysis narrative.txt",
                                "mime_type": "text/plain",
                                "source_url": "",
                                "document_hash": cache_key,
                                "uploaded_at": iso_now(),
                                "notes": expected_note,
                                "extraction_json": safe_json(parsed_result),
                            })
                    except Exception as cache_exc:
                        st.warning(f"Parsing selesai, tetapi cache permanen tidak dapat disimpan: {cache_exc}. Hasil tetap tersedia dalam sesi ini.")
                except Exception as exc:
                    st.error(f"Parsing laporan awal gagal. Tidak ada data yang diterapkan: {exc}")
                    parsed_result = None
            if parsed_result is not None:
                parse_cache[cache_key] = parsed_result
                # Bound session cache growth while retaining recent parsed reports.
                while len(parse_cache) > 10:
                    oldest_key = next(iter(parse_cache))
                    if oldest_key == cache_key and len(parse_cache) > 1:
                        oldest_key = next(key for key in parse_cache if key != cache_key)
                    parse_cache.pop(oldest_key, None)
                st.session_state.na_initial_analysis_parsed = parsed_result
                st.session_state.na_initial_analysis_cache_key = cache_key
                st.session_state.na_initial_analysis_cache_hit = bool(cache_hit_this_run)
                st.success("Laporan berhasil diekstrak. Tinjau preview dan konflik sebelum menerapkan hasil ke Langkah 1–4.")
                st.rerun()

        parsed_intake = st.session_state.get("na_initial_analysis_parsed")
        if isinstance(parsed_intake, dict) and parsed_intake.get("schema_version") == PARSER_SCHEMA_VERSION:
            counts = parsed_intake.get("counts") or {}
            usage = parsed_intake.get("usage") or {}
            metric_cols = st.columns(4)
            metric_cols[0].metric("Pembanding valid", int(counts.get("comparables") or 0))
            metric_cols[1].metric("Risiko", int(counts.get("risks") or 0))
            metric_cols[2].metric("Fasilitas", int(counts.get("facilities") or 0))
            metric_cols[3].metric("Item BoQ", int(counts.get("boq_items") or 0))
            st.caption(f"Pembanding dikecualikan dari valuasi utama: {counts.get('comparables_excluded', 0)} · pembanding ditahan karena bukti harga belum cocok: {counts.get('comparables_unmapped', 0)}.")
            if usage.get("mode") == "direct_json_validation":
                st.success("Sumber ChatGPT berisi blok JSON canonical V1.0.30.5: data divalidasi langsung oleh Python; tidak ada ekstraksi Gemini kedua.")
            elif st.session_state.get("na_initial_analysis_cache_hit"):
                st.caption("Hasil ini dibaca dari cache; tidak ada permintaan Gemini baru untuk laporan ini.")
            elif usage.get("prompt_tokens") is not None or usage.get("output_tokens") is not None:
                st.caption(f"Pemakaian pada parsing tersimpan: {usage.get('api_calls', 1)} percobaan API · input {usage.get('prompt_tokens') or '—'} token · output {usage.get('output_tokens') or '—'} token · model {parsed_intake.get('model') or GEMINI_MODEL}. Ini bukan sisa kuota project Google.")
            with st.expander("Preview data yang akan masuk ke Langkah 1–4", expanded=True):
                prop_preview = parsed_intake.get("property") or {}
                st.markdown("**Langkah 1 — Identitas lelang dan legalitas**")
                st.json({k: v for k, v in prop_preview.items() if v not in (None, "")})
                st.markdown("**Langkah 2 — Survei, lokasi, dan risiko**")
                survey_preview = parsed_intake.get("survey") or {}
                st.write({k: v for k, v in survey_preview.items() if v not in (None, "", [], False)})
                loc_preview = parsed_intake.get("location") or {}
                st.write({k: v for k, v in loc_preview.items() if k != "facilities" and v not in (None, "", [])})
                if loc_preview.get("facilities"):
                    st.dataframe(pd.DataFrame(loc_preview["facilities"]), use_container_width=True, hide_index=True)
                risk_preview = parsed_intake.get("risks") or []
                if risk_preview:
                    st.dataframe(pd.DataFrame(risk_preview), use_container_width=True, hide_index=True)
                demand_preview = parsed_intake.get("buyer_demand") or {}
                if any(v for v in demand_preview.values()):
                    st.markdown("**Buyer Demand & Positioning (diteruskan ke Location/Market Intelligence)**")
                    st.json(demand_preview)
                st.markdown("**Langkah 3 — Pembanding pasar**")
                comp_preview = parsed_intake.get("comparable_candidates") or parsed_intake.get("comparables") or []
                if comp_preview:
                    validated_count = int(counts.get("comparables") or 0)
                    pending_count = int(counts.get("comparables_pending_review") or 0)
                    st.caption(f"Total kandidat diekstrak: {len(comp_preview)} · tervalidasi otomatis: {validated_count} · menunggu verifikasi Owner: {pending_count}. Kandidat pending tetap masuk editor dengan tanda exclude dari Market Engine.")
                    st.dataframe(pd.DataFrame(comp_preview), use_container_width=True, hide_index=True)
                else:
                    st.caption("Tidak ada kandidat pembanding bernama yang berhasil diekstrak dari laporan.")
                unmapped_comps = parsed_intake.get("unmapped_comparables") or []
                if unmapped_comps:
                    with st.expander(f"Detail kandidat pending — tetap berada di editor, alasan verifikasi ({len(unmapped_comps)})", expanded=True):
                        st.dataframe(pd.DataFrame(unmapped_comps), use_container_width=True, hide_index=True)
                st.markdown("**Langkah 4 — BoQ / RAB**")
                boq_preview = parsed_intake.get("boq") or []
                if boq_preview:
                    st.dataframe(pd.DataFrame(boq_preview), use_container_width=True, hide_index=True)
                else:
                    st.caption("Tidak ada item BoQ yang berhasil diekstrak.")
                guidance_preview = parsed_intake.get("valuation_guidance") or {}
                if any(v is not None for v in guidance_preview.values()):
                    st.markdown("**Referensi rentang harga dari laporan analis (bukan FMV/ARV final PFMS)**")
                    st.json(guidance_preview)
            conflicts = parsed_intake.get("conflicts") or []
            missing_verify = parsed_intake.get("missing_or_unverified") or []
            validation_warnings = parsed_intake.get("validation_warnings") or []
            if conflicts:
                st.warning("Konflik data yang perlu diselesaikan: " + " | ".join(str(x) for x in conflicts))
            if missing_verify:
                with st.expander(f"Data/hal yang belum diverifikasi ({len(missing_verify)})", expanded=True):
                    for item in missing_verify:
                        st.write("• " + str(item))
            if validation_warnings:
                with st.expander(f"Peringatan validasi evidence ({len(validation_warnings)})", expanded=True):
                    for item in validation_warnings:
                        st.write("• " + str(item))
            with st.expander(f"Evidence kutipan ({len(parsed_intake.get('evidence') or [])})", expanded=False):
                st.dataframe(pd.DataFrame(parsed_intake.get("evidence") or []), use_container_width=True, hide_index=True)
            apply_mode = st.radio(
                "Cara menerapkan hasil parsing",
                ["Isi kolom kosong dan gabungkan tabel tanpa duplikasi", "Ganti field/tabel terkait dengan hasil laporan ini"],
                index=0,
                key="na_initial_analysis_apply_mode",
                horizontal=True,
            )
            apply_col, clear_col = st.columns([2, 1])
            with apply_col:
                if st.button("✅ Terapkan hasil parsing ke Langkah 1–4", type="primary", use_container_width=True, key="na_apply_initial_analysis"):
                    overwrite = apply_mode.startswith("Ganti")
                    patch = build_initial_analysis_patch(parsed_intake, dict(st.session_state), overwrite=overwrite)
                    apply_initial_analysis_patch(st.session_state, patch)
                    st.session_state.na_initial_analysis_apply_warnings = patch.get("_initial_analysis_apply_warnings", [])
                    st.session_state.na_initial_analysis_applied = True
                    st.session_state.na_initial_analysis_applied_at = iso_now()
                    st.session_state.na_analysis_step = 1
                    st.success("Hasil parsing diterapkan ke draft Langkah 1–4. Status legal, status hunian, struktur, dan persetujuan biaya tetap memerlukan konfirmasi Owner.")
                    st.rerun()
            with clear_col:
                if st.button("Hapus preview", use_container_width=True, key="na_clear_initial_preview"):
                    st.session_state.pop("na_initial_analysis_parsed", None)
                    st.session_state.pop("na_initial_analysis_cache_key", None)
                    st.rerun()
        if st.session_state.get("na_initial_analysis_meta"):
            intake_meta = st.session_state.na_initial_analysis_meta
            st.success("Draft hasil parsing sudah pernah diterapkan ke Langkah 1–4.")
            st.caption(f"Schema {intake_meta.get('schema_version')} · diparse {intake_meta.get('parsed_at')} · sumber hash {str(intake_meta.get('source_hash') or '')[:12]}…")
        if st.session_state.get("na_initial_analysis_apply_warnings"):
            with st.expander("Catatan penerapan ke form", expanded=False):
                for item in st.session_state.na_initial_analysis_apply_warnings:
                    st.write("• " + str(item))

    st.caption("Parser dokumen lelang di bawah tetap tersedia untuk membaca dan mencocokkan tanggal/ketentuan resmi dari PDF atau foto KPKNL. Gunakan bila laporan awal belum memuat bukti dokumen resmi; hasilnya perlu dibandingkan dengan data Step 1.")
    uploaded = st.file_uploader("Upload pengumuman lelang (PDF, PNG, JPG, WEBP)", type=["pdf", "png", "jpg", "jpeg", "webp"], key="na_document")
    if st.button("Parse dengan Gemini AI", type="secondary", disabled=uploaded is None):
        try:
            mime = uploaded.type or "application/octet-stream"
            raw_document = uploaded.getvalue()
            digest = file_sha256(raw_document)
            cached_document = next((d for d in read_table("DOCUMENTS") if d.get("document_hash") == digest and d.get("extraction_json")), None)
            cached_extraction = parse_json(cached_document.get("extraction_json"), {}) if cached_document else {}
            if cached_document and cached_extraction.get("extraction_schema_version") == "AUCTION_EXTRACT_V2":
                extracted = cached_extraction
                st.info("Dokumen yang sama sudah pernah diparse dengan skema tanggal terbaru. Hasil cache digunakan; Gemini tidak dipanggil ulang.")
            else:
                if cached_document:
                    st.info("Dokumen pernah diparse dengan skema lama. Dokumen diparse ulang satu kali agar tanggal KPKNL dan evidence terbaca dengan benar.")
                if not GEMINI_KEY:
                    st.error("GEMINI_API_KEY belum dikonfigurasi dan belum ada hasil cache untuk dokumen ini. Isi Secrets atau gunakan pengisian manual.")
                    extracted = None
                else:
                    with st.spinner("Gemini membaca dokumen dan menilai fasad dalam satu permintaan..."):
                        extracted = extract_auction_document(GEMINI_KEY, raw_document, mime, uploaded.name, GEMINI_MODEL)
            if extracted is not None:
                st.session_state.parse_info = extracted
                field_map = {
                    "lot_code":"na_lot_code", "name":"na_name", "auction_office":"na_office", "seller":"na_seller", "auction_type":"na_auction_type", "bid_method":"na_bid_method",
                    "auction_time":"na_auction_time", "address":"na_address", "district":"na_district", "province":"na_province", "auction_limit":"na_limit",
                    "deposit_amount":"na_deposit", "bid_increment":"na_increment", "certificate_type":"na_certificate", "certificate_no":"na_certificate_no",
                    "land_area":"na_land", "building_area":"na_building", "njop":"na_njop", "auction_url":"na_auction_url", "property_type":"na_property_type", "bedrooms":"na_bedrooms", "bathrooms":"na_bathrooms", "rights_expiry":"na_rights_expiry",
                }
                for src, dst in field_map.items():
                    val = extracted.get(src)
                    if val not in (None, "") and (dst not in st.session_state or st.session_state.get(dst) in (None, "")): st.session_state[dst] = val
                # KPKNL dates prefill editable date pickers. A newly parsed source
                # document refreshes those values; users may edit them afterward.
                apply_extracted_auction_dates(st.session_state, extracted, document_hash=digest)
                st.session_state.na_auction_date_provenance = {
                    "source_file": extracted.get("source_file_name") or uploaded.name,
                    "document_sha256": extracted.get("document_sha256") or digest,
                    "auction_date_evidence": (extracted.get("field_evidence") or {}).get("auction_date", ""),
                    "deposit_deadline_evidence": (extracted.get("field_evidence") or {}).get("deposit_deadline", ""),
                }
                st.session_state.na_facade_ai = extracted.get("facade_assessment") or ""
                st.session_state.na_extraction_evidence = extracted.get("field_evidence", {})
                st.session_state.na_extraction_conflicts = extracted.get("conflicts", [])
                st.success("Ekstraksi selesai. Nilai yang ditemukan sudah diisikan ke form; data yang tidak ditemukan dibiarkan kosong.")
                st.rerun()
        except Exception as exc: st.error(str(exc))
    if uploaded and not GEMINI_KEY: st.warning("GEMINI_API_KEY belum dikonfigurasi. Pengisian manual tetap tersedia.")
    if st.session_state.parse_info:
        with st.expander("Hasil parsing Gemini dan evidence", expanded=True):
            d = st.session_state.parse_info
            st.write(d.get("facade_assessment", "Tidak ada deskripsi fasad."))
            if d.get("facade_visible_findings"): st.write("Temuan terlihat:", d["facade_visible_findings"])
            if d.get("facade_unknowns"): st.write("Tidak dapat dipastikan:", d["facade_unknowns"])
            if d.get("conflicts"): st.warning("Konflik: " + "; ".join(d["conflicts"]))
            if d.get("field_evidence"): st.json(d["field_evidence"])

    st.markdown("---")
    if "na_analysis_step" not in st.session_state:
        st.session_state.na_analysis_step = 1
    active_step = max(1, min(4, safe_int(st.session_state.na_analysis_step, 1)))
    step_titles = ["Data Lelang & Legal", "Survei & Risiko", "Harga Pembanding", "Biaya & RAB"]
    step_cols = st.columns(4)
    for step_index, step_title in enumerate(step_titles, start=1):
        with step_cols[step_index - 1]:
            if step_index < active_step:
                st.success(f"✓ LANGKAH {step_index}\n{step_title}")
            elif step_index == active_step:
                st.info(f"● LANGKAH {step_index}\n{step_title}")
            else:
                st.caption(f"LANGKAH {step_index}\n{step_title}")
    st.progress(active_step / 4, text=f"Langkah {active_step} dari 4 · Selesaikan tahapan secara berurutan")
    # Keep the optional survey uploader mounted across all steps so files are
    # not discarded when Streamlit cleans widgets from hidden sections.
    
    if active_step == 1:
        st.subheader("Identitas lelang")
        c1,c2,c3 = st.columns(3)
        with c1:
            set_default("na_lot_code", ""); st.text_input("Kode lot", key="na_lot_code")
            set_default("na_name", ""); st.text_input("Nama objek", key="na_name")
            set_default("na_complex", ""); st.text_input("Nama kompleks/perumahan", key="na_complex")
            set_default("na_auction_date", "")
            st.session_state.na_auction_date = prefilled_editable_date_picker(
                "Tanggal lelang", st.session_state.na_auction_date, "na_auction_date",
                help_text="Terisi otomatis dari dokumen KPKNL. Tetap dapat dikoreksi melalui date picker."
            )
            set_default("na_auction_time", ""); st.text_input("Jam lelang", key="na_auction_time")
        with c2:
            set_default("na_office", ""); st.text_input("KPKNL", key="na_office")
            set_default("na_seller", ""); st.text_input("Penjual/kreditur", key="na_seller")
            set_default("na_auction_type", ""); st.selectbox("Jenis lelang", ["", "Eksekusi Hak Tanggungan", "Eksekusi Pengadilan", "AYDA", "Lelang sukarela", "Lainnya"], key="na_auction_type")
            set_default("na_bid_method", ""); st.text_input("Cara penawaran (sesuai KPKNL)", key="na_bid_method", placeholder="Contoh: OPEN BIDDING")
            set_default("na_auction_url", ""); st.text_input("URL pengumuman lelang", key="na_auction_url")
            set_default("na_deposit_deadline", "")
            st.session_state.na_deposit_deadline = prefilled_editable_date_picker(
                "Batas setor uang jaminan", st.session_state.na_deposit_deadline, "na_deposit_deadline",
                help_text="Terisi otomatis dari dokumen KPKNL. Tetap dapat dikoreksi melalui date picker."
            )
            # Pre-win display is a scenario only. The actual estimate is refreshed
            # from the real win date in the WON/ACTIVE workflow.
            current_auction_date = st.session_state.get("na_auction_date", "")
            document_payment_date = st.session_state.get("na_payment_deadline_document_value", "")
            document_payment_auction_date = st.session_state.get("na_payment_deadline_document_auction_date", "")
            explicit_payment_date = document_payment_date if current_auction_date and current_auction_date == document_payment_auction_date else ""
            payment_due = derive_payment_deadline(
                current_auction_date,
                auction_type=st.session_state.get("na_auction_type", ""),
                auction_limit=st.session_state.get("na_limit", 0),
                explicit_deadline=explicit_payment_date,
            )
            st.session_state.na_payment_deadline = payment_due.get("payment_deadline", "")
            st.session_state.na_payment_deadline_basis = payment_due.get("payment_deadline_basis", "")
            st.session_state.na_payment_deadline_source = payment_due.get("payment_deadline_source", "")
            if st.session_state.na_payment_deadline:
                if st.session_state.get("na_payment_deadline_source") == "Dokumen KPKNL":
                    st.info(f"**Batas pelunasan yang tertulis pada dokumen KPKNL:** {_indonesian_date_label(st.session_state.na_payment_deadline)}. Ikuti dokumen resmi tersebut.")
                else:
                    st.info(f"**Informasi internal jika menang pada tanggal lelang:** perkiraan lima hari kerja jatuh pada {_indonesian_date_label(st.session_state.na_payment_deadline)}. Ini bukan tenggat resmi.")
                st.caption(st.session_state.na_payment_deadline_basis)
            else:
                st.caption("Perkiraan lima hari kerja akan muncul setelah tanggal lelang diketahui.")
            if st.session_state.get("na_auction_date_document_hash"):
                st.caption("Tanggal lelang dan setor jaminan diisi otomatis dari dokumen KPKNL. Keduanya tetap dapat dikoreksi melalui date picker.")
        with c3:
            set_default("na_address", ""); st.text_input("Alamat objek", key="na_address")
            set_default("na_district", ""); st.text_input("Desa/Kecamatan/Kabupaten", key="na_district")
            set_default("na_province", ""); st.text_input("Provinsi", key="na_province")
        coord1, coord2 = st.columns(2)
        with coord1:
            set_default("na_latitude", None); st.number_input("Latitude objek (opsional)", min_value=-90.0, max_value=90.0, value=st.session_state.na_latitude, step=0.000001, format="%.6f", key="na_latitude", help="Salin koordinat pin objek dari Google Maps. Dipakai untuk mencari pembanding berdasar radius, bukan batas administrasi.")
        with coord2:
            set_default("na_longitude", None); st.number_input("Longitude objek (opsional)", min_value=-180.0, max_value=180.0, value=st.session_state.na_longitude, step=0.000001, format="%.6f", key="na_longitude", help="Salin koordinat pin objek dari Google Maps.")
        st.caption("Untuk pembanding lintas desa/kecamatan, isi latitude dan longitude objek serta masing-masing listing. Sistem mengukur jarak garis lurus; batas administrasi tidak otomatis menggugurkan listing.")
        st.markdown("**Nilai dan karakteristik objek**")
        c1,c2,c3,c4 = st.columns(4)
        with c1:
            set_default("na_limit", None); st.number_input("Nilai limit (Rp)", min_value=0, step=1_000_000, value=st.session_state.na_limit, key="na_limit")
            set_default("na_deposit", None); st.number_input("Uang jaminan (Rp)", min_value=0, step=1_000_000, value=st.session_state.na_deposit, key="na_deposit")
        with c2:
            set_default("na_increment", None); st.number_input("Kelipatan bid (Rp)", min_value=0, step=100_000, value=st.session_state.na_increment, key="na_increment", help="Wajib diverifikasi dari ketentuan penawaran lelang.")
            set_default("na_njop", None); st.number_input("NJOP (Rp)", min_value=0, step=1_000_000, value=st.session_state.na_njop, key="na_njop")
        with c3:
            set_default("na_land", None); st.number_input("Luas tanah (m²)", min_value=0.0, step=1.0, value=st.session_state.na_land, key="na_land")
            set_default("na_building", None); st.number_input("Luas bangunan (m²)", min_value=0.0, step=1.0, value=st.session_state.na_building, key="na_building")
        with c4:
            set_default("na_certificate", ""); st.selectbox("Jenis sertifikat", ["", "SHM", "SHGB/HGB", "Hak lain"], key="na_certificate")
            set_default("na_certificate_no", ""); st.text_input("Nomor sertifikat/hak", key="na_certificate_no")
        set_default("na_rights_expiry", "")
        st.session_state.na_rights_expiry = optional_date_picker("Tanggal berakhir hak SHGB (jika ada)", st.session_state.na_rights_expiry, "na_rights_expiry")
        c1,c2 = st.columns(2)
        with c1:
            set_default("na_bedrooms", None); st.number_input("Jumlah kamar tidur", min_value=0, step=1, value=st.session_state.na_bedrooms, key="na_bedrooms")
        with c2:
            set_default("na_bathrooms", None); st.number_input("Jumlah kamar mandi", min_value=0, step=1, value=st.session_state.na_bathrooms, key="na_bathrooms")
        set_default("na_property_type", ""); property_type_options = ["", "Rumah 1 lantai", "Rumah 2 lantai", "Cluster/modern", "Rumah kecil/standar", "Rumah besar", "Ruko", "Tanah kosong", "Lainnya"]
        if st.session_state.na_property_type and st.session_state.na_property_type not in property_type_options: property_type_options.append(st.session_state.na_property_type)
        st.selectbox("Tipe properti", property_type_options, key="na_property_type")
        set_default("na_floor_count", 1); st.number_input("Jumlah lantai bangunan", min_value=1, max_value=5, step=1, key="na_floor_count", help="Digunakan untuk memperkirakan tapak atap dari luas bangunan total. Periksa bila luas tiap lantai berbeda.")
        set_default("na_building_footprint", None); st.number_input("Luas tapak lantai dasar (m², opsional)", min_value=0.0, step=1.0, value=st.session_state.na_building_footprint, key="na_building_footprint", help="Isi jika diketahui dari site plan/pengukuran. Lebih akurat untuk luas atap daripada LB dibagi jumlah lantai.")
        st.markdown("**Verifikasi legal (berdasarkan dokumen/keterangan resmi yang dapat ditelusuri)**")
        set_default("na_legal_verified", False); st.checkbox("Identitas objek dan dokumen hak sudah saya cocokkan", key="na_legal_verified")
        set_default("na_skpt_verified", False); st.checkbox("Saya sudah memeriksa SKPT dari KPKNL dan mencocokkan objek/hak dengan pengumuman lelang", key="na_skpt_verified", help="SKPT menjadi dasar penting pemeriksaan status tanah pada tanggal penerbitan. Ini dicatat sebagai verifikasi Owner, bukan jaminan absolut atas fakta di luar dokumen.")
        set_default("na_skpt_notes", ""); st.text_input("Catatan/nomor atau tanggal SKPT (opsional)", key="na_skpt_notes")
        original_document_options = [
            "Belum diverifikasi",
            "Asli di bank/kreditur dan siap diserahkan",
            "Asli di bank/kreditur tetapi mekanisme serah terima belum dikonfirmasi",
            "Lokasi dokumen asli belum diketahui",
        ]
        set_default("na_original_certificate_status", "Belum diverifikasi")
        st.selectbox("Status dokumen asli sertifikat (catatan administrasi)", original_document_options, key="na_original_certificate_status", help="Catat informasi serah-terima dokumen asli dari bank/kreditur. Bila SKPT sudah diperiksa dan objek cocok dengan pengumuman KPKNL, status dokumen asli ini menjadi tindak lanjut administrasi/pasca-lelang, bukan veto otomatis atas kelayakan investasi.")
        set_default("na_dispute", False); st.checkbox("Ada indikasi sengketa/ketidaksesuaian yang masih perlu diklarifikasi", key="na_dispute")
        set_default("na_fatal_legal_confirmed", False); st.checkbox("Gugatan/klaim material atau cacat hak telah diverifikasi dan dinilai tidak dapat dimitigasi (HARD STOP)", key="na_fatal_legal_confirmed")
        set_default("na_fatal_access_environment", False); st.checkbox("Tidak ada akses jalan legal atau objek berada di zona bahaya permanen yang telah diverifikasi dan tidak dapat dimitigasi (HARD STOP)", key="na_fatal_access_environment")
        set_default("na_npoptkp_eligible", False); st.checkbox("Objek memenuhi syarat NPOPTKP/perolehan pertama (sudah diverifikasi)", key="na_npoptkp_eligible", help="Jika belum dapat diverifikasi, biarkan tidak dicentang agar estimasi BPHTB konservatif.")
        st.markdown("**Aturan pajak & biaya untuk wilayah objek**")
        current_rules_for_object = get_rules()
        tc1,tc2,tc3 = st.columns(3)
        with tc1:
            set_default("na_tax_region", st.session_state.get("na_district", "")); st.text_input("Wilayah aturan pajak (kabupaten/kota)", key="na_tax_region")
            set_default("na_bphtb_rate", float(current_rules_for_object["bphtb_rate_pct"])); st.number_input("Tarif BPHTB objek (%)", min_value=0.0, max_value=20.0, step=0.5, key="na_bphtb_rate")
        with tc2:
            set_default("na_npoptkp", safe_int(current_rules_for_object["npoptkp"])); st.number_input("NPOPTKP objek (Rp)", min_value=0, step=5_000_000, key="na_npoptkp")
            set_default("na_buyer_fee", float(current_rules_for_object["buyer_auction_fee_pct"])); st.number_input("Bea lelang pembeli (%)", min_value=0.0, max_value=20.0, step=0.5, key="na_buyer_fee")
        with tc3:
            set_default("na_tax_rule_source", ""); st.text_input("URL sumber aturan resmi", key="na_tax_rule_source")
            set_default("na_tax_verified", False); st.checkbox("Saya sudah memverifikasi tarif dan dasar pengenaan untuk objek ini", key="na_tax_verified")
        step1_missing = analysis_step1_missing(st.session_state)
        if step1_missing:
            st.warning("Lengkapi data wajib sebelum melanjutkan: " + "; ".join(step1_missing))
        st.button("LANJUT KE SURVEI →", type="primary", use_container_width=True,
                  disabled=bool(step1_missing), on_click=_persist_and_go_analysis_step, args=(2,), key="na_go_step_2")

    if active_step == 2:
        st.subheader("Survei lapangan dan kondisi penghuni")
        st.caption("Catat fakta lapangan dan asumsi Owner secara terpisah. Informasi yang belum dapat dilihat tidak otomatis membatalkan studi; sistem akan memberi label ketidakpastian dan menghitung cadangan/skenario.")
        statuses = list(OCCUPANCY_DEFAULTS.keys())
        set_default("na_survey_status", "Belum Survei")
        prior_status = st.session_state.get("na_last_occupancy", st.session_state.na_survey_status)
        st.selectbox("Status survei dan penghuni", statuses, key="na_survey_status")
        survey_photos = st.file_uploader("Foto hasil survei (opsional; pilih beberapa foto)", type=["jpg", "jpeg", "png", "webp"], accept_multiple_files=True, key="na_survey_photos")
        st.caption("Foto survei tidak otomatis dikirim ke Gemini. Bila Google Drive archive diaktifkan, foto disimpan ke folder Drive dan metadata/hash dicatat di database.")
        if st.session_state.na_survey_status == "Belum Survei": st.warning("Objek belum disurvei. Anda tetap dapat membuat feasibility study menggunakan asumsi Owner dan cadangan risiko; hasilnya akan ditandai provisional.")
        if st.session_state.na_survey_status != prior_status:
            defaults = OCCUPANCY_DEFAULTS[st.session_state.na_survey_status]
            st.session_state.na_possession_cost = defaults["expected_cost"]
            st.session_state.na_possession_months = float(defaults["months"])
            st.session_state.na_possession_risk_reserve = defaults["risk_reserve"]
            st.session_state.na_last_occupancy = st.session_state.na_survey_status
        defaults = OCCUPANCY_DEFAULTS[st.session_state.na_survey_status]
        c1,c2,c3 = st.columns(3)
        with c1:
            set_default("na_possession_cost", defaults["expected_cost"]); st.number_input("Estimasi biaya penguasaan/pengosongan (Rp)", min_value=0, step=1_000_000, key="na_possession_cost")
        with c2:
            set_default("na_possession_months", float(defaults["months"])); st.number_input("Waktu penguasaan (bulan)", min_value=0.0, step=0.5, key="na_possession_months")
        with c3:
            set_default("na_possession_risk_reserve", defaults["risk_reserve"]); st.number_input("Cadangan risiko penguasaan (Rp)", min_value=0, step=1_000_000, key="na_possession_risk_reserve")
        occupancy_text = str(st.session_state.na_survey_status or "").lower()
        is_currently_occupied = "dihuni" in occupancy_text and "tidak dihuni" not in occupancy_text and "kosong" not in occupancy_text
        set_default("na_possession_plan_confirmed", False)
        if is_currently_occupied:
            st.checkbox(
                "Rencana pengosongan/cash-for-keys, jadwal, dan pembiayaannya sudah dibicarakan serta didokumentasikan",
                key="na_possession_plan_confirmed",
                help="Ini bukan jaminan penghuni pasti keluar. Centang hanya bila ada komunikasi dan rencana yang dapat ditunjukkan kembali.",
            )
        else:
            st.caption("Konfirmasi rencana pengosongan hanya diperlukan untuk objek yang masih berpenghuni.")
        set_default("na_survey_date", date.today().isoformat())
        survey_date_value = st.date_input("Tanggal survei", value=as_date(st.session_state.na_survey_date), disabled=st.session_state.na_survey_status == "Belum Survei", key="na_survey_date_picker")
        st.session_state.na_survey_date = "" if st.session_state.na_survey_status == "Belum Survei" else survey_date_value.isoformat()
        set_default("na_road_width", None); st.number_input("Lebar jalan (meter)", min_value=0.0, step=0.5, value=st.session_state.na_road_width, key="na_road_width")
        set_default("na_access", ""); st.selectbox("Akses jalan", ["", "2 Mobil", "1 Mobil", "Gang"], key="na_access")
        set_default("na_physical_condition", "Belum diketahui")
        physical_options = ["Belum diketahui", "Siap huni", "Renovasi kosmetik", "Renovasi ringan", "Renovasi sedang", "Renovasi berat", "Hitung tanah"]
        if st.session_state.na_physical_condition and st.session_state.na_physical_condition not in physical_options: physical_options.append(st.session_state.na_physical_condition)
        st.selectbox("Kondisi fisik umum", physical_options, key="na_physical_condition")
        set_default("na_structure_verified_safe", False); st.checkbox("Struktur utama/pondasi/dinding penopang sudah diperiksa secara teknis", key="na_structure_verified_safe", help="Centang hanya bila memang diperiksa secara memadai.")
        set_default("na_building_age_years", 0.0); st.number_input("Usia bangunan (tahun, jika diketahui)", min_value=0.0, max_value=150.0, step=1.0, key="na_building_age_years")
        set_default("na_owner_assessed_structure_safe", False); st.checkbox("Menurut penilaian visual Owner, struktur tampak aman meski belum diperiksa teknis", key="na_owner_assessed_structure_safe", help="Mencatat asumsi Owner, bukan pengganti inspeksi teknik. Sistem tetap mempertahankan buffer risiko.")
        set_default("na_structure_assessment_notes", ""); st.text_input("Dasar penilaian Owner (contoh: bangunan 3 tahun, tidak tampak retak mayor)", key="na_structure_assessment_notes")
        set_default("na_interior_inspected", False); st.checkbox("Interior sudah diperiksa", key="na_interior_inspected")
        set_default("na_facade_manual", st.session_state.get("na_facade_ai", "")); st.text_area("Kondisi bangunan yang terlihat / deskripsi fasad (hasil AI dapat diedit)", key="na_facade_manual", height=90)
        set_default("na_survey_notes", ""); st.text_area("Catatan kondisi objek dan survei (penghuni, interior, utilitas, banjir, struktur)", key="na_survey_notes", height=100)
        with st.expander("Informasi lokasi & fasilitas sekitar (opsional — cukup poin penting)", expanded=False):
            set_default("na_location_context", "")
            st.text_area(
                "Fasilitas, akses, karakter lingkungan, dan hambatan sekitar",
                key="na_location_context",
                height=125,
                placeholder="Contoh: tier/kategori kawasan; akses jalan dan waktu tempuh aktual; sekolah/pasar/rumah sakit/stasiun; kondisi lingkungan; titik macet/banjir; area pembatas; proyek infrastruktur yang statusnya sudah diverifikasi. Sertakan sumber/tanggal bila ada.",
                help="Tidak perlu membuat laporan panjang. 5–10 poin faktual sudah cukup. Bedakan pengamatan Owner dengan informasi yang belum diverifikasi.",
            )
        set_default("na_fatal_security_threat", False); st.checkbox("Ada ancaman keamanan/perlawanan fisik yang telah diverifikasi dan tidak dapat diterima (HARD STOP)", key="na_fatal_security_threat")
        st.markdown("### Risk register dan mitigasi")
        st.caption("Pilih risiko yang relevan; sistem mengisi deskripsi, skor awal, mitigasi dan cadangan indikatif. Anda tetap dapat mengubah seluruh nilai. Cadangan risiko menambah kebutuhan kas, bukan biaya profit sampai benar-benar terpakai.")
        risk_columns = RISK_EDITOR_COLUMNS
        if st.session_state.get("na_risk_editor_schema_version") != 2:
            for legacy_key in ("na_risk_editor_widget", "na_risk_editor_widget_v103", "na_risk_editor_widget_v104"):
                st.session_state.pop(legacy_key, None)
            st.session_state.na_risk_editor_schema_version = 2
        if "na_risk_editor" not in st.session_state:
            st.session_state.na_risk_editor = pd.DataFrame(columns=risk_columns)
        with st.container(border=True):
            st.markdown("**Tambah risiko dari daftar terpandu**")
            selected_risk = st.selectbox("Pilih risiko umum", [""] + list(RISK_PRESETS.keys()), key="na_risk_preset_choice")
            if st.button("＋ Tambahkan risiko terpilih", disabled=not selected_risk, key="na_add_risk_preset"):
                rows_now = st.session_state.na_risk_editor.to_dict(orient="records")
                existing_desc = {str(r.get("risk_description", "")).strip().lower() for r in rows_now}
                preset = dict(RISK_PRESETS[selected_risk])
                if preset["risk_description"].strip().lower() not in existing_desc:
                    rows_now.append(preset)
                    st.session_state.na_risk_editor = normalize_risk_editor_frame(pd.DataFrame(rows_now, columns=risk_columns))
                    st.session_state.na_risk_reviewed = False
                    st.session_state.na_risk_reviewed_signature = ""
                    for widget_key in ["na_risk_editor_widget", "na_risk_editor_widget_v103", "na_risk_editor_widget_v104"]:
                        if widget_key in st.session_state:
                            del st.session_state[widget_key]
                    st.rerun()
                else:
                    st.info("Risiko tersebut sudah ada di register.")
            st.caption("Cadangan yang terisi otomatis adalah placeholder konservatif untuk membantu mulai mengisi, bukan tarif resmi. Ubah sesuai kondisi objek dan estimasi yang dapat dipertanggungjawabkan.")
        risk_frame = normalize_risk_editor_frame(st.session_state.na_risk_editor)
        st.session_state.na_risk_editor = risk_frame.copy()
        risk_edited = st.data_editor(risk_frame, num_rows="dynamic", use_container_width=True, key="na_risk_editor_widget_v104", column_config={
            "category": st.column_config.TextColumn("Kategori"),
            "risk_description": st.column_config.TextColumn("Risiko / temuan"),
            "probability_1_5": st.column_config.NumberColumn("Kemungkinan (1–5)", min_value=1, max_value=5, step=1),
            "impact_1_5": st.column_config.NumberColumn("Dampak (1–5)", min_value=1, max_value=5, step=1),
            "cost_reserve": st.column_config.NumberColumn("Cadangan tambahan kas (Rp)", min_value=0, format="Rp %.0f", help="Hanya cadangan tambahan yang belum tercakup dalam contingency RAB atau cadangan kondisi tersembunyi."),
            "exit_price_discount_pct": st.column_config.NumberColumn("Diskon exit (%)", min_value=0.0, max_value=50.0, step=0.5, help="Opsional. Hanya isi jika risiko memiliki dasar yang masuk akal untuk menurunkan harga jual. Diskon diterapkan ke FMV AS-IS dan ARV AFTER REPAIR secara multiplikatif."),
            "holding_delay_months": st.column_config.NumberColumn("Tambahan holding (bln)", min_value=0.0, max_value=36.0, step=0.5, help="Opsional. Tambahan waktu akibat risiko ini. Akan menambah holding cost dan menurunkan MAO melalui perhitungan biaya/durasi."),
            "impact_basis": st.column_config.TextColumn("Dasar dampak / sumber"),
            "critical": st.column_config.CheckboxColumn("Risiko kritis?"),
            "hard_stop_confirmed": st.column_config.CheckboxColumn("Hard stop terverifikasi?", help="Centang hanya untuk risiko fatal yang tidak dapat diterima/tidak dapat dimitigasi, bukan sekadar risiko yang masih perlu ditangani."),
            "mitigation": st.column_config.TextColumn("Mitigasi / tindakan"),
            "status": st.column_config.SelectboxColumn("Status", options=["Open", "Mitigated", "Resolved"]),
        })
        risk_edited = normalize_risk_editor_frame(risk_edited)
        st.session_state.na_risk_current = risk_edited.to_dict(orient="records")
        st.session_state.na_risk_editor = risk_edited.copy()
        if len(risk_edited):
            st.caption("Skor risiko dihitung otomatis: kemungkinan × dampak. Cadangan kas menambah kebutuhan likuiditas, bukan otomatis biaya aktual. Diskon exit dan tambahan holding hanya diterapkan bila Owner mengisi dasar dampak/sumber; risiko tanpa dasar tidak mengubah harga atau waktu secara otomatis. Nilai dampak harus menghindari penghitungan ganda antar-risiko.")
        location_preview = extract_owner_location_intelligence(
            st.session_state.get("na_location_context", ""), risk_edited.to_dict(orient="records")
        )
        if any(location_preview.get(key) for key in ("findings", "facility_mentions", "area_character_signals", "buyer_persona_signals", "infrastructure_catalysts")):
            with st.expander("Hasil pembacaan otomatis catatan lokasi", expanded=True):
                st.caption("Hasil ini adalah ekstraksi dari catatan Owner, bukan verifikasi independen. Sinyal lokasi perlu ditautkan ke Risk Register dan dinilai dampaknya.")
                for finding in location_preview.get("findings", []):
                    linked_text = f"Terkait baris Risk Register #{finding.get('linked_risk_register_row')}" if finding.get("linked_risk_register_row") else "Belum ada baris Risk Register yang cocok"
                    st.write(f"**{finding.get('title')}** · {finding.get('priority')} · {linked_text}")
                    st.caption("; ".join(finding.get("matched_owner_statements") or []))
                    if finding.get("requires_owner_review"):
                        st.warning(f"Perlu review Owner: {finding.get('impact_status')}")
                if location_preview.get("owner_market_tier"):
                    st.write(f"**Tier menurut Owner:** {location_preview['owner_market_tier']} (belum verifikasi independen)")
                if location_preview.get("area_character_signals"):
                    st.write("Karakter kawasan dari catatan: " + ", ".join(x.get("characteristic", "") for x in location_preview["area_character_signals"]))
                if location_preview.get("facility_mentions"):
                    st.write("Fasilitas yang disebut: " + ", ".join(x.get("category", "") for x in location_preview["facility_mentions"]))
                    for facility in location_preview["facility_mentions"]:
                        for proximity in facility.get("proximity_evidence", []):
                            st.caption(f"{proximity.get('term')}: {proximity.get('raw')} ({proximity.get('type')}) — berasal dari teks Owner; bukan rute terverifikasi.")
                if location_preview.get("buyer_persona_signals"):
                    st.write("Sinyal calon pembeli: " + ", ".join(x.get("persona", "") for x in location_preview["buyer_persona_signals"]))
        saved_location_snapshot = st.session_state.get("na_location_intelligence_snapshot") or {}
        if saved_location_snapshot:
            saved_result = saved_location_snapshot.get("result") if isinstance(saved_location_snapshot, dict) else None
            if isinstance(saved_result, dict):
                with st.expander("Snapshot historis pembacaan otomatis catatan lokasi", expanded=False):
                    st.caption(
                        f"Disimpan pada {saved_location_snapshot.get('generated_at') or 'waktu tidak tercatat'} · "
                        f"Engine {saved_location_snapshot.get('engine_version') or 'versi lama'} · "
                        "ini adalah hasil pada saat analisis sebelumnya disimpan, bukan hasil verifikasi eksternal."
                    )
                    st.json(saved_result)
        risk_signature = hashlib.sha256(safe_json(st.session_state.na_risk_current).encode("utf-8")).hexdigest()
        sync_review_confirmation(st.session_state, "na_risk_reviewed", "na_risk_reviewed_signature", risk_signature)
        st.checkbox("Saya sudah meninjau risiko yang relevan dan mitigasinya; saya memahami bahwa risiko yang belum terselesaikan dapat menahan keputusan GO.", key="na_risk_reviewed")
        st.session_state.na_risk_editor = risk_edited.copy()
        step2_missing = []
        if not st.session_state.get("na_survey_status"):
            step2_missing.append("Pilih status survei/penghuni (Belum Survei juga merupakan pilihan yang sah)")
        if not st.session_state.get("na_risk_reviewed", False):
            step2_missing.append("Tinjau dan konfirmasi risk register")
        if step2_missing:
            st.warning("Selesaikan tahap survei: " + "; ".join(step2_missing))
        b2, b2next = st.columns(2)
        with b2:
            st.button("← KEMBALI KE DATA LELANG", use_container_width=True, on_click=_persist_and_go_analysis_step, args=(1,), key="na_back_step_1")
        with b2next:
            st.button("LANJUT KE PEMBANDING →", type="primary", use_container_width=True,
                      disabled=bool(step2_missing), on_click=_persist_and_go_analysis_step, args=(3,), key="na_go_step_3")

    if active_step == 3:
        st.subheader("Data pembanding harga pasar")
        st.caption("Masukkan sekitar 10 listing unik yang paling relevan di sekitar objek. Satu rumah fisik = satu listing utama, meskipun dipasang di beberapa portal. Gemini membantu membaca konteks; angka, ukuran, URL, dan tanggal tetap harus dapat ditelusuri.")
        st.info("Tanggal publikasi iklan tidak wajib tersedia. **Tanggal ditemukan** adalah tanggal Anda mengumpulkan atau mencatat listing di PFMS. URL harus mengarah ke iklan rumah tertentu, bukan halaman pencarian atau daftar kategori.")
        set_default("na_comparable_paste", "")
        paste = st.text_area(
            "Paste narasi 5+ listing pasar",
            key="na_comparable_paste",
            height=270,
            placeholder="1. Rumah Hook Siap Huni...\n• Alamat & Posisi...\n• Harga Penawaran...\n• Spesifikasi Bangunan...\n• Sumber Listing...\n\n2. Rumah berikutnya...",
        )
        ai_col, csv_col = st.columns(2)
        with ai_col:
            parse_ai = st.button("🤖 Parse narasi dengan Gemini AI", type="primary", disabled=not bool(GEMINI_KEY), use_container_width=True)
        with csv_col:
            parse_csv = st.button("Impor CSV/TSV terstruktur", use_container_width=True)
        if not GEMINI_KEY:
            st.info("GEMINI_API_KEY belum dikonfigurasi. Input tabel manual/CSV tetap tersedia. Parsing narasi memerlukan Gemini API.")
        if parse_ai:
            try:
                narrative_digest = hashlib.sha256((paste or "").strip().encode("utf-8")).hexdigest()
                comparable_cache = st.session_state.setdefault("na_comparable_parse_cache", {})
                if narrative_digest in comparable_cache:
                    parsed_result = comparable_cache[narrative_digest]
                    st.info("Narasi identik sudah pernah diparsing pada sesi ini. Hasil cache digunakan; Gemini tidak dipanggil ulang.")
                else:
                    with st.spinner("Gemini mengelompokkan seluruh bullet ke masing-masing listing dan mengisi tabel..."):
                        parsed_result = parse_comparable_narrative(GEMINI_KEY, paste, GEMINI_MODEL)
                    comparable_cache[narrative_digest] = parsed_result
                parsed_rows = parsed_result.get("items", [])
                if not parsed_rows:
                    st.warning("Gemini tidak menemukan struktur listing. Pastikan setiap properti diawali nomor/judul yang jelas.")
                else:
                    st.session_state.na_comparables_editor = pd.DataFrame(parsed_rows)
                    st.session_state.na_comparable_parse_notes = parsed_result.get("parsing_notes", [])
                    st.session_state.na_comparable_parse_summary = {"count": len(parsed_rows), "captured_at": parsed_result.get("captured_at")}
                    for widget_key in ("na_comparables_editor_widget", "na_comparables_editor_widget_v2"):
                        st.session_state.pop(widget_key, None)
                    st.success(f"Berhasil diparsing menjadi {len(parsed_rows)} baris listing. Periksa dan koreksi hasil sebelum analisis.")
                    st.rerun()
            except Exception as exc:
                st.error(f"Parsing comparable dengan Gemini gagal: {exc}")
        if parse_csv:
            try:
                parsed = parse_comparable_paste(paste)
                if not parsed:
                    st.warning("Format CSV/TSV tidak terbaca. Untuk narasi listing, gunakan tombol Parse narasi dengan Gemini AI.")
                else:
                    st.session_state.na_comparables_editor = pd.DataFrame(parsed)
                    for widget_key in ("na_comparables_editor_widget", "na_comparables_editor_widget_v2"):
                        st.session_state.pop(widget_key, None)
                    st.success(f"{len(parsed)} baris CSV/TSV dimuat. Periksa kembali setiap kolom.")
                    st.rerun()
            except Exception as exc:
                st.error(f"Gagal membaca CSV/TSV: {exc}")
        if st.session_state.get("na_comparable_parse_summary"):
            summary = st.session_state.na_comparable_parse_summary
            st.caption(f"Parsing terakhir: {summary.get('count')} listing · tanggal tangkap sistem {summary.get('captured_at')}. Tanggal ini bukan tanggal publikasi iklan.")
            for note in st.session_state.get("na_comparable_parse_notes", []):
                st.warning(note)
        default_cols = COMPARABLE_EDITOR_COLUMNS
        if st.session_state.get("na_comparable_schema_version") != 8:
            for legacy_key in ("na_comparables_editor_widget", "na_comparables_editor_widget_v2"):
                st.session_state.pop(legacy_key, None)
            st.session_state.na_comparable_schema_version = 8
        if "na_comparables_editor" not in st.session_state:
            st.session_state.na_comparables_editor = pd.DataFrame([{c: None for c in default_cols} for _ in range(5)])
        else:
            st.session_state.na_comparables_editor = normalize_comparable_editor_frame(st.session_state.na_comparables_editor)
        st.caption("Untuk estimasi indikatif dibutuhkan minimal 3 pembanding unik yang memiliki nama, harga, minimal salah satu LT/LB, dan sumber yang dapat ditelusuri. Keputusan GO dapat mensyaratkan minimal 5 pembanding individual yang lebih kuat. Untuk rumah lelang/resale, tandai segmen Secondary atau Primary. Listing developer dipisahkan sebagai kompetisi bila tersedia pembanding secondary. Promo hanya mengurangi harga efektif bila nilai rupiahnya benar-benar terverifikasi. Gunakan ID objek fisik yang sama untuk mencegah rumah yang sama dihitung dua kali lintas portal.")
        comparable_editor_input = normalize_comparable_editor_frame(st.session_state.na_comparables_editor)
        # Streamlit DateColumn expects date-like values; normalize back to ISO strings after editing.
        for date_col in ("listing_date", "date_found"):
            if date_col in comparable_editor_input.columns:
                comparable_editor_input[date_col] = comparable_editor_input[date_col].apply(comparable_date_for_editor)
        edited = st.data_editor(comparable_editor_input, num_rows="dynamic", use_container_width=True, key="na_comparables_editor_widget_v2", column_config={
            "name": st.column_config.TextColumn("Nama listing"),
            "address": st.column_config.TextColumn("Alamat/lokasi"),
            "latitude": st.column_config.NumberColumn("Latitude", min_value=-90.0, max_value=90.0, format="%.6f", help="Koordinat pin properti dari Google Maps. Opsional, tetapi diperlukan untuk mengukur jarak lintas desa/kecamatan."),
            "longitude": st.column_config.NumberColumn("Longitude", min_value=-180.0, max_value=180.0, format="%.6f", help="Koordinat pin properti dari Google Maps. Opsional, tetapi diperlukan untuk mengukur jarak lintas desa/kecamatan."),
            "distance_m": st.column_config.NumberColumn("Jarak lurus (meter)", min_value=0, step=50, help="Isi jarak garis lurus dari objek target ke pembanding bila koordinat tidak diisi. Batas desa/kecamatan tidak membatasi pembanding."),
            "underlying_property_id": st.column_config.TextColumn("ID objek fisik (anti-duplikat)", help="Gunakan ID yang sama bila satu rumah dipasang di beberapa portal/agen. Opsional; jangan gunakan ID listing portal."),
            "market_segment": st.column_config.SelectboxColumn("Segmen pasar", options=["Tidak diketahui", "Secondary / resale", "Primary / developer"], help="Secondary menjadi pembanding utama untuk objek rumah lelang/resale. Primary dipisahkan sebagai kompetisi pasar."),
            "seller_type": st.column_config.SelectboxColumn("Jenis penjual", options=["", "Pemilik", "Agen", "Developer", "Tidak diketahui"]),
            "price": st.column_config.NumberColumn("Harga listing (Rp)", min_value=0, format="Rp %.0f"),
            "njop": st.column_config.NumberColumn("NJOP pembanding (Rp, opsional)", min_value=0, format="Rp %.0f", help="Isi hanya bila Anda benar-benar memiliki NJOP/SPPT pembanding tersebut."),
            "land_area": st.column_config.NumberColumn("LT (m²)", min_value=0),
            "building_area": st.column_config.NumberColumn("LB (m²)", min_value=0, help="Boleh kosong bila tidak tercantum; sistem dapat memakai pendekatan LT saja."),
            "condition": st.column_config.SelectboxColumn("Kondisi", options=["", "Siap Huni", "Butuh Renovasi", "Hitung Tanah"]),
            "access": st.column_config.SelectboxColumn("Akses", options=["", "2 Mobil", "1 Mobil", "Gang"]),
            "price_type": st.column_config.SelectboxColumn("Jenis harga", options=["Asking aktif", "Marked sold / perlu verifikasi", "Transaksi terverifikasi", "Over kredit / skema kewajiban"]),
            "promotion_claims": st.column_config.TextColumn("Klaim promosi (teks)"),
            "promotion_value_verified": st.column_config.CheckboxColumn("Nilai promo terverifikasi?", help="Centang hanya jika ada bukti nominal manfaat yang benar-benar mengurangi pengeluaran pembeli."),
            "verified_promotion_value": st.column_config.NumberColumn("Nilai promo terverifikasi (Rp)", min_value=0, format="Rp %.0f"),
            "source_platforms": st.column_config.TextColumn("Portal/platform sumber"),
            "source_url": st.column_config.TextColumn("URL sumber (dari input)"),
            "source_url_scope": st.column_config.SelectboxColumn("Jenis halaman sumber", options=["", "Listing individual", "Portal/domain only", "Portal pencarian/kategori", "Halaman venue/kompleks", "Perlu verifikasi"], help="Domain utama portal cukup sebagai sumber untuk valuasi indikatif, tetapi hanya URL listing individual yang dapat dihitung untuk audit gate GO."),
            "listing_date": st.column_config.DateColumn("Tanggal terbit iklan (opsional)", format="DD/MM/YYYY", help="Kosongkan bila tanggal publikasi tidak tersedia."),
            "date_found": st.column_config.DateColumn("Tanggal ditemukan / dikumpulkan", format="DD/MM/YYYY", help="Tanggal Anda menemukan/mencatat listing; gunakan tombol isi tanggal untuk mengisi tanggal hari ini bila sesuai."),
            "date_found_basis": st.column_config.TextColumn("Dasar tanggal ditemukan", disabled=True),
            "adjustment_pct": st.column_config.NumberColumn("Penyesuaian (%)", help="Penyesuaian total harga pembanding agar sebanding dengan target; harus memiliki alasan."),
            "ai_adjustment_rationale": st.column_config.TextColumn("Alasan saran AI", disabled=True, help="Catatan dari Gemini. Periksa sebelum menggunakan penyesuaian."),
            "ai_exclude_from_primary": st.column_config.CheckboxColumn("Keluarkan dari valuasi utama?", help="Kandidat berstatus pending harus tetap dikecualikan sampai Owner memverifikasi kutipan harga dan URL listing individual. Jangan hapus tanda exclude hanya karena saran AI."),
        })
        edited_normalized = normalize_comparable_editor_frame(edited)
        for date_col in ("listing_date", "date_found"):
            if date_col in edited_normalized.columns:
                edited_normalized[date_col] = edited_normalized[date_col].apply(comparable_date_to_iso)
        st.session_state.na_comparables_editor = edited_normalized.copy()
        st.session_state.na_comparables_current = edited_normalized.to_dict(orient="records")
        intake_counts = (st.session_state.get("na_initial_analysis_meta", {}).get("counts") or {})
        intake_comp_candidates = int(intake_counts.get("comparables_candidates") or intake_counts.get("comparables") or 0)
        intake_comp_validated = int(intake_counts.get("comparables") or 0)
        intake_comp_pending = int(intake_counts.get("comparables_pending_review") or 0)
        if intake_comp_candidates:
            st.info(
                f"{intake_comp_candidates} kandidat pembanding dari Analisa Awal Terpadu sudah dimuat "
                f"({intake_comp_validated} tervalidasi otomatis, {intake_comp_pending} pending). "
                "Kandidat pending tetap terlihat di editor tetapi dikecualikan dari valuasi utama. "
                "Verifikasi sumber, kutipan harga, dan URL listing individual sebelum mengubah tanda exclude. "
                "Gunakan parser Gemini di bawah hanya untuk listing TAMBAHAN yang belum tercakup."
            )
        st.markdown("#### Pemeriksaan kualitas listing dengan AI (opsional)")
        st.caption("Gemini membantu menilai relevansi setiap listing, menemukan data yang janggal, dan menyarankan penyesuaian hanya bila perbedaannya terlihat pada input. Gemini tidak mencari harga transaksi yang tidak tersedia dan tidak menetapkan ARV akhir. Python tetap menghitung valuasi.")
        market_review_rows = edited_normalized.to_dict(orient="records")
        # Pending source evidence must not be upgraded by a Gemini quality review.
        # Only Owner-verified / currently included rows are sent to the AI review.
        market_review_positions = [
            i for i, row in enumerate(market_review_rows)
            if str(row.get("name") or "").strip()
            and to_float(row.get("price")) > 0
            and (to_float(row.get("land_area")) > 0 or to_float(row.get("building_area")) > 0)
            and not bool(row.get("ai_exclude_from_primary"))
        ]
        market_review_comps = [market_review_rows[i] for i in market_review_positions]
        market_review_subject = {
            "name": st.session_state.get("na_name", ""), "address": st.session_state.get("na_address", ""),
            "complex_name": st.session_state.get("na_complex", ""), "land_area": st.session_state.get("na_land"),
            "building_area": st.session_state.get("na_building"), "certificate_type": st.session_state.get("na_certificate", ""),
            "physical_condition": st.session_state.get("na_physical_condition", ""), "access": st.session_state.get("na_access", ""),
            "road_width_m": st.session_state.get("na_road_width"), "njop": st.session_state.get("na_njop"),
            "latitude": st.session_state.get("na_latitude"), "longitude": st.session_state.get("na_longitude"),
        }
        market_review_sig = hashlib.sha256(safe_json({"subject": market_review_subject, "comparables": market_review_comps}).encode("utf-8")).hexdigest()
        if st.button("🧠 Evaluasi kualitas & penyesuaian listing dengan Gemini", disabled=not bool(GEMINI_KEY) or not market_review_comps or len(market_review_comps) > 20, key="na_market_ai_review"):
            try:
                with st.spinner("Gemini menilai relevansi, perbedaan spesifikasi, dan anomali listing..."):
                    python_precheck = assess_comparables(market_review_comps, market_review_subject, to_float(st.session_state.get("na_negotiation_discount", DEFAULT_RULES["negotiation_discount_pct"])), to_float(st.session_state.get("na_quick_sale_discount", DEFAULT_RULES["quick_sale_discount_pct"])), to_float(get_rules().get("njop_market_weight_pct", 10)))
                    ai_result = assess_market_with_ai(GEMINI_KEY, GEMINI_MODEL, market_review_subject, market_review_comps, python_precheck)
                st.session_state.na_market_ai_assessment = ai_result
                st.session_state.na_market_ai_signature = market_review_sig
                st.session_state.na_market_ai_positions = market_review_positions
                st.success("Review AI selesai. Saran belum diterapkan ke perhitungan; tinjau tabel dan pilih Terapkan bila Anda menyetujuinya.")
            except Exception as exc:
                st.error(f"Evaluasi pasar dengan Gemini gagal: {exc}")
        saved_market_review = st.session_state.get("na_market_ai_assessment")
        if saved_market_review:
            review_current = st.session_state.get("na_market_ai_signature") == market_review_sig
            applied_review_current = st.session_state.get("na_market_ai_applied_signature") == market_review_sig
            if not review_current and not applied_review_current:
                st.warning("Data target/listing sudah berubah sejak review AI terakhir. Jalankan evaluasi ulang sebelum menggunakan saran sebelumnya.")
            else:
                st.info(saved_market_review.get("overall_assessment") or "Review pasar tersedia.")
                if saved_market_review.get("limitations"):
                    for limitation in saved_market_review.get("limitations", []): st.caption("Batasan: " + str(limitation))
                judgement_rows = []
                for item in saved_market_review.get("items", []):
                    judgement_rows.append({"Baris": item.get("source_index"), "Relevansi": item.get("relevance_score"), "Saran penyesuaian (%)": item.get("suggested_adjustment_pct"), "Keluarkan dari indikasi utama?": item.get("exclude_from_primary"), "Alasan": item.get("reason"), "Data belum tersedia": ", ".join(item.get("data_gaps", []))})
                if judgement_rows:
                    st.dataframe(pd.DataFrame(judgement_rows), use_container_width=True, hide_index=True)
                st.caption(saved_market_review.get("warning", "Saran AI perlu diperiksa pengguna."))
                if applied_review_current:
                    st.success("Saran AI sudah diterapkan pada tabel pembanding. Periksa kembali nilai penyesuaian sebelum analisis.")
                elif st.button("Terapkan saran penyesuaian AI ke kolom tabel (masih dapat diedit)", key="na_apply_market_ai", disabled=not review_current):
                    rows_to_update = st.session_state.na_comparables_editor.to_dict(orient="records")
                    positions = st.session_state.get("na_market_ai_positions", [])
                    applied = 0
                    for item in saved_market_review.get("items", []):
                        source_idx = int(item.get("source_index") or 0) - 1
                        if source_idx < 0 or source_idx >= len(positions): continue
                        target_pos = positions[source_idx]
                        if target_pos >= len(rows_to_update): continue
                        rows_to_update[target_pos]["ai_exclude_from_primary"] = bool(item.get("exclude_from_primary"))
                        rows_to_update[target_pos]["ai_adjustment_rationale"] = str(item.get("reason") or "Saran AI")
                        if not item.get("exclude_from_primary"):
                            rows_to_update[target_pos]["adjustment_pct"] = float(item.get("suggested_adjustment_pct") or 0)
                            applied += 1
                    st.session_state.na_comparables_editor = pd.DataFrame(rows_to_update)
                    for widget_key in ("na_comparables_editor_widget", "na_comparables_editor_widget_v2"):
                        st.session_state.pop(widget_key, None)
                    applied_rows = [row for row in rows_to_update if str(row.get("name") or "").strip() and to_float(row.get("price")) > 0 and (to_float(row.get("land_area")) > 0 or to_float(row.get("building_area")) > 0)]
                    applied_signature = hashlib.sha256(safe_json({"subject": market_review_subject, "comparables": applied_rows}).encode("utf-8")).hexdigest()
                    st.session_state.na_market_ai_applied_signature = applied_signature
                    st.session_state.na_costs_reviewed = False
                    st.success(f"Saran penyesuaian diterapkan pada {applied} listing. Mohon periksa kembali angka dan alasannya sebelum Analisis Sekarang.")
                    st.rerun()
        market_action_1, market_action_2 = st.columns(2)
        with market_action_1:
            if st.button("Isi tanggal ditemukan untuk baris yang masih kosong", use_container_width=True, key="na_fill_capture_dates"):
                rows_to_update = edited_normalized.to_dict(orient="records")
                changed = 0
                for comp in rows_to_update:
                    if str(comp.get("name") or "").strip() and to_float(comp.get("price")) > 0 and not str(comp.get("date_found") or "").strip():
                        comp["date_found"] = date.today().isoformat()
                        comp["date_found_basis"] = "Dikonfirmasi pengguna: tanggal dikumpulkan di PFMS"
                        changed += 1
                st.session_state.na_comparables_editor = pd.DataFrame(rows_to_update)
                for widget_key in ("na_comparables_editor_widget", "na_comparables_editor_widget_v2"):
                    st.session_state.pop(widget_key, None)
                st.success(f"Tanggal ditemukan diisi untuk {changed} baris. Tanggal publikasi iklan tetap tidak diubah.")
                st.rerun()
        with market_action_2:
            # Any material comparable change invalidates prior URL review. A user
            # must not be able to confirm a URL once, then edit price/area/address
            # and accidentally keep that old confirmation attached to new facts.
            url_review_material = [
                {
                    "name": str(row.get("name") or "").strip(),
                    "address": str(row.get("address") or "").strip(),
                    "price": to_float(row.get("price")),
                    "land_area": to_float(row.get("land_area")),
                    "building_area": to_float(row.get("building_area")),
                    "url": str(row.get("source_url") or "").strip(),
                }
                for row in edited_normalized.to_dict(orient="records")
                if str(row.get("source_url") or "").strip()
            ]
            url_review_signature = hashlib.sha256(safe_json(url_review_material).encode("utf-8")).hexdigest()
            sync_review_confirmation(st.session_state, "na_confirm_individual_urls", "na_confirm_individual_urls_signature", url_review_signature)
            confirm_individual_urls = st.checkbox(
                "Saya sudah membuka satu per satu URL dan memastikan halaman tersebut menampilkan rumah yang sesuai dengan nama, harga, LT/LB dan lokasi pada barisnya (bukan homepage portal atau halaman pencarian).",
                key="na_confirm_individual_urls",
            )
            if st.button("Konfirmasi URL detail yang benar-benar cocok", disabled=not confirm_individual_urls, use_container_width=True, key="na_confirm_url_scope"):
                from urllib.parse import urlparse
                rows_to_update = edited_normalized.to_dict(orient="records")
                changed = 0
                skipped = 0
                for comp in rows_to_update:
                    url = str(comp.get("source_url") or "").strip()
                    scope = str(comp.get("source_url_scope") or "")
                    path = (urlparse(url).path or "").strip("/") if url.startswith(("http://", "https://")) else ""
                    explicitly_portal = scope in {"Portal/domain only", "Portal pencarian/kategori", "Halaman venue/kompleks"}
                    if url.startswith(("http://", "https://")) and path and not explicitly_portal:
                        comp["source_url_scope"] = "Listing individual"
                        changed += 1
                    elif url:
                        skipped += 1
                st.session_state.na_comparables_editor = pd.DataFrame(rows_to_update)
                for widget_key in ("na_comparables_editor_widget", "na_comparables_editor_widget_v2"):
                    st.session_state.pop(widget_key, None)
                st.success(f"{changed} URL dengan halaman detail ditandai sebagai listing individual. {skipped} URL homepage/portal tetap bukan listing individual.")
                st.rerun()
        st.markdown("### Estimasi pasar dari Owner (opsional)")
        st.caption("Bila tidak ada listing tambahan atau pembanding se-kondisi sulit ditemukan, Owner tetap dapat memasukkan FMV as-is/ARV sebelum penyesuaian risiko dari pengalaman, jaringan agen, transaksi sekitar yang diketahui, atau penilaian lapangan. Nilai ini bukan comparable dan akan diberi label asumsi Owner. Jangan mengurangi harga sekali lagi untuk risiko yang sudah akan dihitung melalui Risk Register agar tidak double-count.")
        ov1, ov2 = st.columns(2)
        with ov1:
            set_default("na_owner_fmv_as_is", None); st.number_input("FMV as-is asumsi Owner (Rp)", min_value=0, step=5_000_000, value=st.session_state.na_owner_fmv_as_is, key="na_owner_fmv_as_is")
        with ov2:
            set_default("na_owner_arv", None); st.number_input("ARV setelah renovasi asumsi Owner (Rp)", min_value=0, step=5_000_000, value=st.session_state.na_owner_arv, key="na_owner_arv")
        set_default("na_owner_valuation_basis", ""); st.text_area("Dasar asumsi valuasi Owner (opsional)", key="na_owner_valuation_basis", height=70, placeholder="Contoh: 2 agen lokal, transaksi tetangga, pengalaman closing, kondisi renovasi target...")
        with st.expander("Triangulasi valuasi tambahan — opsional dan harus memiliki sumber terpisah", expanded=False):
            st.caption("Metode biaya dan pendapatan hanya aktif bila Owner memasukkan data serta sumbernya. Hasilnya merupakan cross-check, bukan otomatis dicampur ke ARV comparable.")
            vx1, vx2, vx3 = st.columns(3)
            with vx1:
                set_default("na_owner_land_value_per_sqm", 0); st.number_input("Indikasi nilai tanah (Rp/m²)", min_value=0, step=100_000, key="na_owner_land_value_per_sqm")
            with vx2:
                set_default("na_owner_replacement_cost_per_sqm", 0); st.number_input("Biaya bangun baru (Rp/m²)", min_value=0, step=100_000, key="na_owner_replacement_cost_per_sqm")
            with vx3:
                set_default("na_owner_building_depreciation_pct", 20.0); st.number_input("Depresiasi bangunan (%)", min_value=0.0, max_value=100.0, step=2.5, key="na_owner_building_depreciation_pct")
            lx1, lx2 = st.columns(2)
            with lx1:
                set_default("na_owner_land_reference_area_sqm", 0.0); st.number_input("Luas tanah referensi harga per m² (m²)", min_value=0.0, step=5.0, key="na_owner_land_reference_area_sqm", help="Luas bidang yang menjadi dasar unit rate tanah. Isi 0 bila belum diketahui; cross-check biaya tidak dihitung tanpa luas referensi.")
            with lx2:
                set_default("na_owner_land_size_elasticity_alpha", 0.8); st.number_input("Elastisitas ukuran tanah (α; 1 = linear)", min_value=0.5, max_value=1.0, step=0.05, key="na_owner_land_size_elasticity_alpha", help="Alpha di bawah 1 memberi kontribusi marginal lebih kecil pada tanah tambahan. Ini asumsi sensitivitas, bukan koefisien lokal terkalibrasi. Gunakan 1.0 bila unit rate memang berlaku linear untuk seluruh luas aktual.")
            set_default("na_owner_cost_reference_basis", ""); st.text_input("Sumber nilai tanah/biaya bangunan", key="na_owner_cost_reference_basis", placeholder="Contoh: pembanding tanah LT 90 m², ZNT, penawaran kontraktor tanggal..., RAB aktual...")
            st.markdown("**Cross-check berbasis pendapatan sewa (bila relevan)**")
            ix1, ix2, ix3 = st.columns(3)
            with ix1:
                set_default("na_owner_monthly_market_rent", 0); st.number_input("Estimasi sewa pasar per bulan (Rp)", min_value=0, step=250_000, key="na_owner_monthly_market_rent")
            with ix2:
                set_default("na_owner_rental_operating_expense_pct", 25.0); st.number_input("Biaya operasi tahunan (% sewa bruto)", min_value=0.0, max_value=100.0, step=2.5, key="na_owner_rental_operating_expense_pct", help="Masukkan vacancy, perawatan, pajak/biaya pemilik dan biaya operasi yang relevan. Cap rate diterapkan pada NOI, bukan sewa bruto.")
            with ix3:
                set_default("na_owner_rental_cap_rate_pct", 5.0); st.number_input("Cap rate asumsi (%)", min_value=0.1, max_value=30.0, step=0.25, key="na_owner_rental_cap_rate_pct")
            set_default("na_owner_rental_reference_basis", ""); st.text_input("Sumber data sewa, biaya operasi dan cap rate", key="na_owner_rental_reference_basis", placeholder="Contoh: kontrak sewa sekitar, biaya IPL/PBB/perawatan, data agen...")
        set_default("na_negotiation_discount", DEFAULT_RULES["negotiation_discount_pct"])
        set_default("na_quick_sale_discount", DEFAULT_RULES["quick_sale_discount_pct"])
        c1,c2 = st.columns(2)
        with c1: st.number_input("Negotiation discount listing aktif (%)", min_value=0.0, max_value=50.0, step=1.0, key="na_negotiation_discount")
        with c2: st.number_input("Quick-sale discount (%)", min_value=0.0, max_value=30.0, step=1.0, key="na_quick_sale_discount")
        step3_count = count_valid_comparables(st.session_state.get("na_comparables_current", []))
        if step3_count < 3:
            st.warning(f"Baru {step3_count} comparable tervalidasi. Anda tetap dapat melanjutkan; hasil valuasi akan memakai sampel yang tersedia atau asumsi ARV Owner dengan label provisional.")
        b3, b3next = st.columns(2)
        with b3:
            st.button("← KEMBALI KE SURVEI", use_container_width=True, on_click=_persist_and_go_analysis_step, args=(2,), key="na_back_step_2")
        with b3next:
            st.button("LANJUT KE BIAYA / RAB →", type="primary", use_container_width=True,
                      on_click=_persist_and_go_analysis_step, args=(4,), key="na_go_step_4")

    if active_step == 4:
        st.subheader("Biaya proyek dan target")
        rules = get_rules()
        st.markdown("### RAB renovasi — BoQ terpadu + Pricebook Python")
        unified_boq_present = bool(st.session_state.get("na_initial_analysis_meta", {}).get("counts", {}).get("boq_items")) and bool(st.session_state.get("na_renovation_items_current") or [])
        st.caption("BoQ dari Analisa Awal Terpadu merupakan sumber utama Step 4. Python menghitung harga satuan dari Pricebook regional; item di luar katalog tetap kosong sampai Owner memasukkan quotation/override. Jangan kirim ulang BoQ yang sama ke Gemini.")
        set_default("na_renovation_category", "Auto sesuai kondisi umum")
        rab_category_options = RENOVATION_CATEGORIES
        if st.session_state.na_renovation_category not in rab_category_options: rab_category_options = rab_category_options + [st.session_state.na_renovation_category]
        st.selectbox("Kategori / lingkup RAB", rab_category_options, key="na_renovation_category", help="Pilih Auto agar kategori utama dalam deskripsi rinci dibaca AI/Python. Pilihan manual akan mengesampingkan kategori pada narasi. Untuk pekerjaan struktur, volume tetap wajib dari desain/engineer.")
        set_default("na_rab_condition_description", "")
        st.text_area("Deskripsi kondisi aktual dan pekerjaan yang terlihat/diperlukan", key="na_rab_condition_description", height=115, placeholder="Tempel kondisi properti dan tabel BoQ. Format Markdown atau tabel yang disalin dari Excel/Google Sheets (tab-separated) didukung.")
        boq_preview_rows = [] if unified_boq_present else parse_user_boq_table(st.session_state.get("na_rab_condition_description", ""))
        if boq_preview_rows:
            st.success(f"BoQ terdeteksi sebelum analisis: {len(boq_preview_rows)} item. Nama pekerjaan, volume, dan satuan dari input Anda akan dipertahankan.")
            with st.expander("Pratinjau BoQ yang akan dikirim ke Gemini", expanded=False):
                st.dataframe(pd.DataFrame([{"Kelompok": r.get("subcategory"), "Item pekerjaan": r.get("work_item"), "Volume": r.get("quantity"), "Satuan": r.get("unit"), "Status awal": r.get("priority")} for r in boq_preview_rows]), use_container_width=True, hide_index=True)
        elif not unified_boq_present and any(token in st.session_state.get("na_rab_condition_description", "").lower() for token in ["estimasi volume", "item pekerjaan", "boq"]):
            st.warning("Teks tampaknya memuat BoQ, tetapi belum ada baris yang terbaca. Pastikan header memuat Item Pekerjaan, Estimasi Volume, dan Satuan. Anda boleh memakai tabel Markdown dengan tanda | atau menempel langsung tabel Excel/Google Sheets yang dipisahkan tab.")
        available_rab_files: list[tuple[bytes, str, str]] = []
        if uploaded is not None:
            available_rab_files.append((uploaded.getvalue(), uploaded.type or "application/octet-stream", uploaded.name))
        for photo in _get_survey_photo_payloads()[:5]:
            available_rab_files.append((photo["bytes"], photo.get("mime_type") or "image/jpeg", photo.get("name") or "survey-photo.jpg"))
        st.caption(f"Berkas visual tersedia untuk RAB: {len(available_rab_files)} (dokumen lelang + maksimal 5 foto survei). Bila foto fasad saja, AI tidak boleh menyimpulkan interior/struktur/MEP rusak.")
        if unified_boq_present:
            st.info("BoQ hasil parsing terpadu sudah dimuat ke editor. Parsing Gemini kedua dinonaktifkan agar scope yang sama tidak dihitung dua kali. Tambahkan atau koreksi item langsung pada tabel RAB di bawah; harga satuan tetap dihitung Python.")
        rab_inputs_sufficient = bool(st.session_state.get("na_building") or st.session_state.get("na_land") or available_rab_files or st.session_state.na_rab_condition_description.strip())
        if st.button("✨ Susun RAB awal dengan Gemini", type="secondary", disabled=not GEMINI_KEY or not rab_inputs_sufficient or unified_boq_present, key="na_generate_rab"):
            context = {
                "address": st.session_state.get("na_address", ""), "district": st.session_state.get("na_district", ""),
                "land_area": st.session_state.get("na_land"), "building_area": st.session_state.get("na_building"),
                "building_footprint_m2": st.session_state.get("na_building_footprint"),
                "property_type": st.session_state.get("na_property_type", ""), "floor_count": st.session_state.get("na_floor_count", 1),
                "bedrooms": st.session_state.get("na_bedrooms"), "bathrooms": st.session_state.get("na_bathrooms"),
                "physical_condition": st.session_state.get("na_physical_condition", ""),
                "interior_inspected": bool(st.session_state.get("na_interior_inspected", False)),
                "occupancy_status": st.session_state.get("na_survey_status", "Belum Survei"),
                "renovation_category": st.session_state.get("na_renovation_category", "Auto sesuai kondisi umum"),
                "road_width_m": st.session_state.get("na_road_width"), "access": st.session_state.get("na_access", ""),
                "facade_description": st.session_state.get("na_facade_manual", ""),
                "survey_notes": st.session_state.get("na_survey_notes", ""),
                "condition_description": st.session_state.get("na_rab_condition_description", ""),
            }
            rab_description = "\n".join(x for x in [st.session_state.na_rab_condition_description.strip(), "Deskripsi fasad: " + context["facade_description"] if context["facade_description"] else "", "Catatan survei: " + context["survey_notes"] if context["survey_notes"] else ""] if x)
            cache_material = "RAB_PARSER_V1.0.16|" + rab_description + safe_json(context) + "|" + "|".join(file_sha256(f[0]) for f in available_rab_files)
            cache_key = hashlib.sha256(cache_material.encode("utf-8")).hexdigest()
            cache = st.session_state.setdefault("na_rab_cache", {})
            try:
                if cache_key in cache:
                    rab_result = cache[cache_key]
                    st.info("Hasil RAB untuk input dan foto yang sama digunakan dari cache; Gemini tidak dipanggil ulang.")
                else:
                    with st.spinner("Gemini menilai foto dan deskripsi, lalu menyusun draft RAB per pekerjaan..."):
                        rab_result = estimate_renovation_rab(GEMINI_KEY, available_rab_files, rab_description, context, GEMINI_MODEL)
                    cache[cache_key] = rab_result
                st.session_state.na_rab_estimate = rab_result
                st.session_state.na_renovation_items_editor = pd.DataFrame(rab_result.get("editor_rows", []))
                st.session_state.na_costs_reviewed = False
                for widget_key in ["na_renovation_items_widget", "na_renovation_items_widget_v103", "na_renovation_items_widget_v104", "na_renovation_items_widget_v105"]:
                    if widget_key in st.session_state:
                        del st.session_state[widget_key]
                st.session_state.na_rab_accepted_pending = True
                st.rerun()
            except Exception as exc:
                st.error(f"RAB AI gagal dibuat: {exc}. Anda tetap dapat mengisi RAB secara manual.")
        if not GEMINI_KEY:
            st.info("GEMINI_API_KEY belum diatur. RAB manual tetap tersedia.")
        rab_estimate = st.session_state.get("na_rab_estimate")
        if rab_estimate:
            with st.expander("Ringkasan asumsi dan batasan RAB dari Gemini", expanded=True):
                st.write(f"Kategori RAB: **{rab_estimate.get('category', 'Belum ditentukan')}**")
                if rab_estimate.get("category_basis"):
                    st.caption("Dasar klasifikasi: " + str(rab_estimate.get("category_basis")))
                if rab_estimate.get("rab_deduplication"):
                    with st.expander(f"Pemeriksaan duplikasi scope ({len(rab_estimate.get('rab_deduplication', []))} baris generik disatukan dengan BoQ)", expanded=False):
                        for duplicate in rab_estimate.get("rab_deduplication", []):
                            st.write(f"• {duplicate.get('item_code')}: {duplicate.get('work_item')} — {duplicate.get('reason')}")
                if rab_estimate.get("user_boq_count", 0):
                    st.success(f"BoQ pengguna terbaca: {rab_estimate.get('user_boq_count')} baris. {rab_estimate.get('user_boq_priced_count', rab_estimate.get('user_boq_model_priced_count', 0))} baris sudah memiliki harga konservatif; {rab_estimate.get('user_boq_catalog_priced_count', 0)} di antaranya diisi katalog screening Python. Kuantitas BoQ dipertahankan persis.")
                    st.caption("Baris BoQ eksplisit tetap menjadi allowance modal meskipun interior/komponen belum dapat diinspeksi. Keyakinan diturunkan untuk pekerjaan tersembunyi; keluarkan hanya setelah inspeksi membuktikan tidak diperlukan. Harga katalog/Gemini adalah rentang screening, bukan quotation atau HSPK all-in.")
                    if rab_estimate.get("user_boq_unpriced_items"):
                        with st.expander(f"Lihat {len(rab_estimate.get('user_boq_unpriced_items', []))} item BoQ yang belum memiliki harga satuan"):
                            for unpriced_name in rab_estimate.get("user_boq_unpriced_items", []):
                                st.write(f"• {unpriced_name}")
                elif not unified_boq_present and "estimasi volume" in str(st.session_state.get("na_rab_condition_description", "")).lower():
                    st.error("BoQ belum terbaca. V1.0.16 mendukung tabel Markdown (|) dan tabel tab-separated hasil salin dari Excel/Google Sheets. Periksa header Item Pekerjaan, Estimasi Volume, Satuan serta setiap baris memiliki volume dan satuan.")
                for category_note in rab_estimate.get("category_warnings", []):
                    st.warning(category_note)
                for geometry_note in rab_estimate.get("geometry_warnings", []):
                    st.warning(geometry_note)
                if rab_estimate.get("total_conservative_complete", False):
                    st.success("Seluruh item dalam lingkup sudah memiliki volume dan harga dasar screening. Angka berikut adalah allowance underwriting, bukan nilai kontrak final.")
                    if rab_estimate.get("total_range_complete", False):
                        r1, r2, r3 = st.columns(3)
                        r1.metric("RAB batas bawah", idr(rab_estimate.get("total_low_indicative")))
                        r2.metric("RAB dasar", idr(rab_estimate.get("total_conservative_indicative")))
                        r3.metric("RAB batas atas", idr(rab_estimate.get("total_high_indicative")))
                    else:
                        st.metric("RAB dasar", idr(rab_estimate.get("total_conservative_indicative")))
                        st.caption("Sebagian baris tidak mempunyai batas bawah/atas yang memadai; rentang total tidak ditampilkan agar tidak menyesatkan.")
                else:
                    st.metric("Subtotal item yang sudah memiliki volume dan harga", idr(rab_estimate.get("subtotal_conservative_priced_items", rab_estimate.get("total_conservative_indicative"))))
                    st.metric("Status total RAB", "Belum lengkap — tidak boleh dianggap Rp0")
                    if int(rab_estimate.get("in_scope_item_count", 0) or 0) == 0 and int(rab_estimate.get("excluded_items") and len(rab_estimate.get("excluded_items")) or 0) > 0:
                        st.caption("Belum ada item yang disetujui masuk baseline RAB. Item bersyarat/opsional tetap terlihat, tetapi belum menjadi biaya dasar. Konfirmasikan scope setelah inspeksi.")
                    else:
                        st.caption(f"Item terisi: {rab_estimate.get('priced_item_count', 0)} dari {rab_estimate.get('in_scope_item_count', 0)} item dalam anggaran. Item tak terukur tidak boleh dianggap nol.")
                if rab_estimate.get("visual_findings"):
                    st.markdown("**Temuan yang benar-benar terlihat**")
                    for finding in rab_estimate["visual_findings"]: st.write(f"• {finding}")
                if rab_estimate.get("likely_causes_to_verify"):
                    st.markdown("**Kemungkinan penyebab — masih perlu diverifikasi**")
                    for cause in rab_estimate["likely_causes_to_verify"]: st.write(f"• {cause}")
                if rab_estimate.get("interior_unknowns"):
                    st.markdown("**Bagian interior yang belum dapat dinilai dari foto**")
                    for unknown in rab_estimate["interior_unknowns"]: st.write(f"• {unknown}")
                if rab_estimate.get("occupancy_unknowns"):
                    st.markdown("**Status hunian — tidak dapat disimpulkan dari foto**")
                    for unknown in rab_estimate["occupancy_unknowns"]: st.write(f"• {unknown}")
                if rab_estimate.get("inspection_plan"):
                    st.markdown("**Urutan pemeriksaan lapangan yang disarankan**")
                    for step in rab_estimate["inspection_plan"]: st.write(f"• {step}")
                scenarios = rab_estimate.get("interior_scenarios") or []
                if scenarios:
                    st.markdown("**Skenario risiko interior (sensitivitas, bukan tambahan otomatis)**")
                    for scenario in scenarios:
                        low, high = scenario.get("cost_low"), scenario.get("cost_high")
                        cost_label = f"{idr(low)} – {idr(high)}" if low is not None and high is not None else "Belum cukup dasar untuk menaksir nominal"
                        st.markdown(f"**{scenario.get('scenario_name', 'Skenario')}** · {cost_label} · Keyakinan: {scenario.get('confidence', 'Rendah')}")
                        for assumption in scenario.get("assumptions", []): st.caption(f"Asumsi: {assumption}")
                        for work in scenario.get("potential_work_items", []): st.write(f"• {work}")
                    st.info(rab_estimate.get("interior_scenario_note", "Skenario ini tidak otomatis ditambahkan ke total RAB. Cocokkan daftar pekerjaannya dengan BoQ; tambahkan hanya item/selisih biaya yang belum dianggarkan agar tidak terjadi penghitungan ganda."))
                guidance = rab_estimate.get("quantity_guidance", {})
                if guidance:
                    st.caption(f"Profil volume: LT {guidance.get('land_area') or '—'} m² · LB {guidance.get('building_area') or '—'} m² · {guidance.get('floor_count', 1)} lantai · {guidance.get('bedrooms') or '—'} KT · {guidance.get('bathrooms') or '—'} KM")
                    st.caption(guidance.get("method_note", ""))
                if not rab_estimate.get("total_conservative_complete", False):
                    st.warning("Total RAB masih parsial karena volume atau harga satuan belum terisi pada sebagian pekerjaan. Lengkapi kolom tersebut sebelum mengonfirmasi anggaran.")
                    if rab_estimate.get("unpriced_items"):
                        st.caption("Pekerjaan yang belum masuk total: " + "; ".join(rab_estimate["unpriced_items"]))
                for note in rab_estimate.get("assumptions", []): st.write(f"• {note}")
                if rab_estimate.get("items_to_inspect"):
                    st.warning("Perlu inspeksi sebelum final: " + "; ".join(rab_estimate["items_to_inspect"]))
                if rab_estimate.get("overall_note"): st.caption(rab_estimate["overall_note"])
                if rab_estimate.get("pricing_basis_disclosure"):
                    st.warning(rab_estimate.get("pricing_basis_disclosure"))
                st.caption(rab_estimate.get("estimation_basis", "Draft AI; wajib diverifikasi."))
        renovation_columns = RENOVATION_EDITOR_COLUMNS
        if st.session_state.get("na_renovation_editor_schema_version") != 3:
            for legacy_key in ("na_renovation_items_widget", "na_renovation_items_widget_v103", "na_renovation_items_widget_v104", "na_renovation_items_widget_v105"):
                st.session_state.pop(legacy_key, None)
            st.session_state.na_renovation_editor_schema_version = 3
        if "na_renovation_items_editor" not in st.session_state:
            st.session_state.na_renovation_items_editor = pd.DataFrame([{c: None for c in renovation_columns} for _ in range(4)])
        renovation_frame = normalize_renovation_editor_frame(st.session_state.na_renovation_items_editor)
        st.session_state.na_renovation_items_editor = renovation_frame.copy()
        rate_source_rows = st.session_state.get("na_renovation_items_current") or st.session_state.na_renovation_items_editor.to_dict(orient="records")
        current_rab_rows = [r for r in rate_source_rows if str(r.get("work_item") or "").strip()]
        missing_user_rate_rows = [r for r in current_rab_rows if str(r.get("item_code") or "").startswith("USER_BOQ_") and (r.get("unit_cost") in (None, "") or to_float(r.get("unit_cost")) <= 0)]
        pending_reference_rows = [r for r in current_rab_rows if to_float(r.get("reference_unit_rate")) > 0 and str(r.get("reference_price_verification_status") or "Belum diperiksa") != "Terverifikasi Owner"]
        if pending_reference_rows:
            st.info(f"{len(pending_reference_rows)} item memiliki harga referensi dari ChatGPT/dokumen, tetapi belum menjadi harga proyek. Buka sumbernya, pastikan spesifikasi dan cakupannya cocok, lalu pilih 'Terverifikasi Owner' pada baris terkait. Harga baru diterapkan setelah persetujuan Owner.")
        if missing_user_rate_rows:
            st.info(
                f"{len(missing_user_rate_rows)} item belum tercakup pricebook PFMS versi {PRICE_CATALOG_VERSION}. "
                "Harga kosong tidak diisi dengan tebakan AI agar hasil RAB tetap konsisten. Masukkan harga override dari minimal dua penawaran lokal atau lampirkan dasar harga yang dapat diperiksa."
            )
        st.caption("Harga efektif (unit_cost) adalah angka yang dihitung ke RAB. Harga referensi dari ChatGPT/SSH/HSPK/AHSP/quotation hanya disimpan sebagai pembanding. Untuk menggunakannya, verifikasi dokumen, spesifikasi, satuan, cakupan dan tanggalnya, lalu pilih 'Terverifikasi Owner'.")
        renovation_edited = st.data_editor(renovation_frame, num_rows="dynamic", use_container_width=True, key="na_renovation_items_widget_v106", column_config={
            "item_code": st.column_config.TextColumn("Kode scope", disabled=True),
            "subcategory": st.column_config.TextColumn("Kelompok pekerjaan", disabled=True),
            "work_item": st.column_config.TextColumn("Pekerjaan"),
            "quantity_low": st.column_config.NumberColumn("Vol. rendah", min_value=0.0, step=1.0),
            "quantity": st.column_config.NumberColumn("Volume dipakai", min_value=0.0, step=1.0, help="Volume konservatif yang dipakai Python untuk menghitung RAB; dapat Anda koreksi."),
            "quantity_high": st.column_config.NumberColumn("Vol. atas", min_value=0.0, step=1.0),
            "quantity_basis": st.column_config.TextColumn("Dasar estimasi volume", disabled=True),
            "unit": st.column_config.TextColumn("Satuan"),
            "unit_cost_low": st.column_config.NumberColumn("Harga satuan rendah (Rp)", min_value=0, format="Rp %.0f"),
            "unit_cost": st.column_config.NumberColumn("Harga satuan konservatif (Rp)", min_value=0, format="Rp %.0f", help="Nilai inilah yang dipakai Python untuk menghitung RAB."),
            "unit_cost_high": st.column_config.NumberColumn("Batas atas (Rp)", min_value=0, format="Rp %.0f"),
            "price_source": st.column_config.TextColumn("Sumber harga efektif", disabled=True),
            "reference_unit_rate_low": st.column_config.NumberColumn("Referensi harga rendah (Rp)", min_value=0, format="Rp %.0f"),
            "reference_unit_rate": st.column_config.NumberColumn("Referensi harga dasar (Rp)", min_value=0, format="Rp %.0f"),
            "reference_unit_rate_high": st.column_config.NumberColumn("Referensi harga atas (Rp)", min_value=0, format="Rp %.0f"),
            "reference_price_source_type": st.column_config.SelectboxColumn("Jenis sumber harga referensi", options=["", "SSH resmi — material", "HSPK resmi — pekerjaan", "AHSP — analisis turunan", "Quotation kontraktor", "Survei toko/pasar lokal", "Pricebook PFMS", "Tidak tersedia"]),
            "reference_price_unit": st.column_config.TextColumn("Satuan harga referensi"),
            "reference_price_document": st.column_config.TextColumn("Dokumen/penyedia harga"),
            "reference_price_year": st.column_config.TextColumn("Tahun/periode harga"),
            "reference_price_url": st.column_config.TextColumn("URL sumber harga"),
            "reference_price_page_or_code": st.column_config.TextColumn("Halaman/kode item"),
            "reference_price_evidence": st.column_config.TextColumn("Kutipan bukti harga"),
            "reference_price_scope": st.column_config.TextColumn("Cakupan harga"),
            "reference_includes_material": st.column_config.TextColumn("Termasuk material?"),
            "reference_includes_labor": st.column_config.TextColumn("Termasuk upah?"),
            "reference_includes_equipment": st.column_config.TextColumn("Termasuk alat?"),
            "reference_price_verification_status": st.column_config.SelectboxColumn("Verifikasi harga Owner", options=["Belum diperiksa", "Terverifikasi Owner"], help="Pilih Terverifikasi Owner hanya setelah membuka sumber, memeriksa tahun, spesifikasi, unit dan cakupan pekerjaan. Ini akan menerapkan harga dasar referensi ke unit_cost yang dipakai Python."),
            "priority": st.column_config.SelectboxColumn("Prioritas", options=["Wajib", "Disarankan", "Bersyarat", "Opsional", "Tidak diperlukan setelah ditinjau"]),
            "evidence_basis": st.column_config.SelectboxColumn("Dasar", options=["Fakta visual", "Deskripsi pengguna", "Asumsi kuantitas"]),
            "confidence": st.column_config.SelectboxColumn("Keyakinan", options=["Tinggi", "Sedang", "Rendah"]),
            "notes": st.column_config.TextColumn("Catatan / asumsi / sumber"),
        })
        renovation_edited = normalize_renovation_editor_frame(renovation_edited)
        edited_rab_rows = renovation_edited.to_dict(orient="records")
        original_rab_by_code = {str(r.get("item_code") or ""): r for r in rate_source_rows}
        for edited_row in edited_rab_rows:
            code = str(edited_row.get("item_code") or "")
            original = original_rab_by_code.get(code, {})
            changed_rate = any(
                to_float(edited_row.get(field)) != to_float(original.get(field))
                for field in ("unit_cost_low", "unit_cost", "unit_cost_high")
            )
            if changed_rate and any(edited_row.get(field) not in (None, "") for field in ("unit_cost_low", "unit_cost", "unit_cost_high")):
                edited_row["price_source"] = "Override manual pengguna"
                note = str(edited_row.get("notes") or "")
                if "Harga satuan diubah manual oleh pengguna" not in note:
                    edited_row["notes"] = (note + " | Harga satuan diubah manual oleh pengguna; dokumentasikan penawaran/rujukan harga.").strip(" |")
        edited_rab_rows, reference_rate_warnings = apply_owner_verified_reference_rates(edited_rab_rows, rate_source_rows)
        for warning in reference_rate_warnings:
            st.warning(warning)
        st.session_state.na_renovation_items_current = edited_rab_rows
        st.session_state.na_renovation_items_editor = pd.DataFrame(edited_rab_rows, columns=renovation_columns)
        updated_estimate = dict(st.session_state.get("na_rab_estimate") or {})
        if updated_estimate:
            updated_estimate["editor_rows"] = edited_rab_rows
            updated_estimate.update(summarize_rab_totals(edited_rab_rows))
            st.session_state.na_rab_estimate = updated_estimate
        current_rab_rows = [r for r in st.session_state.na_renovation_items_current if str(r.get("work_item") or "").strip()]
        renovation_items = current_rab_rows
        renovation_item_total = sum(max(0, to_float(r.get("quantity"))) * max(0, to_float(r.get("unit_cost"))) for r in renovation_items if rab_item_is_in_scope(r))
        # Read-only calculated view: deterministic line subtotals and grouped totals.
        detailed_rows = []
        for row in renovation_items:
            sub = rab_row_subtotals(row)
            detailed_rows.append({
                "Kode": row.get("item_code"), "Kelompok scope": row.get("subcategory"), "Pekerjaan": row.get("work_item"),
                "Volume dipakai": row.get("quantity"), "Satuan": row.get("unit"),
                "Harga satuan dasar (Rp)": row.get("unit_cost"), "Subtotal dasar (Rp)": sub.get("subtotal_base"),
                "Subtotal rendah (Rp)": sub.get("subtotal_low"), "Subtotal atas (Rp)": sub.get("subtotal_high"),
                "Status": "Masuk RAB" if rab_item_is_in_scope(row) else str(row.get("priority") or "Di luar RAB"),
            })
        st.markdown("#### Rincian biaya hasil perhitungan Python")
        st.caption("Subtotal per baris = volume dipakai × harga satuan. Harga dari pricebook regional berversi digunakan bila scope dan satuan cocok; item yang tidak tercakup ditandai untuk quotation/override. Item bersyarat tetap terlihat sesuai scope yang disetujui.")
        with st.expander("Dasar acuan harga dan versi pricebook", expanded=False):
            st.write(f"**Versi:** {PRICE_CATALOG_VERSION}")
            st.write(PRICE_CATALOG_BASIS)
            st.markdown(f"- [SSH Sidoarjo TA 2026 — Perbup 27/2025]({PRICE_CATALOG_REFERENCES['ssh_sidoarjo_2026']})")
            st.markdown(f"- [ASB/HSPK Sidoarjo — Perbup 75/2025]({PRICE_CATALOG_REFERENCES['hspk_sidoarjo_2026']})")
            st.markdown(f"- [Pedoman AHSP — Permen PUPR 8/2023]({PRICE_CATALOG_REFERENCES['ahsp_pupr_2023']})")
            st.markdown("**Contoh jangkar harga komponen dari SSH Sidoarjo TA 2026**")
            anchor_frame = pd.DataFrame(PRICE_CATALOG_ANCHORS).rename(columns={"item": "Komponen", "specification": "Sumber", "unit": "Satuan", "rate": "Harga SSH 2026 (Rp)"})
            st.dataframe(anchor_frame, use_container_width=True, hide_index=True, column_config={"Harga SSH 2026 (Rp)": st.column_config.NumberColumn(format="Rp %.0f")})
            st.caption("Jangkar SSH di atas adalah harga komponen, bukan harga pekerjaan terpasang. Pricebook PFMS adalah estimasi screening bahan+upah, bukan SSH/HSPK all-in atau quotation vendor. Override manual pengguna dipertahankan saat analisis ulang.")
        if detailed_rows:
            st.dataframe(pd.DataFrame(detailed_rows), use_container_width=True, hide_index=True, column_config={
                "Harga satuan dasar (Rp)": st.column_config.NumberColumn(format="Rp %.0f"),
                "Subtotal dasar (Rp)": st.column_config.NumberColumn(format="Rp %.0f"),
                "Subtotal rendah (Rp)": st.column_config.NumberColumn(format="Rp %.0f"),
                "Subtotal atas (Rp)": st.column_config.NumberColumn(format="Rp %.0f"),
            })
        grouped_rows = summarize_rab_scope_totals(renovation_items)
        st.markdown("#### Subtotal menurut kelompok pekerjaan")
        if grouped_rows:
            st.dataframe(pd.DataFrame(grouped_rows), use_container_width=True, hide_index=True, column_config={
                "Subtotal rendah (Rp)": st.column_config.NumberColumn(format="Rp %.0f"),
                "Subtotal dasar (Rp)": st.column_config.NumberColumn(format="Rp %.0f"),
                "Subtotal atas (Rp)": st.column_config.NumberColumn(format="Rp %.0f"),
            })
        c1,c2,c3 = st.columns(3)
        with c1:
            set_default("na_renovation_extra", 0); st.number_input("Tambahan renovasi di luar item (Rp)", min_value=0, step=500_000, key="na_renovation_extra")
            set_default("na_renovation_months", 1.0); st.number_input("Waktu renovasi (bulan)", min_value=0.0, step=0.5, key="na_renovation_months")
        with c2:
            set_default("na_monthly_holding", rules["monthly_holding_cost"]); st.number_input("Holding cost per bulan (Rp)", min_value=0, step=250_000, key="na_monthly_holding")
            set_default("na_selling_months", 1.0); st.number_input("Estimasi waktu penjualan (bulan)", min_value=0.0, step=0.5, key="na_selling_months")
        with c3:
            set_default("na_legal_delay_months", 0.5); st.number_input("Estimasi delay legalitas (bulan)", min_value=0.0, step=0.5, key="na_legal_delay_months")
            set_default("na_marketing_cost", 1_000_000); st.number_input("Biaya marketing (Rp)", min_value=0, step=250_000, key="na_marketing_cost")
        st.markdown("### Allowance untuk bagian yang belum dapat diakses")
        st.caption("Item yang tidak terlihat tidak otomatis dianggap nol. Masukkan allowance scope yang belum terukur, cadangan kondisi tersembunyi dalam Rupiah bila diperlukan, serta contingency RAB. Cadangan Rupiah eksplisit akan menggantikan cadangan persentase agar tidak dihitung ganda.")
        u1, u2, u3 = st.columns(3)
        with u1:
            set_default("na_unverified_scope_allowance", 0); st.number_input("Allowance scope belum terukur (Rp)", min_value=0, step=1_000_000, key="na_unverified_scope_allowance")
        with u2:
            set_default("na_hidden_condition_reserve_pct", float(rules.get("hidden_condition_reserve_pct", 7.5))); st.number_input("Cadangan kondisi tersembunyi (%)", min_value=0.0, max_value=100.0, step=2.5, key="na_hidden_condition_reserve_pct")
        with u3:
            set_default("na_renovation_contingency_pct", float(rules.get("renovation_contingency_pct", 15))); st.number_input("Contingency RAB (%)", min_value=0.0, max_value=100.0, step=2.5, key="na_renovation_contingency_pct")
        set_default("na_hidden_condition_reserve_amount", 0)
        st.number_input("Cadangan kondisi tersembunyi eksplisit (Rp, opsional)", min_value=0, step=1_000_000, key="na_hidden_condition_reserve_amount", help="Dipakai bila interior tidak dapat diinspeksi. Jika lebih dari nol, menggantikan perhitungan cadangan persentase.")
        st.markdown("### Dana tambahan yang mungkin tersedia mendekati lelang")
        st.caption("Dana rencana yang belum pasti tidak dihitung sebagai kas. Komitmen terkonfirmasi dihitung sebagai proyeksi kas saat tanggal lelang, tetapi tetap ditandai belum cleared sampai benar-benar tersedia. Bila memilih 'Sudah tersedia / terpisah', pastikan nominal tersebut belum termasuk kas siap investasi utama agar tidak dihitung dua kali.")
        cash1, cash2, cash3 = st.columns(3)
        with cash1:
            set_default("na_expected_cash_amount", 0); st.number_input("Dana tambahan (Rp)", min_value=0, step=5_000_000, key="na_expected_cash_amount")
        with cash2:
            set_default("na_expected_cash_date", st.session_state.get("na_auction_date", date.today().isoformat())); st.date_input("Tanggal dana tersedia", value=as_date(st.session_state.na_expected_cash_date), key="na_expected_cash_date_picker")
            st.session_state.na_expected_cash_date = st.session_state.na_expected_cash_date_picker.isoformat()
        with cash3:
            set_default("na_expected_cash_status", "Rencana / belum pasti"); st.selectbox("Status dana tambahan", ["Rencana / belum pasti", "Komitmen terkonfirmasi", "Sudah tersedia / terpisah"], key="na_expected_cash_status")
        set_default("na_expected_cash_source", ""); st.text_input("Sumber dana / catatan konfirmasi", key="na_expected_cash_source")
        st.markdown("### Parameter skenario tekanan")
        sc1, sc2 = st.columns(2)
        with sc1:
            set_default("na_stress_holding_months", 12.0); st.number_input("Holding period skenario tekanan (bulan)", min_value=3.0, max_value=36.0, step=1.0, key="na_stress_holding_months")
        with sc2:
            set_default("na_stress_sale_discount_pct", 10.0); st.number_input("Penurunan harga jual skenario tekanan (%)", min_value=0.0, max_value=50.0, step=1.0, key="na_stress_sale_discount_pct")
        set_default("na_stress_extra_cost", 0); st.number_input("Biaya tambahan skenario tekanan (contoh: legal/pengosongan) (Rp)", min_value=0, step=5_000_000, key="na_stress_extra_cost")
        stress_more1, stress_more2, stress_more3 = st.columns(3)
        with stress_more1:
            set_default("na_stress_renovation_overrun_pct", 50.0); st.number_input("Kenaikan biaya renovasi pada stress-test (%)", min_value=0.0, max_value=200.0, step=5.0, key="na_stress_renovation_overrun_pct")
        with stress_more2:
            set_default("na_extreme_sale_discount_pct", 20.0); st.number_input("Diskon harga jual skenario ekstrem (%)", min_value=0.0, max_value=70.0, step=5.0, key="na_extreme_sale_discount_pct")
        with stress_more3:
            set_default("na_extreme_holding_months", 18.0); st.number_input("Holding period skenario ekstrem (bulan)", min_value=3.0, max_value=60.0, step=1.0, key="na_extreme_holding_months")
        sim_fixed_months = (
            to_float(st.session_state.get("na_possession_months", 0))
            + to_float(st.session_state.get("na_legal_delay_months", 0))
            + to_float(st.session_state.get("na_renovation_months", 0))
        )
        sim_base_months = max(sim_fixed_months, sim_fixed_months + to_float(st.session_state.get("na_selling_months", 0)))
        with st.expander("Simulasi probabilistik Monte Carlo — asumsi yang dapat diubah Owner", expanded=False):
            st.caption("Model mengambil rentang exit dari market engine, lalu mensimulasikan variasi overrun renovasi, holding, dan pemakaian cadangan. Angka persentase adalah frekuensi dalam simulasi berdasarkan asumsi ini, bukan probabilitas empiris Kayna yang sudah terkalibrasi.")
            mc1, mc2 = st.columns(2)
            with mc1:
                set_default("na_mc_iterations", 5000); st.selectbox("Jumlah iterasi", [1000, 5000, 10000, 20000], key="na_mc_iterations")
                set_default("na_mc_seed", 20261201); st.number_input("Seed simulasi (agar dapat diulang)", min_value=0, max_value=2_147_483_647, step=1, key="na_mc_seed")
                set_default("na_mc_overrun_min", 0.0); st.number_input("Overrun RAB minimum (%)", min_value=0.0, max_value=200.0, step=5.0, key="na_mc_overrun_min")
                set_default("na_mc_overrun_mode", 10.0); st.number_input("Overrun RAB paling mungkin (%)", min_value=0.0, max_value=200.0, step=5.0, key="na_mc_overrun_mode")
                set_default("na_mc_overrun_max", 40.0); st.number_input("Overrun RAB maksimum (%)", min_value=0.0, max_value=300.0, step=5.0, key="na_mc_overrun_max")
            with mc2:
                set_default("na_mc_holding_min", max(0.5, sim_fixed_months)); st.number_input("Holding minimum (bulan)", min_value=0.5, max_value=60.0, step=0.5, key="na_mc_holding_min")
                set_default("na_mc_holding_mode", max(0.5, sim_base_months)); st.number_input("Holding paling mungkin (bulan)", min_value=0.5, max_value=60.0, step=0.5, key="na_mc_holding_mode")
                set_default("na_mc_holding_max", max(float(st.session_state.get("na_stress_holding_months", 12)), float(st.session_state.get("na_extreme_holding_months", 18)), sim_base_months + 6)); st.number_input("Holding maksimum (bulan)", min_value=0.5, max_value=120.0, step=0.5, key="na_mc_holding_max")
                st.caption("Rentang minimum–paling mungkin–maksimum akan diurutkan/ditertibkan oleh engine jika input berbalik.")
            st.markdown("**Persentase cadangan yang mungkin benar-benar terpakai**")
            ru1, ru2, ru3 = st.columns(3)
            with ru1:
                set_default("na_mc_reserve_use_min", 0.0); st.number_input("Minimum cadangan terpakai (%)", min_value=0.0, max_value=100.0, step=5.0, key="na_mc_reserve_use_min")
            with ru2:
                set_default("na_mc_reserve_use_mode", 25.0); st.number_input("Paling mungkin terpakai (%)", min_value=0.0, max_value=100.0, step=5.0, key="na_mc_reserve_use_mode")
            with ru3:
                set_default("na_mc_reserve_use_max", 100.0); st.number_input("Maksimum cadangan terpakai (%)", min_value=0.0, max_value=100.0, step=5.0, key="na_mc_reserve_use_max")
        renovation_total = renovation_item_total + to_float(st.session_state.na_renovation_extra)
        in_scope_rab_rows = [r for r in renovation_items if rab_item_is_in_scope(r)]
        unpriced_rab_rows = [r for r in in_scope_rab_rows if r.get("quantity") in (None, "") or to_float(r.get("quantity")) <= 0 or r.get("unit_cost") in (None, "")]
        if unpriced_rab_rows:
            st.metric("Subtotal sementara — bukan total RAB", idr(renovation_total))
            st.warning(f"RAB belum sepenuhnya terukur: {len(unpriced_rab_rows)} item dalam lingkup belum memiliki volume atau harga satuan. Subtotal di atas hanya komponen yang sudah terukur; masukkan allowance scope dan contingency agar studi tetap dapat dihitung secara indikatif.")
            with st.expander("Lihat pekerjaan yang belum dapat dihitung"):
                for row in unpriced_rab_rows:
                    st.write(f"• {row.get('work_item', 'Pekerjaan tanpa nama')} — volume: {row.get('quantity') or 'belum diisi'} {row.get('unit') or ''}; harga satuan: {idr(row.get('unit_cost')) if row.get('unit_cost') not in (None, '') else 'belum diisi'}")
        else:
            st.metric("TOTAL RAB RENOVASI (seluruh item dalam lingkup sudah terisi)", idr(renovation_total), help="Total volume × harga satuan seluruh item dalam lingkup + tambahan di luar daftar.")
        c1,c2 = st.columns(2)
        with c1:
            set_default("na_other_presale", 0); st.number_input(
                "Tunggakan & kewajiban lain sebelum penjualan (Rp)", min_value=0,
                step=500_000, key="na_other_presale",
                help="Masukkan kewajiban yang sudah diketahui/harus ditanggung pembeli, seperti tunggakan PBB, listrik, PDAM, IPL, keamanan, dan biaya administrasi lokal. Biaya marketing diinput terpisah. Nilai ini masuk ke kalkulasi Full Cost dan MAO 70%."
            )
        with c2:
            set_default("na_risk_ceiling", None); st.number_input("Hard ceiling bid tambahan (opsional, Rp)", min_value=0, step=1_000_000, value=st.session_state.na_risk_ceiling, key="na_risk_ceiling")
        st.caption("Contingency renovasi dihitung otomatis oleh Python berdasarkan persentase Settings & Rules.")
        policy_rules = get_rules()
        st.metric("ROI MAO minimum / target", f"{policy_rules.get('minimum_roi_pct', 20):.0f}% / {policy_rules.get('mid_roi_pct', 30):.0f}%", help="ROI minimum untuk solver MAO Full Cost dan target ROI negosiasi/bid. Klasifikasi investasi memiliki ambang tersendiri.")
        st.caption(f"Kebijakan klasifikasi: CONDITIONAL GO mulai {policy_rules.get('conditional_minimum_roi_pct', 15):.0f}% ROI; GO mulai {policy_rules.get('go_minimum_roi_pct', 25):.0f}%. Profit bersih minimum {idr(policy_rules.get('minimum_net_profit', 50_000_000))}. Durasi GO ≤{policy_rules.get('maximum_holding_days', 180)} hari; CONDITIONAL GO hingga {policy_rules.get('conditional_maximum_holding_days', 365)} hari. MAO rule-of-thumb {policy_rules.get('mao_rule_of_thumb_pct', 70):.0f}% ARV konservatif; MAO Full Cost tetap menjadi batas bidding yang lebih rinci.")
        rules_for_cost_review = get_rules()
        cost_review_payload = {
            "renovation_items": st.session_state.get("na_renovation_items_current", []),
            "renovation_extra": st.session_state.get("na_renovation_extra", 0),
            "renovation_months": st.session_state.get("na_renovation_months", 0),
            "selling_months": st.session_state.get("na_selling_months", 0),
            "legal_delay_months": st.session_state.get("na_legal_delay_months", 0),
            "holding_monthly": st.session_state.get("na_monthly_holding", 0),
            "marketing": st.session_state.get("na_marketing_cost", 0),
            "other_presale": st.session_state.get("na_other_presale", 0),
            "possession": st.session_state.get("na_possession_cost", 0),
            "possession_reserve": st.session_state.get("na_possession_risk_reserve", 0),
            "auction_limit": st.session_state.get("na_limit"),
            "buyer_fee_pct": st.session_state.get("na_buyer_fee"),
            "bphtb_rate_pct": st.session_state.get("na_bphtb_rate"),
            "npoptkp": st.session_state.get("na_npoptkp"),
            "npoptkp_eligible": st.session_state.get("na_npoptkp_eligible"),
            "njop": st.session_state.get("na_njop"),
            "bphtb_basis_mode": rules_for_cost_review.get("bphtb_basis_mode"),
            "bpn_legal_rules": {k: rules_for_cost_review.get(k) for k in ["bpn_pnbp_cost", "roya_cost", "other_acquisition_admin", "other_legal_cost", "acquisition_notary_ppat_fee"]},
            "selling_rules": {k: rules_for_cost_review.get(k) for k in ["seller_final_tax_pct", "seller_agent_pct", "seller_ajb_ppat_pct", "seller_misc_fixed"]},
            "contingency_pct": rules_for_cost_review.get("renovation_contingency_pct"),
            "hidden_condition_reserve_pct": st.session_state.get("na_hidden_condition_reserve_pct", rules_for_cost_review.get("hidden_condition_reserve_pct", 7.5)),
            "hidden_condition_reserve_amount": st.session_state.get("na_hidden_condition_reserve_amount", 0),
            "unverified_scope_allowance": st.session_state.get("na_unverified_scope_allowance", 0),
            "renovation_contingency_pct": st.session_state.get("na_renovation_contingency_pct", rules_for_cost_review.get("renovation_contingency_pct", 15)),
            "expected_cash_amount": st.session_state.get("na_expected_cash_amount", 0),
            "expected_cash_date": st.session_state.get("na_expected_cash_date", ""),
            "expected_cash_status": st.session_state.get("na_expected_cash_status", "Rencana / belum pasti"),
        }
        cost_signature = hashlib.sha256(safe_json(cost_review_payload).encode("utf-8")).hexdigest()
        sync_review_confirmation(st.session_state, "na_costs_reviewed", "na_costs_reviewed_signature", cost_signature)
        st.checkbox("Saya sudah meninjau seluruh estimasi biaya (BPN, penguasaan, setiap item RAB, contingency, holding, marketing dan biaya lain). Nilai nol adalah keputusan yang disengaja.", key="na_costs_reviewed")
        with st.expander("Asumsi biaya dan pajak (editable pada Settings & Rules)"):
            st.json(rules)

    analysis_ready = False
    if active_step == 4:
        draft_comps = count_valid_comparables(st.session_state.get("na_comparables_current", []))
        if not st.session_state.get("na_risk_reviewed", False) or not st.session_state.get("na_costs_reviewed", False):
            st.info("Studi tetap dapat dijalankan dengan data draft. Risk Register/RAB yang belum dikonfirmasi akan ditandai sebagai asumsi dan muncul pada checklist kesiapan.")
        if draft_comps < 3 and not st.session_state.get("na_owner_arv"):
            st.warning("Comparable se-kondisi masih kurang dan belum ada ARV asumsi Owner. Analisis tetap dapat dijalankan, tetapi profit/ROI/MAO mungkin belum dapat dihitung.")
        identity_candidate = {
            "lot_code": st.session_state.get("na_lot_code", ""),
            "name": st.session_state.get("na_name", ""),
            "address": st.session_state.get("na_address", ""),
            "complex_name": st.session_state.get("na_complex", ""),
            "certificate_type": st.session_state.get("na_certificate", ""),
            "certificate_no": st.session_state.get("na_certificate_no", ""),
            "auction_url": st.session_state.get("na_auction_url", ""),
        }
        identity_matches = [] if st.session_state.get("loaded_property_id") else find_property_identity_matches(identity_candidate, existing_props)
        identity_blocked = bool(identity_matches)
        if identity_matches:
            st.error("Potensi duplikasi properti terdeteksi. Sistem menahan analisis baru agar rumah yang sama tidak mendapat Property ID kedua.")
            st.dataframe(pd.DataFrame(identity_matches), use_container_width=True, hide_index=True)
            st.info("Pilih Property ID yang sudah ada pada dropdown 'Muat objek tersimpan' di bagian atas, lalu klik 'Muat objek terpilih'. Setelah itu koreksi data yang diperlukan dan jalankan analisis ulang. Setiap analisis tetap memperoleh Analysis ID baru.")
        analysis_ready = st.button("🚀 SUSUN FEASIBILITY STUDY", type="primary", use_container_width=True, key="na_run_underwriting", disabled=identity_blocked)
        st.button("← KEMBALI KE PEMBANDING", use_container_width=True, on_click=_persist_and_go_analysis_step, args=(3,), key="na_back_step_3")
    if analysis_ready:
        property_data = {
            "lot_code": st.session_state.na_lot_code, "name": st.session_state.na_name, "complex_name": st.session_state.na_complex,
            "address": st.session_state.na_address, "district": st.session_state.na_district, "province": st.session_state.na_province,
            "auction_office": st.session_state.na_office, "seller": st.session_state.na_seller, "auction_type": st.session_state.na_auction_type, "bid_method": st.session_state.get("na_bid_method", ""),
            "auction_date": st.session_state.na_auction_date, "auction_time": st.session_state.get("na_auction_time", ""), "deposit_deadline": st.session_state.get("na_deposit_deadline", ""), "payment_deadline": st.session_state.get("na_payment_deadline", ""), "auction_url": st.session_state.get("na_auction_url", ""),
            "auction_date_evidence": st.session_state.get("na_auction_date_evidence", {}), "auction_date_document_hash": st.session_state.get("na_auction_date_document_hash", ""),
            "auction_date_source_file": st.session_state.get("na_auction_date_source_file", ""),
            "payment_deadline_basis": st.session_state.get("na_payment_deadline_basis", ""), "payment_deadline_source": st.session_state.get("na_payment_deadline_source", ""),
            "payment_deadline_document_value": st.session_state.get("na_payment_deadline_document_value", ""),
            "payment_deadline_document_auction_date": st.session_state.get("na_payment_deadline_document_auction_date", ""),
            "auction_limit": st.session_state.na_limit, "deposit_amount": st.session_state.na_deposit, "bid_increment": st.session_state.na_increment,
            "certificate_type": st.session_state.na_certificate, "certificate_no": st.session_state.na_certificate_no, "rights_expiry": st.session_state.get("na_rights_expiry", ""),
            "land_area": st.session_state.na_land, "building_area": st.session_state.na_building, "building_footprint_m2": st.session_state.get("na_building_footprint"), "njop": st.session_state.na_njop,
            "latitude": st.session_state.get("na_latitude"), "longitude": st.session_state.get("na_longitude"), "bedrooms": st.session_state.get("na_bedrooms"), "bathrooms": st.session_state.get("na_bathrooms"), "property_type": st.session_state.get("na_property_type", ""), "floor_count": st.session_state.get("na_floor_count", 1), "rights_expiry": st.session_state.get("na_rights_expiry", ""),
            "risk_adjusted_ceiling": st.session_state.na_risk_ceiling, "npoptkp_eligible": st.session_state.na_npoptkp_eligible,
            "fatal_access_or_environment_confirmed": bool(st.session_state.get("na_fatal_access_environment", False)),
        }
        survey_data = {"survey_status": st.session_state.na_survey_status, "occupancy_status": st.session_state.na_survey_status, "survey_date": st.session_state.na_survey_date, "possession_cost": st.session_state.na_possession_cost, "possession_risk_reserve": st.session_state.na_possession_risk_reserve, "possession_months": st.session_state.na_possession_months, "road_width_m": st.session_state.na_road_width, "access": st.session_state.na_access, "physical_condition": st.session_state.na_physical_condition, "structure_verified_safe": bool(st.session_state.get("na_structure_verified_safe", False)), "owner_assessed_structure_safe": bool(st.session_state.get("na_owner_assessed_structure_safe", False)), "building_age_years": st.session_state.get("na_building_age_years"), "structure_assessment_notes": st.session_state.get("na_structure_assessment_notes", ""), "interior_inspected": st.session_state.na_interior_inspected, "fatal_security_threat_confirmed": bool(st.session_state.get("na_fatal_security_threat", False)), "possession_plan_confirmed": bool(st.session_state.get("na_possession_plan_confirmed", False)), "facade_ai_description": st.session_state.get("na_facade_ai", ""), "facade_description": st.session_state.na_facade_manual, "survey_notes": st.session_state.na_survey_notes, "location_context": st.session_state.get("na_location_context", ""), "initial_analysis_intake": st.session_state.get("na_initial_analysis_meta", {})}
        legal_data = {"identity_verified": bool(st.session_state.na_legal_verified or st.session_state.get("na_skpt_verified", False)), "skpt_verified": bool(st.session_state.get("na_skpt_verified", False)), "skpt_notes": st.session_state.get("na_skpt_notes", ""), "original_certificate_status": st.session_state.get("na_original_certificate_status", "Belum diverifikasi"), "dispute_detected": st.session_state.na_dispute, "fatal_legal_issue_confirmed": bool(st.session_state.get("na_fatal_legal_confirmed", False)), "tax_rules_verified": st.session_state.na_tax_verified, "tax_region": st.session_state.na_tax_region, "tax_rule_source_url": st.session_state.na_tax_rule_source}
        renovation_items_data = [r for r in st.session_state.get("na_renovation_items_current", []) if str(r.get("work_item") or "").strip()]
        renovation_rab_summary = summarize_rab_totals(renovation_items_data)
        renovation_item_total = sum(max(0, to_float(r.get("quantity"))) * max(0, to_float(r.get("unit_cost"))) for r in renovation_items_data if rab_item_is_in_scope(r))
        renovation_extra_cost = to_float(st.session_state.na_renovation_extra)
        costs_data = {"renovation_cost": renovation_item_total + renovation_extra_cost, "unverified_scope_allowance": to_float(st.session_state.get("na_unverified_scope_allowance")), "hidden_condition_reserve_amount": to_float(st.session_state.get("na_hidden_condition_reserve_amount")), "hidden_condition_reserve_pct": to_float(st.session_state.get("na_hidden_condition_reserve_pct", rules.get("hidden_condition_reserve_pct", 7.5))), "renovation_contingency_pct": to_float(st.session_state.get("na_renovation_contingency_pct", rules.get("renovation_contingency_pct", 15))), "renovation_items": renovation_items_data, "renovation_rab_summary": renovation_rab_summary, "renovation_rab_complete": bool(renovation_rab_summary.get("total_conservative_complete")), "renovation_ai_estimate": st.session_state.get("na_rab_estimate"), "renovation_extra_cost": renovation_extra_cost, "renovation_category": st.session_state.get("na_renovation_category", "Auto sesuai kondisi umum"), "rab_condition_description": st.session_state.get("na_rab_condition_description", ""), "renovation_months": st.session_state.na_renovation_months, "selling_months": st.session_state.na_selling_months, "legal_delay_months": st.session_state.na_legal_delay_months, "monthly_holding_cost": st.session_state.na_monthly_holding, "marketing_cost": st.session_state.na_marketing_cost, "other_presale_cost": st.session_state.na_other_presale, "cost_estimates_reviewed": bool(st.session_state.na_costs_reviewed)}
        comp_data = st.session_state.get("na_comparables_current", [])
        cash_profile, cash_events, liquidity = get_cash_data()
        if not cash_profile.get("cash_confirmed", False): liquidity["cash_confirmed"] = False
        else: liquidity["cash_confirmed"] = True
        expected_cash_amount = to_float(st.session_state.get("na_expected_cash_amount"))
        expected_cash_date = str(st.session_state.get("na_expected_cash_date") or "")[:10]
        expected_cash_status = str(st.session_state.get("na_expected_cash_status") or "Rencana / belum pasti")
        auction_date_text = str(st.session_state.get("na_auction_date") or "")[:10]
        expected_cash_in_time = bool(expected_cash_date and auction_date_text and expected_cash_date <= auction_date_text)
        expected_cash_included = expected_cash_amount if expected_cash_in_time and expected_cash_status in {"Komitmen terkonfirmasi", "Sudah tersedia / terpisah"} else 0.0
        expected_cash_after_auction = bool(expected_cash_amount > 0 and expected_cash_date and auction_date_text and expected_cash_date > auction_date_text)
        liquidity["expected_cash_amount"] = expected_cash_amount
        liquidity["expected_cash_date"] = expected_cash_date
        liquidity["expected_cash_status"] = expected_cash_status
        liquidity["expected_cash_source"] = str(st.session_state.get("na_expected_cash_source") or "")
        liquidity["cash_available_for_new_project_at_auction"] = to_float(liquidity.get("cash_available_for_new_project")) + expected_cash_included
        liquidity["expected_cash_is_provisional"] = expected_cash_included > 0 and expected_cash_status == "Komitmen terkonfirmasi"
        liquidity["expected_cash_after_auction"] = expected_cash_after_auction
        rules = get_rules(); rules["negotiation_discount_pct"] = st.session_state.na_negotiation_discount; rules["quick_sale_discount_pct"] = st.session_state.na_quick_sale_discount
        rules["buyer_auction_fee_pct"] = st.session_state.na_buyer_fee; rules["bphtb_rate_pct"] = st.session_state.na_bphtb_rate; rules["npoptkp"] = st.session_state.na_npoptkp
        risk_data = [r for r in st.session_state.get("na_risk_current", []) if str(r.get("risk_description") or "").strip()]
        risk_reviewed = bool(st.session_state.na_risk_reviewed)
        market_ai_subject_now = {
            "name": property_data.get("name", ""), "address": property_data.get("address", ""),
            "complex_name": property_data.get("complex_name", ""), "land_area": property_data.get("land_area"),
            "building_area": property_data.get("building_area"), "certificate_type": property_data.get("certificate_type", ""),
            "physical_condition": survey_data.get("physical_condition", ""), "access": survey_data.get("access", ""),
            "road_width_m": survey_data.get("road_width_m"), "njop": property_data.get("njop"),
            "latitude": property_data.get("latitude"), "longitude": property_data.get("longitude"),
        }
        market_ai_rows_now = [row for row in comp_data if str(row.get("name") or "").strip() and to_float(row.get("price")) > 0 and (to_float(row.get("land_area")) > 0 or to_float(row.get("building_area")) > 0)]
        market_ai_signature_now = hashlib.sha256(safe_json({"subject": market_ai_subject_now, "comparables": market_ai_rows_now}).encode("utf-8")).hexdigest()
        has_current_ai_review = market_ai_signature_now in {st.session_state.get("na_market_ai_signature"), st.session_state.get("na_market_ai_applied_signature")}
        market_ai_assessment = st.session_state.get("na_market_ai_assessment") if has_current_ai_review else None
        owner_valuation_data = {
            "fmv_as_is_estimate": to_float(st.session_state.get("na_owner_fmv_as_is")) or None,
            "arv_estimate": to_float(st.session_state.get("na_owner_arv")) or None,
            "basis": st.session_state.get("na_owner_valuation_basis", ""),
            "land_value_per_sqm": to_float(st.session_state.get("na_owner_land_value_per_sqm")),
            "land_reference_area_sqm": to_float(st.session_state.get("na_owner_land_reference_area_sqm")),
            "land_size_elasticity_alpha": to_float(st.session_state.get("na_owner_land_size_elasticity_alpha", 0.8)),
            "replacement_cost_per_sqm": to_float(st.session_state.get("na_owner_replacement_cost_per_sqm")),
            "building_depreciation_pct": to_float(st.session_state.get("na_owner_building_depreciation_pct", 20)),
            "cost_reference_basis": st.session_state.get("na_owner_cost_reference_basis", ""),
            "monthly_market_rent": to_float(st.session_state.get("na_owner_monthly_market_rent")),
            "rental_operating_expense_pct": to_float(st.session_state.get("na_owner_rental_operating_expense_pct", 25)),
            "rental_cap_rate_pct": to_float(st.session_state.get("na_owner_rental_cap_rate_pct", 5)),
            "rental_reference_basis": st.session_state.get("na_owner_rental_reference_basis", ""),
        }
        scenario_settings = {
            "stress_holding_months": st.session_state.get("na_stress_holding_months", 12),
            "stress_sale_discount_pct": st.session_state.get("na_stress_sale_discount_pct", 10),
            "stress_renovation_overrun_pct": st.session_state.get("na_stress_renovation_overrun_pct", 50),
            "stress_extra_cost": st.session_state.get("na_stress_extra_cost", 0),
            "extreme_holding_months": st.session_state.get("na_extreme_holding_months", 18),
            "extreme_sale_discount_pct": st.session_state.get("na_extreme_sale_discount_pct", 20),
            "probabilistic": {
                "iterations": st.session_state.get("na_mc_iterations", 5000),
                "seed": st.session_state.get("na_mc_seed", 20261201),
                "renovation_overrun_min_pct": st.session_state.get("na_mc_overrun_min", 0),
                "renovation_overrun_mode_pct": st.session_state.get("na_mc_overrun_mode", 10),
                "renovation_overrun_max_pct": st.session_state.get("na_mc_overrun_max", 40),
                "holding_min_months": st.session_state.get("na_mc_holding_min", max(0.5, sim_fixed_months)),
                "holding_mode_months": st.session_state.get("na_mc_holding_mode", max(0.5, sim_base_months)),
                "holding_max_months": st.session_state.get("na_mc_holding_max", max(18.0, sim_base_months + 6)),
                "risk_reserve_use_min_pct": st.session_state.get("na_mc_reserve_use_min", 0),
                "risk_reserve_use_mode_pct": st.session_state.get("na_mc_reserve_use_mode", 25),
                "risk_reserve_use_max_pct": st.session_state.get("na_mc_reserve_use_max", 100),
            },
        }
        location_source_hash = hashlib.sha256(safe_json({"location_context": survey_data.get("location_context", ""), "risk_register": risk_data}).encode("utf-8")).hexdigest()
        location_intelligence_snapshot = {
            "engine_version": APP_VERSION,
            "generated_at": iso_now(),
            "input_hash": location_source_hash,
            "result": extract_owner_location_intelligence(survey_data.get("location_context", ""), risk_data),
        }
        property_id = st.session_state.loaded_property_id or new_id("PROP")
        auction_event_id = build_auction_event_id(property_id, property_data)
        analysis_id = new_id("ANL")
        inputs = {"property": property_data, "survey": survey_data, "legal": legal_data, "costs": costs_data, "comparables": comp_data, "risk_register": risk_data, "risk_reviewed": risk_reviewed, "market_ai_assessment": market_ai_assessment, "owner_valuation": owner_valuation_data, "scenario_settings": scenario_settings, "location_intelligence_snapshot": location_intelligence_snapshot, "property_id": property_id, "auction_event_id": auction_event_id, "form_state_snapshot": build_form_state_snapshot(st.session_state)}
        result = run_underwriting(inputs, liquidity, rules)
        snapshot = {"analysis_id": analysis_id, "property_id": property_id, "auction_event_id": auction_event_id, "analyzed_at": iso_now(), "property": property_data, "survey": survey_data, "legal": legal_data, "costs": costs_data, "comparables": comp_data, "risk_reviewed": risk_reviewed, "risk_register": risk_data, "market_ai_assessment": market_ai_assessment, "owner_valuation": owner_valuation_data, "scenario_settings": scenario_settings, "location_intelligence_snapshot": location_intelligence_snapshot, "rules": rules, "liquidity": liquidity, "document_extraction": st.session_state.parse_info or {}, **result}
        st.session_state.ai_review = None
        st.session_state.ai_feasibility_brief = None
        st.session_state.ai_feasibility_error = ""
        st.session_state.owner_decision = "Belum diputuskan"
        st.session_state.owner_decision_notes = ""
        # One-click flow: deterministic Python underwriting first, then Gemini
        # interprets the exact snapshot. If Gemini is unavailable, the numeric
        # feasibility study still renders and remains usable.
        snapshot["portfolio_context"] = build_memo_portfolio_context(snapshot.get("property_id", ""))
        if GEMINI_KEY:
            try:
                with st.spinner("Gemini Flash sedang menyusun pertimbangan Analis Senior..."):
                    st.session_state.ai_feasibility_brief = build_ai_feasibility_brief(GEMINI_KEY, GEMINI_MODEL, snapshot)
            except Exception as exc:
                st.session_state.ai_feasibility_error = str(exc)
        snapshot["ai_feasibility_brief"] = st.session_state.ai_feasibility_brief
        st.session_state.current_analysis = snapshot
        st.session_state.current_inputs = inputs
        st.session_state.current_property_id = property_id
    snap = st.session_state.current_analysis
    if snap:
        st.markdown("---")
        decision = snap["decision"]; mkt = snap["market"]; tiers = snap["bidding"]; at = snap["at_limit"]
        st.subheader("Ringkasan Feasibility Study — AI Co-Pilot")
        if mkt.get("conservative_exit") is None:
            st.info("ARV belum dapat dihitung karena belum ada listing dengan harga dan luas yang dapat dinormalisasi. Anda tetap dapat menyimpan draft dan memperbaiki data pembanding.")
        else:
            st.info(
                f"{mkt.get('estimate_label', 'Estimasi pasar indikatif tersedia')}: pool valid {mkt.get('comparable_pool_count', mkt.get('valid_count', 0))} listing; {mkt.get('arv_condition_comparable_count', 0)} listing cocok dengan kondisi exit '{mkt.get('arv_condition_bucket', 'Siap Huni')}'; {mkt.get('go_grade_count', 0)} URL listing individual bertanggal. "
                f"Indikasi dasar {idr(mkt.get('base_exit'))}; konservatif {idr(mkt.get('conservative_exit'))}; "
                f"rentang model {idr(mkt.get('market_range_low'))}–{idr(mkt.get('market_range_high'))}. "
                "Ini estimasi underwriting, bukan appraisal resmi atau harga transaksi terverifikasi."
            )
            if mkt.get("status") != "READY":
                st.warning(
                    f"Kualitas bukti pasar belum mencapai standar verifikasi tertinggi: {mkt.get('go_grade_count', 0)} URL listing individual bertanggal. "
                    f"Indeks kualitas bukti {mkt.get('confidence', 0)}/100 ({mkt.get('confidence_band', 'Rendah')}); bukan probabilitas harga tercapai. Nilai tetap dipakai sebagai indikasi/sensitivitas dengan label provisional dan tidak disamakan dengan appraisal."
                )
        if decision["status"] == "GO": st.success("GO — MODEL MENUNJUKKAN DAYA TARIK INVESTASI TINGGI")
        elif decision["status"] == "CONDITIONAL GO": st.warning("CONDITIONAL GO — ADA FRIKSI / ASUMSI YANG PERLU DIBERI HARGA DAN STRATEGI")
        elif decision["status"] == "DO NOT BID": st.error("DO NOT BID — HARD STOP TERKONFIRMASI / RISIKO STRUKTURAL")
        else: st.warning("HOLD — DASAR EXIT BELUM MEMADAI ATAU RETURN BELUM MEMENUHI HURDLE")
        st.write(decision["summary"])
        readiness = str(decision.get("bid_readiness") or "NOT READY — DUE DILIGENCE")
        if readiness == "READY":
            st.success("Bid Readiness: READY — seluruh syarat eksekusi bidding terpenuhi.")
        else:
            st.warning(f"Kesiapan eksekusi: {readiness}. Ini menjelaskan apa yang masih perlu disiapkan; Owner tetap pengambil keputusan akhir.")
        if decision.get("conditions"):
            with st.expander("Asumsi, friksi, dan faktor yang memengaruhi rekomendasi model", expanded=True):
                for condition in decision.get("conditions", []): st.write("•", condition)
        if decision.get("bid_readiness_issues"):
            with st.expander("Checklist kesiapan bidding", expanded=False):
                for issue in decision.get("bid_readiness_issues", []): st.write(f"• [{issue.get('category')}] {issue.get('message')}")
        if decision.get("hard_stops"):
            for item in decision.get("hard_stops", []): st.error(item)
        location_intel = snap.get("location_intelligence", {}) or {}
        if location_intel.get("findings") or location_intel.get("facility_mentions") or location_intel.get("infrastructure_catalysts"):
            with st.expander("Location Intelligence — hasil input Owner yang masuk ke underwriting", expanded=bool(location_intel.get("unreviewed_findings"))):
                for finding in location_intel.get("findings", []):
                    st.write(f"**{finding.get('title')}** · {finding.get('impact_status')} · {finding.get('priority')}")
                    st.caption("; ".join(finding.get("matched_owner_statements") or []))
                for catalyst in location_intel.get("infrastructure_catalysts", []):
                    st.write("Katalis infrastruktur: " + str(catalyst.get("statement")))
                    st.caption("Status sumber: " + str(catalyst.get("source_status")))
                if location_intel.get("facility_mentions"):
                    st.write("Fasilitas: " + ", ".join(x.get("category", "") for x in location_intel["facility_mentions"]))
                if location_intel.get("buyer_persona_signals"):
                    st.write("Hipotesis persona pembeli: " + ", ".join(x.get("persona", "") for x in location_intel["buyer_persona_signals"]))
                st.caption("Sinyal fasilitas/persona tidak memberi premium harga otomatis. Hasil ini hanya memakai catatan Owner dan perlu pemeriksaan sumber/lapangan.")
        risk_discount = to_float((snap.get("risk_summary") or {}).get("exit_price_discount_pct"))
        risk_delay = to_float((snap.get("risk_summary") or {}).get("holding_delay_months"))
        if risk_discount > 0 or risk_delay > 0:
            st.info(f"Dampak Risk Register yang memiliki dasar tertulis sudah masuk ke underwriting: diskon exit gabungan {risk_discount:.2f}% dan tambahan holding {risk_delay:.1f} bulan. Dampaknya tercermin pada proyeksi harga, biaya holding, dan batas bidding.")
        valuation_cols = st.columns(3)
        fmv_as_is = mkt.get("fmv_as_is") or {}
        fmv_value = fmv_as_is.get("value") or fmv_as_is.get("indicative_value")
        fmv_label = "FMV as-is" if fmv_as_is.get("status") == "VALIDATED" else "FMV as-is indikatif / Owner"
        valuation_cols[0].metric(fmv_label, idr(fmv_value), help=f"Nilai indikatif kondisi saat ini dari {fmv_as_is.get('comparable_count', 0)} comparable bucket '{fmv_as_is.get('condition_bucket') or 'belum diketahui'}'. Status sampel: {fmv_as_is.get('status', 'LOW_SAMPLE')}.")
        arv_summary_display = mkt.get("arv_after_repair") or mkt.get("land_exit_value") or {}
        arv_metric_value = arv_summary_display.get("value") or arv_summary_display.get("indicative_value")
        arv_metric_label = "ARV setelah renovasi" if mkt.get("arv_after_repair") else "Nilai exit tanah"
        if arv_summary_display.get("status") != "VALIDATED": arv_metric_label += " (indikatif)"
        valuation_cols[1].metric(arv_metric_label, idr(arv_metric_value), help=f"Nilai ini berasal dari {arv_summary_display.get('comparable_count', 0)} pembanding se-kondisi atau input Owner. Status: {arv_summary_display.get('status', 'NO_DATA')}; confidence {arv_summary_display.get('confidence', 0)}/100. Nilai provisional membantu simulasi, bukan appraisal atau dasar bidding final.")
        ratio_value = mkt.get("limit_to_fmv_as_is_pct")
        valuation_cols[2].metric("Limit / FMV as-is", f"{ratio_value:.1f}%" if ratio_value is not None else "Belum tersedia", help="Indikator spread harga limit terhadap FMV kondisi saat ini; bukan hard gate dan tidak menggantikan MAO Full Cost.")
        if mkt.get("base_exit"):
            if arv_summary_display.get("status") == "VALIDATED":
                exit_label = "ARV dasar" if mkt.get("arv_after_repair") else "Nilai pasar tanah"
            elif arv_summary_display.get("status") == "OWNER_INPUT":
                exit_label = "ARV asumsi Owner (belum diverifikasi)" if mkt.get("arv_after_repair") else "Nilai exit tanah asumsi Owner"
            else:
                exit_label = "ARV indikatif sampel terbatas" if mkt.get("arv_after_repair") else "Nilai exit indikatif sampel terbatas"
            st.info(f"{exit_label}: {idr(arv_summary_display.get('indicative_value'))} · Exit konservatif: {idr(arv_summary_display.get('indicative_conservative_value'))} · Rentang model: {idr(mkt.get('market_range_low'))} – {idr(mkt.get('market_range_high'))}. Sumber: {arv_summary_display.get('source', 'Comparable se-kondisi')}. FMV as-is dihitung terpisah. Indeks kualitas bukti bukan probabilitas harga tercapai.")
            mao_data = snap.get("mao") or {}
            mao_rule = mao_data.get("rule_of_thumb") or {}
            mao_cols = st.columns(3)
            mao_suffix = " (indikatif)" if mao_data.get("is_provisional") else ""
            mao_cols[0].metric(f"MAO rule of thumb ({to_float(mao_rule.get('factor_pct'), 70):.0f}%)" + mao_suffix, idr(mao_rule.get("mao")), help="Screening cepat dari quick-sale exit konservatif. Gunakan sebagai panduan, bukan instruksi bid.")
            mao_cols[1].metric("MAO Full Cost — CONDITIONAL" + mao_suffix, idr(mao_data.get("full_cost")), help="Solver Full Cost berbasis ROI minimum, semua biaya yang sudah diinput, profit floor dan holding. Jika dasar ARV provisional, MAO juga provisional.")
            mao_cols[2].metric("MAO Full Cost — GO" + mao_suffix, idr(mao_data.get("go_full_cost")), help="Batas referensi untuk target GO; hasil provisional bila valuasi/cost masih provisional.")
            if mao_data.get("full_cost") is not None and to_float(snap.get("property", {}).get("auction_limit")) > to_float(mao_data.get("full_cost")):
                st.warning("Nilai limit berada di atas MAO Full Cost. Jangan bidding pada harga limit; evaluasi peluang relist atau perubahan biaya/valuasi yang dapat dibuktikan.")
        if snap.get("market_ai_assessment"):
            with st.expander("Catatan evaluasi listing oleh Gemini", expanded=False):
                st.write(snap["market_ai_assessment"].get("overall_assessment", ""))
                for point in snap["market_ai_assessment"].get("key_value_drivers", []): st.write("•", point)
                for limitation in snap["market_ai_assessment"].get("limitations", []): st.caption("Batasan: " + str(limitation))
                st.caption("Saran AI yang sudah diterapkan tercatat pada kolom penyesuaian listing. Hasil ini bukan verifikasi transaksi dan bukan appraisal.")
        required_rab_missing = tiers.get("required_rab_unpriced", [])
        in_scope_rab_missing = tiers.get("in_scope_rab_unpriced", required_rab_missing)
        cost_review_pending = not bool(snap.get("costs", {}).get("cost_estimates_reviewed", False))
        arv_after_repair = mkt.get("arv_after_repair") or {}
        market_exit_pending = not bool(arv_after_repair.get("status") == "VALIDATED")
        financial_inputs_partial = bool(in_scope_rab_missing or cost_review_pending or market_exit_pending)
        k1,k2,k3,k4 = st.columns(4)
        exit_summary = mkt.get("arv_after_repair") or mkt.get("land_exit_value") or {}
        exit_validated = exit_summary.get("status") == "VALIDATED"
        provisional_label = "" if exit_validated else " (indikatif)"
        k1.metric(("Quick-sale ARV konservatif" if mkt.get("arv_after_repair") else "Nilai exit tanah konservatif") + provisional_label, idr(exit_summary.get("conservative_value") or exit_summary.get("indicative_conservative_value")), help="Nilai konservatif dari sampel se-kondisi atau asumsi Owner. Bila provisional, rentang ketidakpastian lebih besar dan bukan instruksi bidding.")
        k2.metric("ARV dasar / nilai exit tanah" + provisional_label, idr(exit_summary.get("value") or exit_summary.get("indicative_value")), help="Nilai pasar dasar untuk kondisi exit pasca-renovasi (atau tanah kosong), bukan FMV as-is.")
        k3.metric("Modal sementara / data terisi" if financial_inputs_partial else "Total modal proyek", idr(at.get("capital_before_sale")), help="Jika RAB dalam lingkup belum lengkap atau biaya belum dikonfirmasi, angka ini hanya total komponen yang sudah terdata; belum merupakan total modal akhir.")
        k4.metric("Profit indikatif" if financial_inputs_partial else "Estimasi profit bersih", idr(at.get("net_profit")))
        roi_cols = st.columns(3)
        roi_cols[1].metric("ROI all-in indikatif" if financial_inputs_partial else "ROI proyek all-in", pct(at.get("roi_pct")), help="Profit bersih dibagi total biaya proyek all-in, termasuk biaya transaksi penjualan.")
        if tiers.get("provisional_reasons"):
            st.warning("Tangga bidding dan hasil profit/ROI masih INDIKATIF. Dasar yang belum final: " + "; ".join(tiers.get("provisional_reasons", [])) + ". Jangan gunakan sebagai instruksi bidding final.")
        st.markdown("### Tangga bidding")
        tier_rows = []
        policy_min_roi = to_float(snap.get("rules", {}).get("minimum_roi_pct", 20))
        policy_target_roi = to_float(snap.get("rules", {}).get("mid_roi_pct", 30))
        policy_go_roi = to_float(snap.get("rules", {}).get("go_minimum_roi_pct", 25))
        policy_min_profit = to_float(snap.get("rules", {}).get("minimum_net_profit", 50_000_000))
        policy_target_days = to_float(snap.get("rules", {}).get("target_holding_days", 90))
        policy_go_max_days = to_float(snap.get("rules", {}).get("maximum_holding_days", 180))
        policy_conditional_max_days = to_float(snap.get("rules", {}).get("conditional_maximum_holding_days", 365))
        tier_specs = [
            ("Nilai limit (patokan awal)", tiers.get("min_bid"), None, None, at, "LIMIT_REFERENCE", True, policy_conditional_max_days),
            (f"GO minimum ROI {policy_go_roi:.0f}%", tiers.get("go_bid"), tiers.get("go_economic_ceiling"), tiers.get("go_simulated_ceiling"), tiers.get("go_result"), policy_go_roi, tiers.get("go_limit_feasible", False), policy_go_max_days),
            (f"Target ROI {policy_target_roi:.0f}% (GO target)", tiers.get("mid_bid"), tiers.get("mid_economic_ceiling"), tiers.get("mid_simulated_ceiling"), tiers.get("mid_result"), policy_target_roi, tiers.get("mid_limit_feasible", False), policy_go_max_days),
            (f"MAO Full Cost / Minimum ROI {policy_min_roi:.0f}% (CONDITIONAL GO)", tiers.get("max_bid"), tiers.get("max_economic_ceiling"), tiers.get("max_simulated_ceiling"), tiers.get("max_result"), policy_min_roi, tiers.get("max_limit_feasible", False), policy_conditional_max_days),
        ]
        cash_available_now = to_float(snap.get("liquidity", {}).get("cash_available_for_new_project"))
        cash_available_at_auction = to_float(snap.get("liquidity", {}).get("cash_available_for_new_project_at_auction", cash_available_now))
        auction_limit_now = to_float(snap["property"].get("auction_limit"))
        for label, bid, economic_ceiling, simulated_ceiling, res, hurdle, feasible, tier_max_days in tier_specs:
            cash_need_tier = res.get("cash_requirement_including_reserve") if res else None
            if hurdle == "LIMIT_REFERENCE":
                tier_status = bid_reference_status(
                    res, policy_min_roi, policy_target_roi, policy_min_profit,
                    policy_target_days, tier_max_days, cash_need_tier,
                    cash_available_at_auction, bool(tiers.get("provisional")),
                    bool(snap.get("liquidity", {}).get("cash_confirmed", False)),
                )
            elif not tiers.get("increment_confirmed"):
                tier_status = "INCREMENT RESMI BELUM DIKONFIRMASI — BELUM ADA BID LEGAL"
            elif bid is None or not feasible:
                if hurdle == policy_go_roi:
                    reason_key = "go_reason"
                elif hurdle == policy_target_roi:
                    reason_key = "mid_reason"
                else:
                    reason_key = "max_reason"
                tier_status = str(tiers.get(reason_key) or f"TIDAK ADA BID LEGAL YANG MEMENUHI ROI {hurdle:.0f}%")
            elif bid < auction_limit_now:
                # Defensive guard: an impossible sub-limit price must never be shown
                # as an actionable bid, even if an older snapshot has legacy values.
                tier_status = "TIDAK VALID — DI BAWAH LIMIT"
                bid = None
            elif cash_need_tier is not None and cash_need_tier > cash_available_at_auction:
                tier_status = "PROYEKSI KAS SAAT LELANG BELUM CUKUP"
            elif not res or to_float(res.get("roi_pct"), -999) < hurdle or to_float(res.get("net_profit"), -999) < policy_min_profit or not (0 < to_float(res.get("projected_holding_days")) <= tier_max_days):
                tier_status = "GATE ROI, PROFIT MINIMUM, ATAU DURASI TIDAK TERPENUHI"
            elif tiers.get("provisional"):
                tier_status = "SIMULASI INDIKATIF — DATA PENDUKUNG BELUM FINAL"
            elif to_float(res.get("projected_holding_days")) > policy_target_days:
                tier_status = f"LAYAK PADA BATAS MINIMUM, TETAPI DURASI {to_float(res.get('projected_holding_days')):.0f} HARI DI ATAS TARGET IDEAL"
            else:
                tier_status = "LAYAK SECARA EKONOMI — SELURUH GATE TERPENUHI"
            tier_rows.append({
                "Tier": label,
                "Harga bid / nilai acuan": bid,
                "Ceiling teoritis di bawah limit (bukan harga bid)": economic_ceiling if bid is None else None,
                "Ceiling simulasi (increment belum resmi)": simulated_ceiling if not tiers.get("increment_confirmed") else None,
                "Total modal pada referensi": res.get("capital_before_sale") if res else None,
                "Kebutuhan kas + cadangan": cash_need_tier,
                "Profit bersih pada referensi": res.get("net_profit") if res else None,
                "ROI proyek all-in pada referensi": res.get("roi_pct") if res else None,
                "ROI tahunan ekuivalen (estimasi)": res.get("annualized_roi_pct") if res else None,
                "Durasi proyek (hari)": res.get("projected_holding_days") if res else None,
                "Status": tier_status,
            })
        st.dataframe(pd.DataFrame(tier_rows), use_container_width=True, hide_index=True, column_config={
            "Harga bid / nilai acuan": st.column_config.NumberColumn(format="Rp %.0f"),
            "Ceiling teoritis di bawah limit (bukan harga bid)": st.column_config.NumberColumn(format="Rp %.0f"),
            "Ceiling simulasi (increment belum resmi)": st.column_config.NumberColumn(format="Rp %.0f"),
            "Total modal pada referensi": st.column_config.NumberColumn(format="Rp %.0f"),
            "Kebutuhan kas + cadangan": st.column_config.NumberColumn(format="Rp %.0f"),
            "Profit bersih pada referensi": st.column_config.NumberColumn(format="Rp %.0f"),
            "ROI proyek all-in pada referensi": st.column_config.NumberColumn(format="%.1f%%"),
            "ROI tahunan ekuivalen (estimasi)": st.column_config.NumberColumn(format="%.1f%%"),
        })
        st.caption("Bid legal selalu dimulai dari nilai limit dan mengikuti kelipatan resmi. Quick-sale ARV menjadi referensi konservatif untuk MAO/walk-away. Angka ceiling adalah alat negosiasi dan sensitivitas; Owner tetap menentukan strategi dan tidak boleh mengabaikan ketidakpastian yang belum diberi allowance.")
        scenario_caps = [
            {"Skenario ARV": "Quick Sale / konservatif", "ARV": mkt.get("conservative_exit"), "Maximum Bid": tiers.get("max_bid"), "Project ROI target (%)": tiers.get("max_roi_target"), "Profit minimum (Rp)": tiers.get("minimum_net_profit_required")},
            {"Skenario ARV": "Base ARV", "ARV": mkt.get("base_exit"), "Maximum Bid": tiers.get("base_case_max_bid"), "Project ROI target (%)": tiers.get("max_roi_target"), "Profit minimum (Rp)": tiers.get("minimum_net_profit_required")},
            {"Skenario ARV": "Upper ARV", "ARV": mkt.get("optimistic_exit"), "Maximum Bid": tiers.get("upper_case_max_bid"), "Project ROI target (%)": tiers.get("max_roi_target"), "Profit minimum (Rp)": tiers.get("minimum_net_profit_required")},
        ]
        st.markdown("#### Sensitivitas Maximum Bid berdasarkan ARV")
        st.dataframe(pd.DataFrame(scenario_caps), use_container_width=True, hide_index=True, column_config={"ARV": st.column_config.NumberColumn(format="Rp %.0f"), "Maximum Bid": st.column_config.NumberColumn(format="Rp %.0f"), "Profit minimum (Rp)": st.column_config.NumberColumn(format="Rp %.0f"), "Project ROI target (%)": st.column_config.NumberColumn(format="%.1f%%")})
        duration_days = to_float(at.get("projected_holding_days"))
        target_days = to_float(snap.get("rules", {}).get("target_holding_days", 90))
        go_max_days = to_float(snap.get("rules", {}).get("maximum_holding_days", 180))
        conditional_max_days = to_float(snap.get("rules", {}).get("conditional_maximum_holding_days", 365))
        if duration_days > 0:
            status_duration = "On target" if duration_days <= target_days else ("Dalam jendela GO" if duration_days <= go_max_days else ("Dalam jendela CONDITIONAL GO" if duration_days <= conditional_max_days else "Melewati batas bersyarat"))
            st.caption(f"Estimasi durasi pasca-menang/pelunasan sampai closing: {duration_days} hari · target {target_days:.0f} hari · batas GO {go_max_days:.0f} hari · batas CONDITIONAL GO {conditional_max_days:.0f} hari · status: {status_duration}.")
        if tiers.get("walk_away_from") is not None:
            st.metric("WALK-AWAY — bid berikutnya yang harus dihindari", idr(tiers.get("walk_away_from")))
        else:
            st.error(tiers.get("walk_away_reason", "Tidak ada harga bid yang memenuhi kriteria. Jangan ikut bidding sebelum syarat diperbaiki."))
        f1, f2, f3 = st.columns(3)
        f1.metric("Uang jaminan", idr(snap["property"].get("deposit_amount")))
        f2.metric("Estimasi kebutuhan kas proyek + cadangan risiko", idr(at.get("cash_requirement_including_reserve")))
        f3.metric("Kas siap investasi saat ini", idr(snap.get("liquidity", {}).get("cash_available_for_new_project")))
        expected_cash_summary = to_float(snap.get("liquidity", {}).get("cash_available_for_new_project_at_auction"))
        if expected_cash_summary > to_float(snap.get("liquidity", {}).get("cash_available_for_new_project")):
            st.caption(f"Proyeksi kas pada tanggal lelang: {idr(expected_cash_summary)}. Dana tambahan belum otomatis dianggap cleared; konfirmasi sebelum bidding.")
        risk_summary = snap.get("risk_summary", {})
        st.caption(f"Risk register: {risk_summary.get('count',0)} risiko · Severity maksimum {risk_summary.get('maximum_severity',0)}/25 · Cadangan likuiditas risiko {idr(risk_summary.get('total_cash_reserve',0))}")
        if not tiers.get("increment_confirmed"): st.error("Kelipatan bid belum dikonfirmasi. Tangga bidding belum final.")
        st.markdown("### Kualitas data pasar")
        market_cols = st.columns(4)
        market_cols[0].metric("Comparable terpakai", f"{mkt.get('valid_count', 0)} listing")
        market_cols[1].metric("URL individual", f"{mkt.get('go_grade_count', 0)} / 5")
        market_cols[2].metric("Indeks kualitas data", f"{mkt.get('confidence', 0)}/100")
        market_cols[3].metric("Sebaran estimasi", f"{mkt.get('dispersion_pct', 0)}%")
        if mkt.get("quality_notes"):
            for note in mkt["quality_notes"]: st.caption("• " + note)
        st.caption("Tanggal terbit iklan yang tidak diketahui hanya menurunkan keyakinan umur listing. Syarat kelengkapan untuk GO adalah lima URL iklan individual yang telah dikonfirmasi dan memiliki tanggal ditemukan.")
        mc1,mc2 = st.columns(2)
        mc1.metric("Median indikasi harga / m² tanah", idr(mkt.get("land_unit_price_median")))
        mc2.metric("Median indikasi harga / m² bangunan", idr(mkt.get("building_unit_price_median")))
        if mkt.get("subject_njop"):
            if mkt.get("njop_indicated_exit"):
                st.info(f"Referensi NJOP terkalibrasi: {idr(mkt.get('njop_indicated_exit'))}. Rasio pasar/NJOP lokal dihitung dari {mkt.get('njop_comparable_count')} comparable yang memiliki pasangan harga dan NJOP; kontribusinya {mkt.get('njop_weight_pct_used')}% pada ARV dasar.")
            else:
                st.info(f"NJOP objek tercatat sebesar {idr(mkt.get('subject_njop'))}. Sistem belum menemukan minimal 3 comparable dengan data NJOP untuk mengkalibrasi rasio pasar/NJOP, sehingga NJOP ditampilkan sebagai referensi dan belum dicampurkan ke ARV.")
        elif mkt.get("njop_indicated_exit"):
            st.info(f"Indikasi berbasis NJOP pembanding: {idr(mkt.get('njop_indicated_exit'))}. Isi NJOP objek agar referensi ini dapat dihitung untuk properti target.")
        if mkt.get("valid"):
            with st.expander("Lihat seluruh comparable, penyesuaian dan dasar kualitas data", expanded=False):
                market_view = pd.DataFrame(mkt["valid"])
                preferred_market_cols = [c for c in ["name", "address", "price", "negotiated_price", "land_area", "building_area", "njop", "source_url", "source_url_scope", "date_found", "listing_date", "market_segment", "market_segment_factor", "distance_km", "distance_band", "proximity_score", "similarity_score", "missing_quality_fields", "subject_normalized_value", "market_to_njop_ratio"] if c in market_view.columns]
                st.dataframe(market_view[preferred_market_cols], use_container_width=True, hide_index=True)
        if mkt.get("invalid"):
            with st.expander("Listing yang belum dapat dihitung", expanded=False):
                st.dataframe(pd.DataFrame(mkt["invalid"]), use_container_width=True, hide_index=True)
        if mkt.get("secondary_only"):
            with st.expander("Referensi sekunder — tidak dicampur sebagai harga tunai", expanded=False):
                st.dataframe(pd.DataFrame(mkt["secondary_only"]), use_container_width=True, hide_index=True)
        potential_dupes = mkt.get("potential_duplicates") or []
        if potential_dupes:
            with st.expander("Peringatan: kandidat listing duplikat — perlu verifikasi Owner", expanded=True):
                st.warning("Sistem menemukan pasangan listing yang mungkin merupakan rumah fisik yang sama pada portal/agen berbeda. Data tidak dihapus otomatis; periksa foto, alamat, nomor rumah, ukuran dan agen sebelum memakai semuanya sebagai pembanding terpisah.")
                st.dataframe(pd.DataFrame([{ "Baris A": x.get("row_a"), "Listing A": x.get("name_a"), "Baris B": x.get("row_b"), "Listing B": x.get("name_b"), "Alasan": "; ".join(x.get("reasons") or []) } for x in potential_dupes]), use_container_width=True, hide_index=True)
        valuation_crosscheck = snap.get("valuation_ensemble") or {}
        with st.expander("Triangulasi valuasi multi-metode", expanded=False):
            methods = valuation_crosscheck.get("methods") or []
            if methods:
                st.dataframe(pd.DataFrame([{ "Metode": x.get("method"), "Nilai indikatif": x.get("value"), "Sumber / dasar": x.get("source_note"), "Catatan": x.get("warning", "") } for x in methods]), use_container_width=True, hide_index=True, column_config={"Nilai indikatif": st.column_config.NumberColumn(format="Rp %.0f")})
                st.caption(f"Status cross-check: {valuation_crosscheck.get('status')}. Median cross-check: {idr(valuation_crosscheck.get('crosscheck_median')) if valuation_crosscheck.get('crosscheck_median') else 'belum tersedia'}; dispersi: {f'{valuation_crosscheck.get('dispersion_pct'):.1f}%' if valuation_crosscheck.get('dispersion_pct') is not None else 'belum dapat dihitung'}. Nilai cross-check tidak otomatis menggantikan ARV comparable.")
            else:
                st.info("Belum ada metode valuasi independen tambahan. Ini normal bila data nilai tanah, biaya bangun, atau sewa belum tersedia.")
        st.markdown("### Rincian total modal pada nilai limit")
        cost_rows = [
            {"Kelompok": "Akuisisi", "Komponen": "Harga bid / nilai limit", "Nilai": at.get("bid_price")},
            {"Kelompok": "Akuisisi", "Komponen": "Bea lelang pembeli", "Nilai": at.get("buyer_auction_fee")},
            {"Kelompok": "Akuisisi", "Komponen": "Dasar perhitungan BPHTB", "Nilai": at.get("bphtb_basis")},
            {"Kelompok": "Akuisisi", "Komponen": "BPHTB", "Nilai": at.get("bphtb")},
            {"Kelompok": "Legalitas / BPN", "Komponen": "PNBP BPN", "Nilai": at.get("bpn_pnbp_cost")},
            {"Kelompok": "Legalitas / BPN", "Komponen": "Roya", "Nilai": at.get("roya_cost")},
            {"Kelompok": "Legalitas / BPN", "Komponen": "Administrasi akuisisi", "Nilai": at.get("other_acquisition_admin")},
            {"Kelompok": "Legalitas / BPN", "Komponen": "Biaya legal lain", "Nilai": at.get("other_legal_cost")},
            {"Kelompok": "Legalitas / BPN", "Komponen": "PPAT/notaris akuisisi", "Nilai": at.get("acquisition_notary_ppat_fee")},
            {"Kelompok": "Legalitas / BPN", "Komponen": "Subtotal legalitas / BPN", "Nilai": at.get("legal_bpn_cost")},
            {"Kelompok": "Penguasaan", "Komponen": "Biaya penguasaan / kerohiman", "Nilai": at.get("possession_cost")},
            {"Kelompok": "Renovasi", "Komponen": "RAB renovasi", "Nilai": at.get("renovation_cost")},
            {"Kelompok": "Renovasi", "Komponen": "Contingency renovasi", "Nilai": at.get("renovation_contingency")},
            {"Kelompok": "Renovasi", "Komponen": "Cadangan kondisi tersembunyi (interior belum diinspeksi)", "Nilai": at.get("hidden_condition_reserve")},
            {"Kelompok": "Holding", "Komponen": f"Holding ({at.get('holding_months', 0)} bulan)", "Nilai": at.get("holding_cost")},
            {"Kelompok": "Pra-penjualan", "Komponen": "Marketing", "Nilai": at.get("marketing_cost")},
            {"Kelompok": "Pra-penjualan", "Komponen": "Biaya lain sebelum penjualan", "Nilai": at.get("other_presale_cost_only")},
            {"Kelompok": "TOTAL", "Komponen": "TOTAL MODAL PROYEK (sebelum biaya penjualan)", "Nilai": at.get("capital_before_sale")},
        ]
        st.dataframe(pd.DataFrame(cost_rows), use_container_width=True, hide_index=True, column_config={"Nilai": st.column_config.NumberColumn(format="Rp %.0f")})
        st.markdown("### Kebutuhan kas dan cadangan risiko")
        cash_rows = [
            {"Komponen": "Total modal proyek", "Nilai": at.get("capital_before_sale"), "Keterangan": "Biaya yang diperkirakan keluar sampai properti siap dijual."},
            {"Komponen": "Cadangan risiko penguasaan", "Nilai": at.get("possession_risk_reserve"), "Keterangan": "Cadangan likuiditas; bukan biaya proyek sampai benar-benar terpakai."},
            {"Komponen": "Cadangan risiko lain", "Nilai": at.get("general_risk_reserve"), "Keterangan": "Jumlah cadangan dari risk register yang belum ditutup."},
            {"Komponen": "TOTAL KEBUTUHAN KAS + CADANGAN", "Nilai": at.get("cash_requirement_including_reserve"), "Keterangan": "Dibandingkan dengan kas siap investasi."},
        ]
        st.dataframe(pd.DataFrame(cash_rows), use_container_width=True, hide_index=True, column_config={"Nilai": st.column_config.NumberColumn(format="Rp %.0f")})
        liquidity_rows = [
            {"Komponen": "Real cash investor", "Nilai": snap.get("liquidity", {}).get("real_cash")},
            {"Komponen": "Pengeluaran mendatang yang dikonfirmasi", "Nilai": snap.get("liquidity", {}).get("forecast_outflows")},
            {"Komponen": "Komitmen aktif yang belum dibayar", "Nilai": snap.get("liquidity", {}).get("active_unpaid_commitments")},
            {"Komponen": "Cadangan likuiditas investor", "Nilai": snap.get("liquidity", {}).get("liquidity_reserve")},
            {"Komponen": "KAS SIAP INVESTASI", "Nilai": snap.get("liquidity", {}).get("cash_available_for_new_project")},
        ]
        st.dataframe(pd.DataFrame(liquidity_rows), use_container_width=True, hide_index=True, column_config={"Nilai": st.column_config.NumberColumn(format="Rp %.0f")})
        st.caption("Uang jaminan ditampilkan terpisah sebagai kebutuhan kas di muka sesuai pengumuman lelang; jangan dijumlahkan lagi ke total modal bila sudah diperhitungkan sebagai bagian pelunasan.")
        if at.get("selling_cost") is not None:
            st.markdown("### Biaya penjualan dan hasil bersih")
            selling_rows = [
                {"Komponen": "PPh Final penjual", "Nilai": at.get("seller_final_tax")},
                {"Komponen": "Komisi agen", "Nilai": at.get("seller_agent")},
                {"Komponen": "AJB / PPAT penjual", "Nilai": at.get("seller_ajb_ppat")},
                {"Komponen": "Biaya penjualan lain", "Nilai": at.get("seller_misc")},
                {"Komponen": "TOTAL BIAYA PENJUALAN", "Nilai": at.get("selling_cost")},
                {"Komponen": "Hasil penjualan setelah biaya penjualan", "Nilai": at.get("net_proceeds")},
                {"Komponen": "PROFIT BERSIH PROYEK", "Nilai": at.get("net_profit")},
            ]
            st.dataframe(pd.DataFrame(selling_rows), use_container_width=True, hide_index=True, column_config={"Nilai": st.column_config.NumberColumn(format="Rp %.0f")})
        with st.expander("Cara membaca angka keuangan", expanded=False):
            st.markdown("""
            - **Total modal proyek** adalah harga bid dan semua biaya sebelum penjualan, termasuk contingency dan holding.
            - **Cadangan risiko** ditambahkan pada kebutuhan kas agar dana tersedia bila risiko terjadi. Cadangan tersebut tidak masuk profit sebagai biaya sampai benar-benar digunakan.
            - **Biaya penjualan** dipotong dari hasil penjualan; tidak ditambahkan lagi ke modal sebelum penjualan.
            - **Kebutuhan kas + cadangan** dibandingkan dengan **kas siap investasi**. Uang jaminan adalah kebutuhan waktu awal dan tidak boleh dihitung dua kali.
            """)
        with st.expander("Arti status keputusan", expanded=False):
            st.markdown("""
            - **GO:** skenario dasar menunjukkan daya tarik investasi tinggi dengan asumsi yang relatif terkendali; bukan persetujuan otomatis.
            - **CONDITIONAL GO:** ekonomi proyek berpotensi menarik tetapi mengandung friksi/ketidakpastian yang perlu diberi harga, strategi, atau toleransi risiko oleh Owner.
            - **HOLD:** nilai exit belum memiliki dasar yang dapat dipakai, atau return pada asumsi saat ini belum memenuhi hurdle Owner. HOLD adalah opsi menunggu, bukan menolak selamanya.
            - **DO NOT BID:** hard stop yang telah dikonfirmasi atau kegagalan ekonomi struktural berdasarkan bukti yang cukup kuat.
            - **Bid Readiness:** terpisah dari daya tarik investasi. Conditional GO bisa tetap NOT READY karena kas, dokumen, survey, atau persiapan teknis belum selesai.
            - **Keputusan Owner:** final; dapat berbeda dari status model dengan alasan yang dicatat.
            """)
        if decision.get("blockers"):
            st.markdown("### Hal yang harus diselesaikan sebelum bidding")
            for x in decision["blockers"]: st.error(x)
        if decision.get("warnings"):
            st.markdown("### Catatan kualitas data dan risiko")
            for x in decision["warnings"]: st.warning(x)
        st.markdown("### Skenario kelayakan — dihitung Python")
        scenario_rows = []
        for scenario in snap.get("feasibility_scenarios", []):
            scenario_rows.append({
                "Skenario": scenario.get("scenario"),
                "Harga exit": scenario.get("exit_price"),
                "Holding (hari)": scenario.get("holding_days"),
                "Total modal": scenario.get("total_capital"),
                "Profit bersih": scenario.get("net_profit"),
                "ROI all-in": (f"{to_float(scenario.get('roi_pct')):.1f}%" if scenario.get("roi_pct") is not None else "Belum tersedia"),
                "Asumsi": scenario.get("assumption", scenario.get("message", "")),
            })
        if scenario_rows:
            st.dataframe(pd.DataFrame(scenario_rows), use_container_width=True, hide_index=True, column_config={
                "Harga exit": st.column_config.NumberColumn(format="Rp %.0f"),
                "Total modal": st.column_config.NumberColumn(format="Rp %.0f"),
                "Profit bersih": st.column_config.NumberColumn(format="Rp %.0f"),
            })
        st.caption("Skenario cepat/moderat/tekanan adalah simulasi deterministik dari input Owner dan hasil pasar yang tersedia. Angka bukan forecast terjamin; ubah asumsi holding, harga exit, allowance, dan biaya untuk menguji sensitivitas.")
        buyer_exit = snap.get("buyer_exit_analysis") or {}
        st.markdown("### Strategi Exit Berbasis Kondisi Pembeli")
        st.caption("PFMS membandingkan penjualan apa adanya dan setelah renovasi sesuai RAB. Harga mengikuti indikasi pasar yang cocok dengan kondisi exit; waktu pemasaran adalah asumsi perencanaan dari input Owner, bukan statistik Days on Market lokal.")
        for strategy_key in ("as_is", "after_repair"):
            strategy = buyer_exit.get(strategy_key) or {}
            st.markdown(f"**{strategy.get('strategy', 'Strategi exit')}**")
            if strategy.get("available"):
                evidence_label = "PROVISIONAL / ASUMSI OWNER" if strategy.get("provisional") else "Bukti kondisi-terpadan tervalidasi"
                st.caption(f"Basis: {evidence_label} · {strategy.get('comparable_count', 0)} pembanding · indeks bukti {to_float(strategy.get('confidence')):.1f}/100. Nilai ini tidak setara appraisal atau harga transaksi terverifikasi.")
                strategy_rows = []
                for row in strategy.get("scenarios", []):
                    if not row.get("available"):
                        continue
                    strategy_rows.append({
                        "Skenario": row.get("scenario"),
                        "Harga closing indikatif": row.get("exit_price"),
                        "Waktu pemasaran asumsi (bln)": row.get("marketing_months_assumption"),
                        "Total holding (bln)": row.get("total_holding_months"),
                        "Biaya renovasi": row.get("renovation_budget"),
                        "Profit bersih": row.get("net_profit"),
                        "ROI all-in": f"{to_float(row.get('roi_pct')):.1f}%" if row.get("roi_pct") is not None else "—",
                    })
                if strategy_rows:
                    st.dataframe(pd.DataFrame(strategy_rows), use_container_width=True, hide_index=True, column_config={
                        "Harga closing indikatif": st.column_config.NumberColumn(format="Rp %.0f"),
                        "Biaya renovasi": st.column_config.NumberColumn(format="Rp %.0f"),
                        "Profit bersih": st.column_config.NumberColumn(format="Rp %.0f"),
                    })
                st.caption(strategy.get("time_to_sell_basis", "Durasi pemasaran merupakan asumsi perencanaan."))
                bid_ref = strategy.get("bid_reference") or {}
                stress_ref = strategy.get("financial_stress_test") or {}
                mc_ref = strategy.get("monte_carlo_at_auction_limit") or {}
                mc_roi_ref = mc_ref.get("roi_stats_pct") or {}
                if bid_ref or stress_ref.get("available") or mc_ref.get("available"):
                    st.caption(
                        f"Referensi bid strategi ini — MAO ROI minimum: {idr(bid_ref.get('max_bid_roi_floor'))}; "
                        f"ceiling GO: {idr(bid_ref.get('go_bid_roi_floor'))}; "
                        f"BEP: {idr(stress_ref.get('break_even_exit_price'))}; "
                        f"Monte Carlo P50 ROI: {to_float(mc_roi_ref.get('p50')):.1f}%" if mc_roi_ref.get("p50") is not None else
                        f"Referensi bid strategi ini — MAO ROI minimum: {idr(bid_ref.get('max_bid_roi_floor'))}; ceiling GO: {idr(bid_ref.get('go_bid_roi_floor'))}; BEP: {idr(stress_ref.get('break_even_exit_price'))}; Monte Carlo belum tersedia."
                    )
            else:
                st.info(strategy.get("reason", "Belum ada indikasi nilai untuk strategi ini."))
        if buyer_exit.get("important_limitations"):
            with st.expander("Batasan strategi exit dan asumsi waktu", expanded=False):
                for limitation in buyer_exit.get("important_limitations", []):
                    st.write(f"• {limitation}")
        stress = snap.get("financial_stress_test") or {}
        st.markdown("### Financial Stress Test & Break-Even Point")
        if stress.get("available"):
            be1, be2, be3, be4 = st.columns(4)
            be1.metric("Break-even exit price", idr(stress.get("break_even_exit_price")), help="Harga jual indikatif ketika net project profit mencapai nol pada limit lelang dan asumsi biaya saat ini.")
            be2.metric(f"Exit price untuk ROI {to_float(stress.get('minimum_roi_pct')):.0f}%", idr(stress.get("exit_price_for_minimum_roi")))
            be3.metric(f"Exit price untuk ROI {to_float(stress.get('go_roi_pct')):.0f}%", idr(stress.get("exit_price_for_go_roi")))
            tolerance = stress.get("max_holding_tolerance") or {}
            tol_status = tolerance.get("status")
            tol_label = (
                f"≥ {to_float(tolerance.get('months')):.1f} bln" if tol_status == "AT_LEAST_SEARCH_CAP"
                else f"{to_float(tolerance.get('months')):.1f} bln" if tolerance.get("months") is not None
                else "Belum ada nilai exit" if tol_status == "NO_EXIT_VALUE"
                else "Di bawah hurdle" if tol_status == "BELOW_HURDLE_AT_MINIMUM_DURATION"
                else "Belum dapat dihitung"
            )
            be4.metric(f"Max holding @ ROI {to_float(stress.get('minimum_roi_pct')):.0f}%", tol_label, help="Menggunakan exit konservatif dan monthly holding cost sesuai input. Jika menunjukkan ≥120 bulan, angka dibatasi pada batas pencarian.")
            stress_rows = []
            for row in stress.get("scenarios", []):
                stress_rows.append({
                    "Skenario": row.get("scenario"), "Exit price": row.get("exit_price"),
                    "Diskon jual": f"{to_float(row.get('sale_discount_pct')):.0f}%",
                    "Overrun renovasi": f"{to_float(row.get('renovation_overrun_pct')):.0f}%",
                    "Holding (bln)": row.get("holding_months"), "Total biaya incl. jual": row.get("total_cost_including_selling"),
                    "Profit bersih": row.get("net_profit"), "ROI": f"{to_float(row.get('roi_pct')):.1f}%" if row.get("roi_pct") is not None else "—",
                })
            if stress_rows:
                st.dataframe(pd.DataFrame(stress_rows), use_container_width=True, hide_index=True, column_config={
                    "Exit price": st.column_config.NumberColumn(format="Rp %.0f"),
                    "Total biaya incl. jual": st.column_config.NumberColumn(format="Rp %.0f"),
                    "Profit bersih": st.column_config.NumberColumn(format="Rp %.0f"),
                })
            st.caption("Break-even adalah titik impas matematis berdasarkan asumsi model, bukan jaminan likuidasi pada harga tersebut. Maximum holding adalah perkiraan waktu sampai ROI turun ke ambang minimum; hasilnya sensitif terhadap biaya modal bulanan, keterlambatan dan exit price.")
        else:
            st.info(stress.get("reason") or "BEP belum tersedia karena harga bid atau nilai exit belum cukup untuk dihitung.")
        mc = snap.get("probabilistic_analysis") or {}
        st.markdown("### Analisis Probabilistik — Monte Carlo")
        if mc.get("available") and (mc.get("at_auction_limit") or {}).get("available"):
            mc_limit = mc["at_auction_limit"]
            mc_stats = mc_limit.get("net_profit_stats") or {}
            mc_roi = mc_limit.get("roi_stats_pct") or {}
            p1, p2, p3, p4 = st.columns(4)
            p1.metric("Rata-rata profit simulasi", idr(mc_stats.get("mean")))
            p2.metric("ROI median simulasi", f"{to_float(mc_roi.get('p50')):.1f}%" if mc_roi.get("p50") is not None else "—")
            p3.metric("Frekuensi ROI ≥ minimum", f"{to_float(mc_limit.get('simulated_frequency_roi_at_least_minimum_pct')):.1f}%")
            p4.metric("Frekuensi rugi", f"{to_float(mc_limit.get('simulated_frequency_loss_pct')):.1f}%")
            mc_rows = [{"Indikator": "Exit price P10 / P50 / P90", "Hasil": " / ".join(idr(mc_limit.get('exit_price_stats', {}).get(k)) for k in ('p10','p50','p90'))},
                       {"Indikator": "Profit P10 / P50 / P90", "Hasil": " / ".join(idr(mc_stats.get(k)) for k in ('p10','p50','p90'))},
                       {"Indikator": "ROI P10 / P50 / P90", "Hasil": " / ".join(f"{to_float(mc_roi.get(k)):.1f}%" if mc_roi.get(k) is not None else "—" for k in ('p10','p50','p90'))},
                       {"Indikator": "Frekuensi ROI ≥ GO", "Hasil": f"{to_float(mc_limit.get('simulated_frequency_roi_at_least_go_pct')):.1f}%"},
                       {"Indikator": "Frekuensi kekurangan kas", "Hasil": f"{to_float(mc_limit.get('simulated_frequency_cash_shortfall_pct')):.1f}%" if mc_limit.get('simulated_frequency_cash_shortfall_pct') is not None else "Kas tersedia belum diketahui"},
                       {"Indikator": "Holding P10 / P50 / P90 (bulan)", "Hasil": " / ".join(f"{to_float(mc_limit.get('holding_months_stats', {}).get(k)):.1f}" if mc_limit.get('holding_months_stats', {}).get(k) is not None else "—" for k in ('p10','p50','p90'))}]
            st.dataframe(pd.DataFrame(mc_rows), use_container_width=True, hide_index=True)
            driver_rows = mc_limit.get("roi_driver_rank_correlations") or []
            if driver_rows:
                st.markdown("**Faktor yang paling memengaruhi ROI dalam simulasi (Spearman rank correlation)**")
                st.dataframe(pd.DataFrame([{
                    "Faktor": row.get("driver"),
                    "Korelasi dengan ROI": row.get("spearman_rho_with_roi"),
                    "Arah": row.get("direction"),
                } for row in driver_rows]), use_container_width=True, hide_index=True)
                st.caption("Nilai mendekati +1 berarti faktor bergerak searah dengan ROI; mendekati -1 berlawanan arah. Ini sensitivitas dari simulasi, bukan hubungan kausal atau hasil historis.")
            if mc.get("at_model_bid_ceiling") and mc["at_model_bid_ceiling"].get("available"):
                ceiling_mc = mc["at_model_bid_ceiling"]
                st.caption(f"Pada model bid ceiling {idr(ceiling_mc.get('bid_price'))}: frekuensi ROI ≥ minimum {to_float(ceiling_mc.get('simulated_frequency_roi_at_least_minimum_pct')):.1f}%; frekuensi rugi {to_float(ceiling_mc.get('simulated_frequency_loss_pct')):.1f}%; frekuensi kekurangan kas {to_float(ceiling_mc.get('simulated_frequency_cash_shortfall_pct')):.1f}%.")
            st.warning(mc_limit.get("interpretation_warning", "Hasil adalah simulasi bersyarat pada asumsi, bukan probabilitas empiris."))
            st.caption(f"{mc.get('iterations', 0):,} iterasi · seed {mc.get('seed')} · distribusi triangular · nilai simulasi dapat direproduksi dari seed yang sama. Korelasi diasumsikan melalui shared stress factors, belum diestimasi dari data historis Kayna.")
        else:
            st.info((mc.get("at_auction_limit") or {}).get("reason") or mc.get("reason") or "Monte Carlo belum tersedia karena nilai exit belum tersedia.")
        st.markdown("### AI Feasibility Co-Pilot (Gemini Flash)")
        st.caption("Gemini menginterpretasikan hasil Python, menyoroti blind spot, membandingkan skenario, dan menyusun opsi Owner. Gemini tidak menjadi sumber angka dan tidak mengambil keputusan akhir.")
        if st.session_state.get("ai_feasibility_error"):
            st.warning("Perhitungan Python berhasil, tetapi Gemini belum berhasil menyusun narasi: " + str(st.session_state.ai_feasibility_error))
        if st.button("Perbarui AI Feasibility Brief", disabled=not GEMINI_KEY, key="na_build_ai_feasibility_brief"):
            try:
                with st.spinner("Gemini menyusun ulang studi kelayakan dari hasil hitung Python..."):
                    ai_snapshot = {**snap, "portfolio_context": build_memo_portfolio_context(snap.get("property_id", ""))}
                    st.session_state.ai_feasibility_brief = build_ai_feasibility_brief(GEMINI_KEY, GEMINI_MODEL, ai_snapshot)
                    st.session_state.ai_feasibility_error = ""
                    snap["ai_feasibility_brief"] = st.session_state.ai_feasibility_brief
                    st.session_state.current_analysis = snap
            except Exception as exc:
                st.session_state.ai_feasibility_error = str(exc)
                st.error(f"AI Feasibility Brief gagal dibuat: {exc}")
        brief = st.session_state.get("ai_feasibility_brief")
        if not GEMINI_KEY:
            st.info("Gemini belum terhubung. Studi angka dan skenario Python tetap tersedia; isi GEMINI_API_KEY untuk mengaktifkan interpretasi Analis Senior otomatis.")
        elif not brief and not st.session_state.get("ai_feasibility_error"):
            st.caption("AI Feasibility Brief belum tersedia. Anda dapat menjalankan pembaruan brief dengan tombol di bawah.")
        if brief:
            with st.container(border=True):
                st.markdown("#### Pertimbangan Analis Senior")
                st.write(brief.get("executive_summary", ""))
                st.markdown("**Kelayakan finansial**")
                st.write(brief.get("financial_assessment", ""))
                for label, key in [("Positioning lokasi", "location_positioning"), ("Segmentasi calon pembeli", "buyer_segments"), ("Alternatif / substitusi pembeli", "substitution_analysis")]:
                    value = brief.get(key)
                    if value:
                        st.markdown(f"**{label}**")
                        if isinstance(value, list):
                            for item in value:
                                st.write("•", item)
                        else:
                            st.write(value)
                st.markdown("**Pasar dan valuasi**")
                st.write(brief.get("market_assessment", ""))
                if brief.get("exit_strategy_recommendation"):
                    st.markdown("**Rekomendasi strategi exit**")
                    st.write(brief.get("exit_strategy_recommendation"))
                st.markdown("**Eksekusi dan operasional**")
                st.write(brief.get("execution_assessment", ""))
                for label, key in [("Skenario", "scenario_assessment"), ("Kekuatan", "strengths"), ("Penggerak nilai", "value_drivers"), ("Risiko utama", "key_risks"), ("Mitigasi yang disarankan", "mitigations"), ("Asumsi yang perlu dikonfirmasi", "assumptions_to_validate"), ("Pilihan Owner", "owner_options")]:
                    items = brief.get(key) or []
                    if items:
                        st.markdown(f"**{label}**")
                        for item in items: st.write("•", item)
                st.markdown("**Rekomendasi referensi AI**")
                st.write(f"{brief.get('reference_recommendation', 'Belum ada')} — {brief.get('recommendation_rationale', '')}")
                st.caption(brief.get("owner_decision_authority", "Keputusan akhir berada pada Owner."))
        st.markdown("### Keputusan Owner")
        st.caption("Pilihan Owner terpisah dari status model. Anda dapat memilih GO, CONDITIONAL GO, HOLD, atau SKIP setelah mempertimbangkan studi, pengalaman lapangan, jaringan, strategi dan toleransi risiko.")
        owner_options = ["Belum diputuskan", "GO", "CONDITIONAL GO", "HOLD", "SKIP", "DO NOT BID"]
        if st.session_state.get("owner_decision") not in owner_options:
            st.session_state.owner_decision = "Belum diputuskan"
        st.selectbox("Keputusan akhir Owner", owner_options, key="owner_decision")
        st.text_area("Alasan/strategi Owner (terutama bila berbeda dari status model)", key="owner_decision_notes", height=90)
        owner_choice = st.session_state.get("owner_decision", "Belum diputuskan")
        if owner_choice not in {"Belum diputuskan", decision.get("investment_status", decision.get("status"))} and not str(st.session_state.get("owner_decision_notes") or "").strip():
            st.info("Keputusan Owner berbeda dari status referensi model. Catat alasan singkat agar histori keputusan dan pembelajaran portofolio tetap dapat ditelusuri.")
        if decision.get("hard_stops") and owner_choice in {"GO", "CONDITIONAL GO"}:
            st.error("Owner memilih untuk melanjutkan meskipun terdapat hard stop terkonfirmasi. Ini override keputusan yang sangat berisiko; alasan Owner akan disimpan sebagai catatan, dan sebaiknya minta opini hukum/teknis independen sebelum bertindak.")
        # Portfolio appendix is assembled from the app's cached Sheets reads.
        # It is only embedded in the downloaded report and is not persisted in
        # ANALYSIS_HISTORY, keeping the underwriting snapshot compact.
        memo_snapshot = {
            **snap,
            "ai_feasibility_brief": st.session_state.get("ai_feasibility_brief"),
            "owner_decision": st.session_state.get("owner_decision", "Belum diputuskan"),
            "owner_decision_notes": st.session_state.get("owner_decision_notes", ""),
            "portfolio_context": build_memo_portfolio_context(snap.get("property_id", "")),
        }
        report = build_analysis_markdown(memo_snapshot)
        memo_docx = build_analysis_docx(memo_snapshot)
        memo_pdf = build_analysis_pdf(memo_snapshot)
        memo_col1, memo_col2, memo_col3 = st.columns(3)
        with memo_col1:
            st.download_button("Unduh Memorandum (Word)", memo_docx, file_name=property_filename(memo_snapshot, "docx"), mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document", use_container_width=True)
        with memo_col2:
            st.download_button("Unduh Memorandum (PDF)", memo_pdf, file_name=property_filename(memo_snapshot, "pdf"), mime="application/pdf", use_container_width=True)
        with memo_col3:
            st.download_button("Unduh Memorandum (Markdown)", report, file_name=property_filename(memo_snapshot, "md"), mime="text/markdown", use_container_width=True)
        st.caption("Memo menyediakan Word/PDF, identitas KAYNA PROPERTY, tiga skenario bidding, Stress Test/BEP, RAB dan durasi per item, serta lampiran proyek aktif dan rekam jejak closing yang tersimpan. Data ekonomi makro tidak dimasukkan karena belum tersedia feed dinamis yang dapat diverifikasi saat pembuatan dokumen.")
        if st.button("💾 SIMPAN / UPDATE ANALISIS KE DATABASE", type="primary", use_container_width=True):
            try:
                propid = snap["property_id"]
                latest = {**snap, "ai_review": st.session_state.ai_review, "ai_feasibility_brief": st.session_state.get("ai_feasibility_brief"), "owner_decision": st.session_state.get("owner_decision", "Belum diputuskan"), "owner_decision_notes": st.session_state.get("owner_decision_notes", "")}
                old = next((p for p in list_properties() if p.get("property_id") == propid), None)
                lifecycle = old.get("lifecycle_status", "PROSPECT") if old else "PROSPECT"
                save_property_record(propid, st.session_state.current_inputs, decision["status"], lifecycle, latest)
                event_id = str(snap.get("auction_event_id") or "")
                if event_id:
                    old_event = next((row for row in read_table("AUCTION_EVENTS") if str(row.get("event_id") or "") == event_id), None)
                    event_payload = {
                        "property": snap.get("property") or {},
                        "auction_schedule": {
                            "auction_date": snap.get("property", {}).get("auction_date"),
                            "auction_time": snap.get("property", {}).get("auction_time"),
                            "deposit_deadline": snap.get("property", {}).get("deposit_deadline"),
                            "payment_deadline": snap.get("property", {}).get("payment_deadline"),
                            "payment_deadline_basis": snap.get("property", {}).get("payment_deadline_basis"),
                            "payment_deadline_source": snap.get("property", {}).get("payment_deadline_source"),
                        },
                        "latest_analysis_reference": {
                            "analysis_id": snap.get("analysis_id"),
                            "analyzed_at": snap.get("analyzed_at"),
                            "decision_status": decision.get("status"),
                        },
                    }
                    upsert_record("AUCTION_EVENTS", "event_id", {
                        "event_id": event_id,
                        "property_id": propid,
                        "auction_date": snap.get("property", {}).get("auction_date"),
                        "auction_time": snap.get("property", {}).get("auction_time"),
                        "auction_office": snap.get("property", {}).get("auction_office"),
                        "seller": snap.get("property", {}).get("seller"),
                        "auction_type": snap.get("property", {}).get("auction_type"),
                        "auction_url": snap.get("property", {}).get("auction_url"),
                        "auction_limit": snap.get("property", {}).get("auction_limit"),
                        "first_seen_at": (old_event or {}).get("first_seen_at") or iso_now(),
                        "last_updated_at": iso_now(),
                        "latest_analysis_id": snap.get("analysis_id"),
                        "event_status": "RECORDED",
                        "payload": event_payload,
                    })
                upsert_record("ANALYSIS_HISTORY", "analysis_id", {"analysis_id": snap["analysis_id"], "property_id": propid, "analyzed_at": snap["analyzed_at"], "decision_status": decision["status"], "eligibility_index_pct": snap["eligibility_index_pct"], "conservative_arv": mkt.get("conservative_exit"), "max_bid": tiers.get("max_bid"), "roi_at_limit_pct": at.get("roi_pct"), "payload": latest})
                intake_archive = build_initial_analysis_intake_record(
                    property_id=propid,
                    analysis_id=snap["analysis_id"],
                    auction_event_id=snap.get("auction_event_id", ""),
                    created_at=iso_now(),
                    session_state=st.session_state,
                    owner_reviewed_inputs=st.session_state.current_inputs or {},
                )
                if intake_archive:
                    upsert_record("INITIAL_ANALYSIS_INTAKES", "intake_id", intake_archive)
                upsert_record("SURVEYS", "survey_id", {"survey_id": f"{snap['analysis_id']}-SRV", "property_id": propid, "updated_at": iso_now(), "survey_status": snap["survey"].get("survey_status"), "occupancy_status": snap["survey"].get("occupancy_status"), "payload": snap["survey"]})
                upsert_record("COST_ESTIMATES", "estimate_id", {"estimate_id": f"{snap['analysis_id']}-CST", "property_id": propid, "analysis_id": snap["analysis_id"], "updated_at": iso_now(), "payload": {"costs": snap["costs"], "rules": snap["rules"]}})
                existing_risk_ids = {str(x.get("risk_id")) for x in read_table("RISK_REGISTER")}
                risk_records = []
                for idx, risk in enumerate(snap.get("risk_register", []), start=1):
                    risk_id = f"{snap['analysis_id']}-RISK{idx:02d}"
                    if risk_id in existing_risk_ids: continue
                    risk_records.append({"risk_id": risk_id, "property_id": propid, "analysis_id": snap["analysis_id"], "category": risk.get("category"), "risk_description": risk.get("risk_description"), "probability_1_5": risk.get("probability_1_5"), "impact_1_5": risk.get("impact_1_5"), "severity_score": to_float(risk.get("probability_1_5")) * to_float(risk.get("impact_1_5")), "cost_reserve": risk.get("cost_reserve"), "critical": bool(risk.get("critical", False)), "mitigation": risk.get("mitigation"), "status": risk.get("status"), "created_at": iso_now(), "exit_price_discount_pct": risk.get("exit_price_discount_pct"), "holding_delay_months": risk.get("holding_delay_months"), "impact_basis": risk.get("impact_basis"), "hard_stop_confirmed": bool(risk.get("hard_stop_confirmed", False)), "payload": risk})
                if risk_records:
                    if repo: repo.append_records("RISK_REGISTER", risk_records); cached_read.clear()
                    else: st.session_state.local_db["RISK_REGISTER"].extend(risk_records)
                comps = []
                valid_names = {str(c.get("name")) for c in mkt.get("valid", [])}
                invalid_by_name = {str(x.get("name")): x.get("errors", []) for x in mkt.get("invalid", [])}
                existing_comparable_ids = {str(x.get("comparable_id")) for x in read_table("COMPARABLES")}
                for idx, c in enumerate(snap.get("comparables", []), start=1):
                    cname = str(c.get("name", ""))
                    comparable_id = f"{snap['analysis_id']}-CMP{idx:02d}"
                    if comparable_id in existing_comparable_ids: continue
                    comps.append({"comparable_id": comparable_id, "property_id": propid, "analysis_id": snap["analysis_id"], "name": c.get("name"), "price": c.get("price"), "land_area": c.get("land_area"), "building_area": c.get("building_area"), "price_type": c.get("price_type"), "source_url": c.get("source_url"), "date_found": c.get("date_found"), "payload": {**c, "validation_status": "VALID" if cname in valid_names else "INVALID", "validation_errors": invalid_by_name.get(cname, [])}})
                if comps:
                    if repo: repo.save_comparables(comps); cached_read.clear()
                    else: st.session_state.local_db["COMPARABLES"].extend(comps)
                if uploaded:
                    digest = file_sha256(uploaded.getvalue())
                    existing_doc = next((d for d in read_table("DOCUMENTS") if d.get("property_id") == propid and d.get("document_hash") == digest), None)
                    if not existing_doc:
                        drive_folder_id = str(secret("DRIVE_FOLDER_ID", "") or "")
                        source_link = snap["property"].get("auction_url", "")
                        notes = "Dokumen digunakan untuk ekstraksi AI."
                        if drive_folder_id and service_info:
                            try:
                                drive_file = upload_file_to_drive(dict(service_info), drive_folder_id, uploaded.name, uploaded.type, uploaded.getvalue())
                                source_link = drive_file.get("web_view_link") or source_link
                                notes += f" Diarsipkan di Google Drive; file_id={drive_file.get('file_id')}."
                            except Exception as drive_exc:
                                notes += f" Arsip Drive gagal: {drive_exc}. File binary tidak tersimpan; simpan manual bila diperlukan."
                                st.warning(notes)
                        else:
                            notes += " DRIVE_FOLDER_ID belum diatur; file binary tidak disimpan permanen, hanya metadata dan hash."
                            st.warning(notes)
                        append_record("DOCUMENTS", {"document_id": new_id("DOC"), "property_id": propid, "file_name": uploaded.name, "mime_type": uploaded.type, "source_url": source_link, "document_hash": digest, "uploaded_at": iso_now(), "notes": notes, "extraction_json": safe_json(snap.get("document_extraction") or {})})
                    elif existing_doc and snap.get("document_extraction"):
                        existing_extraction = parse_json(existing_doc.get("extraction_json"), {})
                        new_extraction = snap.get("document_extraction") or {}
                        if new_extraction.get("extraction_schema_version") == "AUCTION_EXTRACT_V2" and existing_extraction.get("extraction_schema_version") != "AUCTION_EXTRACT_V2":
                            upsert_record("DOCUMENTS", "document_id", {**existing_doc, "extraction_json": safe_json(new_extraction), "file_name": uploaded.name, "mime_type": uploaded.type, "source_url": source_link})
                for photo in _get_survey_photo_payloads():
                    photo_bytes = photo["bytes"]
                    photo_name = photo.get("name") or "survey-photo.jpg"
                    photo_mime_type = photo.get("mime_type") or "image/jpeg"
                    photo_digest = file_sha256(photo_bytes)
                    existing_photo = next((d for d in read_table("DOCUMENTS") if d.get("property_id") == propid and d.get("document_hash") == photo_digest), None)
                    if existing_photo: continue
                    photo_link = ""
                    photo_notes = "Foto hasil survei lapangan."
                    drive_folder_id = str(secret("DRIVE_FOLDER_ID", "") or "")
                    if drive_folder_id and service_info:
                        try:
                            drive_file = upload_file_to_drive(dict(service_info), drive_folder_id, photo_name, photo_mime_type, photo_bytes)
                            photo_link = drive_file.get("web_view_link", "")
                            photo_notes += f" Diarsipkan di Google Drive; file_id={drive_file.get('file_id')}."
                        except Exception as photo_exc:
                            photo_notes += f" Arsip Drive gagal: {photo_exc}; simpan manual bila diperlukan."
                            st.warning(photo_notes)
                    else:
                        photo_notes += " DRIVE_FOLDER_ID belum diatur; file binary tidak tersimpan permanen, hanya metadata dan hash."
                    append_record("DOCUMENTS", {"document_id": new_id("DOC"), "property_id": propid, "file_name": photo_name, "mime_type": photo_mime_type, "source_url": photo_link, "document_hash": photo_digest, "uploaded_at": iso_now(), "notes": photo_notes, "extraction_json": ""})
                log_event("ANALYSIS", snap["analysis_id"], "SAVED", {"decision": decision["status"]})
                st.success("Analisis tersimpan. Seluruh status keputusan disimpan sebagai opportunity record.")
                st.session_state.loaded_property_id = propid
            except Exception as save_exc:
                st.error("Gagal menyimpan analisis ke Google Sheets. Tidak semua tab mungkin sudah tersimpan; periksa Database & History sebelum menekan simpan ulang.")
                st.code(str(save_exc))

# ======================== PAGE 3: PROJECT ONBOARDING =======================
elif page == "Project Onboarding":
    st.markdown("<div class='hero'><h1>Daftarkan Proyek Berjalan</h1><p>Masukkan properti yang sudah dimenangkan atau diperoleh sebelum PFMS digunakan. Anda tidak perlu mengulang analisis lelang; catat posisi proyek dan transaksi yang sudah benar-benar terjadi.</p></div>", unsafe_allow_html=True)
    st.info("Gunakan halaman ini untuk proyek yang sudah diperoleh. Keputusan analisis historis tidak dibuat ulang: PFMS menandai asal data sebagai Project Onboarding dan lifecycle sebagai ACTIVE.")
    with st.expander("Panduan pencatatan agar angka tidak terhitung dua kali", expanded=False):
        st.markdown("""
        - **Harga menang** adalah informasi nilai perolehan. Pembayaran harga perolehan dicatat satu kali pada formulir Realisasi Biaya setelah proyek dibuat.
        - Jika deposit menjadi bagian harga menang, catat deposit + sisa pelunasan sehingga totalnya sama dengan harga menang. Jangan mencatat deposit dan harga menang penuh sekaligus.
        - **Sudah dibayar** hanya untuk uang yang benar-benar keluar, termasuk pembayaran historis sebelum PFMS digunakan.
        - **Komitmen belum dibayar** adalah kewajiban yang sudah disepakati. **Forecast tersisa** adalah estimasi biaya yang belum menjadi komitmen.
        - Budget dan forecast bukan pengeluaran aktual. Seluruh pembayaran dan item anggaran ditambahkan setelah proyek terdaftar, di menu Properti Aktif.
        """)
    with st.form("project_onboarding_form_v110", clear_on_submit=False):
        st.markdown("### 1. Identitas properti")
        c1, c2 = st.columns(2)
        with c1:
            onboard_name = st.text_input("Nama proyek / nama properti *", placeholder="Contoh: TAS 3 Blok M6 No. 12")
            onboard_lot = st.text_input("Kode lot / nomor objek lelang (opsional)")
            onboard_address = st.text_input("Alamat lengkap *")
            onboard_district = st.text_input("Kecamatan / kabupaten")
            onboard_province = st.text_input("Provinsi", value="Jawa Timur")
        with c2:
            onboard_certificate = st.selectbox("Jenis sertifikat", ["", "SHM", "SHGB", "HGB", "Lainnya"])
            onboard_certificate_no = st.text_input("Nomor sertifikat (opsional)")
            onboard_land = st.number_input("Luas tanah (m²)", min_value=0.0, step=1.0)
            onboard_building = st.number_input("Luas bangunan (m²)", min_value=0.0, step=1.0)
            onboard_njop = st.number_input("NJOP (Rp, opsional)", min_value=0, step=1_000_000)
        st.markdown("### 2. Informasi perolehan dan posisi proyek")
        c1, c2, c3 = st.columns(3)
        with c1:
            onboard_win_price = st.number_input("Harga menang / harga perolehan (Rp) *", min_value=0, step=1_000_000)
            onboard_limit = st.number_input("Nilai limit lelang (Rp, opsional)", min_value=0, step=1_000_000)
        with c2:
            onboard_win_date = st.date_input("Tanggal menang / perolehan", value=date.today())
            onboard_payment_info = derive_payment_deadline(win_date=onboard_win_date.isoformat())
            st.caption(f"Informasi estimasi 5 hari kerja setelah menang: {_indonesian_date_label(onboard_payment_info['payment_deadline'])}. Bukan tenggat resmi; verifikasi ke KPKNL.")
            onboard_deposit = st.number_input("Uang jaminan (informasi, bukan biaya tambahan)", min_value=0, step=500_000)
        with c3:
            onboard_stage = st.selectbox("Tahap proyek saat ini", PROJECT_STAGES[:-1], index=2)
            onboard_property_type = st.selectbox("Jenis properti", ["Rumah tinggal", "Ruko", "Tanah", "Apartemen", "Lainnya"])
        onboard_notes = st.text_area("Catatan kondisi awal dan progres saat ini", height=90, placeholder="Contoh: penguasaan sudah clean and clear; renovasi berlangsung; atap/plafon selesai; pekerjaan kamar mandi masih berjalan...")
        st.markdown("### 3. Pencatatan keuangan setelah proyek didaftarkan")
        st.info("Agar input lebih mudah, proyek didaftarkan terlebih dahulu. Setelah tersimpan, buka Properti Aktif untuk memasukkan setiap pembayaran historis dan setiap item anggaran/komitmen melalui formulir bertahap (Kategori → Subkategori → Item/Lingkup). Tabel di Properti Aktif hanya menjadi tampilan, bukan tempat mengetik.")
        onboard_submit = st.form_submit_button("Daftarkan proyek ke PFMS", type="primary", use_container_width=True)
    if onboard_submit:
        property_data = {
            "lot_code": onboard_lot.strip(), "name": onboard_name.strip(), "address": onboard_address.strip(),
            "district": onboard_district.strip(), "province": onboard_province.strip(),
            "auction_limit": onboard_limit or None, "land_area": onboard_land or None,
            "building_area": onboard_building or None, "njop": onboard_njop or None,
            "certificate_type": onboard_certificate, "certificate_no": onboard_certificate_no.strip(),
            "property_type": onboard_property_type,
        }
        onboard_payment_info = derive_payment_deadline(win_date=onboard_win_date.isoformat())
        win_details = {"win_price": onboard_win_price, "win_date": onboard_win_date.isoformat(), "deposit_amount": onboard_deposit or None, "payment_deadline_info": onboard_payment_info["payment_deadline"], "payment_deadline_info_basis": onboard_payment_info["payment_deadline_basis"]}
        # Safely merge with an existing prospect when the same lot code is already in PFMS.
        existing_matches = []
        for existing_row in list_properties():
            same_lot = onboard_lot.strip() and str(existing_row.get("lot_code") or "").strip().lower() == onboard_lot.strip().lower()
            same_name_address = str(existing_row.get("name") or "").strip().lower() == onboard_name.strip().lower() and str(existing_row.get("address") or "").strip().lower() == onboard_address.strip().lower()
            if same_lot or (not onboard_lot.strip() and same_name_address):
                existing_matches.append(existing_row)
        if len(existing_matches) > 1:
            st.error("Ditemukan lebih dari satu record yang mungkin merupakan properti yang sama. Periksa Database & Riwayat terlebih dahulu agar tidak membuat duplikasi.")
        elif existing_matches and existing_matches[0].get("lifecycle_status") in {"WON", "ACTIVE", "SOLD"}:
            st.error(f"Properti ini sudah terdaftar dengan status {existing_matches[0].get('lifecycle_status')} (ID: {existing_matches[0].get('property_id')}). Gunakan halaman Properti Aktif untuk memperbarui biaya dan progres, bukan mendaftarkannya ulang.")
        else:
            try:
                records = build_project_onboarding_records(
                    property_data=property_data,
                    win_details=win_details,
                    project_stage=onboard_stage,
                    project_notes=onboard_notes,
                    actual_transactions=[],
                    budget_items=[],
                    existing_property=existing_matches[0] if existing_matches else None,
                )
                upsert_record("PROPERTIES", "property_id", records["property"])
                for actual_record in records["actual_records"]:
                    append_record("COST_ACTUALS", actual_record)
                for budget_record in records["budget_records"]:
                    upsert_record("PROJECT_BUDGETS", "budget_item_id", budget_record)
                log_event("PROPERTY", records["property_id"], "PROJECT_ONBOARDED", {
                    "actual_transaction_count": len(records["actual_records"]),
                    "budget_line_count": len(records["budget_records"]),
                    "project_stage": onboard_stage,
                })
                cached_read.clear()
                st.success(f"Proyek berhasil didaftarkan. Property ID: {records['property_id']}. Status proyek: ACTIVE · Tahap: {onboard_stage}.")
                st.info("Langkah berikutnya: buka Properti Aktif, pilih proyek ini, lalu masukkan pembayaran historis dan item budget satu per satu melalui formulir yang dipandu. Tabel hanya untuk melihat data.")
            except Exception as exc:
                st.error(f"Proyek belum berhasil disimpan: {exc}")

# ============================ PAGE 4: CASHFLOW =============================
elif page == "Investor Cashflow":
    st.markdown("<div class='hero'><h1>Kas & Kemampuan Investasi</h1><p>Perbarui kas aktual dan catat pengeluaran yang benar-benar sudah Anda rencanakan atau konfirmasi.</p></div>", unsafe_allow_html=True)
    profile, events, liquidity = get_cash_data()
    st.caption("Sistem tidak mengarang pengeluaran. Kas siap investasi dihitung dari kas aktual dikurangi pengeluaran terkonfirmasi, komitmen aktif, dan cadangan likuiditas.")
    with st.form("cash_profile_form"):
        real_cash = st.number_input("Real cash saat ini (Rp)", min_value=0, step=1_000_000, value=safe_int(profile.get("real_cash")))
        reserve_pct = st.slider("Cadangan likuiditas minimum (%)", min_value=10, max_value=20, value=int(to_float(profile.get("reserve_pct", 20))))
        note = st.text_input("Catatan saldo / tanggal pembaruan", value=str(profile.get("note", "")))
        confirm = st.checkbox("Saya mengonfirmasi bahwa angka real cash di atas adalah kondisi terkini.", value=bool(profile.get("cash_confirmed", False)))
        save_cash = st.form_submit_button("Simpan posisi kas")
    if save_cash:
        payload = {"real_cash": real_cash, "reserve_pct": reserve_pct, "cash_confirmed": confirm, "note": note}
        upsert_record("CASH_POSITION", "profile_id", {"profile_id": "PRIMARY", "updated_at": iso_now(), "real_cash": real_cash, "reserve_pct": reserve_pct, "payload": payload})
        log_event("CASH_POSITION", "PRIMARY", "UPDATED", payload)
        st.success("Posisi kas investor diperbarui."); st.rerun()
    st.markdown("### Kemungkinan pengeluaran dana")
    st.caption("Masukkan hanya pengeluaran yang Anda perkirakan. Pengeluaran yang sudah terjadi seharusnya sudah tercermin pada real cash saat ini.")
    with st.form("outflow_form"):
        c1,c2,c3 = st.columns(3)
        with c1: out_desc = st.text_input("Keterangan pengeluaran")
        with c2: out_amount = st.number_input("Nominal (Rp)", min_value=0, step=500_000)
        with c3: out_date = st.date_input("Tanggal perkiraan", value=date.today())
        out_property = st.text_input("Property ID (opsional; untuk komitmen proyek aktif)")
        out_confirm = st.checkbox("Pengeluaran ini sudah saya rencanakan/konfirmasi", value=True)
        add_out = st.form_submit_button("Tambah kemungkinan pengeluaran")
    if add_out:
        if out_desc.strip() and out_amount > 0:
            append_record("CASHFLOW_EVENTS", {"event_id": new_id("CFE"), "profile_id": "PRIMARY", "property_id": out_property, "outflow_date": out_date.isoformat(), "direction": "OUT", "amount": out_amount, "description": out_desc, "confirmed": out_confirm, "created_at": iso_now()})
            log_event("CASHFLOW", "PRIMARY", "OUTFLOW_ADDED", {"description": out_desc, "amount": out_amount})
            st.success("Pengeluaran ditambahkan."); st.rerun()
        else: st.warning("Isi keterangan dan nominal lebih dari nol.")
    events = read_table("CASHFLOW_EVENTS")
    if events:
        st.dataframe(pd.DataFrame(events), use_container_width=True, hide_index=True)
        with st.form("delete_outflow_form"):
            ids = [str(x.get("event_id")) for x in events]
            selected_event = st.selectbox("Hapus input pengeluaran yang tidak lagi berlaku", ids)
            delete_event = st.form_submit_button("Hapus pengeluaran terpilih")
        if delete_event:
            # Append a reversal/inactive marker; preserve audit history.
            original = next((x for x in events if str(x.get("event_id")) == str(selected_event)), None)
            if original:
                original["confirmed"] = False
                original["description"] = str(original.get("description", "")) + " [CANCELLED]"
                upsert_record("CASHFLOW_EVENTS", "event_id", original)
                log_event("CASHFLOW", selected_event, "CANCELLED", {})
                st.success("Pengeluaran dibatalkan; riwayat tetap tersimpan.")
                st.rerun()
    profile, events, liquidity = get_cash_data()
    st.markdown("### Posisi likuiditas terkini")
    k1,k2,k3,k4 = st.columns(4)
    k1.metric("Real cash", idr(liquidity["real_cash"]))
    k2.metric("Forecast outflow", idr(liquidity["forecast_outflows"]))
    k3.metric("Reserve", idr(liquidity["liquidity_reserve"]))
    k4.metric("Kas tersedia", idr(liquidity["cash_available_for_new_project"]))
    st.caption("Saldo kas tersedia = real cash – pengeluaran terkonfirmasi mendatang – komitmen belum dibayar dari budget aset aktif – reserve. Forecast yang belum dikomitmen tidak otomatis mengurangi kas.")
    st.markdown("### Rincian proyeksi biaya aset aktif")
    active_rows = []
    for pr in [x for x in list_properties() if x.get("lifecycle_status") in {"WON", "ACTIVE"}]:
        pay = record_payload(pr); latest = pay.get("latest_analysis") or {}; win = pay.get("win_details", {})
        in_data = latest.get("calculation_inputs", {})
        if not in_data: in_data = {"property": latest.get("property", {}), "survey": latest.get("survey", {}), "costs": latest.get("costs", {}), "rules": latest.get("rules", {})}
        win_bid = to_float(win.get("win_price"), to_float(pr.get("auction_limit")))
        exit_price = to_float((latest.get("market") or {}).get("conservative_exit"))
        estimate = calculate_project(win_bid, exit_price, in_data) if win_bid > 0 and exit_price > 0 else {}
        actuals = [x for x in read_table("COST_ACTUALS") if x.get("property_id") == pr.get("property_id") and str(x.get("category", "")).lower() not in {"selling", "penjualan", "biaya penjualan", "pajak penjualan", "komisi agen"}]
        actual_sum = sum(to_float(x.get("amount")) for x in actuals)
        budget = to_float(estimate.get("capital_before_sale"))
        active_rows.append({"Objek":pr.get("name"),"Tahap":pay.get("project_stage","Settlement"),"Estimasi modal proyek":budget,"Biaya aktual tercatat":actual_sum,"Indikasi sisa estimasi":max(0,budget-actual_sum)})
    if active_rows:
        st.dataframe(pd.DataFrame(active_rows), use_container_width=True, hide_index=True, column_config={"Estimasi modal proyek":st.column_config.NumberColumn(format="Rp %.0f"),"Biaya aktual tercatat":st.column_config.NumberColumn(format="Rp %.0f"),"Indikasi sisa estimasi":st.column_config.NumberColumn(format="Rp %.0f")})
        st.info("Komitmen belum dibayar yang sudah dimasukkan pada budget proyek otomatis mengurangi kas siap investasi. Jangan input komitmen yang sama lagi sebagai Cashflow Event; forecast yang belum dikomitmen tetap menjadi informasi proyek dan belum mengurangi kas.")
    else: st.caption("Belum ada aset aktif.")

# ======================== PAGE 4: PORTFOLIO COMPARISON =====================
elif page == "Portfolio Comparison":
    st.markdown("<div class='hero'><h1>Bandingkan Peluang Investasi</h1><p>Ranking otomatis seluruh prospek berdasarkan kelayakan underwriting, potensi hasil, kebutuhan kas, kualitas bukti pasar, dan durasi proyek.</p></div>", unsafe_allow_html=True)
    props = list_properties()
    analyses = list_analyses()
    cash_profile, _, liquidity = get_cash_data()
    liquidity = dict(liquidity)
    liquidity["cash_confirmed"] = bool(cash_profile.get("cash_confirmed", False))
    current_rules = get_rules()
    today_local = jakarta_today()

    latest_by_pid: dict[str, dict[str, Any]] = {}
    for analysis_row in analyses:
        pid = str(analysis_row.get("property_id") or "")
        if not pid:
            continue
        if pid not in latest_by_pid or str(analysis_row.get("analyzed_at") or "") > str(latest_by_pid[pid].get("analyzed_at") or ""):
            latest_by_pid[pid] = analysis_row

    # Only records not already won/active/sold are considered auction prospects.
    prospect_props = [
        prop for prop in props
        if str(prop.get("lifecycle_status") or "PROSPECT").upper() not in {"WON", "ACTIVE", "SOLD"}
    ]
    signature_payload = {
        "release": "PFMS_V1.0.25_RECOMMENDATION_SCORE",
        "prospects": [
            {
                "property_id": str(prop.get("property_id") or ""),
                "updated_at": prop.get("updated_at"),
                "lifecycle_status": prop.get("lifecycle_status"),
                "auction_date": prop.get("auction_date"),
                "analysis_id": latest_by_pid.get(str(prop.get("property_id") or ""), {}).get("analysis_id"),
                "analyzed_at": latest_by_pid.get(str(prop.get("property_id") or ""), {}).get("analyzed_at"),
            }
            for prop in prospect_props
        ],
        "liquidity": liquidity,
        "rules": current_rules,
    }
    ranking_signature = hashlib.sha256(safe_json(signature_payload).encode("utf-8")).hexdigest()
    force_ranking_refresh = st.button("↻ Perbarui ranking sekarang", key="portfolio_refresh_rankings", type="secondary")

    cached_signature = st.session_state.get("portfolio_rankings_v1025_signature")
    if force_ranking_refresh or cached_signature != ranking_signature:
        calculated_rows: list[dict[str, Any]] = []
        for prop in prospect_props:
            pid = str(prop.get("property_id") or "")
            analysis_row = latest_by_pid.get(pid)
            base_row = {
                "property_id": pid,
                "name": prop.get("name") or "(Nama objek belum diisi)",
                "lot_code": prop.get("lot_code") or "—",
                "lifecycle_status": prop.get("lifecycle_status") or "PROSPECT",
                "auction_date": prop.get("auction_date") or "",
                "eligible": False,
                "eligibility_reason": "",
                "decision_status": "BELUM ADA ANALISIS",
                "recommendation_score": None,
                "score_components": {},
                "blockers": [],
                "warnings": [],
                "analysis": {},
            }
            if not analysis_row:
                base_row["eligibility_reason"] = "Belum ada analisis underwriting yang tersimpan."
                calculated_rows.append(base_row)
                continue

            snap = record_payload(analysis_row)
            if not snap:
                base_row["decision_status"] = "DATA ANALISIS TIDAK TERBACA"
                base_row["eligibility_reason"] = "Payload analisis terakhir kosong atau tidak dapat dibaca."
                calculated_rows.append(base_row)
                continue

            data = {
                "property": snap.get("property", {}),
                "survey": snap.get("survey", {}),
                "legal": snap.get("legal", {}),
                "costs": snap.get("costs", {}),
                "comparables": snap.get("comparables", []),
                "risk_register": snap.get("risk_register", []),
                "risk_reviewed": snap.get("risk_reviewed", False),
                "market_ai_assessment": snap.get("market_ai_assessment"),
            }
            snapshot_rules = dict(snap.get("rules")) if isinstance(snap.get("rules"), dict) and snap.get("rules") else dict(current_rules)
            # Re-evaluate historic property inputs under current global decision
            # thresholds. Per-object auction/tax/cost assumptions remain frozen
            # in its analysis snapshot so old records are not silently rewritten.
            current_policy_keys = (
                "minimum_roi_pct", "mid_roi_pct", "conditional_minimum_roi_pct",
                "go_minimum_roi_pct", "minimum_net_profit", "target_holding_days",
                "maximum_holding_days", "conditional_maximum_holding_days",
                "conditional_min_comparables", "go_min_comparables",
                "conditional_market_confidence_pct", "go_market_confidence_pct",
                "renovation_contingency_min_pct", "heavy_renovation_contingency_min_pct",
                "mao_rule_of_thumb_pct", "investment_policy_version",
            )
            for policy_key in current_policy_keys:
                if policy_key in current_rules:
                    snapshot_rules[policy_key] = current_rules[policy_key]
            try:
                # Re-underwrite against current global policy and confirmed
                # cash; saved physical/legal/market/cost inputs remain historical.
                new_result = run_underwriting(data, liquidity, snapshot_rules)
                decision = new_result.get("decision") or {}
                decision_status = str(decision.get("status") or "HOLD").upper()
                auction_date_value = data.get("property", {}).get("auction_date") or prop.get("auction_date")
                auction_date = _optional_auction_date(auction_date_value)
                blockers = list(decision.get("blockers") or [])
                warnings = list(decision.get("warnings") or [])

                eligibility_reason = ""
                if auction_date is None:
                    eligibility_reason = "Tanggal lelang belum tercatat/terbaca; status peluang aktif belum dapat dipastikan."
                elif auction_date < today_local:
                    eligibility_reason = f"Tanggal lelang sudah lewat ({auction_date.strftime('%d/%m/%Y')}); perbarui data setelah ada jadwal lelang baru."
                elif decision_status not in {"GO", "CONDITIONAL GO"}:
                    eligibility_reason = "; ".join(str(item) for item in blockers[:3]) or f"Status underwriting saat ini: {decision_status}."

                is_eligible = bool(auction_date is not None and auction_date >= today_local and decision_status in {"GO", "CONDITIONAL GO"})
                score_data = calculate_recommendation_score(new_result, decision_status, snapshot_rules, liquidity)
                market = new_result.get("market") or {}
                at_limit = new_result.get("at_limit") or {}
                bidding = new_result.get("bidding") or {}
                base_row.update({
                    "auction_date": auction_date.isoformat() if auction_date else str(auction_date_value or ""),
                    "eligible": is_eligible,
                    "eligibility_reason": eligibility_reason or ("GO: seluruh hard gate underwriting terpenuhi." if decision_status == "GO" else "CONDITIONAL GO: selesaikan seluruh syarat/blocker sebelum bidding."),
                    "decision_status": decision_status,
                    "bid_readiness": decision.get("bid_readiness", "NOT READY — DUE DILIGENCE"),
                    "bid_readiness_issues": decision.get("bid_readiness_issues", []),
                    "conditions": decision.get("conditions", []),
                    "mao_rule_of_thumb": (new_result.get("mao") or {}).get("rule_of_thumb", {}).get("mao"),
                    "mao_full_cost": (new_result.get("mao") or {}).get("full_cost"),
                    "mao_go_full_cost": (new_result.get("mao") or {}).get("go_full_cost"),
                    "recommendation_score": score_data["score"],
                    "score_components": score_data["components"],
                    "cash_coverage_pct": score_data["cash_coverage_pct"],
                    "market_confidence_pct": score_data["market_confidence_pct"],
                    "eligibility_index_pct": new_result.get("eligibility_index_pct"),
                    "fmv_as_is": (market.get("fmv_as_is") or {}).get("value"),
                    "limit_to_fmv_as_is_pct": market.get("limit_to_fmv_as_is_pct"),
                    "arv_after_repair": (market.get("arv_after_repair") or {}).get("value") if market.get("arv_after_repair") else None,
                    "conservative_arv": market.get("conservative_exit"),
                    "roi_at_limit_pct": at_limit.get("roi_pct"),
                    "net_profit_at_limit": at_limit.get("net_profit"),
                    "max_bid": bidding.get("max_bid"),
                    "walk_away_from": bidding.get("walk_away_from"),
                    "cash_need": at_limit.get("cash_requirement_including_reserve"),
                    "cash_available": liquidity.get("cash_available_for_new_project"),
                    "projected_holding_days": at_limit.get("projected_holding_days"),
                    "blockers": blockers,
                    "warnings": warnings,
                    "analysis": new_result,
                })
                if decision_status == "CONDITIONAL GO" and blockers:
                    base_row["eligibility_reason"] = "Conditional: " + "; ".join(str(item) for item in blockers[:3])
            except Exception as exc:
                base_row["decision_status"] = "GAGAL DIEVALUASI"
                base_row["eligibility_reason"] = f"Perhitungan ulang gagal: {exc}"
            calculated_rows.append(base_row)

        eligible_rows = [row for row in calculated_rows if row.get("eligible")]
        eligible_rows.sort(key=lambda row: (
            -to_float(row.get("recommendation_score")),
            0 if row.get("decision_status") == "GO" else 1,
            -to_float(row.get("net_profit_at_limit")),
        ))
        for rank, row in enumerate(eligible_rows, start=1):
            row["rank"] = rank
        not_eligible_rows = [row for row in calculated_rows if not row.get("eligible")]
        not_eligible_rows.sort(key=lambda row: (
            str(row.get("decision_status") or ""),
            str(row.get("name") or ""),
        ))
        st.session_state.portfolio_rankings_v1025 = eligible_rows
        st.session_state.portfolio_not_eligible_v1025 = not_eligible_rows
        st.session_state.portfolio_rankings_v1025_signature = ranking_signature
        st.session_state.portfolio_ai_review = None

    eligible_rows = st.session_state.get("portfolio_rankings_v1025", [])
    not_eligible_rows = st.session_state.get("portfolio_not_eligible_v1025", [])
    fully_eligible_count = sum(1 for row in eligible_rows if row.get("decision_status") == "GO")
    conditional_count = sum(1 for row in eligible_rows if row.get("decision_status") == "CONDITIONAL GO")

    metric_cols = st.columns(4)
    metric_cols[0].metric("Total prospek", len(prospect_props))
    metric_cols[1].metric("Eligible — GO", fully_eligible_count)
    metric_cols[2].metric("Eligible bersyarat", conditional_count)
    metric_cols[3].metric("Belum eligible", len(not_eligible_rows))
    st.caption(f"Kas siap investasi saat ini: {idr(liquidity.get('cash_available_for_new_project'))} · Status konfirmasi kas: {'Terkonfirmasi' if liquidity.get('cash_confirmed') else 'Belum dikonfirmasi'}. Ranking dihitung ulang saat data prospek, analisis terakhir, aturan, atau posisi kas berubah.")

    with st.expander("Metodologi Recommendation Score (0–100)", expanded=False):
        st.markdown("""
        Skor ini adalah **alat prioritas untuk memilih objek yang perlu ditelaah lebih dahulu**, bukan probabilitas memperoleh keuntungan dan bukan pengganti hard gate underwriting.

        | Komponen | Bobot | Prinsip penilaian |
        |---|---:|---|
        | ROI pada nilai limit | 25 | Dibandingkan dengan ROI minimum dan target pada Settings & Rules. |
        | Profit bersih pada limit | 15 | Dibandingkan dengan profit minimum, dengan nilai penuh pada 2× ambang minimum. |
        | Kecukupan kas | 20 | Menggunakan kebutuhan kas + cadangan dibanding kas siap investasi yang sudah dikonfirmasi; nilai penuh membutuhkan buffer 25%. |
        | Status underwriting | 20 | GO mendapat nilai penuh; CONDITIONAL GO mendapat nilai lebih rendah. HOLD/DO NOT BID tidak masuk shortlist. |
        | Kualitas bukti pasar | 10 | Menggunakan confidence dari market engine; bukan probabilitas harga tercapai. |
        | Durasi proyek | 10 | Nilai penuh pada/di bawah target holding; menurun hingga nol pada batas maksimum. |

        Status **GO** dan **CONDITIONAL GO** dengan tanggal lelang hari ini atau setelahnya masuk shortlist investasi. Kolom **Bid Readiness** menunjukkan apakah objek benar-benar siap ditawar. Kekurangan kas, increment resmi, bukti pasar GO-grade, atau mitigasi yang belum selesai tetap mengunci kesiapan bidding tanpa otomatis menghilangkan potensi investasi. Objek tanpa tanggal lelang atau dengan tanggal yang telah lewat ditampilkan terpisah.
        """)

    if eligible_rows:
        st.subheader("Ranking peluang investasi (bukan izin otomatis untuk bidding)")
        ranking_table = []
        for row in eligible_rows:
            ranking_table.append({
                "Rank": row.get("rank"),
                "Nama objek": row.get("name"),
                "Lot Code": row.get("lot_code"),
                "Tanggal lelang": row.get("auction_date"),
                "Status investasi": row.get("decision_status"),
                "Bid Readiness": row.get("bid_readiness"),
                "MAO 70%": row.get("mao_rule_of_thumb"),
                "MAO Full Cost — Conditional": row.get("mao_full_cost"),
                "MAO Full Cost — GO": row.get("mao_go_full_cost"),
                "FMV as-is": row.get("fmv_as_is"),
                "Limit / FMV (%)": row.get("limit_to_fmv_as_is_pct"),
                "ARV setelah renovasi": row.get("arv_after_repair"),
                "Recommendation Score": row.get("recommendation_score"),
                "ROI @ limit (%)": row.get("roi_at_limit_pct"),
                "Profit @ limit": row.get("net_profit_at_limit"),
                "Kebutuhan kas + cadangan": row.get("cash_need"),
                "Kas siap investasi": row.get("cash_available"),
                "Cash coverage (%)": row.get("cash_coverage_pct"),
                "Durasi (hari)": row.get("projected_holding_days"),
                "Maximum bid": row.get("max_bid"),
            })
        st.dataframe(
            pd.DataFrame(ranking_table),
            use_container_width=True,
            hide_index=True,
            column_config={
                "Recommendation Score": st.column_config.NumberColumn(format="%.1f"),
                "MAO 70%": st.column_config.NumberColumn(format="Rp %.0f"),
                "MAO Full Cost — Conditional": st.column_config.NumberColumn(format="Rp %.0f"),
                "MAO Full Cost — GO": st.column_config.NumberColumn(format="Rp %.0f"),
                "FMV as-is": st.column_config.NumberColumn(format="Rp %.0f"),
                "Limit / FMV (%)": st.column_config.NumberColumn(format="%.1f"),
                "ARV setelah renovasi": st.column_config.NumberColumn(format="Rp %.0f"),
                "ROI @ limit (%)": st.column_config.NumberColumn(format="%.1f"),
                "Profit @ limit": st.column_config.NumberColumn(format="Rp %.0f"),
                "Kebutuhan kas + cadangan": st.column_config.NumberColumn(format="Rp %.0f"),
                "Kas siap investasi": st.column_config.NumberColumn(format="Rp %.0f"),
                "Cash coverage (%)": st.column_config.NumberColumn(format="%.1f"),
                "Maximum bid": st.column_config.NumberColumn(format="Rp %.0f"),
                "Durasi (hari)": st.column_config.NumberColumn(format="%.0f"),
            },
        )
        top = eligible_rows[0]
        st.success(f"Prioritas telaah saat ini: {top.get('name')} · Score {to_float(top.get('recommendation_score')):.1f}/100 · {top.get('decision_status')}. Ini urutan prioritas analisis, bukan instruksi otomatis untuk ikut bidding.")

        if st.button("Review shortlist eligible dengan Gemini (opsional)", disabled=not GEMINI_KEY, key="portfolio_ai_review_v1025"):
            try:
                candidates = [
                    {
                        key: row.get(key)
                        for key in [
                            "rank", "property_id", "name", "lot_code", "decision_status",
                            "recommendation_score", "roi_at_limit_pct", "net_profit_at_limit",
                            "cash_need", "cash_available", "cash_coverage_pct", "max_bid",
                            "walk_away_from", "projected_holding_days", "blockers",
                        ]
                    }
                    for row in eligible_rows
                ]
                st.session_state.portfolio_ai_review = review_portfolio(GEMINI_KEY, GEMINI_MODEL, candidates)
            except Exception as exc:
                st.error(str(exc))
        if st.session_state.get("portfolio_ai_review"):
            st.json(st.session_state.portfolio_ai_review)

        for row in eligible_rows:
            rank_label = f"#{row.get('rank')}" if row.get("rank") else "Eligible"
            with st.expander(f"{rank_label} · {row.get('name')} · Score {to_float(row.get('recommendation_score')):.1f} · {row.get('decision_status')}"):
                st.write(row.get("eligibility_reason"))
                st.info(f"Bid Readiness: {row.get('bid_readiness') or 'Belum dihitung'} — shortlist investasi bukan izin otomatis untuk bidding.")
                for condition in row.get("conditions", []):
                    st.write("• Syarat: " + str(condition))
                for issue in row.get("bid_readiness_issues", []):
                    st.warning(f"[{issue.get('category')}] {issue.get('message')}")
                score_rows = [{"Komponen": key, "Nilai": value} for key, value in (row.get("score_components") or {}).items()]
                if score_rows:
                    st.dataframe(pd.DataFrame(score_rows), use_container_width=True, hide_index=True)
                if row.get("blockers"):
                    st.markdown("**Syarat/blocker:**")
                    for blocker in row.get("blockers", []):
                        st.warning(str(blocker))
                if row.get("warnings"):
                    st.markdown("**Catatan kualitas data/risiko:**")
                    for warning in row.get("warnings", []):
                        st.caption(str(warning))
    else:
        st.warning("Belum ada objek yang memenuhi kriteria eligible saat ini. Periksa tanggal lelang, kelengkapan analisis, status underwriting, dan konfirmasi kas.")

    if not_eligible_rows:
        st.subheader("Objek yang belum eligible / perlu tindak lanjut")
        noneligible_table = [
            {
                "Nama objek": row.get("name"),
                "Lot Code": row.get("lot_code"),
                "Tanggal lelang": row.get("auction_date") or "—",
                "Status underwriting": row.get("decision_status"),
                "Alasan belum eligible": row.get("eligibility_reason"),
            }
            for row in not_eligible_rows
        ]
        st.dataframe(pd.DataFrame(noneligible_table), use_container_width=True, hide_index=True)
        for row in not_eligible_rows:
            with st.expander(f"{row.get('name')} · {row.get('decision_status')} — alasan belum eligible"):
                st.write(row.get("eligibility_reason") or "Belum memenuhi syarat untuk masuk shortlist.")
                for blocker in row.get("blockers", []):
                    st.warning(str(blocker))
                for warning in row.get("warnings", []):
                    st.caption(str(warning))
    elif not prospect_props:
        st.info("Belum ada objek prospek tersimpan untuk dibandingkan.")

# ============================ PAGE 6: ACTIVE ===============================
elif page == "Market & Auction Data":
    st.markdown("<div class='hero'><h1>Explorer Properti & Database Hasil Lelang</h1><p>Telusuri data yang sudah tersimpan dengan filter dan pengurutan lokal. Hasil lelang yang dimenangkan pihak lain dapat disimpan sebagai referensi harga pasar.</p></div>", unsafe_allow_html=True)
    # Each worksheet is read once through the existing 5-minute Streamlit cache.
    # All filtering/sorting below runs in memory; changing a filter does not call Sheets again.
    saved_properties = list_properties()
    auction_outcomes = read_table("AUCTION_OUTCOMES")
    explore_tab, outcome_tab = st.tabs(["Data objek tersimpan", "Database hasil lelang"])
    with explore_tab:
        if not saved_properties:
            st.info("Belum ada data properti tersimpan.")
        else:
            explore_rows = []
            for prop in saved_properties:
                prop_payload = record_payload(prop)
                latest = prop_payload.get("latest_analysis") if isinstance(prop_payload.get("latest_analysis"), dict) else {}
                market_data = latest.get("market") if isinstance(latest.get("market"), dict) else {}
                at_data = latest.get("at_limit") if isinstance(latest.get("at_limit"), dict) else {}
                explore_rows.append({
                    "Property ID": prop.get("property_id"), "Nama properti": prop.get("name"), "Kode lot": prop.get("lot_code"),
                    "Alamat": prop.get("address"), "Status perjalanan": prop.get("lifecycle_status"), "Keputusan": prop.get("decision_status"),
                    "Tanggal lelang": prop.get("auction_date"), "Nilai limit": to_float(prop.get("auction_limit")),
                    "ARV dasar": to_float(market_data.get("base_exit")), "ARV konservatif": to_float(market_data.get("conservative_exit")),
                    "ROI pada limit (%)": to_float(at_data.get("roi_pct")), "Diubah": prop.get("updated_at"),
                })
            frame = pd.DataFrame(explore_rows)
            f1, f2, f3 = st.columns(3)
            status_values = ["Semua"] + sorted(x for x in frame["Status perjalanan"].dropna().astype(str).unique() if x)
            decision_values = ["Semua"] + sorted(x for x in frame["Keputusan"].dropna().astype(str).unique() if x)
            selected_status = f1.selectbox("Filter status", status_values, key="explorer_status")
            selected_decision = f2.selectbox("Filter keputusan", decision_values, key="explorer_decision")
            search_text = f3.text_input("Cari nama / alamat / lot", key="explorer_search")
            f4, f5 = st.columns(2)
            sort_label = f4.selectbox("Urutkan berdasarkan", ["Tanggal terdekat dari hari ini", "Tanggal paling jauh dari hari ini", "Tanggal lelang paling awal", "Tanggal lelang paling akhir", "Nilai limit termurah", "Nilai limit termahal", "ARV dasar tertinggi", "ROI tertinggi", "Update terbaru"], key="explorer_sort")
            minimum_price = f5.number_input("Limit minimum (Rp, 0 = semua)", min_value=0, step=10_000_000, value=0, key="explorer_min_limit")
            if selected_status != "Semua": frame = frame[frame["Status perjalanan"] == selected_status]
            if selected_decision != "Semua": frame = frame[frame["Keputusan"] == selected_decision]
            if search_text.strip():
                mask = frame[["Nama properti", "Kode lot", "Alamat"]].fillna("").astype(str).apply(lambda col: col.str.contains(search_text.strip(), case=False, regex=False)).any(axis=1)
                frame = frame[mask]
            if minimum_price > 0: frame = frame[frame["Nilai limit"] >= minimum_price]
            frame["_auction_dt"] = pd.to_datetime(frame["Tanggal lelang"], errors="coerce")
            frame["_updated_dt"] = pd.to_datetime(frame["Diubah"], errors="coerce")
            today_ts = pd.Timestamp(jakarta_today())
            frame["_distance"] = (frame["_auction_dt"] - today_ts).abs().dt.days
            if sort_label == "Tanggal terdekat dari hari ini":
                frame = frame.sort_values(["_distance", "_auction_dt"], ascending=[True, True], na_position="last")
            elif sort_label == "Tanggal paling jauh dari hari ini":
                frame = frame.sort_values("_distance", ascending=False, na_position="last")
            elif sort_label == "Tanggal lelang paling awal": frame = frame.sort_values("_auction_dt", ascending=True, na_position="last")
            elif sort_label == "Tanggal lelang paling akhir": frame = frame.sort_values("_auction_dt", ascending=False, na_position="last")
            elif sort_label == "Nilai limit termurah": frame = frame.sort_values("Nilai limit", ascending=True)
            elif sort_label == "Nilai limit termahal": frame = frame.sort_values("Nilai limit", ascending=False)
            elif sort_label == "ARV dasar tertinggi": frame = frame.sort_values("ARV dasar", ascending=False)
            elif sort_label == "ROI tertinggi": frame = frame.sort_values("ROI pada limit (%)", ascending=False)
            else: frame = frame.sort_values("_updated_dt", ascending=False, na_position="last")
            visible_cols = ["Nama properti", "Kode lot", "Alamat", "Status perjalanan", "Keputusan", "Tanggal lelang", "Nilai limit", "ARV dasar", "ARV konservatif", "ROI pada limit (%)"]
            st.caption(f"Menampilkan {len(frame)} dari {len(explore_rows)} objek. Filter dan pengurutan dilakukan lokal dari data cache; tidak menambah pemanggilan Google Sheets untuk setiap perubahan filter.")
            st.dataframe(frame[visible_cols], use_container_width=True, hide_index=True, column_config={
                "Nilai limit": st.column_config.NumberColumn(format="Rp %.0f"), "ARV dasar": st.column_config.NumberColumn(format="Rp %.0f"),
                "ARV konservatif": st.column_config.NumberColumn(format="Rp %.0f"), "ROI pada limit (%)": st.column_config.NumberColumn(format="%.1f%%"),
            })
            st.download_button("Unduh hasil filter CSV", frame[visible_cols].to_csv(index=False).encode("utf-8-sig"), "pfms-property-explorer.csv", "text/csv")
    with outcome_tab:
        st.markdown("### Catat hasil lelang, termasuk bila dimenangkan peserta lain")
        property_link_options = {"Tidak ditautkan ke objek tersimpan": None}
        for prop in saved_properties:
            property_link_options[f"{prop.get('name') or 'Properti'} · {prop.get('lot_code') or prop.get('property_id')}"] = prop
        linked_label = st.selectbox("Hubungkan ke objek tersimpan (opsional)", list(property_link_options.keys()), key="auction_result_link")
        linked = property_link_options[linked_label]
        with st.form("auction_outcome_capture_form"):
            a1, a2, a3 = st.columns(3)
            with a1:
                result_name = st.text_input("Nama properti", value=str((linked or {}).get("name") or ""))
                result_lot = st.text_input("Kode lot / nomor objek", value=str((linked or {}).get("lot_code") or ""))
                result_address = st.text_input("Alamat / perumahan", value=str((linked or {}).get("address") or ""))
            with a2:
                result_auction_date = st.date_input("Tanggal lelang", value=as_date((linked or {}).get("auction_date")))
                result_limit = st.number_input("Nilai limit (Rp)", min_value=0, step=1_000_000, value=safe_int((linked or {}).get("auction_limit", 0)))
                result_status = st.selectbox("Hasil lelang", OUTCOME_STATUSES)
            with a3:
                result_price = st.number_input("Harga menang / penawaran tertinggi (Rp)", min_value=0, step=1_000_000, value=0, help="Masukkan 0 hanya bila tidak ada harga yang diketahui atau lelang dibatalkan.")
                result_price_type = st.selectbox("Jenis harga", [""] + PRICE_TYPES)
                result_source_grade = st.selectbox("Kualitas sumber", SOURCE_GRADES)
            result_url = st.text_input("URL bukti hasil lelang (opsional)")
            result_note = st.text_area("Catatan / kutipan bukti (tanpa data pribadi pemenang)", height=80)
            result_confirm = st.checkbox("Saya sudah memeriksa harga, tanggal, status dan sumber hasil lelang.")
            save_outcome = st.form_submit_button("Simpan hasil lelang sebagai referensi", type="primary")
        if save_outcome:
            if not result_confirm:
                st.warning("Konfirmasi pemeriksaan data terlebih dahulu.")
            else:
                try:
                    existing_match = next((r for r in auction_outcomes if (linked and str(r.get("property_id")) == str(linked.get("property_id")) and str(r.get("auction_date"))[:10] == result_auction_date.isoformat()) or (not linked and str(r.get("lot_code", "")).strip().lower() == result_lot.strip().lower() and result_lot.strip() and str(r.get("auction_date"))[:10] == result_auction_date.isoformat())), None)
                    rec = build_auction_outcome_record(
                        property_id=(linked or {}).get("property_id", ""), property_name=result_name, lot_code=result_lot, address=result_address,
                        auction_date=result_auction_date.isoformat(), auction_limit=result_limit, outcome_status=result_status,
                        winning_price=result_price, price_type=result_price_type, source_grade=result_source_grade, source_url=result_url, source_note=result_note,
                        outcome_id=(existing_match or {}).get("outcome_id"),
                    )
                    upsert_record("AUCTION_OUTCOMES", "outcome_id", rec)
                    log_event("AUCTION_OUTCOME", rec["outcome_id"], "UPSERTED", {"property_id": rec["property_id"], "outcome_status": rec["outcome_status"], "winning_price": rec["winning_price"], "source_grade": rec["source_grade"]})
                    st.success("Hasil lelang tersimpan. Data dapat dipakai sebagai referensi historis tanpa mengubah status proyek/prospek terkait.")
                    cached_read.clear(); st.rerun()
                except Exception as exc:
                    st.error(str(exc))
        st.markdown("### Riwayat harga hasil lelang")
        if auction_outcomes:
            outcome_frame = pd.DataFrame(auction_outcomes)
            status_filter = st.selectbox("Filter hasil", ["Semua"] + sorted(outcome_frame["outcome_status"].dropna().astype(str).unique().tolist()), key="auction_outcome_status_filter")
            sort_result = st.selectbox("Urutkan hasil", ["Tanggal terbaru", "Tanggal terlama", "Harga menang termurah", "Harga menang tertinggi"], key="auction_outcome_sort")
            if status_filter != "Semua": outcome_frame = outcome_frame[outcome_frame["outcome_status"] == status_filter]
            outcome_frame["_date"] = pd.to_datetime(outcome_frame["auction_date"], errors="coerce")
            outcome_frame["_price"] = pd.to_numeric(outcome_frame["winning_price"], errors="coerce")
            if sort_result == "Tanggal terbaru": outcome_frame = outcome_frame.sort_values("_date", ascending=False, na_position="last")
            elif sort_result == "Tanggal terlama": outcome_frame = outcome_frame.sort_values("_date", ascending=True, na_position="last")
            elif sort_result == "Harga menang termurah": outcome_frame = outcome_frame.sort_values("_price", ascending=True, na_position="last")
            else: outcome_frame = outcome_frame.sort_values("_price", ascending=False, na_position="last")
            show_cols = [c for c in ["property_name", "lot_code", "address", "auction_date", "auction_limit", "outcome_status", "winning_price", "price_type", "source_grade", "source_url", "source_note"] if c in outcome_frame.columns]
            st.dataframe(outcome_frame[show_cols], use_container_width=True, hide_index=True, column_config={"auction_limit": st.column_config.NumberColumn("Limit", format="Rp %.0f"), "winning_price": st.column_config.NumberColumn("Harga menang / tertinggi", format="Rp %.0f")})
            st.download_button("Unduh database hasil lelang CSV", outcome_frame[show_cols].to_csv(index=False).encode("utf-8-sig"), "pfms-auction-outcomes.csv", "text/csv")
        else:
            st.info("Belum ada hasil lelang yang dicatat. Anda dapat menyimpan harga pemenang lain sebagai referensi sekalipun Anda tidak menang.")

elif page == "Active Properties":
    st.markdown("<div class='hero'><h1>Properti Aktif</h1><p>Pantau uang yang sudah keluar, kewajiban belum dibayar, perkiraan biaya tersisa, dan progres pekerjaan setiap proyek.</p></div>", unsafe_allow_html=True)
    props = [p for p in list_properties() if p.get("lifecycle_status") in {"WON", "ACTIVE"}]
    if not props:
        st.info("Belum ada proyek aktif. Gunakan menu Daftarkan Proyek Berjalan untuk memasukkan proyek yang sudah diperoleh, atau tandai peluang lelang sebagai WON setelah menang.")
    else:
        options = {f"{p.get('name')} · {p.get('lot_code') or p.get('property_id')} · {p.get('lifecycle_status')}": p for p in props}
        label = st.selectbox("Pilih proyek yang ingin dikelola", list(options.keys()))
        p = options[label]; pid = p["property_id"]
        payload = record_payload(p)
        input_data = payload.get("input_data", {})
        prop_data = input_data.get("property", {}) if isinstance(input_data, dict) else {}
        win = payload.get("win_details", {})
        active_actual_rows = [x for x in read_table("COST_ACTUALS") if x.get("property_id") == pid]
        project_budget_rows = [x for x in read_table("PROJECT_BUDGETS") if x.get("property_id") == pid]
        ledger = summarize_project_ledger(active_actual_rows, project_budget_rows)
        latest = payload.get("latest_analysis") or {}
        calc_inputs = latest.get("calculation_inputs") or {"property": latest.get("property", {}), "survey": latest.get("survey", {}), "costs": latest.get("costs", {}), "rules": latest.get("rules", {})}
        winning_price = to_float(win.get("win_price", p.get("auction_limit")))
        conservative_exit = to_float((latest.get("market") or {}).get("conservative_exit"))
        active_estimate = calculate_project(winning_price, conservative_exit, calc_inputs) if winning_price > 0 and conservative_exit > 0 else {}
        estimate_capital = to_float(active_estimate.get("capital_before_sale"))
        actual_project_cost = ledger["actual_project_cost"]
        committed_total = ledger["committed_project_cost_total"]
        forecast_total = ledger["forecast_project_cost_total"]
        selling_committed = ledger.get("committed_selling_total", 0.0)
        selling_forecast = ledger.get("forecast_selling_total", 0.0)
        selling_budget = sum(to_float(x.get("budget_amount")) for x in project_budget_rows if str(x.get("category") or "").strip().lower() in {"penjualan", "selling", "biaya penjualan", "pajak penjualan", "komisi agen"})
        projected_completion = ledger["project_cost_at_completion_ex_selling"]
        if not project_budget_rows and estimate_capital > actual_project_cost:
            fallback_remaining = max(0.0, estimate_capital - actual_project_cost)
            projected_completion = estimate_capital
        else:
            fallback_remaining = 0.0
        stage_now = payload.get("project_stage", "Settlement")
        st.markdown(f"### {p.get('name')} · {p.get('address') or 'Alamat belum diisi'}")

        # Schedule estimate is based on the saved RAB quantities. If the original
        # analysis is unavailable, fall back to renovation budget items without
        # inventing measured quantities.
        schedule_items = []
        latest_costs_for_schedule = latest.get("costs", {}) if isinstance(latest.get("costs"), dict) else {}
        schedule_items = [x for x in latest_costs_for_schedule.get("renovation_items", []) if isinstance(x, dict)]
        if not schedule_items:
            for budget_row in project_budget_rows:
                if str(budget_row.get("category") or "").strip().lower() != "renovasi":
                    continue
                row_payload = budget_row.get("payload") if isinstance(budget_row.get("payload"), dict) else parse_json(budget_row.get("payload_json"), {})
                if str(row_payload.get("baseline_key") or "").upper().find("CONTINGENCY") >= 0 or "cadangan" in str(budget_row.get("description") or "").lower():
                    continue
                schedule_items.append({"work_item": budget_row.get("description"), "quantity": row_payload.get("quantity"), "unit": row_payload.get("unit")})
        schedule_estimate = estimate_renovation_duration(schedule_items) if schedule_items else {"available": False}
        with st.expander("Estimasi durasi renovasi otomatis", expanded=False):
            if schedule_estimate.get("available"):
                dfast, dbase, dslow = st.columns(3)
                dfast.metric("Cepat", f"{schedule_estimate['calendar_days']['fast']} hari kalender")
                dbase.metric("Dasar", f"{schedule_estimate['calendar_days']['base']} hari kalender")
                dslow.metric("Konservatif", f"{schedule_estimate['calendar_days']['slow']} hari kalender")
                st.dataframe(pd.DataFrame(schedule_estimate.get("phases", [])), use_container_width=True, hide_index=True, column_config={
                    "fast_days": st.column_config.NumberColumn("Cepat (hari kerja)", format="%.1f"),
                    "base_days": st.column_config.NumberColumn("Dasar (hari kerja)", format="%.1f"),
                    "slow_days": st.column_config.NumberColumn("Konservatif (hari kerja)", format="%.1f"),
                })
                st.caption(f"Asumsi: {schedule_estimate['crew_assumption']} Kalender memakai {schedule_estimate['working_days_per_week']} hari kerja/minggu dan buffer {schedule_estimate['buffer_pct']:.0f}%. Tidak termasuk waktu tunggu material, cuaca, izin, perubahan lingkup, atau keterlambatan vendor.")
                if schedule_estimate.get("unmapped_items"):
                    st.warning(f"{schedule_estimate['unmapped_items']} item belum dikenali jenis pekerjaannya dan memakai allowance umum. Periksa kembali klasifikasi serta volumenya.")
            else:
                st.info("Durasi belum dapat dihitung karena daftar item/volume renovasi belum tersedia. Lengkapi BoQ atau rincian budget pekerjaan renovasi.")

        # User-editable target date: use initial underwriting holding estimate as a
        # suggestion only; do not activate overdue alerts until the user saves it.
        stored_target = None
        try:
            stored_target = date.fromisoformat(str(payload.get("planned_sale_date") or "")[:10])
        except (TypeError, ValueError):
            stored_target = None
        suggested_target = None
        try:
            start_for_target = date.fromisoformat(str(win.get("win_date") or "")[:10])
            planned_months = to_float((latest.get("at_limit") or {}).get("holding_months", active_estimate.get("holding_months", 0)))
            if planned_months > 0:
                suggested_target = start_for_target + timedelta(days=round(planned_months * 30.44))
        except (TypeError, ValueError):
            suggested_target = None
        target_picker_default = stored_target or suggested_target or date.today()
        with st.expander("Target waktu penjualan & pengingat", expanded=not bool(stored_target)):
            with st.form(f"planned_sale_target_form_{pid}"):
                target_enabled = st.checkbox("Aktifkan target tanggal properti terjual", value=bool(stored_target), key=f"planned_sale_enabled_{pid}")
                planned_sale_input = st.date_input("Target tanggal closing/terjual", value=target_picker_default, disabled=not target_enabled, key=f"planned_sale_date_picker_{pid}")
                if suggested_target and not stored_target:
                    st.caption(f"Saran awal dari holding pada analisis pra-lelang: {suggested_target.isoformat()}. Anda dapat mengubah tanggal ini sesuai rencana aktual.")
                save_sale_target = st.form_submit_button("Simpan target penjualan")
            if save_sale_target:
                if target_enabled:
                    payload["planned_sale_date"] = planned_sale_input.isoformat()
                    payload["planned_sale_target_source"] = "USER_CONFIRMED"
                else:
                    payload.pop("planned_sale_date", None)
                    payload.pop("planned_sale_target_source", None)
                upsert_record("PROPERTIES", "property_id", {**p, "updated_at": iso_now(), "payload": payload})
                log_event("PROPERTY", pid, "SALE_TARGET_UPDATED", {"planned_sale_date": payload.get("planned_sale_date")})
                cached_read.clear(); st.rerun()
        current_target_date = stored_target

        origin = payload.get("project_origin") or payload.get("project_onboarding", {}).get("onboarding_version")
        if origin == "PROJECT_ONBOARDING":
            st.caption("Asal data: Project Onboarding · Proyek sudah diperoleh sebelum/di luar alur analisis baru PFMS. Keputusan INCOMPLETE pada onboarding tidak berarti aset belum dimenangkan.")

        # A pre-bid analysis is an immutable historical decision snapshot. It is
        # not the active project's current cash position or a lifecycle blocker.
        baseline_meta = payload.get("opening_budget_baseline") if isinstance(payload.get("opening_budget_baseline"), dict) else {}
        baseline_rows_exist = any(
            (x.get("payload") or {}).get("entry_source") == "PRE_BID_ANALYSIS_BASELINE"
            if isinstance(x.get("payload"), dict) else parse_json(x.get("payload_json"), {}).get("entry_source") == "PRE_BID_ANALYSIS_BASELINE"
            for x in project_budget_rows
        )
        if latest and not baseline_rows_exist:
            if not project_budget_rows:
                with st.container(border=True):
                    st.markdown("**Anggaran awal dari hasil analisis pra-lelang belum dibuat**")
                    st.caption("PFMS dapat memindahkan anggaran hasil analisis ke baseline proyek aktif. Harga perolehan akan dihitung ulang memakai harga menang, bukan limit lelang. Snapshot keputusan awal tidak diubah.")
                    if st.button("Buat baseline anggaran dari analisis pra-lelang", key=f"seed_opening_budget_{pid}", type="primary"):
                        seed_result = seed_opening_budget_for_won_property(p, winning_price)
                        if seed_result.get("seeded", 0) > 0 or seed_result.get("rows"):
                            st.success(f"Baseline anggaran dibuat: {seed_result.get('seeded', 0)} item. Harga perolehan yang digunakan {idr(winning_price)}.")
                            if seed_result.get("pending_pricing_items"):
                                st.warning("Ada item RAB yang belum memiliki harga satuan: " + "; ".join(seed_result["pending_pricing_items"][:8]))
                        else:
                            st.warning(seed_result.get("reason", "Baseline belum dapat dibuat."))
                        cached_read.clear(); st.rerun()
            else:
                st.warning("Sudah ada anggaran manual/Project Onboarding. Baseline analisis tidak digabung otomatis agar tidak menggandakan biaya. Bandingkan anggaran manual dengan snapshot analisis sebelum melakukan rekonsiliasi.")

        if latest:
            with st.expander("Riwayat keputusan underwriting pra-lelang (arsip historis)", expanded=False):
                prebid_decision = latest.get("decision", {}) if isinstance(latest.get("decision"), dict) else {}
                prebid_liquidity = latest.get("liquidity", {}) if isinstance(latest.get("liquidity"), dict) else {}
                prebid_at_limit = latest.get("at_limit", {}) if isinstance(latest.get("at_limit"), dict) else {}
                prebid_cash = baseline_meta.get("pre_bid_cash_available", prebid_liquidity.get("cash_available_for_new_project"))
                st.caption(f"Analisis dibuat: {latest.get('analyzed_at', '—')} · Keputusan saat itu: {baseline_meta.get('pre_bid_decision_status') or prebid_decision.get('status') or p.get('decision_status', '—')}")
                pc1, pc2, pc3 = st.columns(3)
                pc1.metric("Kas siap investasi saat pra-lelang", idr(prebid_cash))
                pc2.metric("Kebutuhan kas pada limit saat pra-lelang", idr(prebid_at_limit.get("cash_requirement_including_reserve")))
                pc3.metric("Modal proyek pada limit awal", idr(prebid_at_limit.get("capital_before_sale")))
                st.caption(f"Anggaran baseline proyek aktif dihitung ulang memakai harga menang {idr(winning_price)} (bukan nilai limit {idr((latest.get('property') or {}).get('auction_limit', p.get('auction_limit')))}). Harga menang digunakan untuk menghitung ulang bea lelang dan BPHTB.")
                if prebid_decision.get("summary"):
                    st.write(prebid_decision["summary"])
                if prebid_decision.get("blockers"):
                    st.markdown("**Blocker yang tercatat sebelum bidding**")
                    for blocker in prebid_decision.get("blockers", []):
                        st.write(f"• {blocker}")
                st.info("Ini adalah catatan keputusan dan posisi kas pada saat sebelum lelang. Status HOLD tetap disimpan sebagai audit, tetapi tidak menghalangi pengelolaan proyek yang sudah dimenangkan. Posisi kas saat ini harus diperbarui melalui menu Investor Cashflow; jangan memakai angka pra-lelang sebagai saldo sekarang.")
        if baseline_meta:
            if baseline_meta.get("pending_pricing_items"):
                st.warning("Baseline anggaran berasal dari analisis awal tetapi masih parsial. Item tanpa harga: " + "; ".join(baseline_meta.get("pending_pricing_items", [])[:8]))
            for baseline_warning in baseline_meta.get("baseline_warnings", []):
                st.warning(baseline_warning)
            if baseline_meta.get("risk_reserves_not_budgeted"):
                reserves = baseline_meta.get("risk_reserves_not_budgeted", {})
                reserve_total = to_float(reserves.get("possession_risk_reserve")) + to_float(reserves.get("general_risk_reserve"))
                if reserve_total > 0:
                    st.caption(f"Cadangan risiko pra-lelang yang dicatat terpisah dari budget: {idr(reserve_total)}. Cadangan bukan pengeluaran aktual.")
        current_cash_profile, _current_cash_events, current_liquidity = get_cash_data()
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Total aktual dibayar", idr(ledger["actual_paid_total"]))
        k2.metric("Komitmen biaya proyek", idr(committed_total))
        k3.metric("Forecast biaya proyek tersisa", idr(forecast_total if project_budget_rows else fallback_remaining))
        completion_label = "Proyeksi modal sementara*" if baseline_meta and (not baseline_meta.get("baseline_complete", False) or baseline_meta.get("pending_pricing_items")) else "Proyeksi modal s.d. siap dijual"
        k4.metric(completion_label, idr(projected_completion), help="Aktual biaya proyek + komitmen + forecast pekerjaan tersisa; tidak termasuk biaya penjualan dan cadangan risiko yang belum terpakai. Jika baseline RAB masih memiliki harga/volume kosong, angka ini sementara dan berpotensi lebih rendah dari modal akhir.")
        if completion_label.endswith("*"):
            st.caption("*Proyeksi masih parsial karena ada item RAB awal yang belum terharga/terukur. Lengkapi baseline atau forecast di tabel anggaran sebelum memakai angka ini untuk keputusan baru.")
        st.caption(f"Harga menang/perolehan tercatat: {idr(winning_price)} · Tahap proyek: {stage_now} · Budget biaya penjualan terpisah {idr(selling_budget)} (komitmen {idr(selling_committed)}; forecast {idr(selling_forecast)}).")
        st.caption(f"Kas siap investasi portofolio saat ini: {idr(current_liquidity.get('cash_available_for_new_project'))}. Ini posisi kas terakhir yang Anda input pada Investor Cashflow, bukan angka snapshot pra-lelang. Perbarui saldo setelah pembayaran akuisisi/renovasi agar angka tetap sesuai rekening nyata; PFMS tidak mengakses rekening bank otomatis.")

        st.markdown("### 1. Posisi anggaran dan realisasi")
        project_progress_milestones = [m for m in read_table("PROJECT_MILESTONES") if str(m.get("property_id") or "") == str(pid)]
        project_progress_summary = calculate_project_work_progress(project_budget_rows, project_progress_milestones)
        if project_progress_summary.get("progress_pct") is not None:
            progress_value = max(0.0, min(100.0, float(project_progress_summary["progress_pct"])))
            coverage = project_progress_summary.get("coverage_pct", 0.0)
            st.progress(progress_value / 100.0, text=f"Progres renovasi berbobot: {progress_value:.0f}%")
            st.caption(f"Pembaruan progres tersedia untuk {project_progress_summary.get('tracked_work_items', 0)} dari {project_progress_summary.get('total_work_items', 0)} item. Data yang belum diperbarui diperlakukan 0% untuk perhitungan progres minimum; cakupan data saat ini {coverage:.0f}%.")
        else:
            st.info("Item renovasi sudah tersedia, tetapi progres fisik belum dicatat. Perbarui Status fisik pekerjaan dan persentasenya pada formulir Edit item anggaran. Sistem tidak menyimpulkan progres dari jumlah uang yang sudah dibayar.")
        if project_budget_rows:
            budget_display = pd.DataFrame(ledger["budget_lines"])
            if not budget_display.empty:
                progress_by_budget = {}
                for budget_row in project_budget_rows:
                    progress_payload = budget_payload(budget_row)
                    work_status = str(progress_payload.get("work_status") or ("Selesai" if str(budget_row.get("status") or "").lower() == "completed" else "Belum diperbarui"))
                    progress_value = progress_payload.get("work_progress_pct")
                    if progress_value in (None, "") and work_status == "Selesai":
                        progress_value = 100
                    if progress_value in (None, "") and work_status == "Belum mulai":
                        progress_value = 0
                    progress_by_budget[str(budget_row.get("budget_item_id") or "")] = f"{safe_int(progress_value)}% · {work_status}" if progress_value not in (None, "") else work_status
                if "budget_item_id" in budget_display.columns:
                    budget_display["progres_fisik"] = budget_display["budget_item_id"].astype(str).map(progress_by_budget).fillna("Belum diperbarui")
                st.dataframe(budget_display, use_container_width=True, hide_index=True, column_config={
                    "budget_amount": st.column_config.NumberColumn("Budget total", format="Rp %.0f"),
                    "actual_paid": st.column_config.NumberColumn("Sudah dibayar", format="Rp %.0f"),
                    "committed_unpaid": st.column_config.NumberColumn("Komitmen belum dibayar", format="Rp %.0f"),
                    "forecast_remaining": st.column_config.NumberColumn("Forecast tersisa", format="Rp %.0f"),
                    "expected_at_completion": st.column_config.NumberColumn("Estimasi akhir", format="Rp %.0f"),
                    "variance_at_completion": st.column_config.NumberColumn("Sisa budget / (overrun)", format="Rp %.0f"),
                })
            project_budget_total = sum(to_float(x.get("budget_amount")) for x in project_budget_rows if str(x.get("category") or "").strip().lower() not in {"penjualan", "selling", "biaya penjualan", "pajak penjualan", "komisi agen"})
            st.caption(f"Budget biaya proyek sampai siap jual: {idr(project_budget_total)} · Actual paid proyek: {idr(ledger['actual_project_cost'])} · Komitmen proyek: {idr(committed_total)} · Forecast proyek: {idr(forecast_total)}. Budget penjualan {idr(selling_budget)} dicatat terpisah.")
            budget_cta = assess_project_alerts(today=jakarta_today(), target_sale_date=current_target_date, is_sold=False, budget_total=project_budget_total, projected_completion=projected_completion)
            b1, b2, b3 = st.columns(3)
            b1.metric("Budget sampai siap jual", idr(project_budget_total))
            b2.metric("Proyeksi biaya akhir", idr(projected_completion))
            b3.metric("Sisa budget / (overrun)", idr(budget_cta.get("budget_remaining")), help="Budget dikurangi proyeksi biaya akhir. Positif berarti masih ada sisa; negatif berarti proyeksi melewati budget.")
            if budget_cta.get("budget_remaining") is not None:
                if budget_cta["budget_remaining"] < 0:
                    st.error(f"Budget terlampaui: proyeksi biaya lebih tinggi {idr(abs(budget_cta['budget_remaining']))} dari budget yang disetujui.")
                elif budget_cta.get("budget_usage_pct", 0) >= 85:
                    st.warning(f"Anggaran mendekati batas: {budget_cta['budget_usage_pct']:.1f}% sudah terpakai oleh proyeksi. Tinjau pekerjaan tambahan sebelum membuat komitmen baru.")
                elif budget_cta.get("budget_usage_pct", 0) >= 70:
                    st.info(f"Pemantauan budget: proyeksi sudah {budget_cta['budget_usage_pct']:.1f}% dari budget.")
            if ledger.get("unlinked_actual_cost", 0) > 0:
                st.warning(f"Ada {idr(ledger['unlinked_actual_cost'])} realisasi yang belum ditautkan ke item budget. Jika transaksi tersebut sebenarnya merupakan pembayaran atas pekerjaan yang sudah masuk forecast/komitmen, buka 'Koreksi transaksi yang sudah tercatat', tautkan ke item budget yang sesuai, lalu pilih sumber pembayaran yang benar. Jika memang pekerjaan tambahan di luar budget, biarkan tidak tertaut. Transaksi yang seharusnya mengurangi forecast tetapi dibiarkan tidak tertaut dapat membuat proyeksi biaya akhir terlihat terlalu tinggi.")
        elif active_estimate:
            st.info("Belum ada rincian budget/komitmen per item. Angka perkiraan sisa di atas berasal dari snapshot underwriting lama. Tambahkan budget tiap pekerjaan di bawah agar laporan Budget vs Actual lebih akurat.")
            bva = budget_actual_table(active_estimate, active_actual_rows)
            st.dataframe(bva, use_container_width=True, hide_index=True, column_config={"Anggaran": st.column_config.NumberColumn(format="Rp %.0f"), "Aktual": st.column_config.NumberColumn(format="Rp %.0f"), "Varians (Aktual - Anggaran)": st.column_config.NumberColumn(format="Rp %.0f")})
        else:
            st.warning("Belum ada budget per item. Isi anggaran dan forecast sisa pekerjaan agar total biaya sampai selesai dapat dihitung dari kondisi proyek yang sebenarnya.")

        # Sale-date reminders are independent of budget-row availability. A project
        # may have a confirmed target sale date before a detailed project budget is built.
        if current_target_date:
            sale_cta = assess_project_alerts(today=jakarta_today(), target_sale_date=current_target_date, is_sold=False, budget_total=0, projected_completion=0)
            for alert in sale_cta.get("alerts", []):
                if alert["severity"] == "critical": st.error(f"{alert['title']}. {alert['action']}")
                else: st.warning(f"{alert['title']}. {alert['action']}")
        else:
            st.caption("Pengingat keterlambatan penjualan belum aktif. Tetapkan target tanggal penjualan di bagian Target waktu penjualan & pengingat.")

        st.markdown("### 2. Perbarui progres proyek")
        with st.form("win_update_form_v110"):
            c1, c2, c3 = st.columns(3)
            with c1:
                win_price = st.number_input("Harga menang / perolehan (Rp)", min_value=0, step=1_000_000, value=safe_int(win.get("win_price", prop_data.get("auction_limit", 0))))
            with c2:
                try: win_date_default = date.fromisoformat(str(win.get("win_date") or date.today().isoformat())[:10])
                except ValueError: win_date_default = date.today()
                win_date = st.date_input("Tanggal menang / perolehan", value=win_date_default)
                win_payment_info = derive_payment_deadline(win_date=win_date.isoformat())
                st.caption(f"Informasi estimasi pelunasan 5 hari kerja: {_indonesian_date_label(win_payment_info['payment_deadline'])}. Bukan tenggat resmi; periksa pengumuman/konfirmasi KPKNL.")
            with c3:
                stage_options = PROJECT_STAGES[:-1]
                stage_index = stage_options.index(stage_now) if stage_now in stage_options else 0
                lifecycle_stage = st.selectbox("Tahap proyek saat ini", stage_options, index=stage_index)
            notes = st.text_area("Catatan progres proyek", value=str(payload.get("progress_notes") or payload.get("project_onboarding", {}).get("notes") or ""))
            progress_confirm = st.checkbox("Saya sudah memeriksa harga, tanggal dan tahap proyek yang akan disimpan.", key=f"progress_confirm_{pid}")
            upd = st.form_submit_button("Simpan progres proyek")
        if upd and not progress_confirm:
            st.warning("Centang konfirmasi setelah memastikan perubahan data proyek sudah benar.")
        if upd and progress_confirm:
            win_payment_info = derive_payment_deadline(win_date=win_date.isoformat())
            payload["win_details"] = {**win, "win_price": win_price, "win_date": win_date.isoformat(), "payment_deadline_info": win_payment_info["payment_deadline"], "payment_deadline_info_basis": win_payment_info["payment_deadline_basis"]}
            payload["project_stage"] = lifecycle_stage
            payload["progress_notes"] = notes
            upsert_record("PROPERTIES", "property_id", {**p, "updated_at": iso_now(), "lifecycle_status": "ACTIVE", "payload": payload})
            log_event("PROPERTY", pid, "STAGE_UPDATED", {"stage": lifecycle_stage})
            st.success("Tahap proyek diperbarui."); cached_read.clear(); st.rerun()

        st.markdown("### 3. Catat realisasi biaya")
        st.caption("Catat satu transaksi untuk setiap pembayaran yang benar-benar sudah keluar. Formulir ini terpisah dari tabel riwayat. Sebelum tersimpan, sistem memvalidasi saldo komitmen/forecast bila transaksi ditautkan ke item budget.")
        actual_category = st.selectbox("1. Kategori biaya", ACTUAL_CATEGORIES, key=f"actual_category_{pid}")
        actual_subcategory_options = subcategory_options(actual_category)
        actual_subcategory = st.selectbox("2. Subkategori", actual_subcategory_options, key=f"actual_subcategory_{pid}_{actual_category}")
        actual_scope_options = scope_options(actual_category, actual_subcategory)
        actual_scope_choice = st.selectbox("3. Item / lingkup biaya", actual_scope_options, key=f"actual_scope_{pid}_{actual_category}_{actual_subcategory}")
        actual_scope_custom = st.text_input("Tuliskan item/lingkup lain", key=f"actual_scope_custom_{pid}", placeholder="Contoh: 25 genteng, upah pasang kamar mandi") if actual_scope_choice == "Lainnya" else ""
        actual_scope_text = actual_scope_custom.strip() if actual_scope_choice == "Lainnya" else actual_scope_choice
        budget_choices = {"(Tidak ditautkan ke item budget)": ""}
        budget_by_id = {}
        for budget in project_budget_rows:
            if str(budget.get("status") or "Active") not in {"Cancelled", "Archived"}:
                choice_label = f"{budget.get('category')} · {budget.get('subcategory') or 'Umum'} · {budget.get('description')} · {budget.get('budget_item_id')}"
                budget_choices[choice_label] = str(budget.get("budget_item_id"))
                budget_by_id[str(budget.get("budget_item_id"))] = budget
        link_key = f"actual_budget_link_{pid}"
        source_key = f"actual_payment_source_{pid}"

        def _suggest_payment_source_for_selected_budget() -> None:
            selected_label_now = st.session_state.get(link_key, "(Tidak ditautkan ke item budget)")
            selected_id_now = budget_choices.get(selected_label_now, "")
            selected_budget_now = budget_by_id.get(selected_id_now, {})
            if to_float(selected_budget_now.get("forecast_remaining")) > 0:
                st.session_state[source_key] = "Pembayaran dari forecast"
            elif to_float(selected_budget_now.get("committed_unpaid")) > 0:
                st.session_state[source_key] = "Pembayaran atas komitmen"
            else:
                st.session_state[source_key] = "Pengeluaran di luar budget"

        if link_key not in st.session_state:
            st.session_state[link_key] = "(Tidak ditautkan ke item budget)"
        if source_key not in st.session_state:
            st.session_state[source_key] = "Pengeluaran di luar budget"
        linked_budget_label = st.selectbox("Tautkan pembayaran ke item anggaran (opsional)", list(budget_choices.keys()), key=link_key, on_change=_suggest_payment_source_for_selected_budget)
        payment_source = st.selectbox("Pembayaran ini mengurangi", ["Pengeluaran di luar budget", "Pembayaran atas komitmen", "Pembayaran dari forecast"], key=source_key, help="Jika Anda memilih item anggaran, sistem otomatis menyarankan pengurangan forecast atau komitmen yang masih tersedia. Periksa kembali sebelum menyimpan.")
        with st.form(f"actual_cost_form_v111_{pid}"):
            a1, a2 = st.columns(2)
            with a1:
                txdate = st.date_input("Tanggal pembayaran", value=date.today(), key=f"actual_txdate_{pid}")
                amount = st.number_input("Nominal yang sudah dibayar (Rp)", min_value=0, step=500_000, key=f"actual_amount_{pid}")
                vendor = st.text_input("Penerima / vendor", placeholder="Nama toko, tukang, kontraktor, instansi", key=f"actual_vendor_{pid}")
            with a2:
                payment_method = st.selectbox("Metode pembayaran", ["Transfer", "Tunai", "QRIS", "Debit/kartu", "Lainnya"], key=f"actual_payment_method_{pid}")
                receipt = st.text_input("URL bukti pembayaran (opsional)", key=f"actual_receipt_{pid}")
            payment_note = st.text_area("Catatan tambahan (opsional)", height=68, key=f"actual_payment_note_{pid}")
            confirm_payment = st.checkbox("Saya sudah memeriksa tanggal, kategori, nominal, dan penerima pembayaran.", key=f"confirm_payment_{pid}")
            addcost = st.form_submit_button("Simpan pembayaran", type="primary", use_container_width=True)
        if addcost:
            linked_budget_id = budget_choices[linked_budget_label]
            new_transaction = {
                "actual_id": new_id("ACT"), "property_id": pid,
                "transaction_date": txdate.isoformat(), "category": actual_category,
                "amount": amount, "description": actual_scope_text + (f" — {payment_note.strip()}" if payment_note.strip() else ""),
                "receipt_url": receipt, "created_at": iso_now(), "budget_item_id": linked_budget_id,
                "subcategory": actual_subcategory, "vendor": vendor, "payment_method": payment_method,
                "details_json": {"entry_source": "ACTIVE_PROPERTY_LEDGER", "payment_source": payment_source, "item_scope": actual_scope_text, "additional_note": payment_note.strip()},
            }
            if not confirm_payment:
                st.warning("Centang konfirmasi setelah memeriksa data pembayaran.")
            elif amount <= 0:
                st.warning("Nominal pembayaran harus lebih dari nol.")
            elif not actual_scope_text:
                st.warning("Item/lingkup biaya perlu diisi agar riwayat mudah ditelusuri.")
            elif payment_source != "Pengeluaran di luar budget" and not linked_budget_id:
                st.warning("Pilih item anggaran jika pembayaran akan mengurangi komitmen atau forecast.")
            else:
                reconciled_budgets, allocation_error = reconcile_budget_payment_change(project_budget_rows, None, new_transaction)
                if allocation_error:
                    st.error(allocation_error)
                else:
                    try:
                        append_record("COST_ACTUALS", new_transaction)
                        for updated_budget in reconciled_budgets:
                            original_budget = next((b for b in project_budget_rows if b.get("budget_item_id") == updated_budget.get("budget_item_id")), None)
                            if original_budget and (to_float(original_budget.get("committed_unpaid")) != to_float(updated_budget.get("committed_unpaid")) or to_float(original_budget.get("forecast_remaining")) != to_float(updated_budget.get("forecast_remaining"))):
                                upsert_record("PROJECT_BUDGETS", "budget_item_id", {**updated_budget, "updated_at": iso_now()})
                        log_event("COST_ACTUAL", new_transaction["actual_id"], "ADDED", {"property_id": pid, "amount": amount, "category": actual_category, "budget_item_id": linked_budget_id, "payment_source": payment_source})
                        for field_key in [f"actual_txdate_{pid}", f"actual_amount_{pid}", f"actual_vendor_{pid}", f"actual_budget_link_{pid}", f"actual_payment_source_{pid}", f"actual_payment_method_{pid}", f"actual_receipt_{pid}", f"actual_payment_note_{pid}", f"confirm_payment_{pid}", f"actual_scope_custom_{pid}"]:
                            st.session_state.pop(field_key, None)
                        st.success("Pembayaran berhasil dicatat. Formulir dikosongkan untuk transaksi berikutnya.")
                        cached_read.clear(); st.rerun()
                    except Exception as exc:
                        st.error(f"Penyimpanan pembayaran/budget belum lengkap. Periksa riwayat transaksi dan item budget sebelum mencoba ulang. Detail: {exc}")

        st.markdown("### 4. Riwayat pembayaran proyek")
        if active_actual_rows:
            actual_display = pd.DataFrame(active_actual_rows)
            display_cols = [c for c in ["transaction_date", "category", "subcategory", "description", "vendor", "amount", "payment_method", "receipt_url", "budget_item_id"] if c in actual_display.columns]
            st.dataframe(actual_display[display_cols], use_container_width=True, hide_index=True, column_config={"amount": st.column_config.NumberColumn("Jumlah dibayar", format="Rp %.0f")})
            transaction_options = {
                f"{x.get('transaction_date','—')} · {x.get('category','Lainnya')} · {x.get('description','')} · {idr(x.get('amount'))} · {x.get('actual_id')}": x
                for x in active_actual_rows
            }
            with st.expander("Koreksi transaksi yang sudah tercatat", expanded=False):
                selected_transaction_label = st.selectbox("Pilih transaksi yang akan dikoreksi", list(transaction_options.keys()), key=f"edit_actual_select_{pid}")
                selected_transaction = transaction_options[selected_transaction_label]
                edit_flag_key = f"show_edit_actual_{pid}"
                if st.button("Edit transaksi terpilih", key=f"open_edit_actual_{pid}"):
                    st.session_state[edit_flag_key] = True
                if st.session_state.get(edit_flag_key, False):
                    txid = str(selected_transaction.get("actual_id") or "legacy")
                    tx_details = parse_json(selected_transaction.get("details_json"), {})
                    prior_category = str(selected_transaction.get("category") or "Lainnya")
                    edit_categories = list(ACTUAL_CATEGORIES)
                    if prior_category not in edit_categories: edit_categories.append(prior_category)
                    edit_subcats = subcategory_options(prior_category)
                    prior_subcat = str(selected_transaction.get("subcategory") or "")
                    if prior_subcat and prior_subcat not in edit_subcats: edit_subcats.append(prior_subcat)
                    with st.form(f"edit_actual_form_{pid}_{txid}"):
                        st.caption(f"Transaksi: {txid}. Koreksi akan memperbarui transaksi yang sama dan mencatat perubahan di audit history.")
                        ec1, ec2 = st.columns(2)
                        with ec1:
                            edit_tx_date = st.date_input("Tanggal pembayaran", value=as_date(selected_transaction.get("transaction_date")), key=f"edit_tx_date_{pid}_{txid}")
                            edit_amount = st.number_input("Nominal pembayaran (Rp)", min_value=0, step=500_000, value=safe_int(selected_transaction.get("amount")), key=f"edit_amount_{pid}_{txid}")
                            edit_vendor = st.text_input("Penerima / vendor", value=str(selected_transaction.get("vendor") or ""), key=f"edit_vendor_{pid}_{txid}")
                            edit_category = st.selectbox("Kategori", edit_categories, index=edit_categories.index(prior_category), key=f"edit_category_{pid}_{txid}")
                            edit_subcat_options = subcategory_options(edit_category)
                            if prior_subcat and prior_subcat not in edit_subcat_options: edit_subcat_options.append(prior_subcat)
                            edit_subcategory = st.selectbox("Subkategori", edit_subcat_options, index=edit_subcat_options.index(prior_subcat) if prior_subcat in edit_subcat_options else 0, key=f"edit_subcategory_{pid}_{txid}_{edit_category}")
                        with ec2:
                            existing_budget_id = str(selected_transaction.get("budget_item_id") or "")
                            edit_budget_choices = dict(budget_choices)
                            if existing_budget_id and existing_budget_id not in edit_budget_choices.values():
                                edit_budget_choices[f"(Item budget lama) · {existing_budget_id}"] = existing_budget_id
                            current_budget_label = next((k for k, v in edit_budget_choices.items() if v == existing_budget_id), list(edit_budget_choices.keys())[0])
                            edit_budget_label = st.selectbox("Item anggaran", list(edit_budget_choices.keys()), index=list(edit_budget_choices.keys()).index(current_budget_label), key=f"edit_budget_link_{pid}_{txid}")
                            old_source = str(tx_details.get("payment_source") or "Pengeluaran di luar budget")
                            edit_source_options = ["Pengeluaran di luar budget", "Pembayaran atas komitmen", "Pembayaran dari forecast"]
                            if old_source not in edit_source_options: old_source = edit_source_options[0]
                            edit_payment_source = st.selectbox("Mengurangi saldo", edit_source_options, index=edit_source_options.index(old_source), key=f"edit_payment_source_{pid}_{txid}")
                            methods = ["Transfer", "Tunai", "QRIS", "Debit/kartu", "Lainnya"]
                            old_method = str(selected_transaction.get("payment_method") or "Transfer")
                            if old_method not in methods: old_method = "Lainnya"
                            edit_method = st.selectbox("Metode pembayaran", methods, index=methods.index(old_method), key=f"edit_payment_method_{pid}_{txid}")
                            edit_receipt = st.text_input("URL bukti pembayaran", value=str(selected_transaction.get("receipt_url") or ""), key=f"edit_receipt_{pid}_{txid}")
                        edit_item_scope = st.text_input("Item / lingkup biaya", value=str(tx_details.get("item_scope") or selected_transaction.get("description") or ""), key=f"edit_scope_{pid}_{txid}")
                        edit_note = st.text_area("Catatan tambahan", value=str(tx_details.get("additional_note") or ""), key=f"edit_note_{pid}_{txid}")
                        edit_confirm = st.checkbox("Saya yakin koreksi data transaksi ini sudah benar.", key=f"edit_confirm_{pid}_{txid}")
                        save_transaction_edit = st.form_submit_button("Simpan koreksi transaksi")
                    if save_transaction_edit:
                        new_budget_id = edit_budget_choices[edit_budget_label]
                        updated_transaction = {
                            **selected_transaction, "transaction_date": edit_tx_date.isoformat(), "category": edit_category,
                            "subcategory": edit_subcategory, "amount": edit_amount, "vendor": edit_vendor,
                            "receipt_url": edit_receipt, "payment_method": edit_method,
                            "budget_item_id": new_budget_id,
                            "description": edit_item_scope.strip() + (f" — {edit_note.strip()}" if edit_note.strip() else ""),
                            "details_json": {"entry_source": tx_details.get("entry_source", "ACTIVE_PROPERTY_LEDGER"), "payment_source": edit_payment_source, "item_scope": edit_item_scope.strip(), "additional_note": edit_note.strip()},
                            "updated_at": iso_now(),
                        }
                        if not edit_confirm:
                            st.warning("Centang konfirmasi setelah memeriksa seluruh perubahan.")
                        elif edit_amount <= 0 or not edit_item_scope.strip():
                            st.warning("Nominal harus lebih dari nol dan item/lingkup tidak boleh kosong.")
                        elif edit_payment_source != "Pengeluaran di luar budget" and not new_budget_id:
                            st.warning("Pilih item budget jika pembayaran akan mengurangi komitmen atau forecast.")
                        else:
                            updated_budgets, reconcile_error = reconcile_budget_payment_change(project_budget_rows, selected_transaction, updated_transaction)
                            if reconcile_error:
                                st.error(reconcile_error)
                            else:
                                before = {k: selected_transaction.get(k) for k in ["transaction_date", "category", "subcategory", "description", "amount", "vendor", "budget_item_id", "payment_method"]}
                                upsert_record("COST_ACTUALS", "actual_id", updated_transaction)
                                for updated_budget in updated_budgets:
                                    original_budget = next((b for b in project_budget_rows if b.get("budget_item_id") == updated_budget.get("budget_item_id")), None)
                                    if original_budget and (to_float(original_budget.get("committed_unpaid")) != to_float(updated_budget.get("committed_unpaid")) or to_float(original_budget.get("forecast_remaining")) != to_float(updated_budget.get("forecast_remaining"))):
                                        upsert_record("PROJECT_BUDGETS", "budget_item_id", {**updated_budget, "updated_at": iso_now()})
                                after = {k: updated_transaction.get(k) for k in before}
                                log_event("COST_ACTUAL", txid, "CORRECTED", {"property_id": pid, "before": before, "after": after})
                                st.session_state[edit_flag_key] = False
                                st.success("Transaksi diperbarui. Riwayat perubahan tersimpan di Database & Riwayat.")
                                cached_read.clear(); st.rerun()
                    if st.button("Tutup mode edit", key=f"close_edit_actual_{pid}"):
                        st.session_state[edit_flag_key] = False
                        st.rerun()
        else:
            st.info("Belum ada transaksi pembayaran proyek.")

        st.markdown("### 4. Anggaran, komitmen, dan forecast pekerjaan")
        st.caption("Progres fisik tiap pekerjaan dapat diperbarui pada formulir edit item anggaran. Persentase proyek dihitung berbobot estimasi hari kerja per item; pembayaran tidak dianggap bukti pekerjaan selesai. Item yang belum diperbarui ditampilkan sebagai cakupan data yang belum lengkap.")
        st.caption("Tabel berikut hanya untuk melihat data. Untuk menambah atau mengubah angka, gunakan formulir di bawah. Budget adalah batas/rencana biaya; komitmen adalah kewajiban yang sudah disepakati; forecast adalah biaya tersisa yang belum dikomitmen.")
        if project_budget_rows:
            budget_display = pd.DataFrame(ledger["budget_lines"])
            if not budget_display.empty:
                progress_by_budget = {}
                for budget_row in project_budget_rows:
                    progress_payload = budget_payload(budget_row)
                    work_status = str(progress_payload.get("work_status") or ("Selesai" if str(budget_row.get("status") or "").lower() == "completed" else "Belum diperbarui"))
                    progress_value = progress_payload.get("work_progress_pct")
                    if progress_value in (None, "") and work_status == "Selesai":
                        progress_value = 100
                    if progress_value in (None, "") and work_status == "Belum mulai":
                        progress_value = 0
                    progress_by_budget[str(budget_row.get("budget_item_id") or "")] = f"{safe_int(progress_value)}% · {work_status}" if progress_value not in (None, "") else work_status
                if "budget_item_id" in budget_display.columns:
                    budget_display["progres_fisik"] = budget_display["budget_item_id"].astype(str).map(progress_by_budget).fillna("Belum diperbarui")
                st.dataframe(budget_display, use_container_width=True, hide_index=True, column_config={
                    "budget_amount": st.column_config.NumberColumn("Anggaran", format="Rp %.0f"),
                    "actual_paid": st.column_config.NumberColumn("Sudah dibayar", format="Rp %.0f"),
                    "committed_unpaid": st.column_config.NumberColumn("Komitmen belum dibayar", format="Rp %.0f"),
                    "forecast_remaining": st.column_config.NumberColumn("Forecast tersisa", format="Rp %.0f"),
                    "expected_at_completion": st.column_config.NumberColumn("Estimasi total item", format="Rp %.0f"),
                    "variance_at_completion": st.column_config.NumberColumn("Selisih vs anggaran", format="Rp %.0f"),
                })
            st.caption(f"Total anggaran: {idr(ledger['budget_total'])} · Aktual: {idr(ledger['actual_paid_total'])} · Komitmen: {idr(committed_total)} · Forecast: {idr(forecast_total)}")
            with st.expander("Edit item anggaran yang sudah ada", expanded=False):
                budget_edit_options = {f"{b.get('category')} · {b.get('subcategory') or 'Umum'} · {b.get('description')} · {b.get('budget_item_id')}": b for b in project_budget_rows if str(b.get("status") or "Active") not in {"Cancelled", "Archived"}}
                if budget_edit_options:
                    selected_budget_label = st.selectbox("Pilih item anggaran untuk diperbarui", list(budget_edit_options.keys()), key=f"budget_edit_select_{pid}")
                    selected_budget = budget_edit_options[selected_budget_label]
                    current_budget_category = str(selected_budget.get("category") or "Lainnya")
                    edit_budget_category = st.selectbox("Kategori item terpilih", BUDGET_CATEGORIES, index=BUDGET_CATEGORIES.index(current_budget_category) if current_budget_category in BUDGET_CATEGORIES else len(BUDGET_CATEGORIES)-1, key=f"budget_edit_category_{pid}_{selected_budget.get('budget_item_id')}")
                    edit_subcategory_options = subcategory_options(edit_budget_category)
                    current_budget_subcategory = str(selected_budget.get("subcategory") or edit_subcategory_options[0])
                    edit_budget_subcategory = st.selectbox("Subkategori item terpilih", edit_subcategory_options, index=edit_subcategory_options.index(current_budget_subcategory) if current_budget_subcategory in edit_subcategory_options else 0, key=f"budget_edit_subcategory_{pid}_{selected_budget.get('budget_item_id')}_{edit_budget_category}")
                    try:
                        due_default = date.fromisoformat(str(selected_budget.get("due_date") or date.today().isoformat())[:10])
                        has_due_default = bool(selected_budget.get("due_date"))
                    except ValueError:
                        due_default = date.today(); has_due_default = False
                    with st.form(f"budget_edit_form_{pid}_{selected_budget.get('budget_item_id')}"):
                        st.caption(f"Memperbarui: {selected_budget.get('description')} · {selected_budget.get('budget_item_id')}")
                        edit_budget_description = st.text_input("Nama item / lingkup biaya", value=str(selected_budget.get("description") or ""))
                        e1, e2 = st.columns(2)
                        with e1:
                            edit_budget_amount = st.number_input("Anggaran total item (Rp)", min_value=0, step=500_000, value=safe_int(selected_budget.get("budget_amount")))
                            edit_committed = st.number_input("Komitmen belum dibayar (Rp)", min_value=0, step=500_000, value=safe_int(selected_budget.get("committed_unpaid")))
                            edit_forecast = st.number_input("Forecast belum dikomitmen (Rp)", min_value=0, step=500_000, value=safe_int(selected_budget.get("forecast_remaining")))
                        with e2:
                            edit_vendor = st.text_input("Vendor / kontraktor", value=str(selected_budget.get("vendor") or ""))
                            edit_has_due = st.checkbox("Ada tanggal jatuh tempo", value=has_due_default)
                            edit_due_date = st.date_input("Tanggal jatuh tempo", value=due_default, disabled=not edit_has_due)
                            edit_status = st.selectbox("Status anggaran", ["Active", "Completed", "Archived", "Cancelled"], index=["Active", "Completed", "Archived", "Cancelled"].index(selected_budget.get("status", "Active")) if selected_budget.get("status", "Active") in ["Active", "Completed", "Archived", "Cancelled"] else 0)
                            selected_budget_payload = budget_payload(selected_budget)
                            saved_work_status = str(selected_budget_payload.get("work_status") or ("Selesai" if str(selected_budget.get("status") or "").lower() == "completed" else "Belum diperbarui"))
                            work_status_options = ["Belum diperbarui", "Belum mulai", "Berjalan", "Selesai"]
                            if saved_work_status not in work_status_options:
                                saved_work_status = "Belum diperbarui"
                            edit_work_status = st.selectbox(
                                "Status fisik pekerjaan",
                                work_status_options,
                                index=work_status_options.index(saved_work_status),
                                key=f"work_status_{pid}_{selected_budget.get('budget_item_id')}",
                                help="Status fisik terpisah dari status pembayaran/anggaran. Pembayaran tidak otomatis dianggap pekerjaan selesai.",
                            )
                            saved_work_pct = max(0, min(100, safe_int(selected_budget_payload.get("work_progress_pct"), 0)))
                            if edit_work_status == "Berjalan":
                                edit_work_progress_pct = st.slider(
                                    "Progres fisik item (%)", 0, 100, saved_work_pct,
                                    key=f"work_progress_{pid}_{selected_budget.get('budget_item_id')}",
                                )
                            elif edit_work_status == "Selesai":
                                edit_work_progress_pct = 100
                                st.caption("Progres fisik otomatis 100% untuk item berstatus Selesai.")
                            elif edit_work_status == "Belum mulai":
                                edit_work_progress_pct = 0
                            else:
                                edit_work_progress_pct = None
                        edit_budget_confirm = st.checkbox("Saya yakin perubahan item anggaran ini sudah benar.", key=f"budget_edit_confirm_{pid}_{selected_budget.get('budget_item_id')}")
                        save_budget_edit = st.form_submit_button("Simpan perubahan item anggaran")
                    if save_budget_edit and not edit_budget_confirm:
                        st.warning("Centang konfirmasi setelah memeriksa perubahan anggaran.")
                    elif save_budget_edit:
                        updated_payload = dict(selected_budget_payload)
                        if edit_work_status == "Belum diperbarui":
                            updated_payload.pop("work_status", None)
                            updated_payload.pop("work_progress_pct", None)
                        else:
                            updated_payload["work_status"] = edit_work_status
                            updated_payload["work_progress_pct"] = edit_work_progress_pct
                        updated_budget = {**selected_budget, "category": edit_budget_category, "subcategory": edit_budget_subcategory, "description": edit_budget_description.strip(), "budget_amount": edit_budget_amount, "committed_unpaid": edit_committed, "forecast_remaining": edit_forecast, "vendor": edit_vendor, "due_date": edit_due_date.isoformat() if edit_has_due else "", "status": edit_status, "payload": updated_payload, "updated_at": iso_now()}
                        before = {k: selected_budget.get(k) for k in ["category", "subcategory", "description", "budget_amount", "committed_unpaid", "forecast_remaining", "vendor", "due_date", "status"]}
                        before["work_status"] = selected_budget_payload.get("work_status")
                        before["work_progress_pct"] = selected_budget_payload.get("work_progress_pct")
                        upsert_record("PROJECT_BUDGETS", "budget_item_id", updated_budget)
                        after = {k: updated_budget.get(k) for k in before if k in updated_budget}
                        after["work_status"] = updated_payload.get("work_status")
                        after["work_progress_pct"] = updated_payload.get("work_progress_pct")
                        log_event("PROJECT_BUDGET", selected_budget.get("budget_item_id"), "UPDATED", {"property_id": pid, "before": before, "after": after})
                        st.success("Item anggaran berhasil diperbarui."); cached_read.clear(); st.rerun()
        else:
            st.info("Belum ada item anggaran. Tambahkan budget per lingkup agar PFMS dapat menghitung sisa kebutuhan proyek secara lebih akurat.")

        with st.expander("Tambah item anggaran / komitmen / forecast", expanded=False):
            budget_category = st.selectbox("1. Kategori anggaran", BUDGET_CATEGORIES, key=f"budget_new_category_{pid}")
            budget_subcategory_options = subcategory_options(budget_category)
            budget_subcategory = st.selectbox("2. Subkategori", budget_subcategory_options, key=f"budget_new_subcategory_{pid}_{budget_category}")
            budget_scope_options = scope_options(budget_category, budget_subcategory)
            budget_scope_choice = st.selectbox("3. Item / lingkup anggaran", budget_scope_options, key=f"budget_new_scope_{pid}_{budget_category}_{budget_subcategory}")
            budget_scope_custom = st.text_input("Tuliskan item/lingkup lain", key=f"budget_new_scope_custom_{pid}", placeholder="Contoh: penggantian seluruh genteng dan nok") if budget_scope_choice == "Lainnya" else ""
            budget_scope_text = budget_scope_custom.strip() if budget_scope_choice == "Lainnya" else budget_scope_choice
            with st.form(f"project_budget_add_form_{pid}"):
                b1, b2 = st.columns(2)
                with b1:
                    budget_amount = st.number_input("Anggaran total item (Rp)", min_value=0, step=500_000, key=f"budget_amount_{pid}")
                    committed_unpaid = st.number_input("Komitmen yang sudah disepakati, belum dibayar (Rp)", min_value=0, step=500_000, key=f"budget_commit_{pid}")
                    forecast_remaining = st.number_input("Perkiraan biaya tersisa yang belum dikomitmen (Rp)", min_value=0, step=500_000, key=f"budget_forecast_{pid}")
                with b2:
                    budget_vendor = st.text_input("Vendor / kontraktor (opsional)", key=f"budget_vendor_{pid}")
                    budget_has_due = st.checkbox("Ada tanggal jatuh tempo", key=f"budget_has_due_{pid}")
                    budget_due_date = st.date_input("Tanggal jatuh tempo", value=date.today(), disabled=not budget_has_due, key=f"budget_due_{pid}")
                budget_confirm = st.checkbox("Saya sudah memeriksa anggaran, komitmen dan forecast yang akan disimpan.", key=f"budget_confirm_{pid}")
                add_budget = st.form_submit_button("Tambah item anggaran", type="primary", use_container_width=True)
            if add_budget:
                if not budget_confirm:
                    st.warning("Centang konfirmasi setelah memeriksa seluruh angka.")
                elif not budget_scope_text:
                    st.warning("Item/lingkup anggaran wajib dipilih atau ditulis.")
                elif budget_amount <= 0 and committed_unpaid <= 0 and forecast_remaining <= 0:
                    st.warning("Isi minimal salah satu: anggaran, komitmen, atau forecast.")
                else:
                    budget_rec = {
                        "budget_item_id": new_id("BUD"), "property_id": pid,
                        "category": budget_category, "subcategory": budget_subcategory,
                        "description": budget_scope_text, "budget_amount": budget_amount,
                        "committed_unpaid": committed_unpaid, "forecast_remaining": forecast_remaining,
                        "due_date": budget_due_date.isoformat() if budget_has_due else "", "vendor": budget_vendor, "status": "Active",
                        "updated_at": iso_now(), "payload": {"entry_source": "ACTIVE_PROPERTY_BUDGET", "item_scope": budget_scope_text},
                    }
                    upsert_record("PROJECT_BUDGETS", "budget_item_id", budget_rec)
                    log_event("PROJECT_BUDGET", budget_rec["budget_item_id"], "ADDED", {"property_id": pid, "category": budget_category, "subcategory": budget_subcategory, "item_scope": budget_scope_text})
                    for field_key in [f"budget_scope_custom_{pid}", f"budget_amount_{pid}", f"budget_commit_{pid}", f"budget_forecast_{pid}", f"budget_vendor_{pid}", f"budget_has_due_{pid}", f"budget_due_{pid}", f"budget_confirm_{pid}"]:
                        st.session_state.pop(field_key, None)
                    st.success("Item anggaran berhasil ditambahkan. Formulir dikosongkan untuk item berikutnya.")
                    cached_read.clear(); st.rerun()

        st.markdown("### 6. Milestone proyek")
        milestones = [m for m in read_table("PROJECT_MILESTONES") if m.get("property_id") == pid]
        if milestones: st.dataframe(pd.DataFrame(milestones), use_container_width=True, hide_index=True)
        with st.form(f"milestone_form_v111_{pid}"):
            m1, m2 = st.columns(2)
            with m1:
                milestone_stage = st.selectbox("Tahap milestone", PROJECT_STAGES)
                has_planned = st.checkbox("Tanggal rencana tersedia", key=f"milestone_has_planned_{pid}")
                milestone_planned_value = st.date_input("Tanggal rencana", value=date.today(), disabled=not has_planned, key=f"milestone_planned_{pid}")
            with m2:
                milestone_status = st.selectbox("Status milestone", ["Not Started", "In Progress", "Completed", "Delayed"])
                has_actual = st.checkbox("Tanggal aktual tersedia", key=f"milestone_has_actual_{pid}")
                milestone_actual_value = st.date_input("Tanggal aktual", value=date.today(), disabled=not has_actual, key=f"milestone_actual_{pid}")
            milestone_note = st.text_input("Catatan milestone", key=f"milestone_note_{pid}")
            milestone_confirm = st.checkbox("Saya sudah memeriksa tahap dan tanggal milestone.", key=f"milestone_confirm_{pid}")
            save_milestone = st.form_submit_button("Simpan milestone")
        if save_milestone and not milestone_confirm:
            st.warning("Centang konfirmasi setelah memeriksa milestone.")
        if save_milestone and milestone_confirm:
            milestone_planned = milestone_planned_value.isoformat() if has_planned else ""
            milestone_actual = milestone_actual_value.isoformat() if has_actual else ""
            rec = {"milestone_id": new_id("MIL"), "property_id": pid, "stage": milestone_stage, "status": milestone_status, "planned_date": milestone_planned, "actual_date": milestone_actual, "notes": milestone_note, "updated_at": iso_now()}
            if repo: repo.save_milestone(rec); cached_read.clear()
            else:
                milestones_local = st.session_state.local_db.setdefault("PROJECT_MILESTONES", [])
                match = next((i for i, old in enumerate(milestones_local) if str(old.get("property_id")) == str(pid) and str(old.get("stage")) == str(milestone_stage)), None)
                if match is None: milestones_local.append(rec)
                else: milestones_local[match] = {**milestones_local[match], **rec}
            payload["project_stage"] = milestone_stage
            upsert_record("PROPERTIES", "property_id", {**p, "updated_at": iso_now(), "payload": payload, "lifecycle_status": "ACTIVE"})
            log_event("PROJECT_MILESTONE", rec["milestone_id"], "SAVED", {"property_id": pid, "stage": milestone_stage, "status": milestone_status})
            for field_key in [f"milestone_has_planned_{pid}", f"milestone_planned_{pid}", f"milestone_has_actual_{pid}", f"milestone_actual_{pid}", f"milestone_note_{pid}", f"milestone_confirm_{pid}"]:
                st.session_state.pop(field_key, None)
            st.success("Milestone tersimpan. Formulir dikosongkan untuk milestone berikutnya."); st.rerun()

        st.markdown("### 7. Penjualan / closing")
        with st.form("closing_form_v109"):
            c1, c2, c3 = st.columns(3)
            with c1:
                sold_date = st.date_input("Tanggal closing", value=date.today())
                listing_start = st.date_input("Tanggal mulai listing", value=date.today())
            with c2:
                closing_price = st.number_input("Harga closing (Rp)", min_value=0, step=1_000_000)
                selling_actual = st.number_input("Biaya penjualan aktual (Rp)", min_value=0, step=250_000)
            with c3:
                total_months = st.number_input("Total holding aktual (bulan)", min_value=0.0, step=0.5)
                actual_costs_confirmed = st.checkbox("Saya memastikan seluruh biaya aktual proyek sudah dicatat.")
            closing_notes = st.text_input("Catatan closing")
            closing_confirm = st.checkbox("Saya yakin ingin menandai properti ini SOLD / CLOSED.")
            close = st.form_submit_button("Tandai SOLD / CLOSED")
        if close:
            if closing_price <= 0: st.error("Harga closing wajib diisi.")
            elif not actual_costs_confirmed: st.error("Konfirmasi kelengkapan biaya aktual diperlukan agar profit dan ROI closing tidak menyesatkan.")
            elif not closing_confirm: st.error("Centang konfirmasi sebelum mengubah lifecycle menjadi SOLD.")
            else:
                closing = {"property_id": pid, "sold_date": sold_date.isoformat(), "listing_start_date": listing_start.isoformat(), "closing_price": closing_price, "selling_cost_actual": selling_actual, "total_holding_months": total_months, "notes": closing_notes, "updated_at": iso_now(), "payload": {"closing_price": closing_price}}
                upsert_record("SALES_CLOSING", "property_id", closing)
                payload["project_stage"] = "Sold / Closed"
                upsert_record("PROPERTIES", "property_id", {**p, "updated_at": iso_now(), "lifecycle_status": "SOLD", "decision_status": p.get("decision_status", "GO"), "payload": payload})
                log_event("PROPERTY", pid, "SOLD", closing); st.success("Properti masuk Proyek Selesai."); st.rerun()

# ============================ PAGE 6: CLOSED ===============================
elif page == "Closed Projects & Track Record":
    st.markdown("<div class='hero'><h1>Proyek Selesai & Hasil Investasi</h1><p>Evaluasi harga jual, biaya aktual, laba, dan ROI yang benar-benar terealisasi.</p></div>", unsafe_allow_html=True)
    sold = [p for p in list_properties() if p.get("lifecycle_status") == "SOLD"]
    if not sold: st.info("Belum ada aset berstatus SOLD.")
    else:
        summaries = []
        for p in sold:
            close = next((x for x in read_table("SALES_CLOSING") if x.get("property_id") == p.get("property_id")), {})
            costs = [x for x in read_table("COST_ACTUALS") if x.get("property_id") == p.get("property_id")]
            summary = actual_project_summary(costs, close)
            summaries.append({"Property ID": p.get("property_id"), "Objek": p.get("name"), "Lokasi": p.get("address"), "Tanggal Sold": close.get("sold_date"), "Harga Closing": summary["closing_price"], "Modal Pra-Penjualan Aktual": summary["total_actual_cost"], "Total Biaya All-in Aktual": summary["total_actual_cost_including_selling"], "Profit Aktual": summary["net_profit_actual"], "ROI Aktual All-in (%)": summary["roi_actual_pct"], "ROI Tahunan Ekuivalen Aktual (%)": summary["annualized_roi_actual_pct"], "XIRR Aktual (%)": summary["xirr_actual_pct"], "Status XIRR": summary["xirr_status"], "Holding (bulan)": summary["total_holding_months"]})
        df = pd.DataFrame(summaries)
        st.dataframe(df, use_container_width=True, hide_index=True, column_config={"Harga Closing": st.column_config.NumberColumn(format="Rp %.0f"), "Modal Pra-Penjualan Aktual": st.column_config.NumberColumn(format="Rp %.0f"), "Total Biaya All-in Aktual": st.column_config.NumberColumn(format="Rp %.0f"), "Profit Aktual": st.column_config.NumberColumn(format="Rp %.0f"), "ROI Aktual All-in (%)": st.column_config.NumberColumn(format="%.1f%%"), "ROI Tahunan Ekuivalen Aktual (%)": st.column_config.NumberColumn(format="%.1f%%"), "XIRR Aktual (%)": st.column_config.NumberColumn(format="%.1f%%")})
        total_profit = sum(to_float(x.get("Profit Aktual")) for x in summaries)
        k1,k2,k3 = st.columns(3); k1.metric("Total aset terjual", len(sold)); k2.metric("Total profit aktual", idr(total_profit)); k3.metric("Rata-rata ROI aktual", pct(df["ROI Aktual All-in (%)"].dropna().mean() if df["ROI Aktual All-in (%)"].notna().any() else None))
        selected = st.selectbox("Pilih proyek untuk melihat rincian biaya", [x.get("property_id") for x in sold])
        row = next(p for p in sold if p.get("property_id") == selected); costs = [x for x in read_table("COST_ACTUALS") if x.get("property_id") == selected]
        close = next((x for x in read_table("SALES_CLOSING") if x.get("property_id") == selected), {})
        st.markdown(f"### {row.get('name')} · {row.get('address')}")
        if costs: st.dataframe(pd.DataFrame(costs), use_container_width=True, hide_index=True)
        st.markdown("### Budget vs actual final")
        sold_payload = record_payload(row); sold_latest = sold_payload.get("latest_analysis") or {}; sold_win = sold_payload.get("win_details", {})
        sold_inputs = sold_latest.get("calculation_inputs") or {"property":sold_latest.get("property",{}),"survey":sold_latest.get("survey",{}),"costs":sold_latest.get("costs",{}),"rules":sold_latest.get("rules",{})}
        sold_bid = to_float(sold_win.get("win_price"), to_float(row.get("auction_limit")))
        sold_arv = to_float((sold_latest.get("market") or {}).get("conservative_exit"))
        sold_estimate = calculate_project(sold_bid, sold_arv, sold_inputs) if sold_bid > 0 and sold_arv > 0 else {}
        sold_bva = budget_actual_table(sold_estimate, costs)
        st.dataframe(sold_bva, use_container_width=True, hide_index=True, column_config={"Anggaran":st.column_config.NumberColumn(format="Rp %.0f"),"Aktual":st.column_config.NumberColumn(format="Rp %.0f"),"Varians (Aktual - Anggaran)":st.column_config.NumberColumn(format="Rp %.0f")})
        st.json(actual_project_summary(costs, close))
        st.download_button("Unduh track record CSV", df.to_csv(index=False).encode("utf-8-sig"), "closed-projects-track-record.csv", "text/csv")

# ============================ PAGE 7: DATABASE =============================
elif page == "Database & History":
    st.markdown("<div class='hero'><h1>Database & Riwayat</h1><p>Telusuri seluruh prospek, analisis, status proyek, dan perubahan yang pernah dicatat.</p></div>", unsafe_allow_html=True)
    props = list_properties()
    if props:
        df = pd.DataFrame([{k:p.get(k) for k in ["property_id","lot_code","name","address","auction_date","auction_limit","decision_status","lifecycle_status","updated_at"]} for p in props])
        st.dataframe(df, use_container_width=True, hide_index=True, column_config={"auction_limit": st.column_config.NumberColumn(format="Rp %.0f")})
        property_options = {
            f"{p.get('name') or 'Tanpa nama'} · {p.get('lot_code') or 'Tanpa kode lot'} · {p.get('address') or 'Alamat belum diisi'} · ID {p.get('property_id')}": p
            for p in props
        }
        selected_label = st.selectbox("Pilih properti (nama, lokasi, kode lot)", list(property_options.keys()))
        selected = property_options[selected_label]
        selection = selected.get("property_id")
        with st.expander("Detail objek / lifecycle", expanded=True): st.json({**{k:v for k,v in selected.items() if k != "payload"}, "payload": record_payload(selected)})
        if selected.get("lifecycle_status") not in {"WON", "ACTIVE", "SOLD"}:
            st.markdown("#### Catat hasil lelang")
            st.caption("Jika objek berhasil Anda menangkan, ubah lifecycle menjadi WON. Snapshot analisis, comparable, dan keputusan sebelum lelang tetap dipertahankan. Objek otomatis muncul di Properti Aktif untuk pencatatan pelunasan, penguasaan, renovasi, dan biaya aktual.")
            existing_payload = record_payload(selected)
            existing_win = existing_payload.get("win_details", {}) if isinstance(existing_payload.get("win_details"), dict) else {}
            try: default_win_date = date.fromisoformat(str(existing_win.get("win_date") or date.today().isoformat())[:10])
            except ValueError: default_win_date = date.today()
            with st.form(f"update_opportunity_status_{selection}"):
                new_decision = st.selectbox("Status keputusan analisis (arsip pra-lelang)", DECISION_STATUSES, index=DECISION_STATUSES.index(selected.get("decision_status", "HOLD")) if selected.get("decision_status") in DECISION_STATUSES else 0, help="Saat lifecycle menjadi WON/ACTIVE, sistem mempertahankan keputusan yang sudah tercatat sebelum bidding. Kemenangan berdasarkan keputusan owner tidak otomatis mengubah HOLD menjadi GO.")
                editable_lifecycle = [x for x in LIFECYCLE_STATUSES if x not in {"SOLD"}]
                new_lifecycle = st.selectbox("Status perjalanan properti", editable_lifecycle, index=editable_lifecycle.index(selected.get("lifecycle_status", "PROSPECT")) if selected.get("lifecycle_status") in editable_lifecycle else 0, help="WON = berhasil menang lelang. ACTIVE = proyek sudah masuk tahap pengelolaan/penyelesaian.")
                mark_win_price = st.number_input("Harga menang / harga perolehan (Rp)", min_value=0, step=1_000_000, value=safe_int(existing_win.get("win_price", selected.get("auction_limit", 0))))
                mark_win_date = st.date_input("Tanggal menang", value=default_win_date)
                mark_payment_info = derive_payment_deadline(win_date=mark_win_date.isoformat())
                st.caption(f"Informasi estimasi pelunasan 5 hari kerja: {_indonesian_date_label(mark_payment_info['payment_deadline'])}. Bukan tenggat resmi; verifikasi ke KPKNL.")
                mark_win_deposit = st.number_input("Uang jaminan yang menjadi bagian harga menang (Rp)", min_value=0, step=500_000, value=safe_int(existing_win.get("deposit_amount", 0)))
                update_status = st.form_submit_button("Simpan status dan data kemenangan", type="primary")
            if update_status:
                if new_lifecycle in {"WON", "ACTIVE"}:
                    try:
                        mark_payment_info = derive_payment_deadline(win_date=mark_win_date.isoformat())
                        updated_record = mark_property_won(selected, {"win_price": mark_win_price, "win_date": mark_win_date.isoformat(), "deposit_amount": mark_win_deposit or None, "payment_deadline_info": mark_payment_info["payment_deadline"], "payment_deadline_info_basis": mark_payment_info["payment_deadline_basis"]})
                        if new_lifecycle == "ACTIVE": updated_record["lifecycle_status"] = "ACTIVE"
                        # Preserve the decision made before bidding (including HOLD).
                        # Winning by owner discretion must not rewrite the historical
                        # underwriting decision as GO.
                        preserved_decision = selected.get("decision_status") or ((record_payload(selected).get("latest_analysis") or {}).get("decision") or {}).get("status") or "INCOMPLETE"
                        updated_record["decision_status"] = preserved_decision
                        upsert_record("PROPERTIES", "property_id", updated_record)
                        seed_result = seed_opening_budget_for_won_property(updated_record, mark_win_price)
                        log_event("PROPERTY", selection, "AUCTION_WON", {"pre_bid_decision_preserved": preserved_decision, "lifecycle": updated_record["lifecycle_status"], "win_price": mark_win_price, "win_date": mark_win_date.isoformat(), "budget_items_seeded": seed_result.get("seeded", 0), "budget_seed_reason": seed_result.get("reason")})
                        if seed_result.get("seeded", 0) > 0 or seed_result.get("rows"):
                            success_text = f"Objek berhasil dipindahkan ke portofolio proyek. Keputusan pra-lelang {preserved_decision} tetap disimpan sebagai arsip. Baseline anggaran dibuat dari harga menang {idr(mark_win_price)} ({seed_result.get('seeded', 0)} item)."
                            st.success(success_text)
                            if seed_result.get("pending_pricing_items"):
                                st.warning("Baseline memiliki item RAB yang belum terharga: " + "; ".join(seed_result["pending_pricing_items"][:8]))
                        else:
                            st.success(f"Objek berhasil dipindahkan ke portofolio proyek. Keputusan pra-lelang {preserved_decision} tetap disimpan.")
                            if seed_result.get("reason"):
                                st.warning(seed_result["reason"])
                        cached_read.clear(); st.rerun()
                    except Exception as exc:
                        st.error(str(exc))
                else:
                    upsert_record("PROPERTIES", "property_id", {**selected, "decision_status": new_decision, "lifecycle_status": new_lifecycle, "updated_at": iso_now()})
                    log_event("PROPERTY", selection, "STATUS_CHANGED", {"decision": new_decision, "lifecycle": new_lifecycle})
                    st.success("Status diperbarui."); cached_read.clear(); st.rerun()
        elif selected.get("lifecycle_status") in {"WON", "ACTIVE"}:
            st.info("Objek sudah menjadi proyek berjalan. Status WON menandakan kemenangan lelang; setelah masuk pengelolaan/renovasi, status akan menjadi ACTIVE. Kelola keuangan dan tahap proyek melalui menu Properti Aktif.")
    else: st.info("Database belum memiliki objek. Simpan analisis pertama dari menu New Auction Analysis.")
    st.markdown("### Riwayat perubahan")
    history = read_table("HISTORY")
    if history: st.dataframe(pd.DataFrame(history).sort_values("timestamp", ascending=False), use_container_width=True, hide_index=True)
    else: st.info("Belum ada riwayat.")
    with st.expander("Ekspor database (CSV)"):
        tabs = list(SCHEMA.keys())
        tab = st.selectbox("Pilih tabel", tabs)
        records = read_table(tab)
        if records: st.download_button("Unduh CSV", pd.DataFrame(records).to_csv(index=False).encode("utf-8-sig"), f"{tab.lower()}.csv", "text/csv")
        else: st.caption("Tabel masih kosong.")

# ============================ PAGE 8: SETTINGS =============================
elif page == "Settings & Rules":
    st.markdown("<div class='hero'><h1>Pengaturan Sistem & Asumsi</h1><p>Atur asumsi biaya dan ambang keputusan. Perubahan di sini dapat memengaruhi analisis berikutnya.</p></div>", unsafe_allow_html=True)
    st.caption("Tarif dan biaya adalah asumsi underwriting yang harus diverifikasi untuk setiap wilayah dan transaksi.")
    rules = get_rules()
    with st.form("rules_form"):
        st.subheader("Biaya akuisisi dan asumsi pajak daerah")
        c1,c2,c3 = st.columns(3)
        with c1:
            buyer_fee = st.number_input("Bea lelang pembeli (%)", min_value=0.0, max_value=20.0, value=to_float(rules["buyer_auction_fee_pct"]))
            bphtb_rate = st.number_input("BPHTB (%)", min_value=0.0, max_value=20.0, value=to_float(rules["bphtb_rate_pct"]))
            npoptkp = st.number_input("NPOPTKP (Rp)", min_value=0, step=5_000_000, value=safe_int(rules["npoptkp"]))
        with c2:
            basis_mode = st.selectbox("Dasar BPHTB (perlu verifikasi aturan daerah)", ["max_bid_or_njop", "bid_only", "njop_only"], index=["max_bid_or_njop","bid_only","njop_only"].index(rules.get("bphtb_basis_mode","max_bid_or_njop")))
            bpn = st.number_input("Estimasi PNBP BPN (Rp)", min_value=0, step=250_000, value=safe_int(rules["bpn_pnbp_cost"]))
            roya = st.number_input("Estimasi roya (Rp)", min_value=0, step=250_000, value=safe_int(rules["roya_cost"]))
        with c3:
            other_admin = st.number_input("Administrasi akuisisi lain (Rp)", min_value=0, step=250_000, value=safe_int(rules["other_acquisition_admin"]))
            notary_buy = st.number_input("Jasa PPAT/notaris akuisisi (default 0) (Rp)", min_value=0, step=250_000, value=safe_int(rules["acquisition_notary_ppat_fee"]))
        st.subheader("Biaya penjualan")
        c1,c2,c3,c4 = st.columns(4)
        with c1: pph = st.number_input("PPh Final (%)", min_value=0.0, max_value=20.0, value=to_float(rules["seller_final_tax_pct"]))
        with c2: agent = st.number_input("Komisi agen (%)", min_value=0.0, max_value=20.0, value=to_float(rules["seller_agent_pct"]))
        with c3: ajb = st.number_input("Porsi AJB/PPAT penjual (%)", min_value=0.0, max_value=2.0, value=to_float(rules["seller_ajb_ppat_pct"]))
        with c4: misc = st.number_input("Misc selling cost (Rp)", min_value=0, step=250_000, value=safe_int(rules["seller_misc_fixed"]))
        st.subheader("Asumsi proyek dan pasar")
        c1,c2,c3 = st.columns(3)
        with c1: holding = st.number_input("Holding cost / bulan (Rp)", min_value=0, step=250_000, value=safe_int(rules["monthly_holding_cost"]))
        with c2: contingency = st.number_input("Contingency renovasi (%)", min_value=0.0, max_value=100.0, value=to_float(rules["renovation_contingency_pct"]))
        with c3: negotiation = st.number_input("Negotiation discount (%)", min_value=0.0, max_value=50.0, value=to_float(rules["negotiation_discount_pct"]))
        c1,c2,c3,c4 = st.columns(4)
        with c1: quick_sale = st.number_input("Quick-sale discount (%)", min_value=0.0, max_value=50.0, value=to_float(rules["quick_sale_discount_pct"]))
        with c2: min_roi = st.number_input("Minimum Project ROI untuk MAO / CONDITIONAL GO (%)", min_value=0.0, max_value=100.0, value=to_float(rules["minimum_roi_pct"]), help="Lantai ROI yang wajib dicapai agar MAO Full Cost dapat dipakai untuk bidding bersyarat. GO memiliki ambang ROI tersendiri yang lebih tinggi.")
        with c3: mid_roi = st.number_input("Target Project ROI (%)", min_value=0.0, max_value=300.0, value=to_float(rules["mid_roi_pct"]))
        with c4: min_profit = st.number_input("Profit bersih minimum (Rp)", min_value=0, step=5_000_000, value=safe_int(rules.get("minimum_net_profit", 50_000_000)))
        c1,c2,c3 = st.columns(3)
        conditional_min_roi = min_roi
        with c1: go_min_roi = st.number_input("Minimum ROI GO (%)", min_value=0.0, max_value=150.0, value=to_float(rules.get("go_minimum_roi_pct", 25.0)))
        with c2: mao_factor = st.number_input("MAO rule-of-thumb (% ARV konservatif)", min_value=40.0, max_value=90.0, value=to_float(rules.get("mao_rule_of_thumb_pct", 70.0)))
        c1,c2,c3 = st.columns(3)
        with c1: conditional_max_days = st.number_input("Batas durasi CONDITIONAL GO (hari)", min_value=180, max_value=540, step=15, value=int(to_float(rules.get("conditional_maximum_holding_days", 365))))
        c1,c2,c3 = st.columns(3)
        with c1: target_days = st.number_input("Target durasi ideal (hari)", min_value=30, max_value=180, step=15, value=int(to_float(rules.get("target_holding_days", 90))))
        with c2: max_days = st.number_input("Batas maksimum durasi (hari)", min_value=90, max_value=365, step=15, value=int(to_float(rules.get("maximum_holding_days", 180))))
        with c3: hidden_reserve = st.number_input("Cadangan interior belum diinspeksi (%)", min_value=0.0, max_value=50.0, value=to_float(rules.get("hidden_condition_reserve_pct", 7.5)), help="Tambahan cadangan modal di luar contingency renovasi ketika interior belum dapat diperiksa.")
        njop_market_weight = st.number_input("Bobot referensi NJOP terkalibrasi (%)", min_value=0.0, max_value=25.0, value=to_float(rules.get("njop_market_weight_pct", 10.0)), help="Hanya aktif bila minimal 3 comparable memiliki data harga dan NJOP pembanding. NJOP tidak pernah diperlakukan sebagai harga pasar langsung.")
        save_rules = st.form_submit_button("Simpan asumsi", use_container_width=True)
    if save_rules:
        if mid_roi < min_roi:
            st.error("Target Project ROI tidak boleh lebih rendah dari minimum Project ROI MAO.")
            st.stop()
        if conditional_min_roi >= go_min_roi:
            st.error("Minimum ROI CONDITIONAL GO harus lebih rendah daripada minimum ROI GO.")
            st.stop()
        if mid_roi < go_min_roi:
            st.error("Target Project ROI sebaiknya tidak lebih rendah dari minimum ROI GO.")
            st.stop()
        if max_days < target_days:
            st.error("Batas maksimum durasi tidak boleh lebih pendek dari target ideal.")
            st.stop()
        updated = {"buyer_auction_fee_pct":buyer_fee,"bphtb_rate_pct":bphtb_rate,"npoptkp":npoptkp,"bphtb_basis_mode":basis_mode,"bpn_pnbp_cost":bpn,"roya_cost":roya,"other_acquisition_admin":other_admin,"acquisition_notary_ppat_fee":notary_buy,"seller_final_tax_pct":pph,"seller_agent_pct":agent,"seller_ajb_ppat_pct":ajb,"seller_misc_fixed":misc,"monthly_holding_cost":holding,"renovation_contingency_pct":contingency,"hidden_condition_reserve_pct":hidden_reserve,"negotiation_discount_pct":negotiation,"quick_sale_discount_pct":quick_sale,"minimum_roi_pct":min_roi,"mid_roi_pct":mid_roi,"conditional_minimum_roi_pct":conditional_min_roi,"go_minimum_roi_pct":go_min_roi,"mao_rule_of_thumb_pct":mao_factor,"conditional_maximum_holding_days":conditional_max_days,"minimum_net_profit":min_profit,"target_holding_days":target_days,"maximum_holding_days":max_days,"conditional_min_comparables":int(to_float(rules.get("conditional_min_comparables", 3))),"go_min_comparables":int(to_float(rules.get("go_min_comparables", 5))),"conditional_market_confidence_pct":to_float(rules.get("conditional_market_confidence_pct",45)),"go_market_confidence_pct":to_float(rules.get("go_market_confidence_pct",55)),"renovation_contingency_min_pct":to_float(rules.get("renovation_contingency_min_pct",15)),"heavy_renovation_contingency_min_pct":to_float(rules.get("heavy_renovation_contingency_min_pct",20)),"investment_policy_version":"KAYNA_FLIP_POLICY_V2","njop_market_weight_pct":njop_market_weight}
        st.session_state.rules_local.update(updated)
        upsert_record("RULES_CONFIG", "rule_key", {"rule_key":"GLOBAL","value":updated,"updated_at":iso_now(),"source_note":"User-configured assumptions; verify by property jurisdiction/transaction."})
        log_event("RULES", "GLOBAL", "UPDATED", updated); st.success("Rules tersimpan."); st.rerun()
    st.markdown("### Konfigurasi API")
    st.code(f"GEMINI_MODEL = {GEMINI_MODEL}\nGEMINI_API_KEY = {'configured' if GEMINI_KEY else 'not configured'}\nSPREADSHEET_ID = {'configured' if spreadsheet_id else 'not configured'}", language="text")
    st.markdown("Gemini 3.5 Flash-Lite Free Tier tidak menyediakan Google Search grounding. V1 menggunakan comparable manual; jangan kirim data pribadi sensitif yang tidak diperlukan.")