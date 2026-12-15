# -*- coding: utf-8 -*-
"""Valutarull + leverantör utan fakturanummer (beskod 84/85).

  • Beskod 84 (del b, kvarstår): «kunna sätta att vissa leverantörer
    ej behöver fakturanummer» — ny kryssruta i leverantörsdialogen
    («Fakturanummer krävs inte», sparas som invoice_number_optional);
    registreringsdialogen visar då etiketten utan ✱ och blockerar
    inte tomt nummer. Dubblettkollen körs bara när numret faktiskt
    är ifyllt.
  • Beskod 85 (reverserar beskod 84 del a): valutarullen är SLUTEN —
    «USD eller EURO, SEK är fortfarande standarden — inget annat».
    Ingen fritextvaluta («… annan valuta»); övriga valutor
    (NOK/DKK/GBP/CHF) finns inte. Endast USD (standardkurs 11,5) och
    EUR kräver kursrad. _ensure_currency_item finns kvar enbart för
    ÄLDRE poster med en valuta utanför rullen vid redigering.

Tester kör RIKTIG dialogkod med fejk-Qt + object.__new__ (samma
mönster som test_beskod77/82).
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
def mods(monkeypatch):
    pkg = "Py" + "Side6"
    subs = ("Qt" + "Widgets", "Qt" + "Core", "Qt" + "Gui")
    monkeypatch.setitem(sys.modules, pkg, _FakeModule(pkg))
    for sub in subs:
        monkeypatch.setitem(sys.modules, f"{pkg}.{sub}", _FakeModule(pkg))
    for stale in ("ui", "ui.invoices_helpers", "ui.suppliers_view",
                  "ui.i18n"):
        monkeypatch.delitem(sys.modules, stale, raising=False)
    import ui.invoices_helpers as ih
    import ui.suppliers_view as sv
    return ih, sv


class _Combo:
    """Fejk av valutarullen: items + current med riktig semantik."""

    def __init__(self, items) -> None:
        self.items = list(items)
        self.current = self.items[0] if self.items else ""
        self.set_texts: list[str] = []

    def findText(self, text: str) -> int:
        for i, it in enumerate(self.items):
            if it == text:
                return i
        return -1

    def insertItem(self, idx: int, text: str) -> None:
        self.items.insert(max(0, min(idx, len(self.items))), text)

    def addItem(self, text: str) -> None:
        self.items.append(text)

    def setCurrentText(self, text: str) -> None:
        self.set_texts.append(text)
        if text in self.items:
            self.current = text

    def currentText(self) -> str:
        return self.current

    def itemText(self, idx: int) -> str:
        return self.items[idx]


class _Vis:
    """Fejk av synlighets-/text-widget med inspelning."""

    def __init__(self) -> None:
        self.visible = True
        self.texts: list[str] = []
        self.tips: list[str] = []

    def setVisible(self, v) -> None:
        self.visible = bool(v)

    def setText(self, s) -> None:
        self.texts.append(str(s))

    def setToolTip(self, s) -> None:
        self.tips.append(str(s))


class _W:
    """Fältnudgel (text/value/currentData) — som beskod 77."""

    def __init__(self, v) -> None:
        self._v = v

    def currentData(self):
        return self._v

    def currentText(self):
        return self._v

    def value(self):
        return self._v

    def text(self):
        return self._v

    def toPlainText(self):
        return self._v

    def date(self):
        return self._v

    def setFocus(self) -> None:
        pass


class _Date:
    """Datum-nudge: aldrig förfallen, giltigt str."""

    def __lt__(self, other) -> bool:  # QDate-jämförelsen i valideringen
        return False

    def isValid(self):
        return False

    def year(self):
        return 2024

    def toString(self, fmt):
        return "2024-05-10"


# ── A: sluten valutarull — SEK/USD/EUR, inget annat (beskod 85) ──────


def _currency_view(ih):
    """Minimal dialog för _on_currency_changed/_ensure_currency_item."""
    view = object.__new__(ih.InvoiceDialog)
    view.f_currency = _Combo(list(ih.CURRENCIES))
    view.f_currency.current = "SEK"
    view._rate_row = _Vis()
    view._lbl_sek_preview = _Vis()
    view._lbl_amount_suffix = _Vis()
    view._lbl_rate_suffix = _Vis()
    view._saved_rates = {}
    view.f_total = _W(100.0)

    class _Rate:
        def __init__(self) -> None:
            self.value = None

        def text(self):
            return "" if self.value is None else str(self.value)

        def setValue(self, v) -> None:
            self.value = v

        def setFocus(self) -> None:
            pass

    view.f_rate = _Rate()
    return view


def test_currency_list_is_closed_sek_usd_eur(mods):
    """Beskod 85: rullen är SLUTEN — SEK (standard) + USD + EUR,
    ingen fritextvaluta, inga NOK/DKK/GBP/CHF."""
    ih, _sv = mods
    assert ih.CURRENCIES == ["SEK", "USD", "EUR"]
    view = _currency_view(ih)
    assert view.f_currency.items == ["SEK", "USD", "EUR"]
    for forbidden in ("NOK", "DKK", "GBP", "CHF", "JPY"):
        assert forbidden not in view.f_currency.items


def test_no_free_text_currency_helper_exists(mods):
    """Beskod 84:s «… annan valuta»-fritext (OTHER_CURRENCY_LABEL,
    _on_other_currency_selected) är BORTAGN — ingen fritextvaluta."""
    ih, _sv = mods
    assert not hasattr(ih, "OTHER_CURRENCY_LABEL")
    src = Path(ih.__file__).read_text(encoding="utf-8")
    assert "_on_other_currency_selected" not in src
    # rullen byggs direkt från CURRENCIES — ingen sentinel-post sist
    build = src[src.index("self.f_currency = QComboBox()"):src.index(
        "self.f_currency = QComboBox()"
    ) + 400]
    assert "OTHER_CURRENCY_LABEL" not in build


def test_ensure_currency_item_kept_only_for_legacy_records(mods):
    """_ensure_currency_item finns kvar för ÄLDRE poster med en
    valuta utanför rullen vid redigering — lägger in och väljer,
    annars skulle fältet bli tomt. Nya registreringar kan inte
    skapa sådana poster (rullen är sluten)."""
    ih, _sv = mods
    view = _currency_view(ih)
    assert view._ensure_currency_item("JPY") is True
    assert "JPY" in view.f_currency.items
    assert view.f_currency.current == "JPY"
    assert view.f_currency.items[0] == "SEK"  # SEK-standarden först


def test_ensure_currency_item_rejects_invalid(mods):
    ih, _sv = mods
    view = _currency_view(ih)
    before = list(view.f_currency.items)
    assert view._ensure_currency_item("12") is False
    assert view._ensure_currency_item("AB") is False
    assert view._ensure_currency_item("") is False
    assert view.f_currency.items == before


def test_usd_eur_show_rate_row_sek_hides_it(mods):
    """SEK → kursrad dold; USD/EUR (endast dessa två främmande) →
    kursrad visas och förifylls med standard/sparadt kurs."""
    ih, _sv = mods
    view = _currency_view(ih)

    view.f_currency.current = "USD"
    view._on_currency_changed()
    assert view._rate_row.visible is True
    assert view._lbl_rate_suffix.texts and "USD" in (
        view._lbl_rate_suffix.texts[-1]
    )
    assert view.f_rate.value == ih.DEFAULT_EXCHANGE_RATES["USD"]

    view.f_currency.current = "EUR"
    view.f_rate.value = None  # tomt — EUR har ingen standard
    view._on_currency_changed()
    assert view._rate_row.visible is True
    assert view.f_rate.value is None  # ingen förifyllnad, ingen standard

    view.f_currency.current = "SEK"
    view._on_currency_changed()
    assert view._rate_row.visible is False  # SEK = ingen kurskrav


def test_populate_legacy_currency_is_kept(mods):
    """Äldre post med valuta utanför rullen väljs vid redigering i
    stället för att fältet blir tomt (endast via _ensure_currency_item,
    INGA fritextval)."""
    ih, _sv = mods
    src = Path(ih.__file__).read_text(encoding="utf-8")
    assert "_ensure_currency_item(" in src
    assert 'elif str(d.get("currency", "") or "").strip():' in src


# ── B: leverantör utan fakturanummer-krav ────────────────────────────


def test_supplier_dialog_flag_in_get_data(mods):
    _ih, sv = mods
    dlg = object.__new__(sv.SupplierDialog)

    class _LE:
        def __init__(self, t: str = "") -> None:
            self._t = t

        def text(self):
            return self._t

        def toPlainText(self):
            return ""

    class _Check:
        def __init__(self, v: bool) -> None:
            self._v = v

        def isChecked(self):
            return self._v

    dlg.f_name = _LE("Hans H")
    dlg.f_org = _LE("")
    dlg.f_aliases = _LE()
    dlg.f_bg = _LE("")
    dlg.f_pg = _LE("")
    dlg.f_iban = _LE("")
    dlg.f_bic = _LE("")
    dlg.f_terms = _W(30)
    dlg.f_favorite = _Check(False)
    dlg.f_ocr_rule = _Check(False)
    dlg.f_inv_optional = _Check(True)
    dlg.f_contact = _LE("")
    dlg.f_email = _LE("")
    dlg.f_phone = _LE("")
    dlg.f_address = _LE("")
    dlg.f_note = _LE()
    data = dlg.get_data()
    assert data["invoice_number_optional"] is True
    assert data["name"] == "Hans H"


def test_supplier_dialog_populate_reads_flag(mods):
    """Text-lås: _populate läser invoice_number_optional."""
    _ih, sv = mods
    src = Path(sv.__file__).read_text(encoding="utf-8")
    assert 'd.get("invoice_number_optional", False)' in src
    assert '"invoice_number_optional": self.f_inv_optional.isChecked()' in src
    assert "self.f_inv_optional," in src  # tangentbordsnavigation


def test_label_and_tooltip_follow_supplier_flag(mods):
    ih, _sv = mods
    view = object.__new__(ih.InvoiceDialog)
    view._supplier_rec = {"invoice_number_optional": True}
    view._lbl_inv_nr = _Vis()
    view.f_inv_nr = _Vis()
    view._lookup_supplier = lambda name: None
    view._get_supplier = lambda: "Hans H"
    view._update_invoice_number_required()
    from ui.i18n import tr
    assert view._lbl_inv_nr.texts[-1] == tr(
        "invdialog.invoice_number_optional"
    )
    assert "fakturanummer krävs inte" in view.f_inv_nr.tips[-1]
    # (användarrapport #3) Radens visible är FALSE för flaggade
    # leverantörer — fakturanummer-raden tas helt bort:
    assert view.f_inv_nr.visible is False
    assert view._lbl_inv_nr.visible is False
    # Leverantör utan flagga → ✱-etiketten tillbaka, ingen ledtext:
    view._supplier_rec = {}
    view._update_invoice_number_required()
    assert view._lbl_inv_nr.texts[-1] == tr("invdialog.invoice_number")
    assert view.f_inv_nr.tips[-1] == ""
    # …och raden är synlig igen:
    assert view.f_inv_nr.visible is True
    assert view._lbl_inv_nr.visible is True


def test_allows_missing_number_lookup_fallback(mods):
    ih, _sv = mods
    view = object.__new__(ih.InvoiceDialog)
    view._supplier_rec = None
    view._lookup_supplier = lambda name: {
        "name": name, "invoice_number_optional": True,
    }
    view._get_supplier = lambda: "Hans H"
    assert view._supplier_allows_missing_number() is True
    view._lookup_supplier = lambda name: {"name": name}
    assert view._supplier_allows_missing_number() is False


def _validate_view(ih, supplier_rec, inv_nr_text=""):
    """Dialog för _validate_and_accept: SEK, belopp 100, tomt nummer."""
    view = object.__new__(ih.InvoiceDialog)
    view._supplier_rec = supplier_rec
    view._lookup_supplier = lambda name: None
    view._get_supplier = lambda: "Hans H"
    view._combo_supplier = None
    view._supplier_name = "Hans H"
    view._is_edit = False
    view.f_inv_nr = _W(inv_nr_text)
    view.f_total = _W(100.0)
    view.f_currency = _Combo(["SEK"])
    view.f_currency.current = "SEK"
    view.f_rate = _W("")
    view.f_ocr = _W("")
    view.f_due_date = _W(_Date())
    view.f_status = _W("Obetald")
    view._defaults = None
    accepted: list[bool] = []
    view.accept = lambda: accepted.append(True)  # type: ignore[method-assign]
    return view, accepted


def test_optional_supplier_accepts_empty_number(mods, monkeypatch):
    ih, _sv = mods
    view, accepted = _validate_view(
        ih, {"invoice_number_optional": True}
    )
    warned: list[str] = []
    monkeypatch.setattr(
        ih.QMessageBox, "warning",
        staticmethod(lambda *a, **k: warned.append(str(a))),
        raising=False,
    )
    view._validate_and_accept()
    assert warned == []          # inget nummerkrav
    assert accepted == [True]    # registreringen går igenom


def test_required_supplier_blocks_empty_number(mods, monkeypatch):
    ih, _sv = mods
    view, accepted = _validate_view(ih, {})
    warned: list[str] = []
    monkeypatch.setattr(
        ih.QMessageBox, "warning",
        staticmethod(lambda *a, **k: warned.append(str(a))),
        raising=False,
    )
    view._validate_and_accept()
    assert len(warned) == 1      # number_required
    assert accepted == []        # avbruten


def test_filled_number_accepted_even_for_optional(mods, monkeypatch):
    ih, _sv = mods
    view, accepted = _validate_view(
        ih, {"invoice_number_optional": True}, inv_nr_text="5"
    )
    warned: list[str] = []
    monkeypatch.setattr(
        ih.QMessageBox, "warning",
        staticmethod(lambda *a, **k: warned.append(str(a))),
        raising=False,
    )
    view._validate_and_accept()
    assert warned == [] and accepted == [True]


def test_add_invoice_skips_dup_check_on_empty_number(monkeypatch):
    """Text-lås: dubblettkollen körs bara när numret är ifyllt."""
    pkg = "Py" + "Side6"
    subs = ("Qt" + "Widgets", "Qt" + "Core", "Qt" + "Gui")
    monkeypatch.setitem(sys.modules, pkg, _FakeModule(pkg))
    for sub in subs:
        monkeypatch.setitem(sys.modules, f"{pkg}.{sub}", _FakeModule(pkg))
    for stale in ("ui", "ui.invoices_view", "ui.i18n",
                  "ui.invoices_helpers"):
        monkeypatch.delitem(sys.modules, stale, raising=False)
    import ui.invoices_view as iv
    src = Path(iv.__file__).read_text(encoding="utf-8")
    assert 'if str(data.get("invoice_number", "")).strip()' in src


def test_beskod84_i18n_keys(mods):
    from ui.i18n import tr
    assert tr("invdialog.invoice_number_optional") == "Fakturanummer :"
    assert "krävs inte" in tr("supplierdlg.inv_optional")
    assert tr("invdialog.invoice_number") == "Fakturanummer  ✱ :"