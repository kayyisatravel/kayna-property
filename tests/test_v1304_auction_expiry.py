from __future__ import annotations

from datetime import date
from core.auction_dates import partition_properties_by_auction_date, property_auction_date
from core.dashboard import build_dashboard_view


def test_property_selector_separates_expired_auctions_but_keeps_records_and_undated_rows():
    today = date(2026, 12, 4)
    props = [
        {"property_id": "P-PAST", "auction_date": "2026-12-03", "payload": {}},
        {"property_id": "P-TODAY", "auction_date": "2026-12-04", "payload": {}},
        {"property_id": "P-FUTURE", "auction_date": "2026-12-23", "payload": {}},
        {"property_id": "P-UNDATED", "auction_date": "", "payload": {}},
        {"property_id": "P-LEGACY", "auction_date": "", "payload": {
            "input_data": {"property": {"auction_date": "2026-11-30"}}
        }},
    ]
    current, expired = partition_properties_by_auction_date(props, today=today)
    assert [x["property_id"] for x in current] == ["P-TODAY", "P-FUTURE", "P-UNDATED"]
    assert [x["property_id"] for x in expired] == ["P-PAST", "P-LEGACY"]
    # The function partitions only; no row is deleted or mutated.
    assert len(props) == 5
    assert property_auction_date(props[-1]) == date(2026, 11, 30)


def test_dashboard_upcoming_agenda_does_not_show_any_expired_auction_or_deposit_date():
    today = date(2026, 12, 4)
    properties = [
        {
            "property_id": "P-PAST", "name": "Lelang Lewat", "lot_code": "OLD",
            "auction_date": "2026-12-03", "lifecycle_status": "PROSPECT",
            "payload": {"input_data": {"property": {
                "auction_date": "2026-12-03", "deposit_deadline": "2026-12-02"
            }}}
        },
        {
            "property_id": "P-FUTURE", "name": "Jade Sudimoro H1-35", "lot_code": "JYH7X4",
            "auction_date": "2026-12-23", "lifecycle_status": "PROSPECT",
            "payload": {"input_data": {"property": {
                "auction_date": "2026-12-23", "deposit_deadline": "2026-12-22"
            }}}
        },
    ]
    view = build_dashboard_view(properties, [], [], [], [], today=today)
    agenda = view["auction_events"]
    assert len(agenda) == 2
    assert {row["property"] for row in agenda} == {"Jade Sudimoro H1-35"}
    assert all(row["days"] >= 0 for row in agenda)
    assert view["summary"]["upcoming_auction_events"] == 2


def test_dashboard_does_not_retain_stale_deposit_deadline_when_auction_is_still_future():
    today = date(2026, 12, 4)
    properties = [{
        "property_id": "P-1", "name": "Future Auction", "lifecycle_status": "PROSPECT",
        "auction_date": "2026-12-23",
        "payload": {"input_data": {"property": {
            "auction_date": "2026-12-23", "deposit_deadline": "2026-12-03"
        }}}
    }]
    view = build_dashboard_view(properties, [], [], [], [], today=today)
    assert len(view["auction_events"]) == 1
    assert view["auction_events"][0]["event"] == "Tanggal lelang"
    assert view["auction_events"][0]["date"] == "2026-12-23"
