from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO
import re
from typing import Any
from zoneinfo import ZoneInfo
from urllib.parse import urlparse
from xml.sax.saxutils import escape

from core.utils import idr, pct, to_float
from core.renovation_engine import rab_item_is_in_scope, rab_row_subtotals, summarize_rab_scope_totals
from core.renovation_schedule import estimate_item_duration, estimate_renovation_duration

BRAND = "KAYNA PROPERTY"
BRAND_DESCRIPTOR = "PROPERTY INVESTMENT & PROJECT MANAGEMENT"
DOCUMENT_TITLE = "PROPOSAL INVESTASI PROPERTI"
NAVY = "172B4D"
NAVY_DARK = "10243E"
TEAL = "0F766E"
PALE = "EEF3F8"
MID_GREY = "667085"


def _property(snapshot: dict[str, Any]) -> dict[str, Any]:
    return snapshot.get("property", {}) if isinstance(snapshot.get("property"), dict) else {}


def _fmt_wib(value: Any) -> str:
    """Display analysis timestamps in Asia/Jakarta, preserving date-only values."""
    raw = str(value or "").strip()
    if not raw:
        return "—"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        try:
            only_date = datetime.strptime(raw, "%Y-%m-%d").date()
            months = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"]
            return f"{only_date.day} {months[only_date.month - 1]} {only_date.year}"
        except ValueError:
            return raw
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            # App timestamps are generated on a UTC-hosted Streamlit runtime.
            dt = dt.replace(tzinfo=timezone.utc)
        local = dt.astimezone(ZoneInfo("Asia/Jakarta"))
        months = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"]
        return f"{local.day} {months[local.month - 1]} {local.year}, {local:%H.%M} WIB"
    except (ValueError, TypeError, OverflowError):
        return raw


def _fmt_short_date(value: Any) -> str:
    raw = str(value or "").strip()
    try:
        dt = datetime.fromisoformat(raw[:10])
        months = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
        return f"{dt.day} {months[dt.month - 1]} {dt.year}"
    except (ValueError, TypeError):
        return raw or "—"


def _as_rows(value: Any) -> list[dict[str, Any]]:
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def property_filename(snapshot: dict[str, Any], extension: str = "docx") -> str:
    p = _property(snapshot)
    raw = " ".join(str(x or "") for x in (p.get("name"), p.get("lot_code"), snapshot.get("property_id")))
    slug = re.sub(r"[^a-z0-9]+", "-", raw.lower()).strip("-") or "properti"
    slug = slug[:90].strip("-")
    return f"proposal-investasi-properti-{slug}.{extension.lstrip('.')}"




def _rp_juta(value: Any) -> str:
    """Compact Rupiah value in millions; table heading declares the unit."""
    if value in (None, ""):
        return "—"
    amount = to_float(value) / 1_000_000.0
    return f"{amount:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _idr_plain(value: Any) -> str:
    """Exact integer Rupiah without a prefix; table headings carry the currency."""
    if value in (None, ""):
        return "—"
    return f"{to_float(value):,.0f}".replace(",", ".")


def _price_per_sqm(price: Any, area: Any) -> str:
    amount = to_float(price)
    size = to_float(area)
    if amount <= 0 or size <= 0:
        return "—"
    return _rp_juta(amount / size) + " jt/m²"


def _financial_stress_rows(snapshot: dict[str, Any]) -> list[list[str]]:
    stress = snapshot.get("financial_stress_test") if isinstance(snapshot.get("financial_stress_test"), dict) else {}
    rows: list[list[str]] = []
    for item in stress.get("scenarios", []) or []:
        rows.append([
            str(item.get("scenario") or "—"),
            _rp_juta(item.get("exit_price")),
            f"{to_float(item.get('sale_discount_pct')):.0f}%",
            f"+{to_float(item.get('renovation_overrun_pct')):.0f}%",
            f"{to_float(item.get('holding_months')):.1f}",
            _rp_juta(item.get("total_cost_including_selling")),
            _rp_juta(item.get("net_profit")),
            pct(item.get("roi_pct")),
        ])
    return rows


def _source_label(comp: dict[str, Any]) -> str:
    """Keep comparable source cells compact while retaining a useful source identifier."""
    url = str(comp.get("source_url") or "").strip()
    if url:
        parsed = urlparse(url if url.startswith(("http://", "https://")) else "https://" + url)
        host = parsed.netloc.removeprefix("www.")
        if host:
            return host
    platforms = comp.get("source_platforms") or comp.get("source") or "Sumber tidak dicantumkan"
    if isinstance(platforms, list):
        platforms = ", ".join(str(x) for x in platforms if x)
    return str(platforms)[:60]

def _scenario_target_roi(snapshot: dict[str, Any], scenario_name: str) -> float:
    """Return the configured ROI target for the matching bid scenario."""
    bid = snapshot.get("bidding") if isinstance(snapshot.get("bidding"), dict) else {}
    rules = snapshot.get("rules") if isinstance(snapshot.get("rules"), dict) else {}
    minimum = to_float(rules.get("minimum_roi_pct"), 25.0)
    if scenario_name == "Bid pada Limit":
        return minimum
    if scenario_name == "Skenario Tengah":
        return to_float(bid.get("mid_roi_target"), to_float(rules.get("mid_roi_pct"), 35.0))
    return to_float(bid.get("max_roi_target"), minimum)


def _scenario_rows(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    p = _property(snapshot)
    bid = snapshot.get("bidding") if isinstance(snapshot.get("bidding"), dict) else {}
    at = snapshot.get("at_limit") if isinstance(snapshot.get("at_limit"), dict) else {}
    specs = [
        ("Bid pada Limit", bid.get("min_bid") or p.get("auction_limit"), at, "Harga limit lelang", True),
        ("Skenario Tengah", bid.get("mid_bid"), bid.get("mid_result"), f"Target ROI {to_float(bid.get('mid_roi_target'), 35):.1f}%", bid.get("mid_bid") is not None),
        ("Skenario Atas", bid.get("max_bid"), bid.get("max_result"), f"Target ROI minimum {to_float(bid.get('max_roi_target'), 25):.1f}%", bid.get("max_bid") is not None),
    ]
    out: list[dict[str, Any]] = []
    for name, bid_value, result, note, legal_bid in specs:
        result = result if isinstance(result, dict) else {}
        amount = to_float(bid_value) or to_float(result.get("bid_price"))
        # A ceiling below the auction limit may be a diagnostic only, not a legal bid.
        if name != "Bid pada Limit" and bid_value is None and amount > 0:
            note = f"Ceiling indikatif; bukan bid legal. {note}"
        out.append({"name": name, "bid": amount or None, "result": result, "note": note, "legal_bid": bool(legal_bid)})
    return out


def _sum_rab(rab_rows: list[dict[str, Any]]) -> dict[str, Any]:
    included = [r for r in rab_rows if rab_item_is_in_scope(r)]
    levels = {"low": "subtotal_low", "base": "subtotal_base", "high": "subtotal_high"}
    result: dict[str, Any] = {"count": len(included), "priced": {}, "totals": {}}
    for level, key in levels.items():
        vals = [rab_row_subtotals(row).get(key) for row in included]
        known = [v for v in vals if v is not None]
        result["priced"][level] = len(known)
        result["totals"][level] = sum(known) if known else None
    result["complete_base"] = result["priced"]["base"] == result["count"]
    return result


CAPITAL_COMPONENTS = [
    ("Harga bid / nilai limit", "bid_price"),
    ("Bea lelang pembeli", "buyer_auction_fee"),
    ("BPHTB", "bphtb"),
    ("PNBP BPN", "bpn_pnbp_cost"),
    ("Roya", "roya_cost"),
    ("Administrasi akuisisi", "other_acquisition_admin"),
    ("Biaya legal lain", "other_legal_cost"),
    ("PPAT / notaris akuisisi", "acquisition_notary_ppat_fee"),
    ("Biaya penguasaan / kerohiman", "possession_cost"),
    ("RAB renovasi", "renovation_cost"),
    ("Contingency renovasi", "renovation_contingency"),
    ("Cadangan kondisi tersembunyi", "hidden_condition_reserve"),
    ("Biaya holding", "holding_cost"),
    ("Marketing / persiapan penjualan", "marketing_cost"),
    ("Biaya lain pra-penjualan", "other_presale_cost_only"),
    ("TOTAL MODAL PRA-PENJUALAN", "capital_before_sale"),
]


def _scenario_header(scenario: dict[str, Any]) -> str:
    label = {"Bid pada Limit": "Limit", "Skenario Tengah": "Tengah", "Skenario Atas": "Atas"}.get(scenario.get("name"), str(scenario.get("name") or "Bid"))
    amount = _rp_juta(scenario.get("bid")) if scenario.get("bid") else "—"
    return f"{label} · {amount}"


def _scenario_money(result: dict[str, Any], key: str) -> str:
    value = result.get(key) if isinstance(result, dict) else None
    return _rp_juta(value) if value not in (None, "") else "—"


def _capital_matrix(scenarios: list[dict[str, Any]]) -> list[list[str]]:
    rows: list[list[str]] = []
    for label, key in CAPITAL_COMPONENTS:
        rows.append([label] + [_scenario_money(sc.get("result") or {}, key) for sc in scenarios])
    return rows


def _cash_matrix(snapshot: dict[str, Any], scenarios: list[dict[str, Any]]) -> list[list[str]]:
    liquidity = snapshot.get("liquidity") if isinstance(snapshot.get("liquidity"), dict) else {}
    available = to_float(liquidity.get("cash_available_for_new_project"))
    rows: list[list[str]] = []
    components = [
        ("Modal pra-penjualan", "capital_before_sale"),
        ("Cadangan penguasaan", "possession_risk_reserve"),
        ("Cadangan risiko umum", "general_risk_reserve"),
        ("TOTAL KEBUTUHAN KAS", "cash_requirement_including_reserve"),
    ]
    for label, key in components:
        rows.append([label] + [_scenario_money(sc.get("result") or {}, key) for sc in scenarios])
    if liquidity.get("cash_available_for_new_project") not in (None, ""):
        rows.append(["Kas tersedia"] + [_rp_juta(available)] * len(scenarios))
        balances = []
        for sc in scenarios:
            result = sc.get("result") or {}
            need = result.get("cash_requirement_including_reserve")
            balances.append(_rp_juta(available - to_float(need)) if need not in (None, "") else "—")
        rows.append(["SURPLUS / (KURANG) KAS"] + balances)
    deposit = _property(snapshot).get("deposit_amount")
    if deposit not in (None, ""):
        rows.append(["Uang jaminan (kebutuhan awal)"] + [_rp_juta(deposit)] * len(scenarios))
    return rows


def _sales_matrix(scenarios: list[dict[str, Any]]) -> list[list[str]]:
    rows: list[list[str]] = []
    components = [
        ("Estimasi harga penjualan / exit price", "exit_price"),
        ("PPh final penjual", "seller_final_tax"),
        ("Komisi agen", "seller_agent"),
        ("AJB / PPAT penjual", "seller_ajb_ppat"),
        ("Biaya penjualan lain", "seller_misc"),
        ("TOTAL BIAYA PENJUALAN", "selling_cost"),
        ("PENJUALAN BERSIH setelah biaya penjualan", "net_proceeds"),
        ("Total modal sebelum biaya penjualan", "capital_before_sale"),
        ("PROFIT BERSIH PROYEK", "net_profit"),
    ]
    for label, key in components:
        rows.append([label] + [_scenario_money(sc.get("result") or {}, key) for sc in scenarios])
    rows.append(["ROI PROYEK ALL-IN"] + [pct((sc.get("result") or {}).get("roi_pct")) for sc in scenarios])
    rows.append(["ROI TAHUNAN EKUIVALEN ALL-IN (ESTIMASI)"] + [pct((sc.get("result") or {}).get("annualized_roi_pct")) for sc in scenarios])
    rows.append(["ESTIMASI DURASI PROYEK (HARI)"] + [str((sc.get("result") or {}).get("projected_holding_days") or "—") for sc in scenarios])
    return rows


def _matrix_markdown(title: str, scenarios: list[dict[str, Any]], rows: list[list[str]]) -> list[str]:
    headers = ["Komponen"] + [_scenario_header(sc) for sc in scenarios]
    separator = ["---"] + ["---:"] * len(scenarios)
    output = [f"## {title}", "| " + " | ".join(headers) + " |", "|" + "|".join(separator) + "|"]
    output.extend("| " + " | ".join(str(x) for x in row) + " |" for row in rows)
    return output


def _payment_deadline_display(p: dict[str, Any]) -> tuple[str, str]:
    source = str(p.get("payment_deadline_source") or "")
    basis = str(p.get("payment_deadline_basis") or "Belum tercatat")
    if source == "Dokumen KPKNL":
        return "Batas pelunasan menurut dokumen KPKNL", basis
    return "Informasi perkiraan pelunasan (5 hari kerja; bukan tenggat resmi)", basis


def build_analysis_markdown(snapshot: dict[str, Any]) -> str:
    p = _property(snapshot)
    market = snapshot.get("market", {}) if isinstance(snapshot.get("market"), dict) else {}
    bid = snapshot.get("bidding", {}) if isinstance(snapshot.get("bidding"), dict) else {}
    decision = snapshot.get("decision", {}) if isinstance(snapshot.get("decision"), dict) else {}
    costs = snapshot.get("costs", {}) if isinstance(snapshot.get("costs"), dict) else {}
    rab_rows = _as_rows(costs.get("renovation_items"))
    scenarios = _scenario_rows(snapshot)
    payment_label, payment_basis = _payment_deadline_display(p)
    lines = [
        f"# {DOCUMENT_TITLE}", f"**{BRAND} | {BRAND_DESCRIPTOR}**", "",
        f"## {p.get('name') or p.get('lot_code') or 'Properti Lelang'}", "",
        f"Tanggal analisis: {_fmt_wib(snapshot.get('analyzed_at'))}",
        f"Property ID: {snapshot.get('property_id', '—')}",
        f"Auction Event ID: {snapshot.get('auction_event_id', '—')}",
        f"Analysis ID: {snapshot.get('analysis_id', '—')}",
        f"Keputusan underwriting: **{decision.get('status', 'HOLD')}**", "",
        "## 1. Ringkasan Eksekutif", str(decision.get("summary") or "Analisis investasi berdasarkan data dan asumsi yang tersedia."), "",
        f"- Status referensi model: **{decision.get('investment_status', decision.get('status', 'HOLD'))}**",
        f"- Bid Readiness: **{decision.get('bid_readiness', 'Belum dievaluasi')}**",
        f"- Keputusan akhir Owner: **{snapshot.get('owner_decision', 'Belum diputuskan')}**",
        f"- Alasan/strategi Owner: {snapshot.get('owner_decision_notes') or 'Belum dicatat'}", "",
        "Status model adalah analisis, bukan veto atau persetujuan. Keputusan akhir berada pada Owner; Bid Readiness menjelaskan kesiapan eksekusi secara terpisah.", "",
        "## 2. Identitas dan Jadwal Lelang",
        f"- Alamat: {p.get('address', '—')}", f"- KPKNL: {p.get('auction_office', '—')}",
        f"- Tanggal lelang: {_fmt_short_date(p.get('auction_date'))}", f"- Batas setor jaminan: {_fmt_short_date(p.get('deposit_deadline'))}",
        f"- {payment_label}: {_fmt_short_date(p.get('payment_deadline'))}",
        f"- Dasar estimasi / sumber tanggal: {payment_basis}",
        f"- Dokumen sumber jadwal: {p.get('auction_date_source_file') or 'Dokumen KPKNL belum tercatat'}",
        f"- Limit: {idr(p.get('auction_limit'))}", f"- LT/LB: {p.get('land_area', '—')} / {p.get('building_area', '—')} m²", "",
        "## 3. Penilaian Pasar",
        f"- Pembanding valid: {market.get('valid_count', 0)}", f"- Indeks kualitas data: {market.get('confidence', '—')}/100",
        f"- ARV konservatif: {idr(market.get('conservative_exit'))}", f"- ARV dasar: {idr(market.get('base_exit'))}",
        f"- ARV optimistis: {idr(market.get('optimistic_exit'))}",
        f"- Limit per m² tanah: {_price_per_sqm(p.get('auction_limit'), p.get('land_area'))}",
        f"- Limit per m² bangunan: {_price_per_sqm(p.get('auction_limit'), p.get('building_area'))}", "",
    ]
    risk_summary = snapshot.get("risk_summary") if isinstance(snapshot.get("risk_summary"), dict) else {}
    risk_discount = to_float(risk_summary.get("exit_price_discount_pct"))
    risk_delay = to_float(risk_summary.get("holding_delay_months"))
    if risk_discount > 0 or risk_delay > 0:
        raw_market = market.get("pre_risk_adjustment") if isinstance(market.get("pre_risk_adjustment"), dict) else {}
        lines += [
            "### Penyesuaian Exit dan Holding dari Risk Register",
            f"- Diskon harga exit gabungan yang diterapkan: **{risk_discount:.2f}%**.",
            f"- Tambahan holding yang diterapkan: **{risk_delay:.1f} bulan**.",
            "- Dasar: hanya nilai dampak yang diisi Owner pada risiko aktif dan disertai dasar dampak/sumber; diskon harga diterapkan secara multiplikatif.",
            f"- Harga exit mentah sebelum diskon risiko: konservatif {idr(raw_market.get('conservative_exit'))}; dasar {idr(raw_market.get('base_exit'))}; optimistis {idr(raw_market.get('optimistic_exit'))}.",
            f"- Harga exit setelah diskon risiko: konservatif {idr(market.get('conservative_exit'))}; dasar {idr(market.get('base_exit'))}; optimistis {idr(market.get('optimistic_exit'))}.",
            "- Dampak telah masuk ke FMV/ARV yang dipakai perhitungan, biaya holding, skenario, dan MAO. Ini bukan koefisien pasar empiris.", "",
        ]
    comparables = _as_rows(market.get("valid") or snapshot.get("comparables"))
    if comparables:
        lines += ["### Daftar Pembanding dan Indikator Harga per m²", "| Alamat lengkap | Harga penawaran | LT/LB (m²) | Harga/m² LB | Harga/m² LT | URL / sumber |", "|---|---:|---:|---:|---:|---|"]
        for comp in comparables[:20]:
            address = comp.get("address") or comp.get("full_address") or comp.get("location") or comp.get("name") or "Alamat tidak dicantumkan"
            source = _source_label(comp)
            lines.append(f"| {address} | {idr(comp.get('price'))} | {comp.get('land_area', '—')}/{comp.get('building_area', '—')} | {_price_per_sqm(comp.get('negotiated_price') or comp.get('price'), comp.get('building_area'))} | {_price_per_sqm(comp.get('negotiated_price') or comp.get('price'), comp.get('land_area'))} | {source} |")
        lines.append("Harga/m² memakai asking/adjusted price sesuai field yang tersedia, bukan harga transaksi terverifikasi. Perbedaan luas adalah indikator value driver, bukan uplift ARV otomatis.")
        lines.append("")
    ensemble = snapshot.get("valuation_ensemble") if isinstance(snapshot.get("valuation_ensemble"), dict) else {}
    ensemble_methods = _as_rows(ensemble.get("methods"))
    if ensemble_methods:
        lines += ["### Triangulasi Valuasi Multi-Metode", "| Metode | Nilai indikatif | Dasar / sumber | Catatan |", "|---|---:|---|---|"]
        for method in ensemble_methods:
            lines.append(f"| {method.get('method')} | {idr(method.get('value'))} | {method.get('source_note') or '—'} | {method.get('warning') or 'Cross-check; bukan pengganti ARV utama'} |")
        dispersion_label = f"{to_float(ensemble.get('dispersion_pct')):.1f}%" if ensemble.get("dispersion_pct") is not None else "belum dapat dihitung"
        lines.append(f"Status cross-check: **{ensemble.get('status')}**; median lintas metode yang dapat dibandingkan: {idr(ensemble.get('crosscheck_median')) if ensemble.get('crosscheck_median') else 'belum tersedia'}; dispersi: {dispersion_label}. Metode tidak diberi bobot arbitrer dan nilai income capitalization dipisahkan dari harga jual end-user.")
        lines.append("")
    potential_dupes = _as_rows(market.get("potential_duplicates"))
    if potential_dupes:
        lines += ["### Kandidat Listing Duplikat untuk Review", "| Listing A | Listing B | Indikasi |", "|---|---|---|"]
        for item in potential_dupes[:20]:
            lines.append(f"| {item.get('name_a')} | {item.get('name_b')} | {'; '.join(item.get('reasons') or [])} |")
        lines.append("Kandidat duplikat tidak dihapus otomatis. Owner perlu memeriksa apakah listing berasal dari rumah fisik yang sama.")
        lines.append("")

    buyer_exit = snapshot.get("buyer_exit_analysis") if isinstance(snapshot.get("buyer_exit_analysis"), dict) else {}
    if buyer_exit:
        lines += [
            "### Strategi Exit Berbasis Kondisi Pembeli",
            "Harga merupakan indikasi untuk kondisi exit yang sesuai. Waktu pemasaran adalah asumsi perencanaan dari input Owner, bukan statistik Days on Market lokal. Nilai uang pada tabel dalam Rp juta.",
            "| Strategi / Exit | Harga jt | Jual bln | Hold bln | RAB jt | Profit jt | ROI |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
        strategy_ref_rows = []
        for strategy_key, strategy_label in (("as_is", "AS-IS"), ("after_repair", "REPAIR")):
            strategy = buyer_exit.get(strategy_key) or {}
            for row in strategy.get("scenarios", []):
                if row.get("available"):
                    scenario_label = {"FAST": "CEPAT", "BASE": "DASAR", "OPTIMISTIC": "OPT"}.get(str(row.get("scenario_id") or ""), str(row.get("scenario_id") or "—"))
                    strategy_exit_label = f"{strategy_label}/{scenario_label}"
                    lines.append(f"| {strategy_exit_label} | {_rp_juta(row.get('exit_price'))} | {to_float(row.get('marketing_months_assumption')):.1f} | {to_float(row.get('total_holding_months')):.1f} | {_rp_juta(row.get('renovation_budget'))} | {_rp_juta(row.get('net_profit'))} | {pct(row.get('roi_pct'))} |")
            bid_ref = strategy.get("bid_reference") or {}
            stress_ref = strategy.get("financial_stress_test") or {}
            mc_ref = strategy.get("monte_carlo_at_auction_limit") or {}
            roi_ref = mc_ref.get("roi_stats_pct") or {}
            strategy_ref_rows.append(f"| {strategy_label} | {_rp_juta(bid_ref.get('max_bid_roi_floor'))} | {_rp_juta(bid_ref.get('go_bid_roi_floor'))} | {_rp_juta(stress_ref.get('break_even_exit_price'))} | {pct(roi_ref.get('p50')) if roi_ref.get('p50') is not None else '—'} | {pct(mc_ref.get('simulated_frequency_loss_pct')) if mc_ref.get('simulated_frequency_loss_pct') is not None else '—'} |")
        lines += [
            "",
            "| Strategi | MAO jt | GO jt | BEP jt | MC P50 ROI | MC rugi |",
            "|---|---:|---:|---:|---:|---:|",
            *strategy_ref_rows,
            "CEPAT/DASAR/OPT adalah tiga skenario. Waktu jual diturunkan dari selling_months Owner (70% / 100% / minimal 150% atau +2 bulan); ini asumsi perencanaan, bukan histori closing lokal.",
            "AS-IS tanpa RAB renovasi; REPAIR menggunakan RAB, allowance, contingency, dan cadangan kondisi sesuai input. Biaya penguasaan, legal, pemasaran, holding, dan cadangan risiko tetap dipertahankan sesuai input.",
            "",
        ]

    lines += [""]
    lines += _matrix_markdown("4. Rincian Total Modal per Level Bidding", scenarios, _capital_matrix(scenarios))
    lines += ["", "Nilai modal merinci biaya dari harga bid hingga tahap pra-penjualan. Biaya penjualan belum dimasukkan ke total modal pra-penjualan.", ""]
    lines += _matrix_markdown("5. Kebutuhan Kas dan Cadangan Risiko", scenarios, _cash_matrix(snapshot, scenarios))
    lines += ["", "Cadangan Risk Register diperlakukan sebagai buffer tambahan di luar contingency RAB/hidden-condition reserve; Owner perlu memastikan tidak ada lingkup risiko yang sama dibiayai dua kali. Cadangan yang belum terpakai tidak otomatis menjadi biaya aktual. Uang jaminan adalah kebutuhan kas di muka dan tidak ditambahkan lagi ke total modal karena diperhitungkan dalam pelunasan harga lelang.", ""]
    lines += _matrix_markdown("6. Biaya Penjualan dan Hasil Bersih", scenarios, _sales_matrix(scenarios))
    lines += ["", "Nilai Penjualan bersih adalah estimasi harga penjualan setelah dikurangi biaya penjualan; profit bersih masih mengurangi total modal pra-penjualan.", ""]
    lines += ["## 7. Strategi Penawaran", "| Bid / ceiling (Rp juta) | Target ROI | ROI hasil simulasi | Catatan |", "|---:|---:|---:|---|"]
    for sc in scenarios:
        r = sc["result"]
        target = f"{_scenario_target_roi(snapshot, sc['name']):.1f}%"
        lines.append(f"| {_rp_juta(sc['bid']) if sc['bid'] else '—'} | {target} | {pct(r.get('roi_pct')) if r else '—'} | {sc['name']}: {sc['note']} |")
    walk = bid.get("walk_away_from")
    lines.append(f"| {_rp_juta(walk) if walk is not None else '—'} | — | — | Batas berhenti: {bid.get('walk_away_reason', '—')} |")

    stress = snapshot.get("financial_stress_test") if isinstance(snapshot.get("financial_stress_test"), dict) else {}
    lines += ["", "## 8. Financial Stress Test dan Break-Even Point"]
    if stress.get("available"):
        tolerance = stress.get("max_holding_tolerance") or {}
        tolerance_status = tolerance.get("status")
        tolerance_label = (
            f">= {to_float(tolerance.get('months')):.1f} bulan (batas pencarian)" if tolerance_status == "AT_LEAST_SEARCH_CAP"
            else f"{to_float(tolerance.get('months')):.1f} bulan" if tolerance.get("months") is not None
            else "Belum ada nilai exit konservatif" if tolerance_status == "NO_EXIT_VALUE"
            else "Tidak mencapai ambang pada durasi minimum" if tolerance_status == "BELOW_HURDLE_AT_MINIMUM_DURATION"
            else "Belum dapat dihitung"
        )
        lines += [
            f"- Break-even exit price (profit = 0): {idr(stress.get('break_even_exit_price'))}",
            f"- Exit price untuk ROI minimum {to_float(stress.get('minimum_roi_pct')):.1f}%: {idr(stress.get('exit_price_for_minimum_roi'))}",
            f"- Exit price untuk ROI GO {to_float(stress.get('go_roi_pct')):.1f}%: {idr(stress.get('exit_price_for_go_roi'))}",
            f"- Maximum holding tolerance pada exit konservatif: {tolerance_label}",
            "| Skenario | Exit price (Rp jt) | Diskon | Overrun RAB | Holding (bln) | Total biaya incl. jual | Profit | ROI |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for row in _financial_stress_rows(snapshot):
            lines.append("| " + " | ".join(row) + " |")
        lines.append("Break-even dan stress-test adalah hasil model deterministik pada input saat ini; bukan jaminan bahwa aset dapat dijual pada harga tersebut. Cadangan kas yang belum terpakai tidak otomatis dianggap biaya.")
    else:
        lines.append(str(stress.get("reason") or "Break-even belum tersedia karena nilai exit atau harga bid belum tersedia."))
    probabilistic = snapshot.get("probabilistic_analysis") if isinstance(snapshot.get("probabilistic_analysis"), dict) else {}
    mc_limit = probabilistic.get("at_auction_limit") if isinstance(probabilistic.get("at_auction_limit"), dict) else {}
    lines += ["", "### Simulasi Probabilistik Monte Carlo"]
    if mc_limit.get("available"):
        profit_stats = mc_limit.get("net_profit_stats") or {}
        roi_stats = mc_limit.get("roi_stats_pct") or {}
        exit_stats = mc_limit.get("exit_price_stats") or {}
        lines += [
            f"- Bid yang diuji: {idr(mc_limit.get('bid_price'))}",
            f"- Iterasi / seed: {mc_limit.get('iterations_completed')} / {mc_limit.get('seed')}",
            f"- Exit P10/P50/P90: {idr(exit_stats.get('p10'))} / {idr(exit_stats.get('p50'))} / {idr(exit_stats.get('p90'))}",
            f"- Profit mean simulasi: {idr(profit_stats.get('mean'))}; P10/P50/P90: {idr(profit_stats.get('p10'))} / {idr(profit_stats.get('p50'))} / {idr(profit_stats.get('p90'))}",
            f"- ROI P10/P50/P90: {pct(roi_stats.get('p10'))} / {pct(roi_stats.get('p50'))} / {pct(roi_stats.get('p90'))}",
            f"- Frekuensi simulasi profit negatif: {to_float(mc_limit.get('simulated_frequency_loss_pct')):.1f}%",
            f"- Frekuensi simulasi ROI ≥ minimum: {to_float(mc_limit.get('simulated_frequency_roi_at_least_minimum_pct')):.1f}%",
            f"- Frekuensi simulasi ROI ≥ GO: {to_float(mc_limit.get('simulated_frequency_roi_at_least_go_pct')):.1f}%",
            f"- Frekuensi simulasi kekurangan kas: {pct(mc_limit.get('simulated_frequency_cash_shortfall_pct')) if mc_limit.get('simulated_frequency_cash_shortfall_pct') is not None else 'Belum dapat dihitung'}",
            f"- Rentang exit (min/mode/max): {idr((mc_limit.get('exit_range') or {}).get('minimum'))} / {idr((mc_limit.get('exit_range') or {}).get('most_likely'))} / {idr((mc_limit.get('exit_range') or {}).get('maximum'))}",
            "**Peringatan interpretasi:** persentase di atas adalah frekuensi hasil di dalam simulasi, bersyarat pada distribusi dan asumsi korelasi yang dipilih Owner. Ini bukan probabilitas empiris/terkalibrasi bahwa proyek nyata pasti untung atau rugi.",
            str(mc_limit.get("interpretation_warning") or ""),
        ]
        driver_rows = _as_rows(mc_limit.get("roi_driver_rank_correlations"))
        if driver_rows:
            lines += ["", "**Faktor sensitivitas ROI dalam simulasi (Spearman rank correlation):**", "| Faktor | Korelasi dengan ROI | Arah |", "|---|---:|---|"]
            for row in driver_rows:
                lines.append(f"| {row.get('driver') or '—'} | {to_float(row.get('spearman_rho_with_roi')):.3f} | {row.get('direction') or '—'} |")
            lines.append("Korelasi ini menunjukkan sensitivitas dalam simulasi, bukan hubungan kausal atau estimasi empiris dari histori transaksi Kayna.")
        ceiling_mc = probabilistic.get("at_model_bid_ceiling") if isinstance(probabilistic.get("at_model_bid_ceiling"), dict) else {}
        if ceiling_mc.get("available"):
            lines.append(f"- Pada model bid ceiling {idr(ceiling_mc.get('bid_price'))}: frekuensi ROI ≥ minimum {to_float(ceiling_mc.get('simulated_frequency_roi_at_least_minimum_pct')):.1f}%; frekuensi rugi {to_float(ceiling_mc.get('simulated_frequency_loss_pct')):.1f}%; frekuensi kekurangan kas {pct(ceiling_mc.get('simulated_frequency_cash_shortfall_pct')) if ceiling_mc.get('simulated_frequency_cash_shortfall_pct') is not None else 'Belum dapat dihitung'}.")
    else:
        lines.append("Monte Carlo belum tersedia: " + str(mc_limit.get("reason") or probabilistic.get("reason") or "nilai exit belum tersedia."))
    lines += ["", "## 9. RAB Ringkas dan Durasi per Pekerjaan"]
    lines += ["| Kelompok | Pekerjaan | Volume | Harga efektif dipakai Python | Referensi harga / satuan sumber (belum tentu diterapkan) | Status verifikasi Owner | Subtotal dasar | Durasi C/D/K (hari kerja) |", "|---|---|---:|---:|---:|---|---:|---:|"]
    for row in rab_rows[:80]:
        sub = rab_row_subtotals(row); duration = estimate_item_duration(row)
        effective_rate = idr(row.get('unit_cost')) if to_float(row.get('unit_cost')) > 0 else 'Belum tersedia'
        ref_rate = idr(row.get('reference_unit_rate')) if to_float(row.get('reference_unit_rate')) > 0 else '—'
        ref_status = row.get('reference_price_verification_status') or 'Belum diperiksa'
        ref_type = row.get('reference_price_source_type') or '—'
        lines.append(f"| {row.get('subcategory') or row.get('category') or '—'} | {row.get('work_item') or '—'} | {row.get('quantity') or '—'} {row.get('unit') or ''} | {effective_rate} | {ref_rate} · {ref_type} | {ref_status} | {idr(sub['subtotal_base']) if sub['subtotal_base'] is not None else 'Belum tersedia'} | {duration['fast']:.1f}/{duration['base']:.1f}/{duration['slow']:.1f} |")
    total = _sum_rab(rab_rows)
    base_total = idr(total['totals']['base']) if total['totals']['base'] is not None else "Belum tersedia"
    if not total["complete_base"]:
        base_total += f" (parsial {total['priced']['base']}/{total['count']} item)"
    lines.append(f"| **TOTAL RAB DASAR** |  |  |  | **{base_total}** | Durasi total dihitung terpisah (critical path) |")
    lines.append(f"Rentang RAB screening: rendah {idr(total['totals']['low']) if total['totals']['low'] is not None else '—'}; dasar {base_total}; atas {idr(total['totals']['high']) if total['totals']['high'] is not None else '—'}. Harga yang belum terisi tidak dianggap nol.")
    if any(to_float(r.get("reference_unit_rate")) > 0 for r in rab_rows):
        lines.append("Referensi harga dari ChatGPT/dokumen ditampilkan terpisah dari harga efektif. Hanya referensi yang telah diperiksa dan disetujui Owner yang dapat dipindahkan ke unit_cost dan dipakai dalam underwriting.")
    schedule = estimate_renovation_duration(rab_rows) if rab_rows else {"available": False}
    if schedule.get("available"):
        lines.append(f"Durasi total critical path: cepat {schedule['calendar_days']['fast']} hari kalender; dasar {schedule['calendar_days']['base']} hari; konservatif {schedule['calendar_days']['slow']} hari.")
    else:
        lines.append("Durasi total belum dapat dihitung karena volume pekerjaan belum tersedia.")

    lines += ["", "## 10. Risk Register: Risiko dan Mitigasi"]
    risks = _as_rows(snapshot.get("risk_register"))
    if risks:
        lines += ["| Risiko | Probabilitas/Dampak | Cadangan | Diskon exit | Tambahan holding | Dasar dampak | Mitigasi |", "|---|---:|---:|---:|---:|---|---|"]
        for risk in risks[:40]:
            lines.append(f"| {risk.get('risk_description') or '—'} | {risk.get('probability_1_5', '—')}/{risk.get('impact_1_5', '—')} | {idr(risk.get('cost_reserve'))} | {to_float(risk.get('exit_price_discount_pct')):.1f}% | {to_float(risk.get('holding_delay_months')):.1f} bln | {risk.get('impact_basis') or '—'} | {risk.get('mitigation') or '—'} |")
    else:
        lines.append("Tidak ada risiko yang dicatat pada snapshot.")
    location_intel = snapshot.get("location_intelligence") if isinstance(snapshot.get("location_intelligence"), dict) else {}
    findings = _as_rows(location_intel.get("findings"))
    if findings:
        lines += ["", "### Location Intelligence dari Catatan Owner", "| Temuan | Prioritas | Tautan Risk Register | Status dampak | Status sumber |", "|---|---|---|---|---|"]
        for finding in findings:
            linked = finding.get("linked_risk_description") or "Belum ditautkan"
            source_state = ", ".join(finding.get("verification_labels") or []) or "Owner note"
            lines.append(f"| {finding.get('title')} | {finding.get('priority')} | {linked} | {finding.get('impact_status')} | {source_state} |")
            for statement in finding.get("matched_owner_statements", [])[:3]:
                lines.append(f"| ↳ {statement} |  |  |  |  |")
    owner_tier = location_intel.get("owner_market_tier")
    if owner_tier:
        lines.append(f"Tier/positioning menurut Owner: **{owner_tier}** (klasifikasi Owner; belum diverifikasi independen).")
    area_signals = _as_rows(location_intel.get("area_character_signals"))
    if area_signals:
        lines.append("Karakter kawasan yang diekstrak dari catatan Owner (bukan skor lokasi): " + "; ".join(str(x.get("characteristic")) + " — " + ", ".join(x.get("matched_terms") or []) for x in area_signals))
    facilities = _as_rows(location_intel.get("facility_mentions"))
    if facilities:
        lines.append("Fasilitas yang disebut Owner (belum verifikasi independen): " + "; ".join(str(x.get("category")) + " — " + ", ".join(x.get("mentioned_terms") or []) for x in facilities))
        for facility in facilities:
            for proximity in _as_rows(facility.get("proximity_evidence")):
                lines.append(f"- Kedekatan yang ditulis Owner: {proximity.get('term')} {proximity.get('raw')} ({proximity.get('type')}); bukan jarak rute/waktu tempuh yang diverifikasi sistem.")
    personas = _as_rows(location_intel.get("buyer_persona_signals"))
    if personas:
        lines.append("Hipotesis persona pembeli dari catatan Owner (bukan bukti permintaan): " + "; ".join(str(x.get("persona")) for x in personas))
    catalysts = _as_rows(location_intel.get("infrastructure_catalysts"))
    if catalysts:
        lines.append("Katalis infrastruktur yang disebut: " + "; ".join(str(x.get("statement")) + " [" + str(x.get("source_status")) + "]" for x in catalysts))
    lines += ["", "Ekstraksi lokasi hanya membaca catatan Owner dan tidak membuktikan kebenaran eksternal. Fasilitas/persona tidak otomatis memberi premium harga. Diskon exit dan delay hanya diterapkan bila Owner mengisi angka beserta dasar dampak pada Risk Register. Cadangan risiko adalah buffer likuiditas dan bukan biaya aktual sampai digunakan.", "", "## 11. Blocker dan Peringatan"]
    lines += [f"- **Blocker:** {x}" for x in decision.get("blockers", [])] or ["- Tidak ada blocker utama yang tercatat."]
    lines += [f"- **Peringatan:** {x}" for x in decision.get("warnings", [])] or ["- Tidak ada peringatan tambahan."]
    brief = snapshot.get("ai_feasibility_brief") if isinstance(snapshot.get("ai_feasibility_brief"), dict) else {}
    if brief:
        lines += ["", "## 12. Pertimbangan Analis Senior — AI Feasibility Co-Pilot", str(brief.get("executive_summary") or "")]
        for label, key in (("Kelayakan finansial", "financial_assessment"), ("Positioning lokasi", "location_positioning"), ("Alternatif / substitusi pembeli", "substitution_analysis"), ("Pasar dan valuasi", "market_assessment"), ("Rekomendasi strategi exit", "exit_strategy_recommendation"), ("Eksekusi", "execution_assessment")):
            if brief.get(key): lines += [f"### {label}", str(brief[key])]
        if brief.get("buyer_segments"):
            lines += ["### Segmentasi calon pembeli"] + [f"- {value}" for value in brief.get("buyer_segments", [])]
        for label, key in (("Skenario", "scenario_assessment"), ("Risiko", "key_risks"), ("Mitigasi", "mitigations"), ("Asumsi yang perlu dikonfirmasi", "assumptions_to_validate"), ("Opsi Owner", "owner_options")):
            values = brief.get(key) or []
            if values: lines += [f"### {label}"] + [f"- {value}" for value in values]
        lines += [f"**Rekomendasi referensi AI:** {brief.get('reference_recommendation', 'Belum tersedia')} — {brief.get('recommendation_rationale', '')}", "Keputusan final tetap pada Owner."]
    _append_portfolio_markdown(lines, snapshot.get("portfolio_context"))
    lines += ["", "## Pengelola Investasi dan Proyek", f"{BRAND} | {BRAND_DESCRIPTOR}.", "", "## Batasan", "Dokumen ini merupakan proposal investasi dan alat bantu underwriting, bukan appraisal resmi, pendapat hukum, jaminan hasil investasi, atau quotation kontraktor. Harga penawaran bukan harga transaksi kecuali terverifikasi. Kondisi fisik, dokumen, jadwal, dan seluruh asumsi harus diperiksa sebelum keputusan investasi."]
    return "\n".join(lines)


def _append_portfolio_markdown(lines: list[str], portfolio: Any) -> None:
    if not isinstance(portfolio, dict):
        return
    active = _as_rows(portfolio.get("active_projects")); completed = _as_rows(portfolio.get("completed_projects"))
    if not active and not completed:
        return
    lines += ["", "## 13. Portofolio dan Rekam Jejak Kayna Property"]
    if portfolio.get("as_of"):
        lines.append(f"Posisi data per {_fmt_wib(portfolio.get('as_of'))}. Angka mencerminkan data yang telah dicatat di sistem.")
    if active:
        lines += ["### Proyek Aktif", "| Proyek / Lokasi | Tahap | Progres milestone | Aktual dibayar | Komitmen + forecast | Budget proyek | Target jual |", "|---|---|---:|---:|---:|---:|---|"]
        for item in active[:25]:
            progress = f"{item.get('progress_pct'):.0f}%" if item.get("progress_pct") is not None else "Belum diperbarui"
            if item.get("total_work_items"):
                progress += f" (data {item.get('tracked_work_items', 0)}/{item.get('total_work_items')} item)"
            lines.append(f"| {item.get('name')} / {item.get('address')} | {item.get('stage')} | {progress} | {idr(item.get('actual_paid'))} | {idr(to_float(item.get('committed')) + to_float(item.get('forecast')))} | {idr(item.get('budget_total')) if item.get('budget_total') else 'Belum disusun'} | {item.get('target_sale_date') or '—'} |")
    if completed:
        lines += ["", "### Proyek Selesai dan Hasil Aktual", "| Proyek / Lokasi | Closing | ARV dasar → closing | Budget vs modal aktual | Biaya penjualan | Profit / ROI / XIRR aktual |", "|---|---|---:|---:|---:|---:|"]
        for item in completed[:25]:
            arv_compare = idr(item.get("base_arv"))
            if item.get("closing_vs_base_arv_pct") is not None:
                arv_compare += f" ({item['closing_vs_base_arv_pct']:+.1f}%)"
            if item.get("budget_project_total"):
                budget_compare = f"Budget {idr(item.get('budget_project_total'))} / modal aktual {idr(item.get('total_actual_cost'))}"
                if item.get("budget_variance_actual") is not None:
                    variance = to_float(item.get("budget_variance_actual"))
                    label = "sisa budget" if variance >= 0 else "over budget"
                    budget_compare += f" ({label} {idr(abs(variance))})"
            else:
                budget_compare = f"Budget belum disusun / modal aktual {idr(item.get('total_actual_cost'))}"
            lines.append(f"| {item.get('name')} / {item.get('address')} | {item.get('sold_date') or '—'} · {idr(item.get('closing_price'))} | {arv_compare} | {budget_compare} | {idr(item.get('selling_cost_actual'))} | {idr(item.get('net_profit_actual'))} / {pct(item.get('roi_actual_pct'))} / {pct(item.get('xirr_actual_pct'))} |")


def _portfolio_sections(doc: Any, portfolio: Any, add_table: Any) -> None:
    if not isinstance(portfolio, dict):
        return
    active = _as_rows(portfolio.get("active_projects")); completed = _as_rows(portfolio.get("completed_projects"))
    if not active and not completed:
        return
    doc.add_heading("13. Portofolio dan Rekam Jejak Kayna Property", level=1)
    if portfolio.get("as_of"):
        doc.add_paragraph(f"Posisi data per {_fmt_wib(portfolio.get('as_of'))}. Angka mencerminkan data yang telah dicatat di sistem.")
    if active:
        doc.add_heading("Proyek Aktif", level=2)
        rows = []
        for item in active[:25]:
            progress = f"{item.get('progress_pct'):.0f}%" if item.get("progress_pct") is not None else "Belum diperbarui"
            if item.get("total_work_items"):
                progress += f"\nData {item.get('tracked_work_items', 0)}/{item.get('total_work_items')} item"
            rows.append([
                f"{item.get('name') or 'Properti'}\n{item.get('address') or '—'}",
                f"{item.get('stage') or '—'}\nProgres: {progress}",
                _rp_juta(item.get("actual_paid")),
                _rp_juta(to_float(item.get("committed")) + to_float(item.get("forecast"))),
                _rp_juta(item.get("budget_total")) if item.get("budget_total") else "Belum disusun",
                _fmt_short_date(item.get("target_sale_date")),
            ])
        add_table(["Proyek / Lokasi", "Tahap / Progres", "Aktual (Rp jt)", "Komitmen + forecast (Rp jt)", "Budget (Rp jt)", "Target jual"], rows, widths=[1.5, 1.0, .8, 1.0, .8, 1.15])
    if completed:
        # Keep active and completed portfolio tables together where possible;
        # Word will naturally continue onto the next page only when required.
        doc.add_heading("Proyek Selesai dan Hasil Aktual", level=2)
        rows = []
        for item in completed[:25]:
            arv_text = f"ARV {_rp_juta(item.get('base_arv'))}" if item.get("base_arv") else "ARV belum tersedia"
            if item.get("closing_vs_base_arv_pct") is not None:
                arv_text += f"\nVs ARV {item['closing_vs_base_arv_pct']:+.1f}%"
            if item.get("budget_project_total"):
                budget_text = f"Budget {_rp_juta(item.get('budget_project_total'))}\nModal aktual {_rp_juta(item.get('total_actual_cost'))}"
                if item.get("budget_variance_actual") is not None:
                    variance = to_float(item.get("budget_variance_actual"))
                    variance_label = "Sisa budget" if variance >= 0 else "Over budget"
                    budget_text += f"\n{variance_label} {abs(variance) / 1_000_000:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")
            else:
                budget_text = f"Budget belum disusun\nModal aktual {_rp_juta(item.get('total_actual_cost'))}"
            rows.append([
                f"{item.get('name') or 'Properti'}\n{item.get('address') or '—'}",
                f"{_fmt_short_date(item.get('sold_date'))}\n{_rp_juta(item.get('closing_price'))}",
                arv_text, budget_text, _rp_juta(item.get('selling_cost_actual')),
                f"{_rp_juta(item.get('net_profit_actual'))}\nROI {pct(item.get('roi_actual_pct'))}\nXIRR {pct(item.get('xirr_actual_pct')) if item.get('xirr_actual_pct') is not None else 'Belum tersedia'}",
            ])
        add_table(["Proyek / Lokasi", "Tanggal / harga jual (Rp juta)", "ARV / vs closing (Rp juta)", "Budget / modal aktual (Rp juta)", "Biaya jual (Rp juta)", "Profit / ROI / XIRR aktual (Rp juta / %)"], rows, widths=[1.45, 1.05, 1.0, 1.3, .8, 1.1])


def build_analysis_docx(snapshot: dict[str, Any]) -> bytes:
    """Create a polished Indonesian property investment memorandum; text >=11 pt."""
    try:
        from docx import Document
        from docx.shared import Inches, Pt, RGBColor
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
    except Exception as exc:
        raise RuntimeError("Library python-docx belum tersedia. Tambahkan python-docx pada requirements.txt.") from exc

    p = _property(snapshot)
    payment_label, payment_basis = _payment_deadline_display(p)
    market = snapshot.get("market", {}) if isinstance(snapshot.get("market"), dict) else {}
    bid = snapshot.get("bidding", {}) if isinstance(snapshot.get("bidding"), dict) else {}
    decision = snapshot.get("decision", {}) if isinstance(snapshot.get("decision"), dict) else {}
    costs = snapshot.get("costs", {}) if isinstance(snapshot.get("costs"), dict) else {}
    rab_rows = _as_rows(costs.get("renovation_items"))
    scenarios = _scenario_rows(snapshot)

    doc = Document()
    sec = doc.sections[0]
    sec.top_margin = Inches(.92); sec.bottom_margin = Inches(.50); sec.left_margin = Inches(.72); sec.right_margin = Inches(.72)
    sec.header_distance = Inches(.24); sec.footer_distance = Inches(.30)
    styles = doc.styles
    for name in ("Normal", "Title", "Subtitle", "Heading 1", "Heading 2", "Heading 3"):
        styles[name].font.name = "Aptos"
        styles[name].font.color.rgb = RGBColor.from_string(NAVY)
        styles[name].font.size = Pt(11 if name == "Normal" else (21 if name == "Title" else (14 if name.startswith("Heading") else 11)))
    styles["Normal"].paragraph_format.space_after = Pt(2)

    header = sec.header.paragraphs[0]
    header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    h = header.add_run(f"{BRAND}  |  {BRAND_DESCRIPTOR}")
    h.bold = True; h.font.name = "Aptos"; h.font.size = Pt(11); h.font.color.rgb = RGBColor.from_string(NAVY)
    header.paragraph_format.space_after = Pt(18)
    header.paragraph_format.keep_with_next = True
    header.paragraph_format.line_spacing = 1.15
    footer = sec.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    f = footer.add_run(f"{BRAND}  •  Proposal Investasi Properti  •  {_fmt_wib(snapshot.get('analyzed_at'))}")
    f.font.name = "Aptos"; f.font.size = Pt(11); f.font.color.rgb = RGBColor.from_string(NAVY)

    def shade(cell: Any, fill: str) -> None:
        tc_pr = cell._tc.get_or_add_tcPr()
        shd = tc_pr.find(qn("w:shd"))
        if shd is None:
            shd = OxmlElement("w:shd"); tc_pr.append(shd)
        shd.set(qn("w:fill"), fill)

    def add_table(headers: list[str], rows: list[list[Any]], widths: list[float] | None = None, *, total_last: bool = False):
        """V1.0.18 table layout: clean built-in banding, restrained padding, readable widths."""
        table = doc.add_table(rows=1, cols=len(headers))
        table.style = "Light Shading Accent 1"
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = False
        if widths:
            for idx, width in enumerate(widths):
                if idx < len(table.columns):
                    table.columns[idx].width = Inches(width)
        for idx, label in enumerate(headers):
            table.rows[0].cells[idx].text = str(label)
        for row in rows:
            cells = table.add_row().cells
            for idx, value in enumerate(row):
                if idx < len(cells):
                    cells[idx].text = "—" if value is None or value == "" else str(value)
        header_props = table.rows[0]._tr.get_or_add_trPr()
        repeat = OxmlElement("w:tblHeader")
        repeat.set(qn("w:val"), "true")
        header_props.append(repeat)
        for ridx, row in enumerate(table.rows):
            tr_props = row._tr.get_or_add_trPr()
            tr_props.append(OxmlElement("w:cantSplit"))
            for idx, cell in enumerate(row.cells):
                cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                if widths and idx < len(widths):
                    cell.width = Inches(widths[idx])
                if total_last and ridx == len(table.rows) - 1:
                    shade(cell, "E8EEF5")
                for para in cell.paragraphs:
                    para.paragraph_format.space_after = Pt(1)
                    para.paragraph_format.keep_together = True
                    for run in para.runs:
                        run.font.name = "Aptos"
                        run.font.size = Pt(11)
                        run.font.color.rgb = RGBColor.from_string(NAVY)
                        if ridx == 0 or (total_last and ridx == len(table.rows) - 1):
                            run.bold = True
        return table

    title = doc.add_paragraph(style="Title")
    title.paragraph_format.space_after = Pt(5)
    title.paragraph_format.keep_with_next = True
    title_run = title.add_run(DOCUMENT_TITLE); title_run.bold = True; title_run.font.color.rgb = RGBColor.from_string(NAVY)
    subtitle = doc.add_paragraph()
    subtitle.paragraph_format.space_after = Pt(6)
    sr = subtitle.add_run(str(p.get("name") or p.get("lot_code") or "Properti Lelang")); sr.bold = True; sr.font.size = Pt(15); sr.font.color.rgb = RGBColor.from_string(TEAL)
    meta = doc.add_paragraph(
        f"Tanggal analisis: {_fmt_wib(snapshot.get('analyzed_at'))}  |  "
        f"Property ID: {snapshot.get('property_id', '—')}  |  "
        f"Auction Event ID: {snapshot.get('auction_event_id', '—')}  |  "
        f"Analysis ID: {snapshot.get('analysis_id', '—')}"
    )
    meta.paragraph_format.space_after = Pt(6)

    doc.add_heading("Ringkasan Eksekutif", level=1)
    doc.add_paragraph(str(decision.get("summary") or "Analisis investasi berdasarkan data dan asumsi yang tersedia."))
    owner_paragraph = doc.add_paragraph()
    owner_paragraph.add_run("Status referensi model: ").bold = True
    owner_paragraph.add_run(str(decision.get("investment_status", decision.get("status", "HOLD"))))
    owner_paragraph.add_run("  |  Bid Readiness: ").bold = True
    owner_paragraph.add_run(str(decision.get("bid_readiness", "Belum dievaluasi")))
    owner_paragraph.add_run("  |  Keputusan Owner: ").bold = True
    owner_paragraph.add_run(str(snapshot.get("owner_decision", "Belum diputuskan")))
    doc.add_paragraph("Alasan/strategi Owner: " + str(snapshot.get("owner_decision_notes") or "Belum dicatat"))
    doc.add_paragraph("Status model adalah analisis, bukan veto atau persetujuan. Keputusan akhir berada pada Owner; Bid Readiness menjelaskan kesiapan eksekusi secara terpisah.")
    decision_table = doc.add_table(rows=1, cols=2); decision_table.style = "Light Shading Accent 1"; decision_table.alignment = WD_TABLE_ALIGNMENT.CENTER
    decision_table.cell(0, 0).text = "KEPUTUSAN UNDERWRITING"
    decision_table.cell(0, 1).text = str(decision.get("status", "HOLD"))
    for cell in decision_table.rows[0].cells:
        shade(cell, "E8EEF5")
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        tc_pr = cell._tc.get_or_add_tcPr()
        margins = OxmlElement("w:tcMar")
        for side, twips in (("top", 120), ("bottom", 120), ("start", 140), ("end", 140)):
            node = OxmlElement(f"w:{side}"); node.set(qn("w:w"), str(twips)); node.set(qn("w:type"), "dxa"); margins.append(node)
        tc_pr.append(margins)
        for para in cell.paragraphs:
            for run in para.runs:
                run.bold = True; run.font.size = Pt(11); run.font.color.rgb = RGBColor.from_string(NAVY)

    doc.add_heading("1. Identitas dan Jadwal Lelang", level=1)
    add_table(["Parameter", "Data"], [
        ["Nama objek", p.get("name")], ["Kode lot", p.get("lot_code")], ["Alamat lengkap", p.get("address")],
        ["KPKNL", p.get("auction_office")], ["Tanggal lelang", _fmt_short_date(p.get("auction_date"))],
        ["Batas setor jaminan", _fmt_short_date(p.get("deposit_deadline"))],
        [payment_label, _fmt_short_date(p.get("payment_deadline"))],
        ["Dasar estimasi / sumber tanggal", payment_basis],
        ["Dokumen sumber jadwal", p.get("auction_date_source_file") or "Dokumen KPKNL belum tercatat"],
        ["Nilai limit", idr(p.get("auction_limit"))], ["LT / LB", f"{p.get('land_area', '—')} / {p.get('building_area', '—')} m²"],
        ["Sertifikat", p.get("certificate_type")],
    ], widths=[2.0, 4.8])

    doc.add_heading("2. Penilaian Pasar dan Skenario Exit", level=1)
    add_table(["Indikator", "Nilai"], [
        ["Pembanding valid", market.get("valid_count", 0)], ["Indeks kualitas data", f"{market.get('confidence', '—')}/100"],
        ["ARV konservatif", idr(market.get("conservative_exit"))], ["ARV dasar", idr(market.get("base_exit"))], ["ARV optimistis", idr(market.get("optimistic_exit"))],
        ["Limit per m² tanah", _price_per_sqm(p.get("auction_limit"), p.get("land_area"))], ["Limit per m² bangunan", _price_per_sqm(p.get("auction_limit"), p.get("building_area"))],
    ], widths=[3.4, 3.4])
    raw_market = market.get("pre_risk_adjustment") if isinstance(market.get("pre_risk_adjustment"), dict) else {}
    risk_adjustment = market.get("risk_register_exit_adjustment") if isinstance(market.get("risk_register_exit_adjustment"), dict) else {}
    if risk_adjustment.get("applied"):
        add_table(["Exit value", "Sebelum risiko", "Setelah risiko"], [
            ["Konservatif", idr(raw_market.get("conservative_exit")), idr(market.get("conservative_exit"))],
            ["Dasar", idr(raw_market.get("base_exit")), idr(market.get("base_exit"))],
            ["Optimistis", idr(raw_market.get("optimistic_exit")), idr(market.get("optimistic_exit"))],
        ], widths=[2.1, 2.4, 2.4])
        doc.add_paragraph(f"Diskon gabungan Risk Register: {to_float(risk_adjustment.get('discount_pct')):.2f}%. Nilai sebelum/ sesudah ditampilkan agar Owner dapat menelusuri pengaruh input risiko.")
    comparables = _as_rows(market.get("valid") or snapshot.get("comparables"))
    if comparables:
        doc.add_heading("Daftar Pembanding dan Indikator Harga per m²", level=2)
        comp_rows = []
        for comp in comparables[:20]:
            address = str(comp.get("address") or comp.get("full_address") or comp.get("location") or comp.get("name") or "Alamat lengkap belum dicantumkan")
            source = _source_label(comp)
            comp_rows.append([
                address, idr(comp.get("price")),
                f"{comp.get('land_area') or '—'} / {comp.get('building_area') or '—'}",
                _price_per_sqm(comp.get("negotiated_price") or comp.get("price"), comp.get("building_area")),
                _price_per_sqm(comp.get("negotiated_price") or comp.get("price"), comp.get("land_area")),
                source,
            ])
        add_table(["Alamat lengkap", "Harga penawaran", "LT / LB (m²)", "Rp/m² LB", "Rp/m² LT", "URL / sumber"], comp_rows, widths=[2.15, .9, .72, .8, .8, 1.25])
        doc.add_paragraph("Harga/m² dihitung dari asking/adjusted price dan luas yang diinput. Ini indikator pembanding, bukan harga transaksi terverifikasi atau penyesuaian ARV otomatis.")
    ensemble = snapshot.get("valuation_ensemble") if isinstance(snapshot.get("valuation_ensemble"), dict) else {}
    ensemble_methods = _as_rows(ensemble.get("methods"))
    if ensemble_methods:
        doc.add_heading("Triangulasi Valuasi Multi-Metode", level=2)
        add_table(["Metode", "Nilai indikatif", "Dasar / sumber", "Catatan"], [
            [str(x.get("method") or "—"), idr(x.get("value")), str(x.get("source_note") or "—"), str(x.get("warning") or "Cross-check; bukan pengganti ARV utama")]
            for x in ensemble_methods
        ], widths=[1.7, 1.0, 2.0, 1.6])
        dispersion_label = f"{to_float(ensemble.get('dispersion_pct')):.1f}%" if ensemble.get("dispersion_pct") is not None else "belum dapat dihitung"
        doc.add_paragraph(f"Status cross-check: {ensemble.get('status')}; median metode yang dapat dibandingkan: {idr(ensemble.get('crosscheck_median')) if ensemble.get('crosscheck_median') else 'belum tersedia'}; dispersi: {dispersion_label}. Tidak ada bobot arbitrer; income capitalization dipisahkan dari harga jual end-user.")
    potential_dupes = _as_rows(market.get("potential_duplicates"))
    if potential_dupes:
        doc.add_heading("Kandidat Listing Duplikat untuk Review", level=2)
        add_table(["Listing A", "Listing B", "Indikasi"], [[str(x.get("name_a")), str(x.get("name_b")), "; ".join(x.get("reasons") or [])] for x in potential_dupes[:20]], widths=[2.0, 2.0, 2.8])
        doc.add_paragraph("Kandidat duplikat tidak dihapus otomatis; Owner perlu memeriksa apakah listing berasal dari rumah fisik yang sama.")

    buyer_exit = snapshot.get("buyer_exit_analysis") if isinstance(snapshot.get("buyer_exit_analysis"), dict) else {}
    if buyer_exit:
        doc.add_heading("Strategi Exit Berbasis Kondisi Pembeli", level=2)
        doc.add_paragraph("Harga merupakan indikasi comparable/estimasi Owner yang cocok dengan kondisi exit. Waktu pemasaran adalah asumsi perencanaan dari selling_months Owner, bukan statistik Days on Market lokal. Nilai uang pada tabel dalam Rp juta.")
        exit_rows = []
        strategy_ref_rows = []
        for strategy_key, strategy_label in (("as_is", "AS-IS"), ("after_repair", "REPAIR")):
            strategy = buyer_exit.get(strategy_key) or {}
            for row in strategy.get("scenarios", []):
                if not row.get("available"):
                    continue
                scenario_label = {"FAST": "CEPAT", "BASE": "DASAR", "OPTIMISTIC": "OPT"}.get(str(row.get("scenario_id") or ""), str(row.get("scenario_id") or "—"))
                exit_rows.append([
                    f"{strategy_label}/{scenario_label}", _rp_juta(row.get("exit_price")),
                    f"{to_float(row.get('marketing_months_assumption')):.1f}",
                    f"{to_float(row.get('total_holding_months')):.1f}",
                    _rp_juta(row.get("renovation_budget")), _rp_juta(row.get("net_profit")), pct(row.get("roi_pct")),
                ])
            bid_ref = strategy.get("bid_reference") or {}
            stress_ref = strategy.get("financial_stress_test") or {}
            mc_ref = strategy.get("monte_carlo_at_auction_limit") or {}
            roi_ref = mc_ref.get("roi_stats_pct") or {}
            strategy_ref_rows.append([
                strategy_label, _rp_juta(bid_ref.get("max_bid_roi_floor")), _rp_juta(bid_ref.get("go_bid_roi_floor")),
                _rp_juta(stress_ref.get("break_even_exit_price")),
                pct(roi_ref.get("p50")) if roi_ref.get("p50") is not None else "—",
                pct(mc_ref.get("simulated_frequency_loss_pct")) if mc_ref.get("simulated_frequency_loss_pct") is not None else "—",
            ])
        if exit_rows:
            add_table(["Strategi/Exit", "Harga jt", "Jual", "Hold", "RAB jt", "Profit jt", "ROI"], exit_rows, widths=[1.55, .9, .65, .65, .75, 1.05, .75])
        if strategy_ref_rows:
            add_table(["Strategi", "MAO jt", "GO jt", "BEP jt", "MC P50 ROI", "MC rugi"], strategy_ref_rows, widths=[.9, 1.0, .85, .85, 1.1, .85])
        doc.add_paragraph("CEPAT/DASAR/OPT adalah tiga skenario. Waktu jual diturunkan dari selling_months Owner (70% / 100% / minimal 150% atau +2 bulan); ini asumsi perencanaan, bukan histori closing lokal. AS-IS tanpa RAB renovasi; REPAIR menggunakan RAB dan contingency. Biaya penguasaan, legal, pemasaran, holding, dan cadangan risiko tetap dipertahankan sesuai input.")

    scenario_headers = ["Komponen"] + [_scenario_header(sc) for sc in scenarios]
    matrix_widths = [2.65] + [1.35] * len(scenarios)

    heading = doc.add_heading("3. Rincian Total Modal per Level Bidding", level=1)
    capital_rows = _capital_matrix(scenarios)
    add_table(scenario_headers, capital_rows, widths=matrix_widths, total_last=True)
    doc.add_paragraph("Nilai modal merinci biaya dari harga bid sampai tahap pra-penjualan. Biaya penjualan belum dimasukkan ke total modal pra-penjualan. Seluruh angka dinyatakan dalam Rp juta.")

    doc.add_heading("4. Kebutuhan Kas dan Cadangan Risiko", level=1)
    cash_rows = _cash_matrix(snapshot, scenarios)
    add_table(scenario_headers, cash_rows, widths=matrix_widths)
    doc.add_paragraph("Cadangan risiko dari Risk Register bersifat tambahan di luar contingency RAB dan cadangan kondisi tersembunyi; pastikan tidak membiayai lingkup risiko yang sama dua kali. Cadangan yang belum terpakai adalah kebutuhan likuiditas dan tidak otomatis menjadi biaya aktual. Uang jaminan merupakan kebutuhan kas di muka dan tidak ditambahkan lagi ke total modal karena diperhitungkan dalam pelunasan harga lelang.")

    doc.add_heading("5. Biaya Penjualan dan Hasil Bersih", level=1)
    sale_rows = _sales_matrix(scenarios)
    add_table(scenario_headers, sale_rows, widths=matrix_widths, total_last=True)
    doc.add_paragraph("Penjualan bersih adalah estimasi harga penjualan setelah dikurangi biaya penjualan. ROI proyek all-in dihitung sebagai profit bersih dibagi seluruh biaya proyek termasuk biaya penjualan. ROI tahunan ekuivalen adalah annualisasi matematis dari ROI proyek dan estimasi durasi, bukan XIRR aktual.")

    doc.add_heading("6. Strategi Penawaran", level=1)
    strategy_rows = []
    for sc in scenarios:
        r = sc["result"]
        target_roi = f"{_scenario_target_roi(snapshot, sc['name']):.1f}%"
        strategy_rows.append([
            _rp_juta(sc["bid"]) if sc["bid"] else "—", target_roi,
            pct(r.get("roi_pct")) if r else "—", f"{sc['name']}: {'Bid legal' if sc['legal_bid'] else sc['note']}",
        ])
    strategy_rows.append([_rp_juta(bid.get("walk_away_from")) if bid.get("walk_away_from") is not None else "—", "—", "—", f"Batas berhenti: {bid.get('walk_away_reason') or '—'}"])
    add_table(["Bid / ceiling (Rp juta)", "Target ROI", "ROI simulasi", "Catatan"], strategy_rows, widths=[1.3, .9, .9, 3.6])

    stress = snapshot.get("financial_stress_test") if isinstance(snapshot.get("financial_stress_test"), dict) else {}
    doc.add_heading("7. Financial Stress Test dan Break-Even Point", level=1)
    if stress.get("available"):
        tolerance = stress.get("max_holding_tolerance") or {}
        tolerance_status = tolerance.get("status")
        tolerance_label = (
            f">= {to_float(tolerance.get('months')):.1f} bulan (batas pencarian)" if tolerance_status == "AT_LEAST_SEARCH_CAP"
            else f"{to_float(tolerance.get('months')):.1f} bulan" if tolerance.get("months") is not None
            else "Belum ada nilai exit konservatif" if tolerance_status == "NO_EXIT_VALUE"
            else "Tidak mencapai ambang pada durasi minimum" if tolerance_status == "BELOW_HURDLE_AT_MINIMUM_DURATION"
            else "Belum dapat dihitung"
        )
        add_table(["Indikator", "Hasil"], [
            ["Break-even exit price (profit = 0)", idr(stress.get("break_even_exit_price"))],
            [f"Exit price untuk ROI {to_float(stress.get('minimum_roi_pct')):.1f}%", idr(stress.get("exit_price_for_minimum_roi"))],
            [f"Exit price untuk ROI GO {to_float(stress.get('go_roi_pct')):.1f}%", idr(stress.get("exit_price_for_go_roi"))],
            ["Maximum holding pada exit konservatif", tolerance_label],
        ], widths=[3.4, 3.4])
        stress_rows = []
        for item in stress.get("scenarios", []) or []:
            stress_rows.append([
                str(item.get("scenario") or "—"),
                _rp_juta(item.get("exit_price")),
                f"{to_float(item.get('sale_discount_pct')):.0f}% / +{to_float(item.get('renovation_overrun_pct')):.0f}% / {to_float(item.get('holding_months')):.1f} bln",
                _rp_juta(item.get("total_cost_including_selling")),
                _rp_juta(item.get("net_profit")),
                pct(item.get("roi_pct")),
            ])
        if stress_rows:
            add_table(["Skenario", "Exit (Rp jt)", "Diskon / overrun / holding", "Total biaya", "Profit", "ROI"], stress_rows, widths=[.95, .8, 1.65, 1.1, 1.0, .6])
        doc.add_paragraph("Stress-test dan BEP dihitung deterministik dari input saat ini. Cadangan likuiditas yang belum terpakai tidak otomatis menjadi biaya proyek.")
    else:
        doc.add_paragraph(str(stress.get("reason") or "BEP belum tersedia karena nilai exit atau harga bid belum tersedia."))
    probabilistic = snapshot.get("probabilistic_analysis") if isinstance(snapshot.get("probabilistic_analysis"), dict) else {}
    mc_limit = probabilistic.get("at_auction_limit") if isinstance(probabilistic.get("at_auction_limit"), dict) else {}
    doc.add_heading("Simulasi Probabilistik Monte Carlo", level=2)
    if mc_limit.get("available"):
        profit_stats = mc_limit.get("net_profit_stats") or {}
        roi_stats = mc_limit.get("roi_stats_pct") or {}
        exit_stats = mc_limit.get("exit_price_stats") or {}
        add_table(["Indikator", "Hasil"], [
            ["Bid yang diuji", idr(mc_limit.get("bid_price"))],
            ["Iterasi / seed", f"{mc_limit.get('iterations_completed')} / {mc_limit.get('seed')}"],
            ["Exit P10 / P50 / P90", " / ".join(idr(exit_stats.get(k)) for k in ("p10", "p50", "p90"))],
            ["Profit mean simulasi", idr(profit_stats.get("mean"))],
            ["Profit P10 / P50 / P90", " / ".join(idr(profit_stats.get(k)) for k in ("p10", "p50", "p90"))],
            ["ROI P10 / P50 / P90", " / ".join(pct(roi_stats.get(k)) for k in ("p10", "p50", "p90"))],
            ["Frekuensi simulasi profit negatif", f"{to_float(mc_limit.get('simulated_frequency_loss_pct')):.1f}%"],
            ["Frekuensi simulasi ROI ≥ minimum", f"{to_float(mc_limit.get('simulated_frequency_roi_at_least_minimum_pct')):.1f}%"],
            ["Frekuensi simulasi ROI ≥ GO", f"{to_float(mc_limit.get('simulated_frequency_roi_at_least_go_pct')):.1f}%"],
            ["Frekuensi simulasi kekurangan kas", pct(mc_limit.get("simulated_frequency_cash_shortfall_pct")) if mc_limit.get("simulated_frequency_cash_shortfall_pct") is not None else "Belum tersedia"],
        ], widths=[3.3, 3.5])
        doc.add_paragraph("PERINGATAN: persentase adalah frekuensi di dalam simulasi berdasarkan rentang triangular dan asumsi korelasi Owner; bukan probabilitas empiris/terkalibrasi bahwa proyek nyata pasti untung atau rugi.")
        doc.add_paragraph(str(mc_limit.get("interpretation_warning") or ""))
        driver_rows = _as_rows(mc_limit.get("roi_driver_rank_correlations"))
        if driver_rows:
            doc.add_paragraph("Faktor sensitivitas ROI dalam simulasi (Spearman rank correlation)")
            add_table(["Faktor", "Korelasi dengan ROI", "Arah"], [
                [str(row.get("driver") or "—"), f"{to_float(row.get('spearman_rho_with_roi')):.3f}", str(row.get("direction") or "—")]
                for row in driver_rows
            ], widths=[2.4, 1.7, 1.3])
            doc.add_paragraph("Korelasi ini menunjukkan sensitivitas dalam simulasi, bukan hubungan kausal atau estimasi empiris dari histori transaksi Kayna.")
    else:
        doc.add_paragraph(str(mc_limit.get("reason") or probabilistic.get("reason") or "Monte Carlo belum tersedia karena nilai exit belum tersedia."))

    # Start the detailed RAB on a fresh page so its heading and first work rows
    # are not stranded at the foot of the bidding-strategy page.
    heading = doc.add_heading("8. RAB Ringkas", level=1)
    heading.paragraph_format.page_break_before = True
    rab_table_rows = []
    for row in rab_rows[:80]:
        subtotal = rab_row_subtotals(row)
        duration = estimate_item_duration(row)
        time_label = f"{duration['fast']:.1f} / {duration['base']:.1f} / {duration['slow']:.1f}"
        rab_table_rows.append([
            str(row.get("subcategory") or row.get("category") or "—"), str(row.get("work_item") or "—"),
            f"{row.get('quantity') or '—'} {row.get('unit') or ''}".strip(),
            _idr_plain(row.get("unit_cost")) if to_float(row.get("unit_cost")) > 0 else "Belum ada harga",
            (_idr_plain(row.get("reference_unit_rate")) + "/" + str(row.get("reference_price_unit") or row.get("unit") or "?")) if to_float(row.get("reference_unit_rate")) > 0 else "—",
            str(row.get("reference_price_verification_status") or "Belum diperiksa"),
            _idr_plain(subtotal.get("subtotal_base")) if subtotal.get("subtotal_base") is not None else "Belum lengkap",
            time_label,
        ])
    total = _sum_rab(rab_rows)
    total_base = idr(total["totals"]["base"]) if total["totals"]["base"] is not None else "Belum tersedia"
    if not total["complete_base"]:
        total_base += f" (parsial {total['priced']['base']}/{total['count']} item)"
    rab_table_rows.append(["TOTAL", "Total RAB dasar", "", "", "—", "—", _idr_plain(total["totals"]["base"]) if total["totals"]["base"] is not None else "Belum tersedia", "Critical path"] )
    if rab_table_rows:
        add_table(["Kelompok", "Pekerjaan", "Vol.", "Harga efektif (Rp)", "Ref. harga (Rp)", "Status Owner", "Subtotal (Rp)", "Durasi C/D/K*"], rab_table_rows, widths=[.9, 1.45, .55, .85, .75, .8, .9, .9], total_last=True)
        low = idr(total["totals"]["low"]) if total["totals"]["low"] is not None else "Belum tersedia"
        high = idr(total["totals"]["high"]) if total["totals"]["high"] is not None else "Belum tersedia"
        doc.add_paragraph(f"Harga satuan dan subtotal ditampilkan dalam Rupiah penuh. Rentang total RAB screening: rendah {low}; dasar {total_base}; atas {high}. Item tanpa harga tetap terlihat dan tidak dianggap Rp0.")
        if any(to_float(r.get("reference_unit_rate")) > 0 for r in rab_rows):
            doc.add_paragraph("Referensi harga dari ChatGPT/dokumen ditampilkan terpisah. Hanya referensi yang telah diperiksa dan disetujui Owner yang dapat diterapkan sebagai harga efektif RAB.")
    else:
        doc.add_paragraph("Rincian item RAB tidak tersedia pada snapshot memo ini.")

    schedule = estimate_renovation_duration(rab_rows) if rab_rows else {"available": False}
    doc.add_heading("9. Estimasi Waktu Renovasi", level=1)
    if schedule.get("available"):
        doc.add_paragraph(f"Estimasi durasi total berdasarkan critical path: cepat {schedule['calendar_days']['fast']} hari kalender; dasar {schedule['calendar_days']['base']} hari; konservatif {schedule['calendar_days']['slow']} hari. Asumsi {schedule['working_days_per_week']} hari kerja per minggu dan buffer {schedule['buffer_pct']:.0f}%.")
        add_table(["Tahap", "Cepat (hari kerja)", "Dasar (hari kerja)", "Konservatif (hari kerja)"], [[x["phase"], round(x["fast_days"], 1), round(x["base_days"], 1), round(x["slow_days"], 1)] for x in schedule.get("phases", [])], widths=[3.0, 1.2, 1.2, 1.4])
        doc.add_paragraph("*Durasi per item pada RAB adalah estimasi effort satu regu kecil. Pekerjaan yang berbeda dalam satu fase dapat berlangsung paralel; karena itu jumlah hari per item tidak dijumlahkan langsung. Durasi total menggunakan estimasi critical path yang sama dengan menu Estimasi Waktu Renovasi.")
    else:
        doc.add_paragraph("Durasi belum dapat dihitung karena volume pekerjaan belum tersedia.")

    heading = doc.add_heading("10. Risiko dan Mitigasi", level=1)
    risk_items = _as_rows(snapshot.get("risk_register"))
    if risk_items:
        add_table(
            ["Risiko", "Prob/Dampak", "Cadangan", "Diskon exit", "Delay (bln)", "Dasar dampak", "Mitigasi"],
            [[str(r.get("risk_description") or "Risiko"), f"{r.get('probability_1_5', '—')} / {r.get('impact_1_5', '—')}", idr(r.get("cost_reserve")), f"{to_float(r.get('exit_price_discount_pct')):.1f}%", f"{to_float(r.get('holding_delay_months')):.1f}", str(r.get("impact_basis") or "—"), str(r.get("mitigation") or "—")] for r in risk_items[:20]],
            widths=[1.45, 0.65, 0.75, 0.65, 0.55, 1.2, 1.55],
        )
    else:
        doc.add_paragraph("Tidak ada risiko yang dicatat pada snapshot.")
    location_intel = snapshot.get("location_intelligence") if isinstance(snapshot.get("location_intelligence"), dict) else {}
    location_findings = _as_rows(location_intel.get("findings"))
    if location_findings:
        doc.add_heading("Location Intelligence dari Catatan Owner", level=2)
        add_table(
            ["Temuan", "Prioritas", "Tautan Risk Register", "Status dampak", "Keterangan Owner"],
            [[str(x.get("title")), str(x.get("priority")), str(x.get("linked_risk_description") or "Belum ditautkan"), str(x.get("impact_status")), "; ".join(x.get("matched_owner_statements") or [])] for x in location_findings[:10]],
            widths=[1.15, 0.55, 1.45, 0.9, 2.75],
        )
    owner_tier = location_intel.get("owner_market_tier")
    if owner_tier:
        doc.add_paragraph(f"Tier/positioning menurut Owner: {owner_tier} (klasifikasi Owner; belum diverifikasi independen).")
    area_signals = _as_rows(location_intel.get("area_character_signals"))
    if area_signals:
        doc.add_paragraph("Karakter kawasan dari catatan Owner (bukan skor lokasi): " + "; ".join(str(x.get("characteristic")) + " — " + ", ".join(x.get("matched_terms") or []) for x in area_signals))
    facilities = _as_rows(location_intel.get("facility_mentions"))
    if facilities:
        doc.add_paragraph("Fasilitas yang disebut Owner (belum diverifikasi independen): " + "; ".join(str(x.get("category")) + " — " + ", ".join(x.get("mentioned_terms") or []) for x in facilities))
        for facility in facilities:
            for proximity in _as_rows(facility.get("proximity_evidence")):
                doc.add_paragraph(f"Kedekatan yang ditulis Owner: {proximity.get('term')} {proximity.get('raw')} ({proximity.get('type')}); bukan jarak rute/waktu tempuh yang diverifikasi sistem.", style="List Bullet")
    personas = _as_rows(location_intel.get("buyer_persona_signals"))
    if personas:
        doc.add_paragraph("Hipotesis persona pembeli dari catatan Owner (bukan bukti permintaan): " + "; ".join(str(x.get("persona")) for x in personas))
    risk_summary = snapshot.get("risk_summary") if isinstance(snapshot.get("risk_summary"), dict) else {}
    doc.add_paragraph(
        f"Penyesuaian eksplisit Risk Register: diskon exit {to_float(risk_summary.get('exit_price_discount_pct')):.2f}% dan tambahan holding {to_float(risk_summary.get('holding_delay_months')):.1f} bulan. "
        "Hanya dampak pada risiko aktif yang diisi Owner beserta dasar tertulis yang diterapkan; tidak ada koefisien lokasi otomatis. "
        "Cadangan Risk Register bersifat tambahan di luar contingency RAB dan cadangan kondisi tersembunyi; pastikan tidak ada double counting. Cadangan belum terpakai adalah buffer likuiditas, bukan biaya aktual."
    )

    doc.add_heading("11. Blocker dan Peringatan", level=1)
    for label, values in (("Blocker", decision.get("blockers", [])), ("Peringatan", decision.get("warnings", []))):
        doc.add_heading(label, level=2)
        if values:
            for value in values: doc.add_paragraph(str(value), style="List Bullet")
        else:
            doc.add_paragraph("Tidak ada catatan.")

    brief = snapshot.get("ai_feasibility_brief") if isinstance(snapshot.get("ai_feasibility_brief"), dict) else {}
    if brief:
        doc.add_heading("12. Pertimbangan Analis Senior — AI Feasibility Co-Pilot", level=1)
        if brief.get("executive_summary"): doc.add_paragraph(str(brief["executive_summary"]))
        for label, key in (("Kelayakan finansial", "financial_assessment"), ("Positioning lokasi", "location_positioning"), ("Alternatif / substitusi pembeli", "substitution_analysis"), ("Pasar dan valuasi", "market_assessment"), ("Rekomendasi strategi exit", "exit_strategy_recommendation"), ("Eksekusi", "execution_assessment")):
            if brief.get(key):
                doc.add_heading(label, level=2); doc.add_paragraph(str(brief[key]))
        if brief.get("buyer_segments"):
            doc.add_heading("Segmentasi calon pembeli", level=2)
            for value in brief.get("buyer_segments", []):
                doc.add_paragraph(str(value), style="List Bullet")
        for label, key in (("Skenario", "scenario_assessment"), ("Kekuatan", "strengths"), ("Penggerak nilai", "value_drivers"), ("Risiko utama", "key_risks"), ("Mitigasi", "mitigations"), ("Asumsi yang perlu dikonfirmasi", "assumptions_to_validate"), ("Opsi Owner", "owner_options")):
            values = brief.get(key) or []
            if values:
                doc.add_heading(label, level=2)
                for value in values: doc.add_paragraph(str(value), style="List Bullet")
        if brief.get("reference_recommendation"):
            doc.add_paragraph(f"Rekomendasi referensi AI: {brief.get('reference_recommendation')} — {brief.get('recommendation_rationale', '')}")
        doc.add_paragraph("Keputusan akhir tetap berada pada Owner. Gemini menginterpretasikan hasil hitung dan data yang diberikan; angka finansial berasal dari Python.")
    _portfolio_sections(doc, snapshot.get("portfolio_context"), add_table)
    doc.add_heading("Pengelola Investasi dan Proyek", level=1)
    doc.add_paragraph(f"{BRAND} menjalankan fungsi property investment dan project management: analisis peluang, perencanaan akuisisi, pengendalian anggaran, koordinasi renovasi, serta persiapan pemasaran aset. Ruang lingkup pelaksanaan mengikuti persetujuan dan perjanjian proyek masing-masing.")
    doc.add_heading("Batasan dan Penafian", level=1)
    doc.add_paragraph("Proposal ini bersifat indikatif, bukan appraisal resmi, pendapat hukum, jaminan keuntungan, atau quotation kontraktor. Verifikasi harga transaksi, legalitas, kondisi aset, biaya, dan jadwal sebelum investasi.")

    # Enforce a minimum 11pt font across all visible document content.
    for paragraph in doc.paragraphs:
        for run in paragraph.runs:
            if run.font.size is None or run.font.size.pt < 11:
                run.font.size = Pt(11)
            if run.font.color.rgb is None:
                run.font.color.rgb = RGBColor.from_string(NAVY)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for para in cell.paragraphs:
                    for run in para.runs:
                        if run.font.size is None or run.font.size.pt < 11:
                            run.font.size = Pt(11)
                        if run.font.color.rgb is None:
                            run.font.color.rgb = RGBColor.from_string(NAVY)
    out = BytesIO(); doc.save(out); return out.getvalue()


# Backward-compatible API aliases retained for existing integrations.
def investment_memo_filename(snapshot: dict[str, Any], extension: str = "docx") -> str:
    return property_filename(snapshot, extension)


def build_investment_memo_docx(snapshot: dict[str, Any]) -> bytes:
    return build_analysis_docx(snapshot)



def build_analysis_pdf(snapshot: dict[str, Any]) -> bytes:
    """Render the same investment memo content as a downloadable PDF.

    The PDF is generated from the exact Markdown memorandum to keep section
    content and numbering aligned with DOCX/Markdown exports.
    """
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, LongTable, TableStyle, KeepTogether
    except Exception as exc:
        raise RuntimeError("Library reportlab belum tersedia. Tambahkan reportlab pada requirements.txt.") from exc

    markdown = build_analysis_markdown(snapshot)
    output = BytesIO()

    # Prefer an installed Unicode font for Indonesian punctuation; fall back to
    # built-in Helvetica if the Streamlit host does not expose DejaVu fonts.
    regular_font, bold_font = "Helvetica", "Helvetica-Bold"
    font_pairs = [
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ("/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf", "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"),
    ]
    for regular_path, bold_path in font_pairs:
        try:
            import os
            if os.path.exists(regular_path) and os.path.exists(bold_path):
                pdfmetrics.registerFont(TTFont("KaynaSans", regular_path))
                pdfmetrics.registerFont(TTFont("KaynaSans-Bold", bold_path))
                regular_font, bold_font = "KaynaSans", "KaynaSans-Bold"
                break
        except Exception:
            continue

    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="KaynaTitle", parent=styles["Title"], fontName=bold_font, fontSize=18, leading=22, textColor=colors.HexColor("#172B4D"), alignment=TA_LEFT, spaceAfter=5*mm))
    styles.add(ParagraphStyle(name="KaynaH1", parent=styles["Heading1"], fontName=bold_font, fontSize=13, leading=16, textColor=colors.HexColor("#172B4D"), spaceBefore=5*mm, spaceAfter=2.5*mm, keepWithNext=True))
    styles.add(ParagraphStyle(name="KaynaH2", parent=styles["Heading2"], fontName=bold_font, fontSize=11, leading=14, textColor=colors.HexColor("#0F766E"), spaceBefore=3*mm, spaceAfter=1.5*mm, keepWithNext=True))
    styles.add(ParagraphStyle(name="KaynaBody", parent=styles["BodyText"], fontName=regular_font, fontSize=9.5, leading=13, textColor=colors.HexColor("#172B4D"), spaceAfter=2*mm))
    styles.add(ParagraphStyle(name="KaynaBullet", parent=styles["BodyText"], fontName=regular_font, fontSize=9.2, leading=12, leftIndent=5*mm, firstLineIndent=-3*mm, spaceAfter=1.2*mm))
    styles.add(ParagraphStyle(name="KaynaTable", parent=styles["BodyText"], fontName=regular_font, fontSize=7.8, leading=9.6, textColor=colors.HexColor("#172B4D"), spaceAfter=0))
    styles.add(ParagraphStyle(name="KaynaTableHeader", parent=styles["BodyText"], fontName=bold_font, fontSize=7.9, leading=9.4, textColor=colors.white, spaceAfter=0))

    def md_inline(value: str) -> str:
        safe = escape(str(value), {'"': "&quot;"})
        safe = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", safe)
        safe = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<i>\1</i>", safe)
        safe = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r'<link href="\2" color="#0F766E">\1</link>', safe)
        return safe

    def split_md_row(line: str) -> list[str]:
        raw = line.strip().strip("|")
        return [cell.strip() for cell in raw.split("|")]

    story: list[Any] = []
    lines = markdown.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        if not line:
            index += 1
            continue
        if line.startswith("|"):
            table_lines = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                table_lines.append(lines[index].strip())
                index += 1
            parsed = [split_md_row(item) for item in table_lines]
            parsed = [row for row in parsed if not all(re.fullmatch(r":?-{2,}:?", cell.replace(" ", "")) for cell in row)]
            if parsed:
                width = max(len(row) for row in parsed)
                data = []
                for ridx, row in enumerate(parsed):
                    row = row + [""] * (width - len(row))
                    style = styles["KaynaTableHeader"] if ridx == 0 else styles["KaynaTable"]
                    data.append([Paragraph(md_inline(cell), style) for cell in row])
                avail = A4[0] - 30*mm
                col_width = avail / max(1, width)
                table = LongTable(data, colWidths=[col_width] * width, repeatRows=1, hAlign="LEFT")
                table.setStyle(TableStyle([
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#172B4D")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("GRID", (0, 0), (-1, -1), .35, colors.HexColor("#C9D3DF")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F4F7FA")]),
                ]))
                story.extend([table, Spacer(1, 2*mm)])
            continue
        if line.startswith("### "):
            story.append(Paragraph(md_inline(line[4:]), styles["KaynaH2"]))
        elif line.startswith("## "):
            story.append(Paragraph(md_inline(line[3:]), styles["KaynaH1"]))
        elif line.startswith("# "):
            story.append(Paragraph(md_inline(line[2:]), styles["KaynaTitle"]))
        elif line.startswith("- "):
            story.append(Paragraph("&#8226; " + md_inline(line[2:]), styles["KaynaBullet"]))
        elif re.fullmatch(r"-{3,}", line):
            story.append(Spacer(1, 2*mm))
        else:
            story.append(Paragraph(md_inline(line), styles["KaynaBody"]))
        index += 1

    def decorate(canvas: Any, doc: Any) -> None:
        canvas.saveState()
        width, height = A4
        canvas.setStrokeColor(colors.HexColor("#D7DEE8"))
        canvas.setLineWidth(.5)
        canvas.line(15*mm, height - 12*mm, width - 15*mm, height - 12*mm)
        canvas.setFont(bold_font, 7.5)
        canvas.setFillColor(colors.HexColor("#172B4D"))
        canvas.drawRightString(width - 15*mm, height - 9*mm, f"{BRAND} | {BRAND_DESCRIPTOR}")
        canvas.line(15*mm, 12*mm, width - 15*mm, 12*mm)
        canvas.setFont(regular_font, 7.5)
        canvas.drawString(15*mm, 8*mm, f"Proposal Investasi Properti | {_fmt_wib(snapshot.get('analyzed_at'))}")
        canvas.drawRightString(width - 15*mm, 8*mm, f"Halaman {doc.page}")
        canvas.restoreState()

    document = SimpleDocTemplate(
        output, pagesize=A4, rightMargin=15*mm, leftMargin=15*mm,
        topMargin=18*mm, bottomMargin=18*mm,
        title=f"{DOCUMENT_TITLE} - {_property(snapshot).get('name') or 'Properti Lelang'}",
        author=BRAND,
        subject="Feasibility Study Investasi Properti Lelang",
    )
    document.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return output.getvalue()
