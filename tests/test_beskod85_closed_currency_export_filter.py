# -*- coding: utf-8 -*-
"""Beskod 85 — sluten valutarull + «Exportera alla» respecterar filter.

Användaren (skärmdump på exportbekräftelsen):
  • «när man väljer vilken leverantör, ska endast dessas skrivas ut» —
    Exportera alla tog ALLA obetalda även när filtret stod på Hans H
    (bekräftelsen listade Hans H + Pilkington). Nu: exporten = det
    FILTRERADE urvalet ∩ exporterbara.
  • «USD eller EURO, SEK är fortfarande standarden — inget annat» —
    valutarullen är SLUTEN: SEK (standard) + USD + EUR. Beskod 84:s
    fritextvaluta («… annan valuta») tas bort, inga NOK/DKK/GBP/CHF.
  • «standard för usd är 11,5 sek — kan justeras i inställningar» —
    ny kursgrupp i Inställningar: USD (krav, default 11,5) + EUR
    (valfri), sparas i settings["exchange_rates"].

Tester kör RIKTIG kod med fejk-Qt + object.__new__ (mönstret från
test_beskod77/82/84).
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
    for stale in ("ui", "ui.invoices_helpers", "ui.invoices_view",
                  "ui.i18n", "ui.main_window"):
        monkeypatch.delitem(sys.modules, stale, raising=False)
    import ui.invoices_helpers as ih
    import ui.invoices_view as iv
    return ih, iv


# ── Fjäll: fejk för filterwidgets och knappar ─────────────────────────


class _FakeCombo:
    def __init__(self, data: str = "", text: str = "") -> None:
        self._data = data
        self._text = text

    def currentData(self):
        return self._data or None

    def currentText(self):
        return self._text


class _FakeSearch:
    def __init__(self, text: str = "") -> None:
        self._text = text

    def text(self):
        return self._text


class _FakeBtn:
    def __init__(self) -> None:
        self.enabled = True
        self.texts: list[str] = []

    def setEnabled(self, v) -> None:
        self.enabled = bool(v)

    def setText(self, s) -> None:
        self.texts.append(str(s))


class _FakeHist:
    def count(self):
        return 0


class _FakeLabel:
    def setText(self, s) -> None:
        pass


def _export_view(iv, all_data, supplier_filter: str = ""):
    """InvoicesView med _apply_filters-världen instillad."""
    view = object.__new__(iv.InvoicesView)
    view._all_data = list(all_data)
    view._search = _FakeSearch()
    view._filter_type = _FakeCombo()
    view._filter_status = _FakeCombo()
    view._filter_supplier = _FakeCombo(
        data=supplier_filter or None,
        text=supplier_filter,
    )
    view._supplier_selector_filter = lambda: ""  # ingen snabbval
    view._chip_mode = ""
    view._marked_export_ids = set()
    view._export_history = _FakeHist()
    view._lbl_history_count = _FakeLabel()
    return view


# ── A: «Exportera alla» = endast det filtrerade urvalet ──────────────


def test_export_all_respects_supplier_filter(mods):
    """Filtrerat på Hans H → exporterbara är ENDAST Hans H.

    Screenshot-motivet: exporten visade Hans H + Pilkington trots
    filter. Nu följer bekräftelsens Leverantörer/Att betala med.
    """
    _ih, iv = mods
    rows = [
        {"id": "1", "supplier": "Hans H", "status": "Obetald",
         "total_amount": 489.59},
        {"id": "2", "supplier": "Hans H", "status": "Obetald",
         "total_amount": 338.0},
        {"id": "3", "supplier": "Pilkington", "status": "Obetald",
         "total_amount": 100.0},
    ]
    view = _export_view(iv, rows, supplier_filter="Hans H")
    got = view._get_exportable_visible()
    assert [r["id"] for r in got] == ["1", "2"]
    assert all(r["supplier"] == "Hans H" for r in got)


def test_export_all_without_filter_keeps_all_unpaid(mods):
    """Utan filter = alla obetalda, som förut."""
    _ih, iv = mods
    rows = [
        {"id": "1", "supplier": "Hans H", "status": "Obetald"},
        {"id": "2", "supplier": "Pilkington", "status": "Obetald"},
        {"id": "3", "supplier": "X", "status": "Delbetald"},
    ]
    view = _export_view(iv, rows)
    got = view._get_exportable_visible()
    assert [r["id"] for r in got] == ["1", "2", "3"]


def test_export_all_still_excludes_paid_statuses(mods):
    """Betald/Arkiverad/Makulerad ingår ALDRIG, vare sig sig det är
    filtrerat urval eller ej."""
    _ih, iv = mods
    rows = [
        {"id": "1", "supplier": "Hans H", "status": "Obetald"},
        {"id": "2", "supplier": "Hans H", "status": "Betald"},
        {"id": "3", "supplier": "Hans H", "status": "Arkiverad"},
        {"id": "4", "supplier": "Hans H", "status": "Makulerad"},
        {"id": "5", "supplier": "Hans H", "status": "Delbetald"},
    ]
    view = _export_view(iv, rows, supplier_filter="Hans H")
    got = view._get_exportable_visible()
    assert [r["id"] for r in got] == ["1", "5"]


def test_export_all_button_count_matches_visible_selection(mods):
    """Knappantalet på «Exportera alla» = vad exporten innehåller."""
    _ih, iv = mods
    rows = [
        {"id": "1", "supplier": "Hans H", "status": "Obetald",
         "total_amount": 500.0},
        {"id": "2", "supplier": "Pilkington", "status": "Obetald",
         "total_amount": 500.0},
    ]
    view = _export_view(iv, rows, supplier_filter="Hans H")
    view._btn_export_all = _FakeBtn()
    view._update_export_buttons()
    assert view._btn_export_all.enabled is True
    assert "1" in view._btn_export_all.texts[-1]
    assert "Pilkington" not in view._btn_export_all.texts[-1]


def test_export_all_button_disabled_when_filtered_none(mods):
    _ih, iv = mods
    rows = [
        {"id": "1", "supplier": "Hans H", "status": "Obetald"},
    ]
    view = _export_view(iv, rows, supplier_filter="Pilkington")
    view._btn_export_all = _FakeBtn()
    view._update_export_buttons()
    assert view._btn_export_all.enabled is False


def test_selected_export_follows_marks_not_filter(mods):
    """Markerade följer med även om ett filter just nu döljer dem
    (Exportera markerade påverkas inte av filtret)."""
    _ih, iv = mods
    rows = [
        {"id": "1", "supplier": "Hans H", "status": "Obetald"},
        {"id": "2", "supplier": "Pilkington", "status": "Obetald"},
    ]
    view = _export_view(iv, rows, supplier_filter="Hans H")
    view._marked_export_ids = {"2"}
    got = view._get_selected_exportable()
    assert [r["id"] for r in got] == ["2"]


# ── B: sluten valutarull ────────────────────────────────────────────


def test_currencies_exactly_sek_usd_eur(mods):
    ih, _iv = mods
    assert ih.CURRENCIES == ["SEK", "USD", "EUR"]
    for forbidden in ("NOK", "DKK", "GBP", "CHF", "JPY", "annan"):
        assert forbidden not in ih.CURRENCIES


def test_free_text_currency_helpers_removed(mods):
    """Beskod 84:s fritextvaluta (OTHER_CURRENCY_LABEL,
    _on_other_currency_selected) är BORTAGN."""
    ih, _iv = mods
    src = Path(ih.__file__).read_text(encoding="utf-8")
    assert not hasattr(ih, "OTHER_CURRENCY_LABEL")
    assert "_on_other_currency_selected" not in src
    assert "OTHER_CURRENCY_LABEL" not in src


def test_default_usd_rate_11_5(mods):
    ih, _iv = mods
    assert ih.DEFAULT_EXCHANGE_RATES == {"USD": 11.5}


# ── C: apply_default_rates (Qt-fri) ──────────────────────────────────


class _FakeSettings:
    def __init__(self, data=None):
        self.data = dict(data or {})
        self.saved: dict = {}

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        self.saved[key] = value


def test_apply_default_rates_saves_usd_and_eur(mods):
    ih, _iv = mods
    s = _FakeSettings({"exchange_rates": {"USD": 9.9, "SEK": 1.0}})
    ok, err = ih.apply_default_rates(s, "11,5", "12,75")
    assert ok and err == ""
    assert s.data["exchange_rates"] == {"USD": 11.5, "EUR": 12.75, "SEK": 1.0}


def test_apply_default_rates_usd_required(mods):
    ih, _iv = mods
    s = _FakeSettings()
    for bad in ("", "abc", "0", "-3", "neg"):
        ok, err = ih.apply_default_rates(s, bad, "12,75")
        assert ok is False and err == "usd"
    assert "exchange_rates" not in s.data  # nothing saved


def test_apply_default_rates_eur_optional_removes_old(mods):
    """EUR-fältet tomt → tidigare EUR-kurs tas bort (ingen spars)."""
    ih, _iv = mods
    s = _FakeSettings({"exchange_rates": {"USD": 9.0, "EUR": 12.0}})
    ok, err = ih.apply_default_rates(s, "11,5", "")
    assert ok and err == ""
    assert s.data["exchange_rates"] == {"USD": 11.5}


def test_apply_default_rates_eur_invalid(mods):
    ih, _iv = mods
    s = _FakeSettings({"exchange_rates": {"USD": 9.0}})
    ok, err = ih.apply_default_rates(s, "11,5", "xyz")
    assert ok is False and err == "eur"
    assert s.data["exchange_rates"] == {"USD": 9.0}  # orört


def test_apply_default_rates_accepts_dot_decimal(mods):
    ih, _iv = mods
    s = _FakeSettings()
    ok, err = ih.apply_default_rates(s, "11.5", "12.5")
    assert ok and err == ""
    assert s.data["exchange_rates"]["USD"] == 11.5
    assert s.data["exchange_rates"]["EUR"] == 12.5


def test_apply_default_rates_survives_broken_settings(mods):
    ih, _iv = mods

    class _Broken:
        def get(self, key, default=None):
            return "not-a-dict"  # skadat värde — startar tom

        def set(self, key, value):
            self.saved = {key: value}

    ok, err = ih.apply_default_rates(_Broken(), "11,5", "")
    assert ok and err == ""


# ── D: text-lås för kopplingar ───────────────────────────────────────


def test_export_all_uses_get_exportable_visible(mods):
    """Exportknappen/exporten räknar det FILTRERADE urvalet — inte
    _get_exportable() (alla)."""
    _ih, iv = mods
    src = Path(iv.__file__).read_text(encoding="utf-8")
    v = src[src.index("def _get_exportable_visible"):src.index(
        "def _get_selected_exportable"
    )]
    assert "self._apply_filters()" in v
    assert "NON_UNPAID_STATUSES" in v
    assert src.count("self._get_exportable_visible()") >= 2  # knapp + export


def test_settings_panel_wires_rate_edits_and_save():
    """Inställningar: kursfält (USD/EUR) + spara-knapp + spara-metod."""
    mw = (PROJECT_DIR / "ui" / "main_window.py").read_text(encoding="utf-8")
    p = mw[mw.index("def _build_settings_panel"):]
    p = p[:p.index("\n    def ", 10)]
    assert "settings.rates_group" in p
    assert "self._edit_rate_usd = QLineEdit()" in p
    assert "self._edit_rate_eur = QLineEdit()" in p
    assert "settings.rates_save" in p
    assert "btn_rates_save.clicked.connect(self._save_default_rates)" in p
    assert "DEFAULT_EXCHANGE_RATES" in p
    # spara-metoden ligger EFTER panelbygget (inte mitt i)
    assert mw.index("def _save_default_rates") > mw.index(
        "def _build_settings_panel"
    )
    m = mw[mw.index("def _save_default_rates"):mw.index(
        "def _font_size_changed"
    )]
    assert "apply_default_rates" in m
    assert "self._edit_rate_usd.text()" in m
    assert "self._edit_rate_eur.text()" in m


def test_currency_row_sits_directly_under_amount_row(mods):
    """Valutavalet ligger direkt UNDER beloppsfältet i vänster-
    kolonnen (inte i högerkolonnen) — inför kursraden."""
    ih, _iv = mods
    src = Path(ih.__file__).read_text(encoding="utf-8")
    # User requirement: valutavalet under fältet för belopp.
    assert src.index('pf.addRow(tr("invdialog.amount"), amount_widget)') < (
        src.index('pf.addRow(tr("invdialog.currency"), self.f_currency)')
    ) < src.index('pf.addRow(tr("invdialog.rate"), rate_widget)')
    # Inte i högerkolonnen längre.
    sf_part = src[src.index("def _build_dialog_ui"):]
    sf_add = sf_part.index('sf.addRow(tr("invdialog.payment_date")')
    assert 'sf.addRow(tr("invdialog.currency")' not in sf_part[sf_add:]


def test_rates_i18n_keys_exist_sv_and_en():
    import ui.i18n as i18n  # Qt-fri

    for key in ("settings.rates_group", "settings.rates_usd",
                "settings.rates_eur", "settings.rates_save",
                "settings.rates_hint", "settings.rates_invalid",
                "settings.rates_save_failed", "settings.rates_saved"):
        i18n.set_language("sv", notify=False)
        assert i18n.tr(key), key
        i18n.set_language("en", notify=False)
        assert i18n.tr(key), key
    i18n.set_language("sv", notify=False)
