"""IMPORT-ÅTERHÄMTNING vid MemoryError (beskod 30).

Funktionstester av plugins/import_recovery.robust_import + lås av
inkopplingen i de två laddare som krachade i användarens logg
(ui.invoices_view via main_window._safe_load_view och
ui.scan_import_view via scan_import.register_ui — båda loggade
MemoryError 2026-11-30).
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

import plugins.import_recovery as ir  # noqa: E402

MAIN = PROJECT_DIR / "ui" / "main_window.py"
SCAN = PROJECT_DIR / "plugins" / "scan_import.py"
REC = PROJECT_DIR / "plugins" / "import_recovery.py"


# ── Funktionella tester ─────────────────────────────────────────────


def test_normal_import_unchanged():
    mod = ir.robust_import("json")
    assert mod.__name__ == "json"


def test_retries_after_transient_memoryerror_and_purges(monkeypatch):
    calls = []

    def flaky_import(name):
        calls.append(name)
        if len(calls) == 1:
            raise MemoryError("simulerad minnespress (försök 1)")
        return types.ModuleType(name)

    monkeypatch.setattr(ir, "import_module", flaky_import)
    # Halvfärdigt modulobjekt kvarstår i sys.modules efter den
    # misslyckade importen — purge måste ta bort det.
    sys.modules["fake.heavy.view"] = types.ModuleType("fake.heavy.view")
    try:
        mod = ir.robust_import("fake.heavy.view", logger=lambda *a: None)
    finally:
        sys.modules.pop("fake.heavy.view", None)
    assert mod.__name__ == "fake.heavy.view"
    assert calls == ["fake.heavy.view", "fake.heavy.view"]


def test_persistent_memoryerror_raises_after_last_retry(monkeypatch):
    calls = []

    def always_out_of_memory(name):
        calls.append(name)
        raise MemoryError("bestående minnesbrist")

    monkeypatch.setattr(ir, "import_module", always_out_of_memory)
    with pytest.raises(MemoryError):
        ir.robust_import("fake.never.loads", logger=lambda *a: None)
    # default retries=1 → exakt 2 försök
    assert len(calls) == 2


def test_purge_module_tree_removes_submodules():
    sys.modules["fakepkg.sub"] = types.ModuleType("fakepkg.sub")
    sys.modules["fakepkg"] = types.ModuleType("fakepkg")
    try:
        removed = ir.purge_module_tree("fakepkg")
    finally:
        sys.modules.pop("fakepkg.sub", None)
        sys.modules.pop("fakepkg", None)
    assert removed == 2


# ── Lås: inkoppling i de laddare som krachade i loggen ──────────────


def test_main_window_view_loader_uses_robust_import():
    t = MAIN.read_text(encoding="utf-8")
    assert (
        "from plugins.import_recovery import robust_import" in t
    )
    assert "mod = robust_import(mod_name)" in t
    # Försök 2 (direktfil) ska vara orörd
    assert "spec_from_file_location" in t


def test_scan_import_register_ui_has_memoryerror_retry():
    t = SCAN.read_text(encoding="utf-8")
    assert "except MemoryError:" in t
    assert '"ui.scan_import_view", retries=2, logger=log' in t


def test_modules_still_compile():
    for path in (REC, MAIN, SCAN):
        compile(path.read_text(encoding="utf-8"), str(path), "exec")
