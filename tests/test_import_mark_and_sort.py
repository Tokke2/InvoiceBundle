# -*- coding: utf-8 -*-
"""Importfliken: kryssmarkering + äldsta-först-sortering + match-fix.

Användarkrav:
  1. I importfliken ska man kunna markera fakturor med
     KRYSSMARKERING för att ställa om en bunt till faktura —
     «Skapa fakturor» registrar de kryssmarkerade raderna.
  2. Läsa in de ÄLDSTA fakturorna först innan man går vidare till
     nyare — tabellen sorteras äldsta först (fakturadatum).
  3. Information ska inte saknas även fast man matchat mot rad:
     vid en TVETYDIG mallval ska osäkerhetsflaggan bevaras (inne
     mpel information inte blekas bort som fullständig).

Tester kör RIKTIG logik på riktig vy-kod (fejk-Qt + object.__new__,
samma mönster som test_beskod82_simpler_flow).
"""
from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
for _d in (str(PROJECT_DIR), str(PROJECT_DIR / "ui"),
           str(PROJECT_DIR / "plugins")):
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
    return sview


# ── Hjälpmedel ───────────────────────────────────────────────────────


class _TableStub:
    def __init__(self) -> None:
        self.cleared = 0
        self.selected: list[int] = []
        self._selected_rows: list[int] = []
        self._rows_count = 0

    def clearSelection(self) -> None:
        self.cleared += 1

    def selectRow(self, i: int) -> None:
        self.selected.append(i)

    def selectedIndexes(self):
        return [
            __import__("types").SimpleNamespace(row=lambda r=i: r)
            for i in self._selected_rows
        ]

    def currentRow(self) -> int:
        return -1

    def blockSignals(self, _flag: bool) -> None:
        pass

    def setRowCount(self, n: int) -> None:
        self._rows_count = n

    def rowCount(self) -> int:
        return self._rows_count

    def resizeRowsToContents(self) -> None:
        pass

    def item(self, r: int, c: int):
        # För sök/markering — returnerar en fake-item så setCheckState
        # kan kallas; vi validerar inte cell-tillstånd i dessa tester.
        return types.SimpleNamespace(setCheckState=lambda _state: None)


def _row(**kw) -> dict:
    row = {
        "file": "x.pdf", "supplier": "A AB", "invoice_number": "1",
        "date": "", "due_date": "", "ocr": "", "total_amount": 100.0,
        "method": "pdf", "status": "redo", "missing": [], "_path": "",
    }
    row.update(kw)
    return row


def _bare_view(sview):
    view = object.__new__(sview.ScanImportView)
    view._rows = []
    view._tbl = _TableStub()
    view._update_preview_panel = lambda **k: None
    view._update_next_batch_button = lambda: None
    view._update_sum = lambda: None
    statuses: list[str] = []
    view._lbl_status = type("L", (), {"setText": staticmethod(
        lambda s: statuses.append(s))})()
    return view, statuses


# ── 1: kryssmarkering ────────────────────────────────────────────────


def test_marked_rows_returns_ticked_indices(view_mod):
    sview = view_mod
    view, _ = _bare_view(sview)
    view._rows = [
        _row(_marked=True),
        _row(),
        _row(_marked=True),
        _row(),
    ]
    assert view._marked_rows() == [0, 2]


def test_update_marked_status_shows_count(view_mod):
    sview = view_mod
    view, statuses = _bare_view(sview)
    view._rows = [_row(_marked=True), _row(), _row(_marked=True)]
    view._update_marked_status()
    assert view._marked_active is True
    assert statuses and "2" in statuses[-1] and "3" in statuses[-1]


def test_update_marked_status_none_restores_scan_summary(view_mod):
    """När kryssen tas bort återgår statusen till scan-sammanfattningen
    bara om markeringsstatus var aktiv."""
    sview = view_mod
    view, statuses = _bare_view(sview)
    view._rows = [_row(_marked=True)]
    view._marked_active = True
    view._update_marked_status()
    assert statuses and "kryssmarkerade" in statuses[-1]
    view._rows = [_row()]
    view._update_marked_status()
    assert view._marked_active is False
    # Markeringsnotisen byts ut mot "inga kryssmarkerade"-notisen.
    assert "Inga rader kryssmarkerade" in statuses[-1]


def test_mark_safe_rows_ticks_safe_rows(view_mod):
    """«Kryssa klara» sätter _marked på de säkra raderna — kryssmarkering
    är grunden för bunching."""
    sview = view_mod
    view, _ = _bare_view(sview)
    view._supplier_exists = lambda name: str(name or "").strip() == "A AB"
    view._rows = [
        _row(),                        # 0 säker → kryss
        _row(match_uncertain=True),    # 1 osäker → inget kryss
        _row(_scan_error="x"),         # 2 felrad → inget kryss
        _row(missing=["invoice_number"]),  # 3 ofullständig → inget kryss
        _row(supplier="Okänd AB"),     # 4 okänt → inget kryss
        _row(),                        # 5 säker → kryss
    ]
    view._mark_safe_rows()
    assert [view._rows[i].get("_marked", False) for i in range(6)] == [
        True, False, False, False, False, True,
    ]
    assert view._tbl.selected == [0, 5]


def test_create_invoices_uses_marked_rows(view_mod):
    """«Skapa fakturor» registrar de KRYSSMARKERADE raderna."""
    sview = view_mod
    view, _ = _bare_view(sview)
    created: list[list[int]] = []
    view._create_invoices_inner = lambda idxs: created.append(list(idxs))
    view._rows = [_row(), _row(), _row(), _row()]
    view._rows[1]["_marked"] = True
    view._rows[3]["_marked"] = True
    view._create_invoices()
    assert created == [[1, 3]]


def test_create_invoices_falls_back_to_selection(view_mod):
    sview = view_mod
    view, _ = _bare_view(sview)
    created: list[list[int]] = []
    view._create_invoices_inner = lambda idxs: created.append(list(idxs))
    view._rows = [_row(), _row(), _row()]
    view._tbl._selected_rows = [0, 2]
    view._create_invoices()
    assert created == [[0, 2]]


def test_create_invoices_marked_beats_selection(view_mod):
    """Kryssmarkering vinner över radval: en kryssmarkerad rad registreras
    även om en annan rad är vanligt vald."""
    sview = view_mod
    view, _ = _bare_view(sview)
    created: list[list[int]] = []
    view._create_invoices_inner = lambda idxs: created.append(list(idxs))
    view._rows = [_row(), _row(), _row()]
    view._rows[2]["_marked"] = True
    view._tbl._selected_rows = [0]
    view._create_invoices()
    assert created == [[2]]


def test_mark_col_is_first_column(view_mod):
    """Kryskolumnen är kolumn 0 i COLUMNS (text-lås)."""
    sview = view_mod
    cols = dict((name, idx) for idx, (name, key, _w, _a)
                in enumerate(sview.COLUMNS))
    assert cols["Kryssa"] == 0
    assert sview.COLUMNS[0][1] == "_marked"
    assert sview.MARK_COL == 0


# ── 2: äldsta-först-sortering ───────────────────────────────────────


def test_sort_key_oldest_first_orders_by_invoice_date(view_mod):
    sview = view_mod
    key = sview.ScanImportView._sort_key_oldest_first
    rows = [
        _row(file="c.pdf", date="2026-03-01"),
        _row(file="a.pdf", date="2026-01-01"),
        _row(file="b.pdf", date="2026-02-01"),
    ]
    ordered = sorted(rows, key=key)
    assert [r["file"] for r in ordered] == ["a.pdf", "b.pdf", "c.pdf"]


def test_sort_key_oldest_first_unknown_dates_last(view_mod):
    """Rader med okänt fakturadatum sorteras sist så de äldsta
    alltid kommer först."""
    sview = view_mod
    key = sview.ScanImportView._sort_key_oldest_first
    rows = [
        _row(file="unknown.pdf", date=""),
        _row(file="new.pdf", date="2026-12-31"),
        _row(file="old.pdf", date="2026-01-01"),
    ]
    ordered = sorted(rows, key=key)
    assert [r["file"] for r in ordered] == ["old.pdf", "new.pdf",
                                            "unknown.pdf"]


def test_sort_key_oldest_first_breaks_ties_by_due_then_file(view_mod):
    """Samma fakturadatum sorteras efter förfallodatum och filnamn."""
    sview = view_mod
    key = sview.ScanImportView._sort_key_oldest_first
    rows = [
        _row(file="z.pdf", date="2026-05-01", due_date="2026-06-01"),
        _row(file="a.pdf", date="2026-05-01", due_date="2026-05-10"),
        _row(file="m.pdf", date="2026-05-01", due_date="2026-05-10"),
    ]
    ordered = sorted(rows, key=key)
    assert [r["file"] for r in ordered] == ["a.pdf", "m.pdf", "z.pdf"]


def test_refresh_table_sorts_oldest_first(view_mod):
    """_refresh_table sorteras äldsta först via _sort_key_oldest_first."""
    sview = view_mod
    view, _ = _bare_view(sview)
    view._rows = [
        _row(file="c.pdf", date="2026-03-01"),
        _row(file="a.pdf", date="2026-01-01"),
        _row(file="b.pdf", date="2026-02-01"),
    ]
    view._fill_table_row = lambda r, row: None
    view._update_sum = lambda: None
    view._refresh_table()
    assert [row["file"] for row in view._rows] == ["a.pdf", "b.pdf",
                                                   "c.pdf"]


# ── 3: information efter matchning (tvetydigt mallval) ──────────────


def _manual_match_view(sview, template_ambiguous: bool):
    """Visar _apply_manual_match med stubbade beroenden.

    `template_ambiguous` simulerar att _apply_template_to_row märkte
    raden som osäker (tvetydig mall) utan att fylla fält.
    """
    view = object.__new__(sview.ScanImportView)
    view._get_templates = lambda: {}
    view._suppliers = lambda: []
    view._get_match_learning = lambda: {}
    view._save_match_learning = lambda: None
    view._refresh_payment_details = lambda *a, **k: None
    view._learn_from_match = lambda *a, **k: ""

    def _apply_template(row, text):
        if template_ambiguous:
            # _apply_template_to_row vid tvetydig mall: flaggar
            # osäkerhet och fyller inga fält.
            row["match_uncertain"] = True
            row["match_reason"] = "template_ambiguous"
            row["match_kind"] = "template"
        return row

    view._apply_template_to_row = _apply_template
    return view


def test_manual_match_ambiguous_keeps_uncertainty(view_mod):
    """Bugg-fix: vid tvetydig mallval bevaras match_uncertain så
    raden inte registreras som fullständig och informationen visas
    som saknad istället för att blekas bort."""
    sview = view_mod
    view = _manual_match_view(sview, template_ambiguous=True)
    row = _row(supplier="A AB", _text="fakturatext",
               invoice_number="123", total_amount=100.0)
    note = view._apply_manual_match(row, "A AB")
    # Osäkerhetsflaggan bevaras — raden förblir osäker.
    assert row["match_uncertain"] is True
    assert row["match_reason"] == "template_ambiguous"
    assert row["match_kind"] == "template"
    # match_candidates rensas (det var gamla matchdata).
    assert "match_candidates" not in row
    # Notis berättar att information saknades.
    assert note and "tvetydigt" in note


def test_manual_match_clean_template_clears_flags(view_mod):
    """Kontroll: vid en entydig mallval rensas osäkerhetsflaggorna
    som förut."""
    sview = view_mod
    view = _manual_match_view(sview, template_ambiguous=False)
    row = _row(supplier="A AB", _text="fakturatext",
               invoice_number="123", total_amount=100.0,
               match_uncertain=True, match_reason="weak",
               match_kind="supplier")
    note = view._apply_manual_match(row, "A AB")
    assert "match_uncertain" not in row
    assert "match_reason" not in row
    assert "match_kind" not in row
    assert note == ""


def test_manual_match_supplier_always_set(view_mod):
    """Leverantören sätts även vid tvetydigt mallval."""
    sview = view_mod
    view = _manual_match_view(sview, template_ambiguous=True)
    row = _row(supplier="", _text="fakturatext",
               invoice_number="123", total_amount=100.0)
    view._apply_manual_match(row, "A AB")
    assert row["supplier"] == "A AB"


# ── 4: i18n ─────────────────────────────────────────────────────────


def test_import_mark_i18n_keys():
    from ui.i18n import tr
    tip = tr("scan.mark_tip")
    assert tip and tip.strip()
    marked = tr("scan.marked_status", n=2, total=5)
    assert "2" in marked and "5" in marked
    none = tr("scan.marked_none", total=5)
    assert "5" in none
    note = tr("scan.match_template_ambiguous_note")
    assert "tvetydigt" in note
    auto_skip = tr("scan.auto_skip_learned_status", supplier="Bilrutan AB")
    assert "Bilrutan AB" in auto_skip and "skip" in auto_skip.lower()


# ── 5: apply_template — svenska belopp skall inte krascha ─────────


def _load_scan_import():
    """Importerar plugins/scan_import.py (inga Qt-beroenden)."""
    import importlib

    plugins_dir = str(PROJECT_DIR / "plugins")
    if plugins_dir not in sys.path:
        sys.path.insert(0, plugins_dir)
    return importlib.import_module("scan_import")


def test_apply_template_swedish_amount_no_crash():
    """Bugg-fix: belopp med svenska format ("71 144,00 kr") tolkade
    float() inte och spjälkade hela apply_template — ALLA mall-
    fält (fakturanummer, datum, belopp) lämnades SAKTA. _norm_amount
    hanterar svenska/US-format."""
    si = _load_scan_import()
    text = (
        "Testbolaget AB\n"
        "Faktnr: 916336\n"
        "Fakturadatum: 2024-05-08\n"
        "Att betala: 71 144,00 kr\n"
    )
    tmpl = {"fields": {
        "invoice_number": {"label": "Faktnr"},
        "date": {"label": "Fakturadatum"},
        "total_amount": {"label": "Att betala"},
    }}
    found = si.apply_template(text, tmpl)
    assert found.get("invoice_number") == "916336"
    assert found.get("date") == "2024-05-08"
    assert abs(float(found.get("total_amount")) - 71144.0) < 0.01


def test_apply_template_below_label_swedish_amount_no_crash():
    """Under-rubrikläsning (below) med svenskt belopp — samma
    skydd gäller."""
    si = _load_scan_import()
    text = (
        "Att betala\n"
        "71 144,00\n"
        "Faktnr\n"
        "916336\n"
    )
    tmpl = {"fields": {
        "invoice_number": {"label": "Faktnr", "below": True},
        "total_amount": {"label": "Att betala", "below": True},
    }}
    found = si.apply_template(text, tmpl)
    assert found.get("invoice_number") == "916336"
    assert abs(float(found.get("total_amount")) - 71144.0) < 0.01


# ── 6: loggvy — knapp för att kopiera ALL logtext ──────────────────


def test_log_view_copy_all_button_wired(view_mod):
    """Text-lås: knappen för att kopiera all logtext finns i verktygs-
    raden och är ansluten till _copy_all."""
    import ui.log_view as lv

    src = Path(lv.__file__).read_text(encoding="utf-8")
    assert 'self._btn_copy_all.clicked.connect(self._copy_all)' in src
    assert "self._btn_copy_all.setText(tr(\"log.copy_all\"))" in src
    assert "self._btn_copy_all," in src


def test_log_view_copy_all_method_uses_today_and_unresolved(view_mod):
    """_copy_all kopierar ENBART dagens loggar + alla kvarvarande ej
    åtgärdade fel — äldre dagars rena INFO-inlägg ska inte med."""
    import ui.log_view as lv
    from datetime import datetime

    view = object.__new__(lv.LogView)
    copied: list[str] = []
    view._btn_copy_all = object()
    today = datetime.now().strftime("%Y-%m-%d")
    view._all_entries = [
        # Idag — INFO
        {"ts": f"{today}T10:00:00", "level": "INFO",
         "logger": "X", "action": "", "msg": "hej idag", "loc": ""},
        # Idag — kvarvarande fel
        {"ts": f"{today}T10:00:01", "level": "ERROR",
         "logger": "Y", "action": "", "msg": "fel idag", "loc": ""},
        # Idag — fel som redan rensats (ej kvarvarande)
        {"ts": f"{today}T09:00:00", "level": "ERROR",
         "logger": "Y", "action": "", "msg": "rensat fel", "loc": ""},
        # Förra dagen — INFO (ska inte med)
        {"ts": "2020-01-01T10:00:00", "level": "INFO",
         "logger": "Z", "action": "", "msg": "gammalt", "loc": ""},
        # Förra dagen — fel (kvarvarande? nej: inte idag → ej med)
        {"ts": "2020-01-01T10:00:01", "level": "ERROR",
         "logger": "Z", "action": "", "msg": "gammalt fel", "loc": ""},
    ]

    def _fake_cleared():
        # Simulera att fel innan 10:00:01 på idag har rensats.
        return f"{today}T09:30:00"

    view._errors_cleared_before = _fake_cleared

    def _fake_copy(text, _btn, _key):
        copied.append(text)

    view._copy_to_clipboard = _fake_copy
    view._copy_all()
    assert len(copied) == 1
    text = copied[0]
    # Dagens loggar med (inklusive dagens rensade fel — det är dagens log)
    assert "hej idag" in text
    assert "fel idag" in text
    assert "rensat fel" in text
    # Kvarvarande fel presenteras i rubriken
    assert "kvarvarande fel" in text
    # Förra dagens inlägg — inga, oavsett nivå
    assert "gammalt" not in text
    assert "gammalt fel" not in text
    # Rubrik med datum
    assert today in text


def test_log_copy_all_i18n_keys():
    from ui.i18n import tr
    assert tr("log.copy_all") == "📋  Kopiera dagens loggar"


# ── Överkants-knappar: markera, godkänna, skippa, scanna ─────────────


def test_mark_selected_rows_ticks_selected(view_mod):
    """«Markera utvalda» sätter _marked på de UTVALDA raderna."""
    sview = view_mod
    view, statuses = _bare_view(sview)
    view._tbl._selected_rows = [0, 2]
    view._rows = [_row(), _row(), _row(), _row()]
    view._mark_selected_rows()
    assert [view._rows[i].get("_marked", False) for i in range(4)] == [
        True, False, True, False,
    ]
    assert statuses and "2" in statuses[-1]


def test_mark_selected_rows_skips_already_skipped(view_mod):
    """En rad markerad för att skippas kryssas MEDVETET inte."""
    sview = view_mod
    view, _ = _bare_view(sview)
    view._tbl._selected_rows = [0, 1]
    view._rows = [_row(), _row(_skip=True), _row()]
    view._mark_selected_rows()
    assert view._rows[0].get("_marked", False) is True
    assert view._rows[1].get("_marked", False) is False  # skippad exkluderas


def test_mark_selected_rows_without_selection_warns(view_mod):
    sview = view_mod
    view, statuses = _bare_view(sview)
    view._rows = [_row(), _row()]
    view._mark_selected_rows()
    assert statuses and "Välj" in statuses[-1]


def test_approve_selected_rows_registers_selected(view_mod):
    """«Godkänna utvalda» registrerar de utvalda raderna via
    _create_invoices_inner — utan att kryssa först."""
    sview = view_mod
    view, _ = _bare_view(sview)
    view._tbl._selected_rows = [1, 3]
    view._rows = [_row(), _row(), _row(), _row()]
    created: list[list[int]] = []
    view._create_invoices_inner = lambda idxs: created.append(list(idxs))
    view._approve_selected_rows()
    assert created == [[1, 3]]


def test_approve_selected_rows_excludes_skipped(view_mod):
    """Rader markerade för att skippas registreras inte vid Godkänna."""
    sview = view_mod
    view, _ = _bare_view(sview)
    view._tbl._selected_rows = [0, 1]
    view._rows = [_row(), _row(_skip=True), _row()]
    created: list[list[int]] = []
    view._create_invoices_inner = lambda idxs: created.append(list(idxs))
    view._approve_selected_rows()
    assert created == [[0]]


def test_skip_selected_rows_sets_skip_and_unticks(view_mod):
    """«Markera för att skippa» sätter _skip och avkryssar raden."""
    sview = view_mod
    view, statuses = _bare_view(sview)
    view._tbl._selected_rows = [0, 2]
    view._rows = [_row(), _row(), _row(), _row()]
    view._rows[0]["_marked"] = True
    view._rows[2]["_marked"] = True
    view._refresh_table = lambda: None
    view._skip_selected_rows()
    assert view._rows[0].get("_skip") is True
    assert view._rows[0].get("_marked") is False
    assert view._rows[2].get("_skip") is True
    assert view._rows[2].get("_marked") is False
    assert statuses and "skippas" in statuses[-1]


def test_skipped_rows_excluded_from_marked_rows(view_mod):
    """En skippad rad är inte kryssmarkerad för skapande — även om
    _marked är satt, exkluderas den av _marked_rows."""
    sview = view_mod
    view, _ = _bare_view(sview)
    view._rows = [
        _row(_marked=True),
        _row(_marked=True, _skip=True),
        _row(_marked=True),
    ]
    assert view._marked_rows() == [0, 2]


def test_skipped_rows_excluded_from_create_invoices(view_mod):
    """En rad med _skip registreras inte — _create_invoices använder
    _marked_rows som exkluderar _skip-rader."""
    sview = view_mod
    view, _ = _bare_view(sview)
    created: list[list[int]] = []
    view._create_invoices_inner = lambda idxs: created.append(list(idxs))
    view._rows = [_row(), _row(_marked=True), _row(_marked=True, _skip=True)]
    view._create_invoices()
    assert created == [[1]]  # rad 2 är _skip → exkluderad


def test_display_status_shows_skipped(view_mod):
    """En skippad rad visar 'skippad' i statuskolumnen."""
    sview = view_mod
    view = object.__new__(sview.ScanImportView)
    assert view._display_status(_row(_skip=True)) == \
        sview.tr("scan.skipped_status")


def test_scan_by_invoice_number_marks_matches(view_mod):
    """«Scanna» efter fakturanummer markerar de rader som matcher."""
    sview = view_mod
    view, statuses = _bare_view(sview)
    view._rows = [
        _row(invoice_number="123 456-78"),
        _row(invoice_number="999-000"),
        _row(invoice_number="12345678"),
        _row(invoice_number=""),
    ]
    view._invoice_search = type("S", (), {
        "text": lambda self: "12345678",
    })()
    view._scan_by_invoice_number()
    assert view._rows[0].get("_marked", False) is True
    assert view._rows[1].get("_marked", False) is False
    assert view._rows[2].get("_marked", False) is True
    assert view._rows[3].get("_marked", False) is False
    assert statuses and "2" in statuses[-1]


def test_scan_by_invoice_number_falls_back_to_ocr(view_mod):
    """Inga fakturanummer — sökning faller tillbaka till OCR-text."""
    sview = view_mod
    view, statuses = _bare_view(sview)
    view._rows = [
        _row(invoice_number="", ocr="Ref: 555-222"),
        _row(invoice_number="", ocr="annan text"),
    ]
    view._invoice_search = type("S", (), {
        "text": lambda self: "555222",
    })()
    view._scan_by_invoice_number()
    assert view._rows[0].get("_marked", False) is True
    assert view._rows[1].get("_marked", False) is False


def test_scan_by_invoice_number_empty_warns(view_mod):
    sview = view_mod
    view, statuses = _bare_view(sview)
    view._rows = [_row()]
    view._invoice_search = type("S", (), {"text": lambda self: "  "})()
    view._scan_by_invoice_number()
    assert statuses and "fakturanummer" in statuses[-1]


def test_scan_by_invoice_number_no_match(view_mod):
    sview = view_mod
    view, statuses = _bare_view(sview)
    view._rows = [_row(invoice_number="123")]
    view._invoice_search = type("S", (), {"text": lambda self: "abc"})()
    view._scan_by_invoice_number()
    assert view._rows[0].get("_marked", False) is False
    assert statuses and "match" in statuses[-1]


def test_new_top_tools_buttons_wired(view_mod):
    """Överkants-knappar finns och är kopplade i _build_ui."""
    sview = view_mod
    view, _ = _bare_view(sview)
    # Verifiera att knapparna är skapade som attribut och har rätt
    # text via i18n (vi kan inte bygga hela UI:et med fejk-Qt, men vi
    # bekräftar nyckelorden finns i i18n så knapparna kan byggas).
    from ui.i18n import tr
    assert "Markera utvalda" in tr("scan.mark_selected_btn")
    assert "Godkänna utvalda" in tr("scan.approve_selected_btn")
    assert "skippas" in tr("scan.skip_selected_btn") or \
        "skip" in tr("scan.skip_selected_btn").lower()
    assert "Scanna" in tr("scan.scan_invoice_number_btn")


# ── «Markera för att skippa — appen ska lära sig» ─────────────────


def test_record_skip_learning_stores_identifiers():
    """record_skip_learning sparar identifier-kännetecken i learning."""
    import scan_import as si

    learning = {}
    si.record_skip_learning(
        learning, "Bilrutan AB",
        text="Momsreg.nr SE556824-5806-01  Bankgiro: 123-4567  Belopp 1500",
        path="faktura.pdf",
    )
    entry = learning["Bilrutan AB"]
    assert entry["skipped_count"] == 1
    assert "5568245806" in entry["skipped"]["org"]
    assert "1234567" in entry["skipped"]["bg"]


def test_skip_learning_matches_returns_supplier():
    """En skip-regel matchar framtida fakturor med samma kännetecken."""
    import scan_import as si

    learning = {}
    si.record_skip_learning(
        learning, "Bilrutan AB",
        text="Momsreg.nr SE556824-5806-01  Belopp 1500",
    )
    got = si.skip_learning_matches(
        "Momsreg.nr SE556824-5806-01  Belopp 2000", learning
    )
    assert got == ["Bilrutan AB"]


def test_skip_learning_ambiguous_identifier_not_matched():
    """Samma kännetecken hos flera leverantörer matchar aldrig."""
    import scan_import as si

    learning = {}
    si.record_skip_learning(
        learning, "A AB", text="Momsreg.nr SE556824-5806-01",
    )
    si.record_skip_learning(
        learning, "B AB", text="Momsreg.nr SE556824-5806-01",
    )
    got = si.skip_learning_matches(
        "Momsreg.nr SE556824-5806-01", learning
    )
    assert got == []


def test_learn_from_skipped_rows_saves_learning(view_mod, monkeypatch):
    """_learn_from_skipped_rows sparar skip-regler för de markerade."""
    sview = view_mod
    view, _ = _bare_view(sview)
    saved = {}

    class _Si:
        def learned_supplier_candidates(self, text, learning):
            return ["Bilrutan AB"]

        def record_skip_learning(self, learning, supplier, *, text="",
                                 path=""):
            learning.setdefault(supplier, {})
            entry = learning[supplier]
            entry["skipped_count"] = int(
                entry.get("skipped_count", 0) or 0
            ) + 1

    monkeypatch.setattr(sview, "_scan_module", lambda: _Si())
    view._rows = [
        _row(_path="a.pdf", _text="Organisation 5566778890", supplier=""),
        _row(_path="b.pdf", _text="Organisation 1122334455", supplier=""),
    ]
    view._get_match_learning = lambda: saved
    view._save_match_learning = lambda: saved.update({"_saved": True})

    view._learn_from_skipped_rows([0, 1])
    assert saved.get("_saved") is True
    assert "Bilrutan AB" in saved


def test_try_match_saved_templates_auto_skips_learned(view_mod, monkeypatch):
    """En rad med ett skip-kännetecken auto-skippas utan matchningsfrågan."""
    sview = view_mod
    view, _ = _bare_view(sview)

    class _Si:
        def skip_learning_matches(self, text, learning):
            if "5566778890" in text:
                return ["Bilrutan AB"]
            return []

    monkeypatch.setattr(sview, "_scan_module", lambda: _Si())
    view._rows = [_row(_text="Organisation 5566778890  Belopp 1500")]
    row = view._rows[0]
    view._get_match_learning = lambda: {}

    assert view._try_match_saved_templates(row) is True
    assert row.get("_skip") is True
    assert row.get("supplier") == "Bilrutan AB"


def test_try_match_saved_templates_no_skip_rule_returns_false(
    view_mod, monkeypatch
):
    """Utan skip-regel fortsätter normal match-logik (False)."""
    sview = view_mod
    view, _ = _bare_view(sview)

    class _Si:
        def skip_learning_matches(self, text, learning):
            return []

    monkeypatch.setattr(sview, "_scan_module", lambda: _Si())
    view._get_match_learning = lambda: {}
    view._get_templates = lambda: {}
    view._suppliers = lambda: []
    row = _row(_text="Organisation 9988776655  Belopp 1500")
    assert view._try_match_saved_templates(row) is False
