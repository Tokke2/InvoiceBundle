"""Årsrapport per leverantör (förslag 66, beskod 52).

Användaren valde ID 66 från batch 6: tabell i Historik — antal
fakturor + totalbelopp per leverantör och år, klickbar rad →
Historik filtrerad på den leverantören/året. Helt lokalt ur
arkivposterna (data/betalda/), ingen grafikmotor.

ui/yearly_report är Qt-fri → FUNKTIONELLA tester; kopplingarna i
ui/history_view (Qt-fil) låses med text-kontrakt enligt etablerat
mönster.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from ui.yearly_report import (  # noqa: E402
    build_yearly_report,
    record_year,
)

HIST = PROJECT_DIR / "ui" / "history_view.py"


def _mk(supplier, amount, payment="", date="", status="Betald"):
    return {
        "supplier": supplier,
        "total_amount": amount,
        "payment_date": payment,
        "date": date,
        "status": status,
    }


# ── record_year (funktionell) ────────────────────────────────────────


def test_record_year_prefers_payment_date():
    assert record_year(_mk("A", 100, payment="2024-03-01",
                           date="2023-11-02")) == "2024"


def test_record_year_falls_back_to_invoice_date():
    assert record_year(_mk("A", 100, date="2023-11-02")) == "2023"


def test_record_year_invalid_is_empty():
    assert record_year(_mk("A", 100, payment="saknas", date="")) == ""
    assert record_year({}) == ""
    assert record_year(None) == ""
    assert record_year(_mk("A", 100, payment="24-03-01")) == ""


# ── build_yearly_report (funktionell) ────────────────────────────────


def test_report_groups_by_supplier_and_year():
    records = [
        _mk("Pilkington", 1000, payment="2024-01-15"),
        _mk("Pilkington", 2000, payment="2024-06-01"),
        _mk("Pilkington", 3000, payment="2023-02-02"),
        _mk("Ellevio", 500, payment="2024-01-20"),
    ]
    report = build_yearly_report(records)
    rows = {(r["supplier"], r["year"]): r for r in report["rows"]}
    assert rows[("Pilkington", "2024")]["count"] == 2
    assert rows[("Pilkington", "2024")]["amount"] == 3000.0
    assert rows[("Pilkington", "2023")]["amount"] == 3000.0
    assert rows[("Ellevio", "2024")]["count"] == 1
    assert report["grand"] == {"count": 4, "amount": 6500.0}


def test_report_year_from_invoice_date_when_unpaid():
    records = [_mk("A", 100, date="2022-05-05")]
    report = build_yearly_report(records)
    assert report["rows"][0]["year"] == "2022"


def test_report_credits_count_negative():
    records = [
        _mk("A", 1000, payment="2024-01-01"),
        _mk("A", -250, payment="2024-02-01", status="Makulerad"),
    ]
    report = build_yearly_report(records)
    assert report["rows"][0]["amount"] == 750.0
    assert report["rows"][0]["count"] == 2


def test_report_sorted_supplier_then_year():
    records = [
        _mk("b", 1, payment="2025-01-01"),
        _mk("B", 1, payment="2024-01-01"),
        _mk("a", 1, payment="2024-01-01"),
    ]
    report = build_yearly_report(records)
    keys = [(r["supplier"], r["year"]) for r in report["rows"]]
    assert keys == [("a", "2024"), ("B", "2024"), ("b", "2025")]


def test_report_missing_supplier_and_year_get_placeholder():
    records = [{"total_amount": 10}]
    report = build_yearly_report(records)
    assert report["rows"][0]["supplier"] == "—"
    assert report["rows"][0]["year"] == "—"


def test_report_empty():
    report = build_yearly_report([])
    assert report == {"rows": [], "grand": {"count": 0, "amount": 0.0}}
    report = build_yearly_report(None)
    assert report["rows"] == []


def test_report_bad_amounts_are_zero():
    records = [{"supplier": "A", "payment_date": "2024-01-01",
                "total_amount": "fel"}]
    report = build_yearly_report(records)
    assert report["rows"][0]["amount"] == 0.0
    assert report["rows"][0]["count"] == 1


# ── Kopplings-lås (history_view är Qt-bundet) ────────────────────────


def test_filter_history_has_year_param():
    t = HIST.read_text(encoding="utf-8")
    assert 'records: list[dict], query: str = "", supplier: str = "",' in t
    assert "year: str = \"\"," in t
    assert "record_year(r) != yr" in t


def test_view_wires_button_chip_and_pick():
    t = HIST.read_text(encoding="utf-8")
    # knapp + ikon + koppling
    assert 'tr("history.report_btn")' in t
    assert 'bind_icon(self._btn_report, "invoices", size=15)' in t
    assert "self._btn_report.clicked.connect(self._open_yearly_report)" in t
    # år-chip
    assert "self._btn_report_year.clicked.connect(self._clear_report_year)" in t
    assert "history.report_year_chip" in t
    # state + refresh använder året
    assert "self._report_year: str = \"\"" in t
    assert "year=self._report_year," in t
    # pick: blockSignals + findData (ingen dubbel-refresh)
    assert "combo.blockSignals(True)" in t
    assert "combo.setCurrentIndex(max(idx, 0))" in t
    # dialog bygger Qt-fritt + klick väljer
    assert "report = build_yearly_report(records or [])" in t
    assert "self._table.cellClicked.connect(self._pick_row)" in t
    assert "self.picked = (supplier, year)" in t
    assert "tr('common.close')" in t


def test_i18n_report_keys_sv_en():
    t = (PROJECT_DIR / "ui" / "i18n.py").read_text(encoding="utf-8")
    for key, sv, en in (
        ("history.report_btn", "Årsrapport", "Yearly report"),
        ("history.report_title", "Årsrapport per leverantör",
         "Yearly report per supplier"),
        ("history.report_hint", "Klicka på en rad",
         "Click a row"),
        ("history.report_year_chip", "År {year}", "Year {year}"),
        ("history.report_total", "Totalt: {n}",
         "Total: {n}"),
    ):
        assert f'"{key}":' in t, key
        assert sv in t, sv
        assert en in t, en


def test_yearly_report_module_is_shipped():
    t = (PROJECT_DIR / "build_release.py").read_text(encoding="utf-8")
    assert '"ui/yearly_report.py"' in t


def test_changed_files_still_compile():
    import py_compile

    for f in (
        "ui/yearly_report.py",
        "ui/history_view.py",
        "ui/i18n.py",
        "build_release.py",
    ):
        py_compile.compile(str(PROJECT_DIR / f), doraise=True)
