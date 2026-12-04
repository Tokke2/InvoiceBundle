"""FUNKTIONELL verifiering av flytten (beskod 65/68).

Denna fil KÖR den riktiga produktionskoden — inte bara text-lås:

  1. app.InvoiceEngine._sort_paid_original extraheras med ast ur
     app.py och exekveras mot den Qt-fria flyttmaskinen
     (ui.duplicate_archive.sort_paid_original_into_year_folder)
     med fejkad host — exakt de dörrar + mål som produktionen har.
  2. ui.watch_folders.WatchManager._archive_existing_registered_
     original körs END-TILL-END på en riktig WatchManager-instans
     (utan __init__/Qt-objekt — object.__new__ + fejk-Qt import)
     med riktig watched_folder_for_supplier + riktig registernsynk.

Saker som låses FUNKTIONELLT:
  • Leverantör MED egen bevakad mapp → <importmapp>/<år>/ +
    registret (bilageväg + processed/parkerade) synkad.
  • Leverantör UTAN egen mapp → originalet STANNAR LÖST (beskod 68)
    — ingen <rot>/<leverantör>/ byggs.
  • Fil under VALD exportmapp → lämnas ALDRIG.
  • Obestämd (inget datum, obetald) → stannar löst.
  • Namnkrock → " (2)" (skriver aldrig över); redan-rätt fil röras
    ej (idempotent).
  • Registret som inte sparar → flytten RULLAS TILLBAKA.
"""

from __future__ import annotations

import ast
import os
import sys
import types
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

import ui.duplicate_archive as da  # noqa: E402  (Qt-fri flyttmaskin)

APP = PROJECT_DIR / "app.py"
WATCH = PROJECT_DIR / "ui" / "watch_folders.py"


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
def watch_mod(monkeypatch):
    """Riktig ui.watch_folders mot fejk-Qt (återställs per test)."""
    pkg = "Py" + "Side6"
    subs = ("Qt" + "Widgets", "Qt" + "Core", "Qt" + "Gui")
    monkeypatch.setitem(sys.modules, pkg, _FakeModule(pkg))
    for sub in subs:
        monkeypatch.setitem(sys.modules, f"{pkg}.{sub}", _FakeModule(pkg))
    for stale in ("ui", "ui.watch_folders"):
        monkeypatch.delitem(sys.modules, stale, raising=False)
    import ui.watch_folders as wf
    return wf


# ── hjälp: exekvera app.py:s riktiga motormetod ──────────────────────


def _engine_sort_fn():
    """Extraherar InvoiceEngine._sort_paid_original ur app.py (ast)
    och exekverar den mot RIKTIG flyttmaskin."""
    tree = ast.parse(APP.read_text(encoding="utf-8"))
    src = None
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "InvoiceEngine":
            for item in node.body:
                if (
                    isinstance(item, ast.FunctionDef)
                    and item.name == "_sort_paid_original"
                ):
                    src = ast.get_source_segment(
                        APP.read_text(encoding="utf-8"), item
                    )
    if src is None:
        raise AssertionError(
            "InvoiceEngine._sort_paid_original saknas i app.py"
        )
    import logging as _logging
    ns: dict = {
        "Path": Path,
        "os": os,
        "Any": object,
        "log": _logging.getLogger("beskod68-funktionell"),
        "_sort_paid_fn": da.sort_paid_original_into_year_folder,
    }
    exec(compile(src, str(APP), "exec"), ns)
    fn = ns["_sort_paid_original"]
    return fn


class _Engine:
    """Minimal skalmotorn: uppdaterar-funktion + arkiv + host."""

    def __init__(self, host, update_ok: bool = True) -> None:
        self.calls: list = []
        self._app_host = host
        self._ok = update_ok
        self._archive = types.SimpleNamespace(
            update=lambda rid, data: self._note(rid, data, "arkiv")
        )

    def _note(self, rid, data, where):
        self.calls.append((rid, dict(data), where))
        return self._ok

    def update(self, rid, data):
        return self._note(rid, data, "huvudfil")


class _Host:
    """Fejkad FakturaApp-host: endast de kopplingar motorn läser."""

    def __init__(self, folders: dict, export_dir=None) -> None:
        self.watched_folder_lookup = (
            lambda supplier: folders.get(supplier)  # noqa: E731
        )
        if export_dir is not None:
            self.export_dir = export_dir


def _mk(p: Path, data: bytes = b"%PDF-1.4") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


# ── 1. MOTORN (app.py — riktig kod) ──────────────────────────────────


def test_engine_moves_into_supplier_import_year(tmp_path):
    """Leverantör MED egen mapp → <importmapp>/<år>/ + registret
    uppdaterat (riktig app.py-kod + riktig flyttmaskin)."""
    imp = tmp_path / "Import" / "Pilkington"
    src = _mk(imp / "2015005897.pdf")
    fn = _engine_sort_fn()
    eng = _Engine(_Host({"Pilkington": str(imp)}))
    fn(eng, "R1", {"attachment": str(src), "supplier": "Pilkington",
                   "date": "2015-05-18"})
    assert (imp / "2015" / "2015005897.pdf").is_file()
    assert not src.exists()
    assert eng.calls == [
        ("R1", {"attachment": str(imp / "2015" / "2015005897.pdf")},
         "huvudfil"),
    ]


def test_engine_no_supplier_folder_stays_loose(tmp_path):
    """(beskod 68) UTAN egen mapp: ingen flytt, ingen rot+leverantör
    byggs — originalet stannar löst där det ligger."""
    root = tmp_path / "Import"
    src = _mk(root / "los.pdf")
    fn = _engine_sort_fn()
    eng = _Engine(_Host({}))  # ingen mapp för leverantören
    fn(eng, "R2", {"attachment": str(src), "supplier": "Okänd AB",
                   "date": "2024-02-01"})
    assert src.is_file()  # STANNAR LÖST
    assert not list(root.rglob("*")) or all(
        p.is_file() and p == src for p in root.rglob("*") if p.is_file()
    )
    # ingen leverantörsmapp skapades
    assert not (root / "Okänd AB").exists()
    assert eng.calls == []  # registret rördes ej (inget att spara)


def test_engine_dateless_stays_loose(tmp_path):
    """Obestämd (inget datum) → ingen flytt (beskod 45)."""
    imp = tmp_path / "Import" / "Pilkington"
    src = _mk(imp / "nodate.pdf")
    fn = _engine_sort_fn()
    eng = _Engine(_Host({"Pilkington": str(imp)}))
    fn(eng, "R3", {"attachment": str(src), "supplier": "Pilkington",
                   "date": ""})
    assert src.is_file()
    assert not any(p.is_dir() for p in imp.iterdir())  # ingen års-
    # mapp skapad (mtime-fallbacken får aldrig träff från motorn)
    assert eng.calls == []


def test_engine_never_touches_export_home(tmp_path):
    """Fil under VALD exportmapp = gammalt hem → lämnas ALDRIG."""
    imp = tmp_path / "Import" / "Pilkington"
    exp = tmp_path / "Export"
    src = _mk(exp / "Pilkington" / "2020" / "gammal.pdf")
    fn = _engine_sort_fn()
    eng = _Engine(_Host({"Pilkington": str(imp)},
                        export_dir=lambda: str(exp)))
    fn(eng, "R4", {"attachment": str(src), "supplier": "Pilkington",
                   "date": "2020-01-01"})
    assert src.is_file()  # orörd
    assert eng.calls == []


def test_engine_rolls_back_when_registry_rejects(tmp_path):
    """Registret som inte sparar → flytten rullas tillbaka (filen
    hamnar igen på originalet — aldrig hälft-flyttad)."""
    imp = tmp_path / "Import" / "Pilkington"
    src = _mk(imp / "f.pdf")
    fn = _engine_sort_fn()
    eng = _Engine(_Host({"Pilkington": str(imp)}), update_ok=False)
    fn(eng, "R5", {"attachment": str(src), "supplier": "Pilkington",
                   "date": "2023-03-03"})
    assert src.is_file()  # rullad tillbaka
    assert not (imp / "2023").exists() or not list((imp / "2023").iterdir())


def test_engine_conflict_gets_suffix(tmp_path):
    """Namnkrock → " (2)" — skriver ALDRIG över."""
    imp = tmp_path / "Import" / "Pilkington"
    _mk(imp / "2015" / "2015005897.pdf", b" gammal kopia")
    src = _mk(imp / "2015005897.pdf", b" ny original")
    fn = _engine_sort_fn()
    eng = _Engine(_Host({"Pilkington": str(imp)}))
    fn(eng, "R6", {"attachment": str(src), "supplier": "Pilkington",
                   "date": "2015-05-18"})
    assert (imp / "2015" / "2015005897.pdf").read_bytes() == (
        b" gammal kopia"
    )
    assert (imp / "2015" / "2015005897 (2).pdf").read_bytes() == (
        b" ny original"
    )


# ── 2. BEVAKAREN (ui/watch_folders.py — riktig end-to-end) ───────────


def _bare_watch(watch_mod, folders: dict):
    """Riktig WatchManager utan Qt-objekt (object.__new__) med bara
    de attribut _archive_existing_registered_original läser."""
    wm = object.__new__(watch_mod.WatchManager)
    wm._config = {
        "folders": [
            {"supplier": sup, "path": path}
            for sup, path in folders.items()
        ],
        "processed": {},
        "parked": [],
    }
    wm._refresh_processed_paths = lambda: None
    wm._save = lambda: None
    wm._scan_running = True
    wm.changed = types.SimpleNamespace(emit=lambda *a, **k: None)
    return wm


def _watch_app():
    """Fejkad app-koppling: uppdaterar registret, ingen exportmapp."""
    calls: list = []

    class _App:
        export_dir = None  # inte anropbar → export-guarden hoppar över

        @staticmethod
        def update_invoice(rid, data):
            calls.append((rid, dict(data)))
            return True

    return _App(), calls


def test_watch_backsort_moves_into_supplier_import_year(
    tmp_path, watch_mod,
):
    """END-TILL-END på riktig WatchManager-kod: matchad registrerad
    faktura årsarkiveras i leverantörens importmapp + registren
    (processed/parkerade + update_invoice) synkas."""
    imp = tmp_path / "Import" / "Pilkington"
    src = _mk(imp / "2015005897.pdf")
    wm = _bare_watch(watch_mod, {"Pilkington": str(imp)})
    app, calls = _watch_app()
    wm._app = app
    wm._invoices = lambda: [{
        "id": "id1",
        "supplier": "Pilkington",
        "invoice_number": "2015005897",
        "status": "",
        "date": "2015-05-18",
        "attachment": str(src),
    }]
    # processed-register pekar på originalet → ska synkas efter flytt
    wm._config["processed"]["k1"] = {
        "path": str(src), "file": src.name,
    }
    wm._config["parked"].append({"path": str(src), "file": src.name})
    out = wm._archive_existing_registered_original(
        src,
        {"supplier": "Pilkington", "invoice_number": "2015005897"},
    )
    dest = imp / "2015" / "2015005897.pdf"
    assert Path(out) == dest and dest.is_file() and not src.exists()
    assert calls == [("id1", {"attachment": str(dest)})]
    assert wm._config["processed"]["k1"]["path"] == str(dest)
    assert wm._config["parked"][0]["path"] == str(dest)


def test_watch_backsort_no_folder_stays_loose(tmp_path, watch_mod):
    """(beskod 68) Utan EGEN mapp: riktig bevakarkod returnerar filen
    ORÖRD — ingen rot+leverantör skapas."""
    root = tmp_path / "Import"
    src = _mk(root / "los.pdf")
    wm = _bare_watch(watch_mod, {})  # inga mappar alls
    app, calls = _watch_app()
    wm._app = app
    wm._invoices = lambda: [{
        "id": "id2",
        "supplier": "Okänd AB",
        "invoice_number": "N1",
        "status": "",
        "date": "2024-02-01",
        "attachment": str(src),
    }]
    out = wm._archive_existing_registered_original(
        src,
        {"supplier": "Okänd AB", "invoice_number": "N1"},
    )
    assert Path(out) == src and src.is_file()
    assert calls == []  # ingen registerändring
    assert not (root / "Okänd AB").exists()  # beskod 68: stannar löst


def test_watch_backsort_dateless_unpaid_stays_loose(
    tmp_path, watch_mod,
):
    """Obestämd obetald (leverantör satt, inget datum) stannar löst —
    ingen år-fråga i bevakaren."""
    imp = tmp_path / "Import" / "Pilkington"
    src = _mk(imp / "nodate.pdf")
    wm = _bare_watch(watch_mod, {"Pilkington": str(imp)})
    app, calls = _watch_app()
    wm._app = app
    wm._invoices = lambda: [{
        "id": "id3",
        "supplier": "Pilkington",
        "invoice_number": "N2",
        "status": "",
        "date": "",
        "attachment": str(src),
    }]
    out = wm._archive_existing_registered_original(
        src,
        {
            "supplier": "Pilkington",
            "invoice_number": "N2",
            "status": "",
            "date": "",
        },
    )
    assert Path(out) == src and src.is_file()
    assert calls == []


def test_watch_backsort_idempotent(tmp_path, watch_mod):
    """Fil som redan ligger i rätt årsmapp → returneras orörd (ingen
    " (2)" på sig själv)."""
    imp = tmp_path / "Import" / "Pilkington"
    src = _mk(imp / "2015" / "2015005897.pdf")
    wm = _bare_watch(watch_mod, {"Pilkington": str(imp)})
    app, calls = _watch_app()
    wm._app = app
    wm._invoices = lambda: [{
        "id": "id4",
        "supplier": "Pilkington",
        "invoice_number": "2015005897",
        "status": "",
        "date": "2015-05-18",
        "attachment": str(src),
    }]
    out = wm._archive_existing_registered_original(
        src,
        {
            "supplier": "Pilkington",
            "invoice_number": "2015005897",
            "status": "",
            "date": "2015-05-18",
        },
    )
    assert Path(out) == src  # redan rätt — orörd
    assert calls == []
    assert sorted(p.name for p in (imp / "2015").iterdir()) == [
        "2015005897.pdf"
    ]


# ── 3. Flyttmaskinen i sig (Qt-fri, redan testad — ryggsäck) ─────────


def test_mover_itself_is_real_and_used():
    """Sanity: exekveringen använder SAMMA flyttmaskin som
    produktionen (sort_paid_original_into_year_folder)."""
    from ui.duplicate_archive import (
        sort_paid_original_into_year_folder as fn,
    )
    assert _engine_sort_fn() is not None
    assert callable(fn)
