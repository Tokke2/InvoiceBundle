# -*- coding: utf-8 -*-
"""Logg-fixar från användarens loggutdrag 2026-12-11 (beskod 76).

1. STATUSBACKUP ARKIV BRUTET: «status_backup: arkiv: 'list' object
   has no attribute 'values'» (status_backup:141, vid varje start).
   SupplierArchiveStore.all() returnerar en PLATT lista av poster;
   collect_entries krävde dict (slug → poster) → ARKIVPOSTERNA
   (data/betalda/<leverantör>.json) backades ALDRIG upp av den
   dagliga statusbackupen (beskod 71). Nu: både lista och dict.

2. FÖRSTA RUNDAN EFTER START SA OSANNING: sammanfattningen
   «1318 filer väntar på skrivslut» följdes 30 s senare av «1318
   väntar i parkering». Orsak: hash-cachen är tom efter start →
   stabilitetsprovet (2 s) gav settling för ALLA filer innan
   parkeringskollen hunnit säga att de är parkerade. Nu hashas
   filen FÖRE stabilitetsväntan (hashning är read-only) — digest-
   grenarna (redan bearbetat/parkerat) klassas rätt redan i
   första rundan; TOLKNING kräver fortfarande skrivslut (grind
   före parse).

FUNKTIONELLA tester kör RIKTIG WatchManager-kod (fejk-Qt +
object.__new__, samma mönster som test_manual_registered_original).
"""

from __future__ import annotations

import collections
import sys
import time
import types
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

WATCH = PROJECT_DIR / "ui" / "watch_folders.py"
BACKUP = PROJECT_DIR / "plugins" / "status_backup.py"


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
    """Spärren STÄNGD (ingen exportmapp vald — som i loggen)."""

    def __init__(self):
        self._records = []

    def get_invoices(self):
        return [dict(r) for r in self._records]

    def export_dir_chosen(self):
        return False  # beskod 58-spärren stängd

    def export_dir(self):
        return None


def _bare_watch(watch_mod, app):
    wm = object.__new__(watch_mod.WatchManager)
    wm._config = {
        "processed": {}, "parked": [], "folders": [],
        "auto_create": False,
    }
    wm._app = app
    wm._scan_running = True
    # auto_create är en property mot _config (True = på; sätts per test)
    wm._reported_file_errors = {}
    wm._scan_stats = collections.defaultdict(int)
    wm._waiting_reasons = {}
    wm._hash_cache = collections.OrderedDict()
    wm._stable_signatures = {}
    wm._stability_samples = {}
    wm._processed_path_keys = set()
    wm._warned_missing = set()
    wm._last_logged_scan_summary = None
    wm._scan_new_limit = 0
    wm._scan_analyzed_new = 0
    wm._scan_deferred_files = 0
    wm.file_recovered = _FakeAttr("file_recovered")
    wm._settle_timer = _FakeAttr("_settle_timer")  # isActive() → truthy
    wm._save = lambda: None
    return wm


def _mk(p: Path, data: bytes) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def _signature(p: Path):
    st = p.stat()
    return (int(st.st_size), int(st.st_mtime_ns), int(st.st_ctime_ns))


def _drive(wm, entry: dict, path: Path):
    """Kör _iter_scan_single_file; svarar «analyze» om tolknings-
    stadiet nås (då stängs generatorn — parse körs inte i testet)."""
    gen = wm._iter_scan_single_file(entry, path, False)
    req = next(gen, None)
    if isinstance(req, dict) and req.get("kind") == "analyze":
        gen.close()
        return "analyze"
    try:
        next(gen, None)
    except StopIteration:
        pass
    return "done"


# ── 1: statusbackup — arkivet är en lista (beskod 76) ────────────────


class _Store:
    def __init__(self, recs):
        self._recs = recs

    def all(self):
        return [dict(r) for r in self._recs]


class _BackupApp:
    def __init__(self, main_recs, arkiv_raw):
        self.invoices_store = _Store(main_recs)
        self.invoices_archive = _Store([])

        class _Arch:
            def __init__(self, raw):
                self._raw = raw

            def all(self):
                return self._raw

        self.invoices_archive = _Arch(arkiv_raw)


def test_archive_list_records_are_backed_up(caplog):
    """SupplierArchiveStore.all() → LISTA: arkivposterna ska tas med
    i snapshoten (förut: 'list' object has no attribute 'values')."""
    from plugins.status_backup import StatusBackupManager

    app = _BackupApp(
        [{"id": "m1", "supplier": "Pilkington", "status": "Obetald"}],
        [  # PLATT lista — exakt vad SupplierArchiveStore.all() ger
            {"id": "a1", "supplier": "Tadega AB", "status": "Betald"},
            {"id": "a2", "supplier": "Pilkington", "status": "Arkiverad"},
        ],
    )
    with caplog.at_level("WARNING"):
        out = StatusBackupManager.collect_entries(app)
    assert not any("arkiv" in r.message for r in caplog.records), (
        "arkiv-listan ska inte längre varna"
    )
    assert set(out) == {"Pilkington", "Tadega AB"}
    assert len(out["Pilkington"]) == 2  # huvudfil + arkiv
    ark = [e for e in out["Pilkington"] if e["status"] == "Arkiverad"]
    assert ark and ark[0]["id"] == "a2"


def test_archive_dict_form_still_works():
    """Äldre form (slug → poster) fortsätter fungera."""
    from plugins.status_backup import StatusBackupManager

    app = _BackupApp(
        [],
        {"tadega-ab": [
            {"id": "a1", "supplier": "Tadega AB", "status": "Betald"},
        ]},
    )
    out = StatusBackupManager.collect_entries(app)
    assert set(out) == {"Tadega AB"}
    assert out["Tadega AB"][0]["status"] == "Betald"


def test_collect_source_handles_list():
    """Text-lås: grenen för platt lista finns i collect_entries."""
    t = BACKUP.read_text(encoding="utf-8")
    assert "isinstance(raw, dict)" in t
    assert "groups = [list(raw)]" in t


# ── 2: första rundan efter start säger sanningen (beskod 76) ─────────


def test_parked_file_counted_in_first_round(watch_mod, tmp_path):
    """Parkerad fil, tom hash-cache (appstart): första rundan räknar
    den som VÄNTANDE I PARKERING — inte som 'väntar på skrivslut'."""
    imp = tmp_path / "Import" / "Pilkington"
    f = _mk(imp / "2020" / "kopia.pdf", b"%PDF-1.4 parked file")
    digest = watch_mod.file_hash(f)
    app = _App()
    wm = _bare_watch(watch_mod, app)
    wm._config["parked"] = [{
        "hash": digest, "path": str(f), "file": f.name,
        "reason": "review",
    }]
    sig = _signature(f)

    res = _drive(wm, {"supplier": "Pilkington", "path": str(imp)}, f)

    assert res == "done", "parkerad fil ska inte tolkas"
    assert wm._scan_stats["waiting"] == 1
    assert wm._scan_stats["settling"] == 0, (
        "parkerad fil klassades som 'väntar på skrivslut' i första "
        "rundan — loggen sa 1318 filer väntar på skrivslut och sedan "
        "1318 väntar i parkering"
    )
    assert wm._waiting_reasons.get("review") == 1


def test_processed_file_counted_in_first_round(watch_mod, tmp_path):
    """Redan bearbetad fil, tom hash-cache: redan bearbetad redan i
    första rundan — och spärrräknaren (beskod 58) tickar funktionellt."""
    imp = tmp_path / "Import" / "Pilkington"
    f = _mk(imp / "2020" / "dub.pdf", b"%PDF-1.4 duplicate copy")
    digest = watch_mod.file_hash(f)
    app = _App()
    wm = _bare_watch(watch_mod, app)
    wm._config["processed"][digest] = {
        "hash": digest, "path": str(f), "file": f.name,
        "supplier": "Pilkington",
    }

    res = _drive(wm, {"supplier": "Pilkington", "path": str(imp)}, f)

    assert res == "done"
    assert wm._scan_stats["already"] == 1
    assert wm._scan_stats["settling"] == 0
    assert wm._scan_stats["dup_gate_blocked"] == 1, (
        "stängd spärr ska räkna dubbletten (beskod 58/74) i första "
        "rundan — gate-texten i sammanfattningen byggs på denna"
    )


def test_new_file_still_requires_write_end(watch_mod, tmp_path):
    """NY fil (varken bearbetad eller parkerad): ingen tolkning förrän
    filen varit oförändrad 2 s — skrivslutsskyddet är kvar."""
    imp = tmp_path / "Import" / "Pilkington"
    f = _mk(imp / "ny.pdf", b"%PDF-1.4 brand new")
    app = _App()
    wm = _bare_watch(watch_mod, app)
    entry = {"supplier": "Pilkington", "path": str(imp)}

    res = _drive(wm, entry, f)
    assert res == "done", "ny fil får inte tolkas direkt"
    assert wm._scan_stats["settling"] == 1

    # 2 s tystnad har passerat → nästa rundan når tolkningsstadiet
    wm._stability_samples[
        watch_mod._norm_path_key(str(f))
    ] = (_signature(f), time.monotonic() - 3.0)
    res = _drive(wm, entry, f)
    assert res == "analyze", "stabil fil ska nå tolkningen"


def test_rewritten_parked_file_gets_stability_before_parse(
    watch_mod, tmp_path,
):
    """Omprovad parkerad fil (auto-registrering slagen på — samma
    innehåll, digest matchar parkeringen, retry) tolkas först efter
    skrivslut (grinden före parse, beskod 76)."""
    imp = tmp_path / "Import" / "Pilkington"
    f = _mk(imp / "omprovad.pdf", b"%PDF-1.4 parked content")
    digest = watch_mod.file_hash(f)
    app = _App()
    wm = _bare_watch(watch_mod, app)
    wm._config["auto_create"] = True  # review-filer retry:as nu
    wm._config["parked"] = [{
        "hash": digest, "path": str(f), "file": f.name,
        "reason": "review",
    }]

    res = _drive(wm, {"supplier": "Pilkington", "path": str(imp)}, f)
    assert res == "done", "omprovad fil ska vänta på skrivslut först"
    assert wm._scan_stats["settling"] == 1
    # parkerade-posten borttagen (retry), men ingen parse skedde
    assert wm._config["parked"] == []
    # 2 s tystnad → nästa rundan når tolkningen (nya-vägen)
    wm._stability_samples[
        watch_mod._norm_path_key(str(f))
    ] = (_signature(f), time.monotonic() - 3.0)
    res = _drive(wm, {"supplier": "Pilkington", "path": str(imp)}, f)
    assert res == "analyze"
