# -*- coding: utf-8 -*-
"""Valuta + växelkurs vid registrering (beskod 70).

Krav: «kunna välja valuta när man registrerar fakturor, väljer man
USD tex så ska beloppet bli 11.5 per SEK».

Regler:
  • InvoiceDialog har redan en valutarälare (SEK/EUR/USD/NOK/DKK/
    GBP/CHF) men inget belopp konverterades — valutan var bara en
    etikett. Nu: främmande valuta KRÄVER en kurs (SEK per valutaenhet,
    t.ex. 11,5 för USD) och SEK-beloppet = belopp × kurs sparas i
    total_amount — summeringar/dashboard/export räknar oförändrat
    i SEK.
  • Kursraden + live-förhandsgranskningen ("100 USD × 11,5 =
    1 150,00 SEK") syns ENDAST för främmande valuta.
  • Standardkurs: USD = 11,5 (användarens exempel). Senast använda
    kurs per valuta sparas i settings["exchange_rates"] och förifylls
    nästa gång (vinner över standarden).
  • Registrering blockeras utan positiv kurs (tydligt meddelande).
  • Poster sparar amount_original (valutabeloppet, signerat) +
    exchange_rate — redigering visar originalbeloppet igen; gamla
    poster utan kurs redigeras med kurs 1,0 (värdet bevaras exakt).
  • Kreditfaktura: kursen tillämpas på det signerade beloppet
    (−100 USD × 11,5 = −1 150,00 SEK).

Qt-filer kan inte importeras i sandboxen (libGL) → Qt-fri
FUNKTIONELL testning av hjälparna via fejk-Qt-import (mönstret från
test_generated_pdf_home) + ast-exekvering av dialogens metodkod +
text-lås för kopplingarna.
"""

from __future__ import annotations

import ast
import sys
import types
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

HELPERS = PROJECT_DIR / "ui" / "invoices_helpers.py"
I18N = PROJECT_DIR / "ui" / "i18n.py"


# ── fejk-Qt (samma mönster som test_generated_pdf_home.py) ───────────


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
                  "ui.design"):
        monkeypatch.delitem(sys.modules, stale, raising=False)
    import ui.invoices_helpers as mod
    return mod


# ── Funktionellt: standardkurser + Qt-fria hjälpare ──────────────────


def test_default_usd_rate_is_user_example(ih):
    """Användarens exempel: 1 USD = 11,5 SEK.

    Beskod 85: valutarullen är SLUTEN — SEK (standard) + USD + EUR,
    inget annat."""
    assert ih.DEFAULT_EXCHANGE_RATES["USD"] == 11.5
    assert ih.CURRENCIES[0] == "SEK"  # SEK förvald
    assert ih.CURRENCIES == ["SEK", "USD", "EUR"]  # sluten rull, inga andra


def test_parse_exchange_rate(ih):
    assert ih.parse_exchange_rate("11,5") == 11.5
    assert ih.parse_exchange_rate("11.50") == 11.5
    assert ih.parse_exchange_rate(" 11,50 ") == 11.5
    assert ih.parse_exchange_rate("11,5 SEK") == 11.5
    assert ih.parse_exchange_rate("") is None
    assert ih.parse_exchange_rate("abc") is None
    assert ih.parse_exchange_rate("0") is None
    assert ih.parse_exchange_rate("-3") is None


def test_compute_sek_amount(ih):
    assert ih.compute_sek_amount(100, 11.5) == 1150.0
    assert ih.compute_sek_amount(-100, 11.5) == -1150.0  # kredit
    assert ih.compute_sek_amount(333.333, 3) == 1000.0  # 999,999 → 1 000,00
    assert ih.compute_sek_amount(1, 0.123456) == 0.12


def test_format_rate_and_preview_sv(ih):
    assert ih.format_rate_sv(11.5) == "11,5"
    assert ih.format_rate_sv(11.55) == "11,55"
    assert ih.format_rate_sv(1.0) == "1"
    assert ih.format_rate_sv(0.5) == "0,5"
    preview = ih.format_sek_preview(100, "USD", 11.5).replace(
        "\u2009", " "
    )
    assert "100,00 USD" in preview
    assert "11,5" in preview
    assert "1 150,00 SEK" in preview


# ── Ast-exekvering: dialogens riktiga metodkod ───────────────────────


def _extract_method(name: str) -> str:
    src = HELPERS.read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "InvoiceDialog":
            for item in node.body:
                if (isinstance(item, ast.FunctionDef)
                        and item.name == name):
                    return ast.get_source_segment(src, item)
    raise AssertionError(f"InvoiceDialog.{name} saknas")


class _FakeCombo:
    def __init__(self, text: str) -> None:
        self._t = text

    def currentText(self):
        return self._t


class _FakeAmount:
    """AmountLineEdit-yta: text + value + setValue."""

    def __init__(self, text: str = "") -> None:
        self._t = text

    def text(self):
        return self._t

    def value(self):
        raw = self._t.replace(" ", "").replace(",", ".")
        try:
            return float(raw) if raw else 0.0
        except ValueError:
            return 0.0

    def setValue(self, v: float) -> None:
        self._t = f"{v:.2f}".replace(".", ",").rstrip("0").rstrip(",")


class _FakeLabel:
    def __init__(self) -> None:
        self.text = ""

    def setText(self, s: str) -> None:
        self.text = str(s)

    def setVisible(self, v: bool) -> None:
        pass


class _FakeSettings:
    def __init__(self, data=None):
        self.data = dict(data or {})
        self.saved: dict = {}

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        self.saved[key] = value


def _dialog(ih, currency: str, amount_text: str, rate_text: str = "",
            saved_rates: dict | None = None):
    """En yta som EXEKVERAR dialogens RIKTIGA metoder mot."""
    records: list = []

    def _fake_tr(key, **fmt):
        return key + ("|" + ",".join(f"{k}={v}" for k, v in fmt.items()))

    def _capture_alog(*a, **k):
        return None

    ns: dict = {
        "tr": _fake_tr,
        "_get_alog": lambda: _capture_alog,
        "logging": types.SimpleNamespace(
            DEBUG=10, INFO=20, WARNING=30, ERROR=40,
            getLogger=lambda *a: types.SimpleNamespace(
                debug=lambda *a, **k: None,
                info=lambda *a, **k: None,
                warning=lambda *a, **k: None,
                error=lambda *a, **k: None,
                log=lambda *a, **k: None,
            ),
        ),
        "sys": sys,
        "Path": Path,
        "Any": object,
        "QMessageBox": types.SimpleNamespace(
            warning=lambda *a, **k: records.append(
                ("warn", str(a[2] if len(a) > 2 else a))
            ),
            question=lambda *a, **k: 0,
        ),
    }
    for m in ("parse_exchange_rate", "compute_sek_amount",
              "format_rate_sv", "format_sek_preview",
              "fmt_amount", "DEFAULT_EXCHANGE_RATES"):
        ns[m] = getattr(ih, m)
    code = "\n\n".join(
        _extract_method(m) for m in (
            "_currency", "_rate_for", "_current_rate",
            "_on_currency_changed", "_update_sek_preview",
            "_save_rate_memory",
        )
    )
    exec(compile(code, str(HELPERS), "exec"), ns)

    d = types.SimpleNamespace()
    settings = _FakeSettings(
        {"exchange_rates": saved_rates} if saved_rates is not None else {}
    )
    app_core = types.SimpleNamespace(settings=settings)
    d._saved_rates = {
        str(k): float(v) for k, v in settings.data[
            "exchange_rates"
        ].items()
    } if settings.data.get("exchange_rates") else {}
    d._app_core = app_core
    d.f_currency = _FakeCombo(currency)
    d.f_total = _FakeAmount(amount_text)
    d.f_rate = _FakeAmount(rate_text)
    d._lbl_amount_suffix = _FakeLabel()
    d._lbl_rate_suffix = _FakeLabel()
    d._lbl_sek_preview = _FakeLabel()
    d._rate_row = _FakeLabel()
    for m in ("_currency", "_rate_for", "_current_rate",
              "_on_currency_changed", "_update_sek_preview",
              "_save_rate_memory"):
        setattr(d, m, ns[m].__get__(d))
    return d, records, settings


def test_dialog_sek_hides_rate_and_labels_kr(ih):
    d, records, settings = _dialog(ih, "SEK", "1 500,00")
    d._on_currency_changed()
    assert d._lbl_amount_suffix.text == "kr"
    assert d._lbl_sek_preview.text == ""  # dold → ingen text


def test_dialog_usd_prefills_user_default_and_previews(ih):
    """USD utan sparad kurs → 11,5 förifylls (användarens exempel)
    och förhandsgranskningen räknar 100 USD → 1 150,00 SEK."""
    d, records, settings = _dialog(ih, "SEK", "100")
    d.f_currency = _FakeCombo("USD")
    d._on_currency_changed()
    assert d.f_rate.value() == 11.5
    assert d._lbl_rate_suffix.text == "SEK per USD"
    assert d._lbl_amount_suffix.text == "USD"
    prev = d._lbl_sek_preview.text.replace("\u2009", " ")
    assert "1 150,00 SEK" in prev
    assert "100,00 USD" in prev


def test_dialog_usd_saved_rate_wins_over_default(ih):
    d, records, settings = _dialog(
        ih, "SEK", "100", saved_rates={"USD": 10.75}
    )
    d.f_currency = _FakeCombo("USD")
    d._on_currency_changed()
    assert d.f_rate.value() == 10.75  # senast använd — inte 11,5


def test_dialog_unknown_currency_no_prefill_and_prompt(ih):
    d, records, settings = _dialog(ih, "SEK", "100")
    d.f_currency = _FakeCombo("GBP")  # ingen standard, ingen sparad
    d._on_currency_changed()
    assert d.f_rate.value() == 0.0  # tomt → användaren måste ange
    assert "invdialog.rate_needed" in d._lbl_sek_preview.text


def test_dialog_rate_memory_saved(ih):
    d, records, settings = _dialog(ih, "USD", "100", "11,5")
    d._save_rate_memory("USD", 11.5)
    assert settings.data["exchange_rates"]["USD"] == 11.5
    assert d._saved_rates["USD"] == 11.5


def _amount_ns(ih):
    ns: dict = {
        "parse_exchange_rate": ih.parse_exchange_rate,
        "compute_sek_amount": ih.compute_sek_amount,
        "round": round,
    }
    code = _extract_method("_amount_and_rate")
    exec(compile(code, str(HELPERS), "exec"), ns)
    return ns


def test_amount_sek_unchanged_semantics(ih):
    """_amount_and_rate (riktig metod): SEK → total = beloppet,
    kurs 1.0, original = signerat belopp."""
    ns = _amount_ns(ih)
    d = types.SimpleNamespace(
        f_sign=types.SimpleNamespace(currentData=lambda: +1),
        f_total=_FakeAmount("1 500,00"),
    )
    d._currency = lambda: "SEK"
    d.f_rate = _FakeAmount("")
    total, orig, rate = ns["_amount_and_rate"](d)
    assert total == 1500.0
    assert rate == 1.0
    assert orig == 1500.0


def test_amount_usd_converts_with_rate(ih):
    """_amount_and_rate: 100 USD × 11,5 = 1 150,00 SEK i total;
    original = 100 (valutabeloppet), kurs = 11.5."""
    ns = _amount_ns(ih)
    d = types.SimpleNamespace(
        f_sign=types.SimpleNamespace(currentData=lambda: +1),
        f_total=_FakeAmount("100"),
    )
    d._currency = lambda: "USD"
    d.f_rate = _FakeAmount("11,5")
    total, orig, rate = ns["_amount_and_rate"](d)
    assert total == 1150.0
    assert orig == 100.0
    assert rate == 11.5


def test_amount_credit_usd_negative_sek(ih):
    """Kreditfaktura i USD: −100 × 11,5 = −1 150,00 SEK."""
    ns = _amount_ns(ih)
    d = types.SimpleNamespace(
        f_sign=types.SimpleNamespace(currentData=lambda: -1),
        f_total=_FakeAmount("100"),
    )
    d._currency = lambda: "USD"
    d.f_rate = _FakeAmount("11,5")
    total, orig, rate = ns["_amount_and_rate"](d)
    assert total == -1150.0
    assert orig == -100.0


# ── Lås: UI-kopplingar + validering + populate ───────────────────────


def test_dialog_builds_rate_row_and_wires_signals():
    t = HELPERS.read_text(encoding="utf-8")
    build = t[t.index("def _build_dialog_ui"):t.index(
        "def _populate", t.index("class InvoiceDialog")
    )]
    assert "self.f_rate = AmountLineEdit" in build
    assert 'addRow(tr("invdialog.rate"), rate_widget)' in build
    assert "self._lbl_sek_preview" in build
    assert "currentIndexChanged.connect" in build
    assert "self._on_currency_changed" in build
    assert "textChanged.connect(self._update_sek_preview)" in build


def test_validation_blocks_missing_rate():
    t = HELPERS.read_text(encoding="utf-8")
    v = t[t.index("def _validate_and_accept"):t.index(
        "def _get_supplier"
    )]
    assert "rate = self._current_rate()" in v
    assert 'tr("invdialog.rate_needed", cur=cur)' in v
    assert "self.f_rate.setFocus()" in v
    # kursminnet sparas före accept
    assert "self._save_rate_memory(cur, rate)" in v


def test_populate_uses_original_amount_and_saved_rate():
    t = HELPERS.read_text(encoding="utf-8")
    p = t[t.index("def _populate"):t.index("def _validate_and_accept")]
    assert 'orig = d.get("amount_original")' in p
    assert 'rate_saved = d.get("exchange_rate")' in p
    assert "self.f_rate.setValue(1.0)" in p  # gamla poster: kurs 1
    assert "self.f_total.setValue(abs(float(orig)))" in p


def test_i18n_keys_exist_sv_and_en():
    import ui.i18n as i18n  # Qt-fri

    i18n.set_language("sv", notify=False)
    assert "Kurs" in i18n.tr("invdialog.rate")
    assert "SEK per USD" in i18n.tr("invdialog.rate_needed", cur="USD")
    i18n.set_language("en", notify=False)
    assert "Rate" in i18n.tr("invdialog.rate")
    assert "SEK per USD" in i18n.tr("invdialog.rate_needed", cur="USD")
    i18n.set_language("sv", notify=False)


def test_settings_default_merges_only_when_missing():
    """Sparad kurs vinner; standard fyller bara tomrum — och skadade
    värden (< 0, fel typ) filtreras bort i __init__."""
    t = HELPERS.read_text(encoding="utf-8")
    init = t[t.index("self._saved_rates: dict = {}"):t.index(
        '# Värdet OCR-fältet fick av leverantörsregeln'
    )]
    assert 'app_core.settings.get("exchange_rates", {})' in init
    assert "float(v) > 0" in init  # skräpfiltrering


def test_get_data_uses_amount_helper_and_keys():
    """get_data (text-lås): använder _amount_and_rate + sparar alla
    tre nycklarna (total_amount/amount_original/exchange_rate)."""
    t = HELPERS.read_text(encoding="utf-8")
    g = t[t.index("def get_data"):t.index("class ", t.index("def get_data"))] if "class " in t[t.index("def get_data"):] else t[t.index("def get_data"):t.index("def get_data") + 2400]
    g = g[:g.index("\n\nclass") if "\n\nclass" in g else len(g)]
    assert "total, amount_original, rate = self._amount_and_rate()" in g
    assert '"total_amount": total' in g
    assert '"amount_original": amount_original' in g
    assert '"exchange_rate": rate' in g


def test_helpers_compile():
    compile(HELPERS.read_text(encoding="utf-8"), str(HELPERS), "exec")
