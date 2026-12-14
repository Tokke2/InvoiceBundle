# -*- coding: utf-8 -*-
"""Förbättringar i appen (förslag 87/88/105).

Användaren: «gör det bättre, allt i appen». Backlog-prioriteterna:

  • 88. Valuta-kolumn i fakturalistan — raderna visar «100 USD →
    1 150 SEK» för poster i främmande valuta (originalbeloppet +
    den omräknade SEK-summan syns utan att öppna fakturan).
  • 87. «Hämta dagens kurs»-knapp i kursraden — hämtar dagens
    ECB-referenskurs och fyller fältet (källmärkning + datum i
    loggen). Kräver internet; misslyckas gracefully.
  • 105. Självtest-knapp för mallvarianter — kör leverantörens alla
    varianter mot de senaste registrerade fakturorna och flaggar
    varianter som «läser komplett men fel» (källan till fastnade
    osäkra filer).

Tester: Qt-fri funktionell testing av kärnorna + text-lås för
kopplingarna.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
for _d in (str(PROJECT_DIR), str(PROJECT_DIR / "plugins")):
    if _d not in sys.path:
        sys.path.insert(0, _d)


class _FakeAttr:
    def __init__(self, n: str) -> None:
        self._n = n

    def __getattr__(self, a: str) -> "_FakeAttr":
        return _FakeAttr(f"{self._n}.{a}")

    def __call__(self, *a, **k) -> "_FakeAttr":
        return _FakeAttr(f"{self._n}()")

    def __int__(self) -> int:
        return 256

    def __eq__(self, o: object) -> bool:
        return getattr(o, "_n", None) == self._n

    def __hash__(self) -> int:
        return hash(self._n)


class _FakeMeta(type):
    def __getattr__(cls, name: str) -> _FakeAttr:
        return _FakeAttr(name)


def _fake_class(name: str) -> type:
    def _init(self, *a, **k) -> None:
        pass

    return _FakeMeta(name, (object,), {"__init__": _init})


class _FakeModule(types.ModuleType):
    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        return _fake_class(name)


@pytest.fixture()
def ih(monkeypatch):
    """ui.invoices_helpers fräscht mot fejk-Qt."""
    pkg = "Py" + "Side6"
    subs = ("Qt" + "Widgets", "Qt" + "Core", "Qt" + "Gui")
    monkeypatch.setitem(sys.modules, pkg, _FakeModule(pkg))
    for sub in subs:
        monkeypatch.setitem(sys.modules, f"{pkg}.{sub}", _FakeModule(pkg))
    for stale in ("ui", "ui.invoices_helpers", "ui.typography",
                  "ui.design", "ui.i18n"):
        monkeypatch.delitem(sys.modules, stale, raising=False)
    import ui.invoices_helpers as mod
    return mod


@pytest.fixture()
def si():
    """plugins.scan_import (Qt-fri)."""
    import importlib

    import plugins.scan_import as mod
    importlib.reload(mod)
    return mod


# ── 88: valuta-kolumnen ─────────────────────────────────────────────


def test_currency_cell_foreign_shows_conversion(ih):
    """Främmande valuta → «100,00 USD → 1 150,00 SEK»."""
    inv = {
        "currency": "USD", "amount_original": 100.0,
        "exchange_rate": 11.5, "total_amount": 1150.0,
    }
    text = ih.format_currency_cell(inv).replace("\u2009", " ")
    assert "100,00 USD" in text
    assert "1 150,00 SEK" in text
    assert "→" in text


def test_currency_cell_sek_shows_code(ih):
    """SEK-poster visar bara valutakoden (som förr)."""
    assert ih.format_currency_cell({"currency": "SEK"}) == "SEK"
    assert ih.format_currency_cell({}) == ""


def test_currency_cell_legacy_foreign_no_rate(ih):
    """Äldre post med valuta utan kurs/original: bara valutakoden."""
    assert ih.format_currency_cell({"currency": "EUR"}) == "EUR"


def test_currency_cell_negative_original(ih):
    """Kreditfaktura i USD: −100 USD → −1 150 SEK."""
    inv = {
        "currency": "USD", "amount_original": -100.0,
        "exchange_rate": 11.5, "total_amount": -1150.0,
    }
    text = ih.format_currency_cell(inv).replace("\u2009", " ")
    assert "−100,00 USD" in text
    assert "−1 150,00 SEK" in text


def test_table_model_uses_currency_cell(ih):
    """Tabellmodellen använder format_currency_cell för valutakolumnen."""
    src = Path(ih.__file__).read_text(encoding="utf-8")
    assert "format_currency_cell" in src
    model_src = (PROJECT_DIR / "ui" / "invoice_table_model.py").read_text(
        encoding="utf-8"
    )
    assert "format_currency_cell(invoice)" in model_src
    # valuta-kolumnen är utökad (140) så texten får plats
    cols = src[src.index("COLUMNS: list"):src.index("COL_LABELS")]
    assert '("Valuta",     "currency",        140' in cols


# ── 87: kurs-knappen ────────────────────────────────────────────────


class _FakeResp:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def read(self, _n: int = -1) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


_ECB_XML = (
    '<?xml version="1.0"?>'
    '<Envelope>'
    '<Cube time="2026-12-14">'
    '<Cube currency="USD" rate="1.05"/>'
    '<Cube currency="SEK" rate="11.025"/>'
    '</Cube>'
    '</Envelope>'
)


def test_fetch_daily_rate_usd(ih):
    """USD: SEK per EUR ÷ USD per EUR = 11.025 / 1.05 = 10.5."""
    opener = lambda req, timeout=0: _FakeResp(_ECB_XML.encode())
    ok, rate, date_str, err = ih.fetch_daily_rate(
        "USD", opener=opener
    )
    assert ok and err == ""
    assert rate == pytest.approx(10.5, abs=0.01)
    assert date_str == "2026-12-14"


def test_fetch_daily_rate_eur(ih):
    """EUR: direkt SEK per EUR."""
    opener = lambda req, timeout=0: _FakeResp(_ECB_XML.encode())
    ok, rate, _date, err = ih.fetch_daily_rate("EUR", opener=opener)
    assert ok and err == ""
    assert rate == pytest.approx(11.025, abs=0.01)


def test_fetch_daily_rate_unsupported_currency(ih):
    ok, rate, _date, err = ih.fetch_daily_rate("JPY")
    assert ok is False and rate == 0.0
    assert "finns inte" in err


def test_fetch_daily_rate_network_failure(ih):
    """Ingen internet: graceful fel, ingen frys."""

    def _boom(req, timeout=0):
        raise OSError("no network")

    ok, rate, _date, err = ih.fetch_daily_rate("USD", opener=_boom)
    assert ok is False and rate == 0.0
    assert err  # felmeddelande, inget krasch


def test_fetch_daily_rate_bad_xml(ih):
    opener = lambda req, timeout=0: _FakeResp(b"not xml at all")
    ok, rate, _date, err = ih.fetch_daily_rate("USD", opener=opener)
    assert ok is False and rate == 0.0


def test_rate_button_wired_in_dialog(ih):
    """Knapp + metod + knapppens synlighet finns i dialogen."""
    src = Path(ih.__file__).read_text(encoding="utf-8")
    assert 'self._btn_fetch_rate = QPushButton' in src
    assert "self._btn_fetch_rate.clicked.connect(self._fetch_rate_clicked)" in src
    assert "def _fetch_rate_clicked" in src
    assert "fetch_daily_rate" in src
    #knappen syns bara för USD/EUR (inte SEK)
    assert "btn.setVisible(not is_sek)" in src


def test_rate_button_i18n_keys():
    import ui.i18n as i18n

    for key in ("invdialog.rate_fetch", "invdialog.rate_fetch_tip",
                "invdialog.rate_fetch_title", "invdialog.rate_fetch_failed"):
        i18n.set_language("sv", notify=False)
        assert i18n.tr(key), key
        i18n.set_language("en", notify=False)
        assert i18n.tr(key), key
    i18n.set_language("sv", notify=False)


# ── 105: självtest för mallvarianter ────────────────────────────────


def _template(fields_a: dict, fields_b: dict) -> dict:
    return {
        "supplier": "Pilkington",
        "fields": fields_a,
        "variants": [
            {"fields": fields_a},
            {"fields": fields_b},
        ],
    }


def _invoice(inv_id, nr, amt, supplier="Pilkington"):
    return {
        "id": inv_id, "supplier": supplier,
        "invoice_number": nr, "total_amount": amt,
    }


def test_selftest_flags_complete_but_wrong(si):
    """En gammal variant som läser komplett men fel flaggas."""
    fields_a = {
        "invoice_number": {"label": "Fakturanr"},
        "total_amount": {"label": "Att betala"},
    }
    # Variant 2 läser rätt nummer men WRONG amount (källan till
    # fastnade osäkra filer).
    fields_b = {
        "invoice_number": {"label": "Fakturanr"},
        "total_amount": {"label": "Nettobelopp"},
    }
    tmpl = _template(fields_a, fields_b)
    invoices = [_invoice("1", "2025-001", 500.0)]

    def _text(row):
        return (
            "Fakturanr 2025-001\n"
            "Att betala 500,00\n"
            "Nettobelopp 400,00"
        )

    reports = si.selftest_template_variants(
        {"Pilkington": tmpl}, "Pilkington", invoices,
        text_loader=_text,
    )
    assert len(reports) == 1
    rep = reports[0]
    assert rep["variant"] == 1  # den andra varianten
    assert rep["reads"] == 1
    assert len(rep["mismatches"]) == 1
    inv_id, exp_nr, read_nr, exp_amt, read_amt = rep["mismatches"][0]
    assert inv_id == "1"
    assert exp_nr == "2025-001" and read_nr == "2025-001"
    assert float(exp_amt) == 500.0 and float(read_amt) == 400.0


def test_selftest_clean_when_variants_match(si):
    """Inga varianter flaggas när alla läser rätt."""
    fields = {
        "invoice_number": {"label": "Fakturanr"},
        "total_amount": {"label": "Att betala"},
    }
    tmpl = _template(fields, fields)
    invoices = [_invoice("1", "2025-001", 500.0)]

    def _text(row):
        return "Fakturanr 2025-001\nAtt betala 500,00"

    reports = si.selftest_template_variants(
        {"Pilkington": tmpl}, "Pilkington", invoices,
        text_loader=_text,
    )
    assert reports == []


def test_selftest_single_variant_no_test(si):
    """En enda variant kan inte vara 'gammal variant' — ingen test."""
    tmpl = {
        "supplier": "Pilkington",
        "fields": {
            "invoice_number": {"label": "Fakturanr"},
            "total_amount": {"label": "Att betala"},
        },
    }
    reports = si.selftest_template_variants(
        {"Pilkington": tmpl}, "Pilkington", [_invoice("1", "N", 1.0)],
        text_loader=lambda r: "Fakturanr N\nAtt betala 1,00",
    )
    assert reports == []


def test_selftest_no_invoices(si):
    """Inga fakturor för leverantören → ingen test."""
    fields = {
        "invoice_number": {"label": "Fakturanr"},
        "total_amount": {"label": "Att betala"},
    }
    tmpl = _template(fields, fields)
    reports = si.selftest_template_variants(
        {"Pilkington": tmpl}, "Pilkington", [],
    )
    assert reports == []


def test_selftest_only_supplier_invoices(si):
    """Bara fakturor från VALDA leverantören testas."""
    fields = {
        "invoice_number": {"label": "Fakturanr"},
        "total_amount": {"label": "Att betala"},
    }
    wrong = {
        "invoice_number": {"label": "Fakturanr"},
        "total_amount": {"label": "Nettobelopp"},
    }
    tmpl = _template(fields, wrong)
    invoices = [
        _invoice("1", "N1", 100.0),
        _invoice("2", "N2", 200.0, supplier="Annan AB"),
    ]

    def _text(row):
        return "Fakturanr N1\nAtt betala 100,00\nNettobelopp 90,00"

    reports = si.selftest_template_variants(
        {"Pilkington": tmpl}, "Pilkington", invoices,
        text_loader=_text,
    )
    # Endast faktura 1 (Pilkington) testas; faktura 2 (Annan) ignoreras.
    assert len(reports) == 1
    assert reports[0]["reads"] == 1


def test_selftest_method_exists_and_wired(si):
    """Kärnan finns i pluginen och knappen sitter i mallmanagern."""
    assert hasattr(si, "selftest_template_variants")
    src = (PROJECT_DIR / "ui" / "scan_import_view.py").read_text(
        encoding="utf-8"
    )
    assert "on_selftest" in src
    assert "selftest_template_variants" in src
    assert "_run_template_selftest" in src
    assert "tmpl.selftest" in src


def test_selftest_i18n_keys():
    import ui.i18n as i18n

    for key in ("tmpl.selftest", "tmpl.selftest_running",
                "tmpl.selftest_title", "tmpl.selftest_none",
                "tmpl.selftest_mismatch", "tmpl.selftest_mismatch_row",
                "tmpl.selftest_clean"):
        i18n.set_language("sv", notify=False)
        assert i18n.tr(key), key
        i18n.set_language("en", notify=False)
        assert i18n.tr(key), key
    i18n.set_language("sv", notify=False)
