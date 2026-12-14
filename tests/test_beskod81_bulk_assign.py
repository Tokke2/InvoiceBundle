# -*- coding: utf-8 -*-
"""Bulk-koppling av markerade osäkra rader (beskod 81).

Användarens krav (förslag 100, beskod 81): «kryss på dom man via
boka av och behandla» — kryssa i de osäkra raderna i Import och
behandla dem med EN leverantörsfråga i stället för EN DIALOG PER
RAD (12 Pilkington-filer = ett klick, inte tolv).

Flödet (i Skapa-flödet, _resolve_uncertain_before_create):
  1. sparade mallar prövas per rad först (besked 23) — en träff
     som läser tillbaka exakt fakturanummer + belopp rensar
     osäkerheten UTAN fråga;
  2. minst två rader kvar → EN dialog «Koppla samtliga» med en
     leverantör; SAMMA väg som enskild matchning (_apply_manual_match)
     körs per rad (mall in, inlärning per fil) men omprövningen av
     parkerade original + bevakad mapp körs EN gång efter gruppen;
  3. en ensam kvarvarande rad frågas som vanligt; Avbryt → inget
     registreras på gissning (unresolved), raderna stannar i listan.

Tester kör RIKTIG orkestrering på riktig ScanImportView-kod
(fejk-Qt + object.__new__, samma mönster som test_beskod78/80).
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

from plugins import learning_logger as ll
from plugins import scan_import as si


# ── fejk-Qt (samma mönster som test_beskod78/80) ─────────────────────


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
def view_mod(monkeypatch, tmp_path):
    pkg = "Py" + "Side6"
    subs = ("Qt" + "Widgets", "Qt" + "Core", "Qt" + "Gui")
    monkeypatch.setitem(sys.modules, pkg, _FakeModule(pkg))
    for sub in subs:
        monkeypatch.setitem(sys.modules, f"{pkg}.{sub}", _FakeModule(pkg))
    for stale in ("ui", "ui.scan_import_view", "ui.i18n"):
        monkeypatch.delitem(sys.modules, stale, raising=False)
    import ui.scan_import_view as sview
    ll.set_learning_log_dir(tmp_path / "logs")
    yield sview
    ll.set_learning_log_dir(None)


def _uncertain_row(name: str) -> dict:
    return {
        "file": name,
        "invoice_number": f"NR-{name}",
        "total_amount": 11000.0,
        "match_uncertain": True,
        "match_kind": "supplier",
        "match_reason": "weak",
        "match_candidates": ["Någon AB"],
        "_path": f"Z:/PDF/Fakturor/{name}",
        "_text": "Pilkington\nAtt betala: 11 000,00",
    }


class _Recorder:
    """Fejk av _apply_manual_match: noterar val + rensar osäkerheten."""

    def __init__(self, fail_for: set[str] | None = None) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.fail_for = fail_for or set()
        self.rescan_flag_used: list[bool] = []

    def __call__(self, row, chosen, kind="", candidates=None,
                 amount=None, rescan=True):
        if row["file"] in self.fail_for:
            raise RuntimeError("mallen kraschade för den här raden")
        self.calls.append((chosen, row))
        self.rescan_flag_used.append(rescan)
        row["supplier"] = chosen
        for key in ("match_uncertain", "match_kind", "match_reason"):
            row.pop(key, None)
        return ""


def _bare_bulk_view(view_mod, monkeypatch, recorder, choice, rescans):
    view = object.__new__(view_mod.ScanImportView)
    view._ask_supplier_choice = lambda n, rows=None: choice
    view._apply_manual_match = recorder
    view._rescan_everything_after_learning = lambda *a, **k: (
        rescans.append(1) or ""
    )
    return view


# ── 1: bulk-vägen ────────────────────────────────────────────────────


def test_bulk_applies_chosen_supplier_to_all(view_mod, monkeypatch):
    """12 filer, EN fråga: samma leverantör på ALLA rader och EN
    gemensam omprövning efter gruppen — inte en per rad."""
    recorder = _Recorder()
    rescans: list[int] = []
    view = _bare_bulk_view(view_mod, monkeypatch, recorder, "Pilkington ABC", rescans)
    rows = [_uncertain_row(f"f{i}.pdf") for i in range(3)]
    applied, note = view._bulk_resolve_uncertain_rows(rows)
    assert [r["file"] for r in applied] == [
        "f0.pdf", "f1.pdf", "f2.pdf",
    ]
    assert all(r["supplier"] == "Pilkington ABC" for r in rows)
    assert all(not r.get("match_uncertain") for r in rows)
    assert len(recorder.calls) == 3
    assert all(chosen == "Pilkington ABC" for chosen, _ in recorder.calls)
    # rescan=False per rad — EN gemensam omprövning efter gruppen:
    assert recorder.rescan_flag_used == [False, False, False]
    assert len(rescans) == 1


def test_bulk_cancel_touches_nothing(view_mod, monkeypatch):
    """Avbryt → None; inget val, ingen omprövning, raderna fortfarande
    osäkra (appen gissar aldrig)."""
    recorder = _Recorder()
    rescans: list[int] = []
    view = _bare_bulk_view(view_mod, monkeypatch, recorder, "", rescans)
    rows = [_uncertain_row("a.pdf"), _uncertain_row("b.pdf")]
    result = view._bulk_resolve_uncertain_rows(rows)
    assert result is None
    assert recorder.calls == []
    assert rescans == []
    assert all(r["match_uncertain"] for r in rows)


def test_bulk_survives_failing_row_and_still_rescans_once(
    view_mod, monkeypatch,
):
    """En rad som kraschar i tillämpningen stoppar inte gruppen —
    de övriga kopplas, omprövningen körs en gång."""
    recorder = _Recorder(fail_for={"f1.pdf"})
    rescans: list[int] = []
    view = _bare_bulk_view(view_mod, monkeypatch, recorder, "Pilkington ABC", rescans)
    rows = [_uncertain_row("f0.pdf"), _uncertain_row("f1.pdf"),
            _uncertain_row("f2.pdf")]
    applied, _note = view._bulk_resolve_uncertain_rows(rows)
    assert [r["file"] for r in applied] == ["f0.pdf", "f2.pdf"]
    assert rows[1].get("match_uncertain") is True  # orörd
    assert len(rescans) == 1


# ── 2: orkestreringen före Skapa ─────────────────────────────────────


def test_resolve_prefers_saved_templates_then_bulk(view_mod, monkeypatch):
    """Tre osäkra rader: rad 0 träffas av sparad mall (besked 23,
    ingen fråga), de två övriga får bulk-dialogen. Per-rad-dialogen
    anropas ALDRIG när bulk vägen tagit över."""
    view = object.__new__(view_mod.ScanImportView)
    rows = {
        0: _uncertain_row("mall.pdf"),
        1: _uncertain_row("b1.pdf"),
        2: _uncertain_row("b2.pdf"),
        3: {"file": "ok.pdf"},
    }
    view._rows = rows
    asked_templates: list[str] = []

    def _try(row):
        asked_templates.append(row["file"])
        if row["file"] == "mall.pdf":
            row.pop("match_uncertain")
            return True
        return False

    view._try_match_saved_templates = _try
    bulk_rows: list[dict] = []
    def _bulk(rs):
        bulk_rows.extend(rs)
        for r in rs:  # riktig _apply_manual_match rensar osäkerheten
            for key in ("match_uncertain", "match_kind", "match_reason"):
                r.pop(key, None)
        return (rs, "bulknatis")

    view._bulk_resolve_uncertain_rows = _bulk
    per_row_asked: list[dict] = []
    view._ask_user_for_match = lambda row: per_row_asked.append(row) or True
    unresolved, notes = view._resolve_uncertain_before_create([0, 1, 2, 3])
    assert asked_templates == ["mall.pdf", "b1.pdf", "b2.pdf"]
    assert [r["file"] for r in bulk_rows] == ["b1.pdf", "b2.pdf"]
    assert per_row_asked == []
    assert unresolved == set()
    assert notes == ["bulknatis"]


def test_resolve_single_uncertain_row_uses_per_row_dialog(
    view_mod, monkeypatch,
):
    """En ensam osäker rad = vanlig dialog (bulk är onödig)."""
    view = object.__new__(view_mod.ScanImportView)
    row = _uncertain_row("ensam.pdf")
    view._rows = {0: row, 1: {"file": "ok.pdf"}}
    view._try_match_saved_templates = lambda row: False
    bulk_called: list = []
    view._bulk_resolve_uncertain_rows = lambda rs: bulk_called.append(rs)
    view._ask_user_for_match = lambda row: True
    unresolved, notes = view._resolve_uncertain_before_create([0, 1])
    assert bulk_called == []
    assert unresolved == set()
    assert notes == []


def test_resolve_single_row_cancel_is_unresolved(view_mod, monkeypatch):
    view = object.__new__(view_mod.ScanImportView)
    row = _uncertain_row("ensam.pdf")
    view._rows = {0: row}
    view._try_match_saved_templates = lambda row: False
    view._ask_user_for_match = lambda row: False
    unresolved, _notes = view._resolve_uncertain_before_create([0])
    assert unresolved == {0}


def test_resolve_bulk_cancel_marks_all_unresolved(view_mod, monkeypatch):
    """Avbryt i bulk-dialogen: INGEN av de markerade raderna
    registreras (de stannar osäkra i listan)."""
    view = object.__new__(view_mod.ScanImportView)
    rows = {0: _uncertain_row("a.pdf"), 1: _uncertain_row("b.pdf")}
    view._rows = rows
    view._try_match_saved_templates = lambda row: False
    view._bulk_resolve_uncertain_rows = lambda rs: None
    unresolved, notes = view._resolve_uncertain_before_create([0, 1])
    assert unresolved == {0, 1}
    assert notes == []
    assert rows[0]["match_uncertain"] and rows[1]["match_uncertain"]


def test_resolve_bulk_leaves_failed_rows_unresolved(
    view_mod, monkeypatch,
):
    """Rad som INTE kunde tillämpas förblir osäker → hamnar i
    unresolved (aldrig registrera på gissning)."""
    view = object.__new__(view_mod.ScanImportView)
    rows = {0: _uncertain_row("a.pdf"), 1: _uncertain_row("b.pdf")}
    view._rows = rows
    view._try_match_saved_templates = lambda row: False

    def _bulk(rs):
        rs[0].pop("match_uncertain")
        rs[0]["supplier"] = "Pilkington ABC"
        # rs[1] lämnas orörd (t.ex. mallfel)
        return ([rs[0]], "")

    view._bulk_resolve_uncertain_rows = _bulk
    unresolved, _notes = view._resolve_uncertain_before_create([0, 1])
    assert unresolved == {1}


# ── 3: riktig _learn_from_match med rescan-flaggan ───────────────────


class _RealSIStub:
    """Allt delegeras till RIKTIG plugins.scan_import."""

    def __getattr__(self, name: str):
        return getattr(si, name)


def _learn_view(view_mod, monkeypatch, rescans: list[int]):
    view = object.__new__(view_mod.ScanImportView)
    view._scan_module = lambda: _RealSIStub()

    def _ensure(row, supplier):
        return ("Pilkington ABC", None, [], False)

    view._ensure_verified_template_from_row = _ensure
    view._get_templates = lambda: {}
    view._get_match_learning = lambda: {}
    view._save_match_learning = lambda: True
    view._suppliers = lambda: []
    view._row_pages = lambda row: 1
    view._rescan_everything_after_learning = lambda *a, **k: (
        rescans.append(1) or ""
    )
    return view


def _learn_row() -> dict:
    return {
        "file": "f.pdf",
        "invoice_number": "NR-1",
        "total_amount": 11000.0,
        "date": "2026-12-14",
        "due_date": "",
        "ocr": "",
        "_path": "",
        "_text": "",
    }


def test_learn_from_match_counts_and_rescans_by_flag(
    view_mod, monkeypatch,
):
    """RIKTIG inlärning: varje rad räknas EN bekräftelse per fil, och
    omprövningen styrs av flaggan — False = 0, True = 1."""
    rescans: list[int] = []
    view = _learn_view(view_mod, monkeypatch, rescans)
    learning: dict = {}
    view._get_match_learning = lambda: learning
    note = view._learn_from_match(_learn_row(), "Pilkington ABC", rescan=False)
    assert note  # inlärningsnotis utan omprövning
    assert len(rescans) == 0
    entry = learning.get("Pilkington ABC", {})
    assert entry.get("confirmed") == 1
    # Andra raden (olika fakturanr = nytt stabilt ID) MED rescan:
    view._get_match_learning = lambda: learning
    second = _learn_row()
    second["invoice_number"] = "NR-2"
    view._learn_from_match(second, "Pilkington ABC", rescan=True)
    assert len(rescans) == 1
    assert learning["Pilkington ABC"]["confirmed"] == 2


# ── 4: text-lås + i18n ───────────────────────────────────────────────


def test_create_flow_uses_bulk_resolution(view_mod):
    """Skapa-flödet kör bulk-orkestreringen och ärver dess notiser."""
    src = Path(view_mod.__file__).read_text(encoding="utf-8")
    assert "self._resolve_uncertain_before_create(idxs)" in src
    assert "template_learning_notes: list[str] = list(bulk_learning_notes)" in src


def test_bulk_i18n_strings_exist():
    from ui.i18n import tr
    assert tr("scan.bulk_assign_title") == (
        "Koppla samtliga markerade till leverantör"
    )
    assert tr("scan.bulk_assign_use") == "✔  Koppla samtliga"
    body = tr("scan.bulk_assign_body", n=12)
    assert "12" in body and "SAMTLIGA" in body
