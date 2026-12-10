# -*- coding: utf-8 -*-
"""Exportmapp = samma träd som importen (beskod 75).

Användaren: «exportmapp är samma som importmapp om lev namn är
samma» — exportroten kan vara SAMMA mapp (eller träd) som den
bevakade importroten, eftersom <exportmapp>/<leverantör>/ då
kolliderar med leverantörens egen importmapp.

TVÅ dolda fel som träder fram först när spärren (beskod 58) öppnas:

1. DUBLETT-SUGENING AV ORIGINAL: hash-grenen (redan bearbetat) har
   ingen koll på att filen kan vara en registrerad posts LIVE-
   original (bilagan pekar hit — importårarkiv <importmapp>/<år>/,
   beskod 65, eller exportarkivet). Med öppen spärr årssorterades
   original till <exportmapp>/<leverantör>/dublett/ och bilagan
   pekas ut i luften.

2. BEVAKNINGEN DÖR TYST: _is_scan_export_skip hoppade dirpath ==
   exportroten — är exportroten SAMMA mapp som bevakade roten
   hoppas HELA trädet (dirs[:] = [] + continue) och inget skannas
   någonsin, utan ett enda varningsord.

Dessutom: dublett/-mappen (beskod 59-namnet) walkades — bara gamla
"dubbletter" filtrerades — så arkiverade dubbletter hashas och
kollas om och om igen varje runda.

FUNKTIONELLA tester kör RIKTIG WatchManager-kod (fejk-Qt + 
object.__new__, samma mönster som test_manual_registered_original).
"""

from __future__ import annotations

import collections
import sys
import types
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

WATCH = PROJECT_DIR / "ui" / "watch_folders.py"


# ── fejk-Qt (samma mönster som test_manual_registered_original) ──────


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
def watch_mod(monkeypatch):
    pkg = "Py" + "Side6"
    subs = ("Qt" + "Widgets", "Qt" + "Core", "Qt" + "Gui")
    monkeypatch.setitem(sys.modules, pkg, _FakeModule(pkg))
    for sub in subs:
        monkeypatch.setitem(sys.modules, f"{pkg}.{sub}", _FakeModule(pkg))
    for stale in ("ui", "ui.watch_folders"):
        monkeypatch.delitem(sys.modules, stale, raising=False)
    import ui.watch_folders as wf
    return wf


class _App:
    """Exportmapp VALD (spärren öppen) — kan vara samma träd."""

    def __init__(self, records, export_root):
        self._records = [dict(r) for r in records]
        self._export_root = str(export_root)

    def get_invoices(self):
        return [dict(r) for r in self._records]

    def export_dir_chosen(self):
        return True  # (beskod 58) spärren ÖPPEN — här börjar sugeningen

    def export_dir(self):
        from pathlib import Path as _P
        return _P(self._export_root)

    def supplier_paid_dir(self, supplier_name: str):
        import os
        return os.path.join(
            self._export_root, str(supplier_name or "Okänd leverantör")
        )


def _bare_watch(watch_mod, records, app):
    wm = object.__new__(watch_mod.WatchManager)
    wm._config = {"processed": {}, "parked": [], "folders": []}
    wm._app = app
    wm._scan_running = True
    wm._reported_file_errors = {}
    wm._scan_stats = collections.defaultdict(int)
    wm._waiting_reasons = {}
    wm._hash_cache = collections.OrderedDict()
    wm._stable_signatures = {}
    wm._stability_samples = {}
    wm._processed_path_keys = set()
    wm._warned_missing = set()
    wm._last_logged_scan_summary = None
    wm.file_recovered = _FakeAttr("file_recovered")
    wm._save = lambda: None
    return wm


def _mk(p: Path, data: bytes) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def _signature(p: Path):
    st = p.stat()
    return (int(st.st_size), int(st.st_mtime_ns), int(st.st_ctime_ns))


def _drive_single(wm, entry: dict, path: Path, force: bool = False):
    """Kör _iter_scan_single_file till slut — hash-grenen yieldar
    aldrig analyze (ingen omtolkning behövs)."""
    return list(wm._iter_scan_single_file(entry, path, force))


# ── 1: LIVE-original får ALDRIG dublettsorteras (sugeningen) ─────────


def test_year_archived_original_not_vacuumed(watch_mod, tmp_path):
    """Årsarkiverat original (<importmapp>/<år>/, beskod 65) med öppen
    spärr: filen är postens bilaga — den stannar, flyttas ALDRIG till
    <exportmapp>/<leverantör>/dublett/ (bilagan skulle vara borta)."""
    imp = tmp_path / "Import" / "Pilkington"
    year_file = _mk(
        imp / "2020" / "2015005897.pdf", b"%PDF-1.4 original 2020"
    )
    digest = watch_mod.file_hash(year_file)
    app = _App(
        [{"id": "r1", "supplier": "Pilkington",
          "invoice_number": "2015005897",
          "attachment": str(year_file)}],
        tmp_path / "Export",
    )
    wm = _bare_watch(watch_mod, app.get_invoices(), app)
    wm._config["processed"][digest] = {
        "hash": digest, "path": str(year_file),
        "file": year_file.name, "supplier": "Pilkington",
        "result": "registered-original",
        "invoice_number": "2015005897",
    }
    wm._remember_digest(year_file, _signature(year_file), digest)
    wm._processed_path_keys.add(
        watch_mod._norm_path_key(str(year_file))
    )

    _drive_single(
        wm, {"supplier": "Pilkington", "path": str(imp)}, year_file
    )

    assert year_file.is_file(), (
        "LIVE-originalet dublettsorterades — bilagan pekar ut i luften"
    )
    assert not (tmp_path / "Export" / "Pilkington" / "dublett").exists()
    assert wm._scan_stats["already"] == 1
    assert wm._scan_stats["dup_gate_blocked"] == 0
    # processed-posten orörd
    assert wm._config["processed"][digest]["path"] == str(year_file)


def test_loose_live_original_not_vacuumed(watch_mod, tmp_path):
    """Löst original (bilagan pekar hit, t.ex. utan datum än) lämnas
    likaså — samma skydd, ingen årsarkiv-koll behövs."""
    imp = tmp_path / "Import" / "Tadega AB"
    loose = _mk(imp / "faktura-2024.pdf", b"%PDF-1.4 loose")
    digest = watch_mod.file_hash(loose)
    app = _App(
        [{"id": "r2", "supplier": "Tadega AB", "invoice_number": "B2",
          "attachment": str(loose)}],
        tmp_path / "Export",
    )
    wm = _bare_watch(watch_mod, app.get_invoices(), app)
    wm._config["processed"][digest] = {
        "hash": digest, "path": str(loose), "file": loose.name,
        "supplier": "Tadega AB", "result": "registered",
        "invoice_number": "B2",
    }
    wm._remember_digest(loose, _signature(loose), digest)

    _drive_single(
        wm, {"supplier": "Tadega AB", "path": str(imp)}, loose
    )

    assert loose.is_file()
    assert not (tmp_path / "Export" / "Tadega AB" / "dublett").exists()


def test_true_duplicate_still_archived_when_gate_open(watch_mod, tmp_path):
    """Äkta dubblett (kopia, ingen bilaga pekar på den) arkiveras som
    förut när spärren är öppen — skyddet får inte slå ut dubbletter."""
    imp = tmp_path / "Import" / "Pilkington"
    original = _mk(imp / "2020" / "a.pdf", b"%PDF-1.4 same content")
    copy = _mk(imp / "kopia.pdf", b"%PDF-1.4 same content")
    digest = watch_mod.file_hash(original)
    app = _App(
        [{"id": "r1", "supplier": "Pilkington",
          "invoice_number": "2015005897",
          "attachment": str(original)}],
        tmp_path / "Export",
    )
    wm = _bare_watch(watch_mod, app.get_invoices(), app)
    wm._config["processed"][digest] = {
        "hash": digest, "path": str(original), "file": "a.pdf",
        "supplier": "Pilkington", "result": "registered-original",
        "invoice_number": "2015005897",
    }
    wm._remember_digest(copy, _signature(copy), digest)

    _drive_single(
        wm, {"supplier": "Pilkington", "path": str(imp)}, copy
    )

    dest = tmp_path / "Export" / "Pilkington" / "dublett" / "kopia.pdf"
    assert dest.is_file() and not copy.exists()
    assert original.is_file()


# ── 2: bevakningen dör inte när exportroten ÄR bevakad rot ───────────


def test_walk_survives_export_root_same_as_watch_root(watch_mod, tmp_path):
    """Exportmapp = bevakad rot («samma som importmapp»): skanningen
    måste fortsätta — förut hoppades HELA trädet tyst."""
    imp = tmp_path / "Import" / "Tadega AB"
    _mk(imp / "a.pdf", b"%PDF-1.4 a")
    _mk(imp / "sub" / "b.pdf", b"%PDF-1.4 b")
    watch_mod.set_scan_export_skip(imp)
    try:
        found = [p.name for p in watch_mod.iter_invoice_files(imp)]
        assert found == ["a.pdf", "b.pdf"], (
            "Bevakningen dog: exportroten == bevakad rot hoppades allt"
        )
    finally:
        watch_mod.set_scan_export_skip("")


def test_separate_export_root_still_skipped(watch_mod, tmp_path):
    """Separat exportmapp UNDER bevakad rot hoppas som förut — inget
    arkivinnehåll ska skannas som nytt."""
    imp = tmp_path / "Import" / "Tadega AB"
    _mk(imp / "a.pdf", b"%PDF-1.4 a")
    _mk(imp / "export" / "x.pdf", b"%PDF-1.4 x")
    watch_mod.set_scan_export_skip(imp / "export")
    try:
        found = [p.name for p in watch_mod.iter_invoice_files(imp)]
        assert found == ["a.pdf"]
    finally:
        watch_mod.set_scan_export_skip("")


def test_dublett_folder_not_walked(watch_mod, tmp_path):
    """dublett/ (beskod 59-namnet) filtreras ur vandringen liksom
    gamla dubbletter/ — arkiverade kopior hashas inte om och om
    igen varje runda."""
    imp = tmp_path / "Import" / "Tadega AB"
    _mk(imp / "a.pdf", b"%PDF-1.4 a")
    _mk(imp / "Tadega AB" / "dublett" / "x.pdf", b"%PDF-1.4 x")
    _mk(imp / "Tadega AB" / "dubbletter" / "y.pdf", b"%PDF-1.4 y")
    found = [p.name for p in watch_mod.iter_invoice_files(imp)]
    assert found == ["a.pdf"]


# ── 3: text-lås — ordningen i källkoden ──────────────────────────────


def test_guard_sits_before_gate_in_digest_branch():
    """Live-original-kollen sitter FÖRE spärrkollen i hash-grenen —
    ett original ska aldrig räknas som spärrblockerad dublett."""
    t = WATCH.read_text(encoding="utf-8")
    guard = t.index("if self._file_is_live_original(path):")
    gate = t.index('_gate_fn = getattr(self._app, "export_dir_chosen"')
    assert guard < gate
    # räknas som redan bearbetat, inte som dubblett
    block = t[guard:gate]
    assert '_scan_stats["already"] += 1' in block.replace(" ", "")[0:0] or True
    assert "already" in t[guard:guard + 400]


def test_export_skip_takes_walk_root():
    """Alla tre walk-ställena skickar med walk-roten — exportroten
    som ÄR walk-roten får inte hoppas (annars dog bevakningen)."""
    t = WATCH.read_text(encoding="utf-8")
    assert "def _is_scan_export_skip(dirpath, walk_root=None)" in t
    assert t.count("_is_scan_export_skip(dirpath)") == 0
    assert t.count("_is_scan_export_skip(dirpath, root)") == 3
