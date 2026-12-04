from __future__ import annotations

import importlib.util
import importlib.machinery
import sys
import types

if importlib.util.find_spec("gspread") is None:
    fake = types.ModuleType("gspread")
    fake.__path__ = []
    fake.__spec__ = importlib.machinery.ModuleSpec("gspread", loader=None, is_package=True)
    fake.service_account_from_dict = lambda *_a, **_k: None
    exc_module = types.ModuleType("gspread.exceptions")
    exc_module.__spec__ = importlib.machinery.ModuleSpec("gspread.exceptions", loader=None)
    class WorksheetNotFound(Exception):
        pass
    exc_module.WorksheetNotFound = WorksheetNotFound
    fake.exceptions = exc_module
    sys.modules["gspread"] = fake
    sys.modules["gspread.exceptions"] = exc_module

from core.form_state import _float_or_none, build_form_state_snapshot, form_state_from_input_data
from core.intake_archive import build_initial_analysis_intake_record
from core.property_identity import build_auction_event_id, find_property_identity_matches, property_identity_match
from storage.gsheets_db import GoogleSheetsDB, SCHEMA


def test_form_state_snapshot_round_trips_new_survey_fields_and_editor_rows():
    class FakeFrame:
        def to_dict(self, orient="records"):
            assert orient == "records"
            return [{"risk_description": "Banjir", "impact_basis": "Tanya RT", "exit_price_discount_pct": 5.0}]

    source = {
        "na_facade_ai": "Deskripsi dari AI",
        "na_facade_manual": "Deskripsi direvisi Owner",
        "na_survey_notes": "Interior belum dicek",
        "na_location_context": "Pasar 1 km",
        "na_owner_assessed_structure_safe": True,
        "na_building_age_years": 12,
        "na_structure_assessment_notes": "Tidak tampak retak mayor",
        "na_risk_editor": FakeFrame(),
        "na_initial_analysis_raw": "JANGAN DITARUH DI SNAPSHOT FORM; diarsipkan terpisah",
        "na_risk_editor_widget_v104": {"transient": True},
        "na_run_underwriting": True,
        "na_apply_initial_analysis": True,
    }
    saved = build_form_state_snapshot(source)
    assert saved["na_facade_ai"] == "Deskripsi dari AI"
    assert saved["na_facade_manual"] == "Deskripsi direvisi Owner"
    assert saved["na_owner_assessed_structure_safe"] is True
    assert saved["na_building_age_years"] == 12
    assert saved["na_structure_assessment_notes"] == "Tidak tampak retak mayor"
    assert saved["na_risk_editor"][0]["exit_price_discount_pct"] == 5.0
    assert "na_initial_analysis_raw" not in saved
    assert "na_risk_editor_widget_v104" not in saved
    assert "na_run_underwriting" not in saved
    assert "na_apply_initial_analysis" not in saved

    restored = form_state_from_input_data({"form_state_snapshot": saved})
    assert restored["na_owner_assessed_structure_safe"] is True
    assert restored["na_building_age_years"] == 12
    assert restored["na_structure_assessment_notes"] == "Tidak tampak retak mayor"
    assert restored["na_facade_ai"] == "Deskripsi dari AI"
    assert restored["na_facade_manual"] == "Deskripsi direvisi Owner"


def test_float_restore_helper_retains_valid_decimals_for_legacy_records():
    from core.form_state import form_state_from_input_data
    restored = form_state_from_input_data({"survey": {"road_width_m": 5.5}})
    assert _float_or_none("5.5") == 5.5
    assert _float_or_none("not-a-number") is None
    assert restored["na_road_width"] == 5.5


def test_form_state_legacy_survey_fields_are_restored_without_snapshot():
    restored = form_state_from_input_data({"survey": {
        "owner_assessed_structure_safe": True,
        "building_age_years": 28,
        "structure_assessment_notes": "Retak rambut pada dinding luar",
        "facade_ai_description": "Fasad asli dari ekstraksi AI",
        "facade_description": "Koreksi Owner",
    }})
    assert restored["na_owner_assessed_structure_safe"] is True
    assert restored["na_building_age_years"] == 28
    assert restored["na_structure_assessment_notes"] == "Retak rambut pada dinding luar"
    assert restored["na_facade_ai"] == "Fasad asli dari ekstraksi AI"
    assert restored["na_facade_manual"] == "Koreksi Owner"


def test_intake_archive_preserves_exact_source_full_extraction_preview_and_owner_inputs():
    raw = "  LAPORAN PRIMER Jade Sudimoro\nBaris kedua  "
    parsed = {
        "schema_version": "INITIAL_ANALYSIS_V3",
        "model": "gemini-test",
        "source_hash": "source-sha256",
        "property": {"name": "Jade Sudimoro H1-35"},
        "risks": [{"risk_description": "Banjir", "mitigation": "Cek drainase"}],
        "comparable_candidates": [{"name": "Comp A", "price": 300000000}],
        "boq": [{"work_item": "Cat", "quantity": 10}],
        "evidence": [{"field": "price", "quote": "Rp300 juta"}],
    }
    state = {
        "na_initial_analysis_raw": raw,
        "na_initial_analysis_parsed": parsed,
        "na_initial_analysis_cache_key": "cache-key",
        "na_initial_analysis_applied": True,
        "na_initial_analysis_applied_at": "2026-12-04T11:00:00+07:00",
        "na_initial_analysis_apply_mode": "Isi kolom kosong",
        "na_initial_analysis_apply_warnings": ["Periksa LT"],
        "na_initial_analysis_meta": {"schema_version": "INITIAL_ANALYSIS_V3"},
    }
    owner_inputs = {"property": {"name": "Jade Sudimoro H1-35"}, "survey": {"survey_notes": "Sudah diedit Owner"}}
    record = build_initial_analysis_intake_record(
        property_id="PROP-1", analysis_id="ANL-1", auction_event_id="AUC-123", created_at="2026-12-04T12:00:00+07:00",
        session_state=state, owner_reviewed_inputs=owner_inputs,
    )
    assert record is not None
    assert record["intake_id"].startswith("INT-")
    assert record["property_id"] == "PROP-1"
    assert record["analysis_id"] == "ANL-1"
    assert record["auction_event_id"] == "AUC-123"
    assert record["apply_status"] == "APPLIED"
    assert record["payload"]["source"]["raw_text"] == raw
    assert record["payload"]["ai_extraction"] == parsed
    assert record["payload"]["preview_snapshot"]["boq"] == parsed["boq"]
    assert record["payload"]["owner_application"]["reviewed_operational_inputs"] == owner_inputs
    identical_record = build_initial_analysis_intake_record(
        property_id="PROP-1", analysis_id="ANL-1", auction_event_id="AUC-123",
        created_at="2026-12-04T12:00:00+07:00", session_state=state, owner_reviewed_inputs=owner_inputs,
    )
    changed_owner_inputs = {"property": {"name": "Jade Sudimoro H1-35"}, "survey": {"survey_notes": "Survey diperbarui"}}
    changed_record = build_initial_analysis_intake_record(
        property_id="PROP-1", analysis_id="ANL-1", auction_event_id="AUC-123",
        created_at="2026-12-04T12:05:00+07:00", session_state=state, owner_reviewed_inputs=changed_owner_inputs,
    )
    assert identical_record["intake_id"] == record["intake_id"]
    assert changed_record["intake_id"] != record["intake_id"]
    new_analysis_record = build_initial_analysis_intake_record(
        property_id="PROP-1", analysis_id="ANL-2", auction_event_id="AUC-123",
        created_at="2026-12-04T12:00:00+07:00", session_state=state, owner_reviewed_inputs=owner_inputs,
    )
    assert new_analysis_record["intake_id"] != record["intake_id"]


def test_intake_archive_skips_empty_intake_but_archives_unparsed_raw_input():
    assert build_initial_analysis_intake_record(
        property_id="PROP-1", analysis_id="ANL-1", created_at="now",
        session_state={}, owner_reviewed_inputs={},
    ) is None
    raw_only = build_initial_analysis_intake_record(
        property_id="PROP-1", analysis_id="ANL-2", created_at="now",
        session_state={"na_initial_analysis_raw": "Laporan belum diparse"}, owner_reviewed_inputs={},
    )
    assert raw_only is not None
    assert raw_only["payload"]["source"]["raw_text"] == "Laporan belum diparse"
    assert raw_only["payload"]["ai_extraction"] is None


def test_property_identity_detection_uses_strong_keys_and_not_name_alone():
    existing = {
        "property_id": "PROP-JADE",
        "name": "Jade Sudimoro H1-35",
        "lot_code": "H1-35",
        "address": "Perumahan Jade Sudimoro, Tulangan, Sidoarjo",
        "payload": {"input_data": {"property": {
            "certificate_type": "SHM", "certificate_no": "12345", "auction_url": "https://lelang.go.id/item/abc"
        }}}
    }
    same_certificate = {"certificate_type": "SHM", "certificate_no": "12345", "name": "Nama berbeda"}
    match = property_identity_match(same_certificate, existing)
    assert match == {"match_basis": "Nomor sertifikat cocok", "match_strength": "HIGH"}

    same_lot_and_address = {
        "lot_code": "H1-35", "address": "Perumahan Jade Sudimoro, Tulangan, Sidoarjo"
    }
    match = property_identity_match(same_lot_and_address, existing)
    assert match and match["match_basis"] == "Kode lot dan alamat lengkap cocok"

    name_only = {"name": "Jade Sudimoro H1-35"}
    assert property_identity_match(name_only, existing) is None

    found = find_property_identity_matches(same_lot_and_address, [existing])
    assert len(found) == 1
    assert found[0]["property_id"] == "PROP-JADE"

    no_lot_existing = {
        "property_id": "PROP-JADE-UNIT",
        "name": "Jade Sudimoro H1-35",
        "address": "Perumahan Jade Sudimoro Blok H1-35, Dusun Sudimoro Selatan, Tulangan, Sidoarjo",
    }
    same_unit = {
        "name": "Jade Sudimoro H1-35",
        "address": "Perumahan Jade Sudimoro Blok H1-35, Dusun Sudimoro Selatan, Tulangan, Sidoarjo",
    }
    assert property_identity_match(same_unit, no_lot_existing)["match_basis"] == "Alamat spesifik dan nama unit cocok"


def test_auction_event_id_is_stable_for_same_event_and_changes_for_reauction():
    same_event = {
        "auction_date": "2026-12-23",
        "auction_office": "KPKNL Sidoarjo",
        "seller": "BRI KC Surabaya Diponegoro",
        "auction_limit": 130000000,
    }
    first = build_auction_event_id("PROP-JADE", same_event)
    revised_limit = {**same_event, "auction_limit": 120000000, "seller": "Bank berbeda setelah koreksi"}
    assert first == build_auction_event_id("PROP-JADE", revised_limit)
    relisted = {**same_event, "auction_date": "2027-02-15"}
    assert first != build_auction_event_id("PROP-JADE", relisted)
    assert build_auction_event_id("PROP-JADE", {"auction_date": "", "auction_url": ""}) == ""


def test_google_sheets_rows_keep_intake_event_link_and_risk_payload_fields():
    db = object.__new__(GoogleSheetsDB)
    intake_row = db._row_values("INITIAL_ANALYSIS_INTAKES", {
        "intake_id": "ANL-1-INTAKE", "property_id": "PROP-1", "analysis_id": "ANL-1",
        "auction_event_id": "AUC-123", "payload": {"source": {"raw_text": "source"}},
    })
    assert intake_row[SCHEMA["INITIAL_ANALYSIS_INTAKES"].index("auction_event_id")] == "AUC-123"
    assert intake_row[SCHEMA["INITIAL_ANALYSIS_INTAKES"].index("payload_json")]
    risk_row = db._row_values("RISK_REGISTER", {
        "risk_id": "ANL-1-RISK01", "exit_price_discount_pct": 7.5,
        "holding_delay_months": 2, "impact_basis": "Banjir setempat",
        "hard_stop_confirmed": True, "payload": {"risk_description": "Banjir"},
    })
    risk_values = dict(zip(SCHEMA["RISK_REGISTER"], risk_row))
    assert risk_values["exit_price_discount_pct"] == 7.5
    assert risk_values["holding_delay_months"] == 2
    assert risk_values["impact_basis"] == "Banjir setempat"
    assert risk_values["hard_stop_confirmed"] is True
    assert risk_values["payload_json"]


def test_new_storage_tabs_and_risk_columns_are_additive_and_include_all_risk_details():
    assert "INITIAL_ANALYSIS_INTAKES" in SCHEMA
    assert SCHEMA["INITIAL_ANALYSIS_INTAKES"][-1] == "auction_event_id"
    assert "AUCTION_EVENTS" in SCHEMA
    assert SCHEMA["RISK_REGISTER"][-5:] == [
        "exit_price_discount_pct", "holding_delay_months", "impact_basis", "hard_stop_confirmed", "payload_json"
    ]


def test_google_sheets_schema_migration_appends_columns_and_adds_tabs_without_dropping_rows():
    class FakeWorksheet:
        def __init__(self, title, headers=None):
            self.title = title
            self.rows = [list(headers or [])] if headers else []

        def row_values(self, row_number):
            return list(self.rows[row_number - 1]) if len(self.rows) >= row_number else []

        def update(self, range_name=None, values=None, value_input_option=None):
            if range_name and range_name.startswith("A1:"):
                if not self.rows:
                    self.rows.append(list(values[0]))
                else:
                    self.rows[0] = list(values[0])

    class FakeBook:
        def __init__(self, worksheets):
            self._worksheets = list(worksheets)

        def worksheets(self):
            return list(self._worksheets)

        def add_worksheet(self, title, rows, cols):
            sheet = FakeWorksheet(title)
            self._worksheets.append(sheet)
            return sheet

    old_risk_headers = SCHEMA["RISK_REGISTER"][:13]
    existing_sheets = [
        FakeWorksheet(title, old_risk_headers if title == "RISK_REGISTER" else headers)
        for title, headers in SCHEMA.items()
        if title not in {"INITIAL_ANALYSIS_INTAKES", "AUCTION_EVENTS"}
    ]
    risk_sheet = next(sheet for sheet in existing_sheets if sheet.title == "RISK_REGISTER")
    risk_sheet.rows.append(["RISK-OLD", "PROP-OLD", "ANL-OLD"] + [""] * (len(old_risk_headers) - 3))
    book = FakeBook(existing_sheets)
    db = object.__new__(GoogleSheetsDB)
    db.book = book
    db.ensure_schema()

    titles = {sheet.title for sheet in book.worksheets()}
    assert "INITIAL_ANALYSIS_INTAKES" in titles
    assert "AUCTION_EVENTS" in titles
    assert risk_sheet.row_values(1) == SCHEMA["RISK_REGISTER"]
    assert risk_sheet.row_values(2)[0] == "RISK-OLD"
