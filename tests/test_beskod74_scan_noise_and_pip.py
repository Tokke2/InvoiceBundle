# -*- coding: utf-8 -*-
"""Dubblett-spam + pip-feldetaljer (beskod 74).

Användarloggen (2026-12-10) visade:
  1. Samma 10 dubbletter skrev ut DEBUG-raden «ingen exportmapp
     vald — dubbletten … lämnas orörd» OM OCH OM IGEN varje
     skanningsrunda (30 s) — watch_folders:1478. Rot-orsak: det
     redan-bearbetat-flödet försöker routa dubbletten varje runda
     (beskod 59), och spärren (beskod 58) loggar per fil.
  2. Felsamlingen FB-1E2D64CAA3 «Package update exit code 1.»
     utan förklaring — pip-felraderna fanns bara i pip-loggen,
     inte i felmeddelandet.

Lås:
  • gate-checken FÖRE routingförsöket i det redan-bearbetat-flödet:
    utan vald exportmapp räknas filen (dup_gate_blocked) utan att
    _archive_duplicate_copy anropas (ingen per-fil-rad);
  • sammanfattningen (EN rad per skanning) säger antalet +
    «lämnas orörd(a) tills en exportmapp väljs»;
  • run_package_worker samlar pip-felrader och inkluderar sista 3
    i felmeddelandet; lyckad körning loggas «completed».
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

WATCH = PROJECT_DIR / "ui" / "watch_folders.py"
SCHED = PROJECT_DIR / "plugins" / "python_update_scheduler.py"


def test_gate_checked_before_routing():
    """(beskod 74) det redan-bearbetat-flödet: gate först — utan
    vald exportmapp inget routingförsök, räknaren ökar i stället."""
    t = WATCH.read_text(encoding="utf-8")
    block = t[
        t.index('(beskod 59) dubbletten routas per leverantör')::
    ]
    gate = block[
        block.index("(beskod 74) SPÄRREN först")::
    ]
    gate = gate[:gate.index("if dest and _norm_path_key")]
    assert 'getattr(self._app, "export_dir_chosen", None)' in gate
    assert "_gate_open = bool(_gate_fn())" in gate
    assert "if _gate_open:" in gate
    assert "self._archive_duplicate_copy(\n                        path, supplier=_sup\n                    )" in gate
    assert 'self._scan_stats.get("dup_gate_blocked", 0) + 1' in gate
    # gate-texten hamnar FÖRE routing-försöket (ingen per-fil-logg)
    assert gate.index("_gate_open") < gate.index("_archive_duplicate_copy")


def test_summary_counts_blocked_duplicates_once():
    """(beskod 74) sammanfattningen: EN rad per skanning med antalet —
    aldrig en DEBUG-rad per fil per runda."""
    t = WATCH.read_text(encoding="utf-8")
    comp = t[t.index("def _complete_scan"):]
    for stop in ("\n\ndef ", "\n\nclass "):
        i = comp.find(stop, 10)
        if i != -1:
            comp = comp[:i]
            break
    assert 'dup_blocked = self._scan_stats.get("dup_gate_blocked", 0)' in comp
    assert "dup_blocked" in comp and comp.count("dup_blocked," ) == 1
    assert "tills en exportmapp väljs (beskod 58)" in comp
    # per-fil-DEBUG-raden är borta ur _archive_duplicate_copy —
    # den förekommer nu bara i docstringen (beskrivning), inte som logg
    dup = t[t.index("def _archive_duplicate_copy"):t.index(
        "def _attach_scanned_original"
    )]
    assert "ingen exportmapp vald" in dup  # docstringen (beskod 58-text)
    assert '"SCAN_WATCH: ingen exportmapp vald — "' not in dup


def test_pip_errors_surface_in_message():
    """(beskod 74) run_package_worker: pip-felrader sista 3 i
    felmeddelandet; lyckad körning → «completed»."""
    src = SCHED.read_text(encoding="utf-8")
    w = src[src.index("def run_package_worker"):]
    assert "pip_errors: list[str] = []" in w
    assert '"error" in low' in w and '"failed" in low' in w
    assert 'tail = " | ".join(pip_errors[-3:])' in w
    assert 'f"Package update exit code {code}."' in w
    assert 'message = "Package update completed."' in w


def test_pip_error_capture_functional(tmp_path, monkeypatch):
    """FUNKTIONELLT: en pip-körning som skriver felrader →
    felmeddelandet innehåller sista felraden."""
    import json

    import plugins.python_update_scheduler as sched

    class _Proc:
        stdout = iter((
            "Collecting pyside6\n",
            "ERROR: Could not install packages due to an OSError\n",
            "[Errno 28] No space left on device\n",
        ))

        @staticmethod
        def wait():
            return 1

    monkeypatch.setattr(sched, "_wait_for_pid", lambda _pid: None)
    monkeypatch.setattr(sched, "_append_log", lambda *_a, **_k: None)
    monkeypatch.setattr(
        sched.subprocess, "Popen", lambda cmd, **kw: _Proc()
    )
    msgs: list[tuple[str, str]] = []
    monkeypatch.setattr(
        sched, "_finish_state",
        lambda base, slot, status, message: msgs.append((status, message)),
    )
    (tmp_path / "requirements.txt").write_text("x\n", encoding="utf-8")
    (tmp_path / "ensure_packages.py").write_text("x\n", encoding="utf-8")
    code = sched.run_package_worker(tmp_path, 0, "python", "s1")
    assert code == 1
    status, message = msgs[-1]
    assert status == "failed"
    assert "exit code 1" in message
    assert "No space left on device" in message  # sista felraden med
    assert "ERROR: Could not install" in message


def test_pip_success_message_clean(tmp_path, monkeypatch):
    import plugins.python_update_scheduler as sched

    class _Proc:
        stdout = iter(("Collecting x\n", "Successfully installed x\n"))

        @staticmethod
        def wait():
            return 0

    monkeypatch.setattr(sched, "_wait_for_pid", lambda _pid: None)
    monkeypatch.setattr(sched, "_append_log", lambda *_a, **_k: None)
    monkeypatch.setattr(
        sched.subprocess, "Popen", lambda cmd, **kw: _Proc()
    )
    msgs: list[tuple[str, str]] = []
    monkeypatch.setattr(
        sched, "_finish_state",
        lambda base, slot, status, message: msgs.append((status, message)),
    )
    (tmp_path / "requirements.txt").write_text("x\n", encoding="utf-8")
    (tmp_path / "ensure_packages.py").write_text("x\n", encoding="utf-8")
    code = sched.run_package_worker(tmp_path, 0, "python", "s1")
    assert code == 0
    status, message = msgs[-1]
    assert status == "success" and message == "Package update completed."


def test_modules_compile():
    for f in (WATCH, SCHED):
        compile(f.read_text(encoding="utf-8"), str(f), "exec")
