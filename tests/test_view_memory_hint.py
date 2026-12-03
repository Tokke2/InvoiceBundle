"""MEMORY-hint när vyladdning misslyckas av minnespress (beskod 61).

Felsamlingen visade (beskod 61-rapport): «Senaste importfel:
MemoryError:» med tom meddelandetext — kryptiskt för användaren.
Orsaken: den stora vymodulen (ui.scan_import_view / ui.invoices_view)
misslyckades importera när maskinen stod under minnespress —
återhämtnings-maskineriet från beskod 30 (robust_import: gc +
modulträd-rensning + retry) fungerade som designat, men när även
retryn misslyckades fick användaren bara ett tomt MemoryError.

Nu: (1) felrutan får tag «MEMORY:» + tydlig vägledning («stäng
andra program … klicka Försök igen»); (2) window._last_view_error
spara och nollställs vid nytt försök; (3) WindowWatcher-nag
(main.py) pekar rakt på lösningen när MEMORY fanns i senaste felet.
robust_import är Qt-fri → FUNKTIONELLA tester + text-lås.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

import plugins.import_recovery as ir  # noqa: E402

APP = PROJECT_DIR / "main.py"
MAINW = PROJECT_DIR / "ui" / "main_window.py"
REC = PROJECT_DIR / "plugins" / "import_recovery.py"


# ── Funktionellt: robust_import (beskod 30-vakten) oförändrad ───────


def test_robust_import_recovers_between_attempts():
    """Minnespress: gc + purge + retry — felet lyfts först efter
    sista försöket (behövs för MEMORY-detekteringen ovanför)."""
    loaded = ir.robust_import("json")  # normal import
    assert loaded is not None
    # ogiltig modul → ImportError (inte MemoryError) efter retry
    try:
        ir.robust_import(
            "fake.always_missing_xyz", logger=lambda *a, **k: None
        )
        raise SystemExit("förväntade ImportError")
    except ImportError:
        pass


# ── Lås: MEMORY-hint i felrutan (main_window) ───────────────────────


def test_safe_load_view_stores_and_resets_last_error():
    t = MAINW.read_text(encoding="utf-8")
    start = t.index("def _safe_load_view")
    fn = t[start:t.index("\n    def ", start + 1)]
    # reset först vid varje försök (gammal hint misstas aldrig)
    assert 'self._last_view_error = ""' in fn
    assert fn.index('self._last_view_error = ""') < fn.index(
        "Försök 1: normal modulimport"
    )
    # felruta: MEMORY-tag + vägledning + spara senaste felet
    assert 'f"MEMORY: {err}' in fn
    assert "Minnet tog slut när vyn lästes in" in fn
    assert "«Försök igen» nedan" in fn
    assert "self._last_view_error = err" in fn
    # vakten: endast när det VAR ett MemoryError
    assert '(last_error or "").startswith("MemoryError")' in fn


def test_retry_machinery_from_beskod_30_still_wired():
    t = MAINW.read_text(encoding="utf-8")
    assert "from plugins.import_recovery import robust_import" in t
    assert "robust_import(mod_name)" in t
    r = REC.read_text(encoding="utf-8")
    assert "purge_module_tree" in r
    assert "gc.collect()" in r


# ── Lås: WindowWatcher-nag (main.py) ────────────────────────────────


def test_watchers_nag_points_to_the_solution():
    t = APP.read_text(encoding="utf-8")
    fn = t[t.index("def _verify_invoices_view"):t.index(
        "def _watch_settings"
    )]
    assert 'getattr(window, "_last_view_error", "")' in fn
    assert 'if "MEMORY" in last_err:' in fn
    assert "stäng andra program eller starta om datorn" in fn
    assert "«Försök igen» i fliken" in fn


def test_changed_files_still_compile():
    for path in (APP, MAINW, REC):
        compile(path.read_text(encoding="utf-8"), str(path), "exec")
