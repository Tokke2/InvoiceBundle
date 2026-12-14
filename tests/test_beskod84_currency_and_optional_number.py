# -*- coding: utf-8 -*-
"""Valfri valuta + leverantör utan fakturanummer (beskod 84).

Användaren (skärmdump på registreringsdialogen):
  • «i dialogen under belopp, ska man kunna ange annan valuta, USD
    eller EURO, Sek är fortfarande standarden» — rullen har SEK
    (standard) + USD/EUR/NOK/DKK/GBP/CHF sedan beskod 70; NYTT är
    sista posten «… annan valuta (ange kod)»: fritextfråga där ANY
    3-bokstavskod (t.ex. JPY/CZK/PLN) läggs in i rullen och väljs,
    med kurskrav precis som övriga främmande valutor.
  • «kunna sätta att vissa leverantörer ej behöver fakturanummer» —
    ny kryssruta i leverantörsdialogen («Fakturanummer krävs inte»,
    sparas som invoice_number_optional); registreringsdialogen visar
    då etiketten utan ✱ och blockerar inte tomt nummer. Dubblett-
    kollen körs bara när numret faktiskt är ifyllt.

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


# ── A: valfri valuta via «… annan valuta» ─────────────────────────────


def _patch_qinput(monkeypatch, cls) -> None:
    """_on_other_currency_selected importerar QInputDialog från
    PySide6.QtWidgets (sys.modules) — patcha DÄR."""
    import sys as _sys
    widgets = _sys.modules.get("Py" + "Side6.QtWidgets")
    monkeypatch.setattr(widgets, "QInputDialog", cls, raising=False)


def _currency_view(ih):
    """Minimal dialog för _on_currency_changed/_ensure_currency_item."""
    view = object.__new__(ih.InvoiceDialog)
    view.f_currency = _Combo(list(ih.CURRENCIES) + [ih.OTHER_CURRENCY_LABEL])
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


def test_currency_list_sek_first_and_other_last(mods):
    ih, _sv = mods
    assert ih.CURRENCIES[0] == "SEK"
    assert "EUR" in ih.CURRENCIES and "USD" in ih.CURRENCIES
    view = _currency_view(ih)
    assert view.f_currency.items[-1] == ih.OTHER_CURRENCY_LABEL


def test_ensure_currency_item_inserts_and_selects(mods):
    ih, _sv = mods
    view = _currency_view(ih)
    assert view._ensure_currency_item("jpy") is True
    assert "JPY" in view.f_currency.items
    assert ih.OTHER_CURRENCY_LABEL in view.f_currency.items  # kvar sist
    assert view.f_currency.items.index("JPY") < view.f_currency.items.index(
        ih.OTHER_CURRENCY_LABEL
    )
    assert view.f_currency.current == "JPY"


def test_ensure_currency_item_rejects_invalid(mods):
    ih, _sv = mods
    view = _currency_view(ih)
    before = list(view.f_currency.items)
    assert view._ensure_currency_item("12") is False
    assert view._ensure_currency_item("AB") is False
    assert view._ensure_currency_item("") is False
    assert view.f_currency.items == before


def test_other_currency_prompt_creates_and_shows_rate_row(
    mods, monkeypatch,
):
    """«… annan valuta» → fritextfråga → koden i rullen, kursrad visas
    (kurskrav som för alla främmande valutor)."""
    ih, _sv = mods
    view = _currency_view(ih)

    class _QInput:
        answer = ("JPY", True)

        @staticmethod
        def getText(*a, **k):
            return _QInput.answer

    _patch_qinput(monkeypatch, _QInput)
    view.f_currency.current = ih.OTHER_CURRENCY_LABEL
    view._on_currency_changed()
    assert view.f_currency.current == "JPY"
    assert "JPY" in view.f_currency.items
    assert view._rate_row.visible is True
    assert view._lbl_rate_suffix.texts and "JPY" in (
        view._lbl_rate_suffix.texts[-1]
    )


def test_other_currency_cancel_returns_to_sek(mods, monkeypatch):
    ih, _sv = mods
    view = _currency_view(ih)

    class _QInput:
        answer = ("", False)

        @staticmethod
        def getText(*a, **k):
            return _QInput.answer

    _patch_qinput(monkeypatch, _QInput)
    view.f_currency.current = ih.OTHER_CURRENCY_LABEL
    view._on_currency_changed()
    assert view.f_currency.current == "SEK"
    assert view._rate_row.visible is False  # SEK = ingen kurskrav


def test_other_currency_invalid_warns_and_reverts(mods, monkeypatch):
    ih, _sv = mods
    view = _currency_view(ih)
    warned: list[str] = []

    class _QInput:
        answer = ("1234", True)

        @staticmethod
        def getText(*a, **k):
            return _QInput.answer

    class _QMB:
        @staticmethod
        def warning(*a, **k):
            warned.append(str(k.get("text") or (a[2] if len(a) > 2 else "")))

    _patch_qinput(monkeypatch, _QInput)
    monkeypatch.setattr(ih, "QMessageBox", _QMB, raising=False)
    view.f_currency.current = ih.OTHER_CURRENCY_LABEL
    view._on_currency_changed()
    assert warned and "3 bokstäver" in warned[0]
    assert view.f_currency.current == "SEK"


def test_populate_custom_currency_is_kept(mods):
    """Äldre post med valuta utanför rullen (vald via «annan») väljs
    vid redigering i stället för att fältet blir tomt."""
    ih, _sv = mods
    src = Path(ih.__file__).read_text(encoding="utf-8")
    assert "_ensure_currency_item(" in src
    assert 'elif str(d.get("currency", "") or "").strip():' in src


def test_currency_i18n_keys(mods):
    from ui.i18n import tr
    assert tr("invdialog.currency_other_title") == "Ange valuta"
    assert "3 bokstäver" in tr("invdialog.currency_other_body")
    assert "3 bokstäver" in tr("invdialog.currency_other_invalid")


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
    # Leverantör utan flagga → ✱-etiketten tillbaka, ingen ledtext:
    view._supplier_rec = {}
    view._update_invoice_number_required()
    assert view._lbl_inv_nr.texts[-1] == tr("invdialog.invoice_number")
    assert view.f_inv_nr.tips[-1] == ""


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
