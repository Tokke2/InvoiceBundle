# -*- coding: utf-8 -*-
"""Hela flödet ännu bättre och enklare (beskod 82).

Tre enklare-leveranser på toppen av bulk-kopplingen (beskod 81):

  1. «Kryssa osäkra»-knapp: ett klick markerar ALLA osäkra rader i
     Import-tabellen (felrader hoppar över) — veckans stapel blir
     tre klick: Kryssa osäkra → Skapa → välj leverantör.

  2. Bulk-listan smart-ordnad: leverantörerna matchningsbedömningen
     redan pekat ut (kandidater + mappens koppling) ligger TOPPEN —
     oftast rätt svar direkt, inget letande i hela registret.

  3. Dublett-frågan (ny registrering + redigering) visar VILKEN
     post som krockar: «leverantör · belopp · datum · status»
     (förslag 102) — verkliga dubletter syns direkt i stället för
     ett påstående utan kropp.

Tester kör RIKTIG logik på riktig vy-kod (fejk-Qt + object.__new__,
samma mönster som test_beskod81).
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
def view_mod(monkeypatch):
    pkg = "Py" + "Side6"
    subs = ("Qt" + "Widgets", "Qt" + "Core", "Qt" + "Gui")
    monkeypatch.setitem(sys.modules, pkg, _FakeModule(pkg))
    for sub in subs:
        monkeypatch.setitem(sys.modules, f"{pkg}.{sub}", _FakeModule(pkg))
    for stale in ("ui", "ui.scan_import_view", "ui.i18n",
                  "ui.invoices_view", "ui.invoices_helpers"):
        monkeypatch.delitem(sys.modules, stale, raising=False)
    import ui.scan_import_view as sview
    import ui.invoices_view as iview
    return sview, iview


# ── 1: «Kryssa osäkra» ────────────────────────────────────────────────


class _TableStub:
    def __init__(self) -> None:
        self.cleared = 0
        self.selected: list[int] = []

    def clearSelection(self) -> None:
        self.cleared += 1

    def selectRow(self, i: int) -> None:
        self.selected.append(i)


def _bare_mark_view(view_mod):
    sview, _iv = view_mod
    view = object.__new__(sview.ScanImportView)
    view._tbl = _TableStub()
    view._update_preview_panel = lambda **k: None
    view._supplier_exists = lambda name: str(name or "").strip() == "A AB"
    statuses: list[str] = []
    view._lbl_status = type("L", (), {"setText": staticmethod(
        lambda s: statuses.append(s))})()
    return view, statuses


def _row(uncertain=False, err=False, missing=False,
         supplier="A AB") -> dict:
    row: dict = {"file": "x.pdf", "supplier": supplier}
    if uncertain:
        row["match_uncertain"] = True
    if err:
        row["_scan_error"] = "OCR-fel"
    if missing:
        row["missing"] = ["invoice_number"]
    return row


def test_mark_safe_selects_only_safe_rows(view_mod):
    """(beskod 83) Säkra rader markeras; osäkra, felrader, rader med
    saknade uppgifter och okänd leverantör kryssas INTE — osäkra ska
    kontrolleras manuellt."""
    view, statuses = _bare_mark_view(view_mod)
    view._rows = [
        _row(),                                   # 0 säker
        _row(uncertain=True),                     # 1 osäker → ut
        _row(err=True),                           # 2 felrad → ut
        _row(missing=True),                       # 3 ofullständig → ut
        _row(supplier="Okänd AB"),                # 4 okänd leverantör → ut
        _row(),                                   # 5 säker
        _row(uncertain=True, err=True),           # 6 osäker + fel → ut
    ]
    view._mark_safe_rows()
    assert view._tbl.cleared == 1
    assert view._tbl.selected == [0, 5]
    # Sista statusen är säkra-radernas (kryssmarkeringsstatusen
    # ställs först, sedan knappen's egen sammanfattning).
    assert statuses and "2" in statuses[-1] and "2 osäkra" in statuses[-1]
    # Kryssmarkeringsstatusen synkroniseras också med knappen.
    assert any("kryssmarkerade" in s for s in statuses)


def test_mark_safe_none_gives_clear_message(view_mod):
    view, statuses = _bare_mark_view(view_mod)
    view._rows = [_row(uncertain=True), _row(uncertain=True)]
    view._mark_safe_rows()
    assert view._tbl.selected == []
    assert statuses and "manuell kontroll" in statuses[0]


def test_mark_safe_empty_table(view_mod):
    view, statuses = _bare_mark_view(view_mod)
    view._rows = []
    view._mark_safe_rows()
    assert view._tbl.selected == []
    assert statuses


def test_mark_safe_button_wired(view_mod):
    """Text-lås: knappen finns i verktygsraden bredvid Skapa."""
    sview, _iv = view_mod
    src = Path(sview.__file__).read_text(encoding="utf-8")
    assert "scan.mark_safe_btn" in src
    assert "btn_safe.clicked.connect(self._mark_safe_rows)" in src
    assert src.index("row3.addWidget(btn_create)") < src.index(
        "row3.addWidget(btn_safe)"
    ) < src.index("row3.addWidget(self._btn_mark_ready_move)")


# ── 2: kandidater först i bulk-listan ────────────────────────────────


def test_order_supplier_options_puts_candidates_first(view_mod):
    sview, _iv = view_mod
    options = ["Andra AB", "Pilkington ABC", "Zeta HB"]
    rows = [
        {"match_candidates": ["Pilkington ABC"]},
        {"folder_supplier_candidate": "Andra AB"},
    ]
    ordered = sview.ScanImportView._order_supplier_options(rows, options)
    assert ordered[:2] == ["Pilkington ABC", "Andra AB"]
    assert ordered[-1] == "Zeta HB"


def test_order_supplier_options_skips_unknown_candidates(view_mod):
    """Kandidater som inte finns i registret påverkar inte ordningen
    (de kan aldrig väljas ändå)."""
    sview, _iv = view_mod
    options = ["Pilkington ABC"]
    rows = [{"match_candidates": [{"name": "Någon Okänd"}]}]
    ordered = sview.ScanImportView._order_supplier_options(rows, options)
    assert ordered == ["Pilkington ABC"]


def test_order_supplier_options_empty(view_mod):
    sview, _iv = view_mod
    assert sview.ScanImportView._order_supplier_options([], []) == []


# ── 3: dublett-frågan visar kroppen ──────────────────────────────────


def _invoice_view_with(view_mod, engine_hits=None, all_data=None,
                       exclude=None):
    _sview, iv = view_mod
    view = object.__new__(iv.InvoicesView)

    class _Engine:
        def __init__(self, hits, exclude) -> None:
            self._hits = hits
            self._exclude = exclude

        def check_duplicate_number(self, nr, sup, exclude_id=""):
            if exclude_id and exclude_id == self._exclude:
                return []
            return list(self._hits)

    view._app = type("A", (), {"invoices": _Engine(engine_hits or [], exclude)})()
    view._all_data = list(all_data or [])
    return view


def test_duplicate_hits_from_engine(view_mod):
    hits = [{"supplier": "X AB", "total_amount": 4500.0}]
    view = _invoice_view_with(view_mod, engine_hits=hits)
    assert view._duplicate_hits_for("N1", "X AB") == hits


def test_duplicate_hits_fallback_casefold(view_mod):
    view = _invoice_view_with(
        view_mod,
        all_data=[{"id": "I2", "invoice_number": "n1", "supplier": "x ab",
                   "total_amount": 4500.0}],
    )
    got = view._duplicate_hits_for("N1", "X AB")
    assert len(got) == 1 and got[0]["id"] == "I2"


def test_duplicate_hits_except_self(view_mod):
    """Den egna posten exkluderas; andra casefold-krockar når fram."""
    view = _invoice_view_with(
        view_mod,
        all_data=[
            {"id": "I1", "invoice_number": "N1", "supplier": "X"},
            {"id": "I2", "invoice_number": "n1", "supplier": "x"},
        ],
        exclude="I1",
    )
    got = view._duplicate_hits_except_self("N1", "X", "I1")
    assert [h["id"] for h in got] == ["I2"]
    # Sökning med exclude I2 hittar I1:
    got2 = view._duplicate_hits_except_self("N1", "X", "I2")
    assert [h["id"] for h in got2] == ["I1"]


def test_format_duplicate_hits_lines(view_mod):
    _sview, iv = view_mod
    hits = [
        {"supplier": "X AB", "total_amount": 4500.0,
         "date": "2026-11-30", "status": "Obetald"},
        {"supplier": "X AB", "total_amount": 120.5,
         "created_at": "2026-10-02T10:00:00", "status": "Betald"},
    ]
    text = iv.InvoicesView._format_duplicate_hits(hits)
    assert "X AB" in text and "500,00" in text and "SEK" in text
    assert "2026-11-30" in text and "Obetald" in text
    assert "2026-10-02" in text
    assert text.startswith("• ")
    assert " kr " not in text  # ingen dubbel enhet (fmt_amount ger SEK)


def test_format_duplicate_hits_more_line(view_mod):
    _sview, iv = view_mod
    hits = [
        {"supplier": f"S{i}", "total_amount": 1.0, "status": "Obetald"}
        for i in range(5)
    ]
    text = iv.InvoicesView._format_duplicate_hits(hits)
    assert text.count("• ") == 4  # 3 träffar + «och 2 fler»-raden
    assert "och 2 fler" in text


def test_duplicate_question_uses_details_key(view_mod):
    """Text-lås: båda vägarna (ny registrering + redigering) visar
    detaljerade träffar."""
    _sview, iv = view_mod
    src = Path(iv.__file__).read_text(encoding="utf-8")
    assert src.count("invoices.duplicate_confirm_body_details") == 2
    assert "_duplicate_hits_for(" in src
    assert "_duplicate_hits_except_self(" in src


# ── 4: i18n ───────────────────────────────────────────────────────────


def test_beskod82_i18n_keys_exist():
    from ui.i18n import tr
    assert tr("scan.mark_safe_btn") == "☑  Kryssa klara"
    status = tr("scan.mark_safe_status", n=3, m=2)
    assert status.startswith("☑") and "manuell kontroll" in status
    assert "manuell kontroll" in tr("scan.mark_safe_none", m=1)
    assert "SAMTLIGA" in tr("scan.bulk_assign_body", n=2)
    details = tr(
        "invoices.duplicate_confirm_body_details",
        nr="N1", supplier="X", details="• rad",
    )
    assert "finns redan registrerad" in details and "• rad" in details
