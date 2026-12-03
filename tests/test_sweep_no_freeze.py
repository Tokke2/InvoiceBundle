"""Svepet får aldrig låsa fönstret + cachade mappar (beskod 57).

Användaren: «låser dig efter updateringen» — första körningen
efter en uppdatering flyttar tusentals filer (alla betalda →
Klara/<leverantör>/<år>, alla dubbletter → Klara/dubbletter) och
gjordes i ETT svep på GUI-tråden → fönstret frös («Programmet
svarar inte»). Dessutom mkdir per betald fil — ett långsamt eller
nerkoplat disk-jobb (vald exportmapp) prickades om och om igen.

Fixen (samma mönster som parkerade-insert): svepet körs i chunker
via QTimer.singleShot(0, self._sweep_step) med fas-tillstånd på
self, re-entry-vakt (_sweep_running), progress-logg var 250:e post
och slutstatus. export_dir()/klara_duplicates_dir() cachas (mkdir
EN gång per val) med 60-s-fellminne + cache-nollställning vid
mappbyte. Qt-filerna kan inte importeras i sandboxen →
text-kontrakt enligt etablerat mönster.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

APP = PROJECT_DIR / "app.py"
VIEW = PROJECT_DIR / "ui" / "scan_import_view.py"
I18N = PROJECT_DIR / "ui" / "i18n.py"


def _view_sweep() -> str:
    t = VIEW.read_text(encoding="utf-8")
    return t[
        t.index("SWEEP_RECORDS_PER_CHUNK = 25"):
        t.index("def _ensure_verified_template_from_row")
    ]


# ── Svepet i chunker (funktionellt lås via text-kontrakt) ───────────


def test_sweep_runs_in_chunks_not_one_blocking_pass():
    sweep = _view_sweep()
    # statemaskin: fas 0–5 + chunk-fortsättning via händelseloopen
    assert "SWEEP_RECORDS_PER_CHUNK = 25" in sweep
    assert "QTimer.singleShot(0, self._sweep_step)" in sweep
    assert "self._sweep_cursor < len(self._sweep_work)" in sweep
    assert "SWEEP_RECORDS_PER_CHUNK,\n" in sweep.replace(
        "self.SWEEP_RECORDS_PER_CHUNK,", "SWEEP_RECORDS_PER_CHUNK,"
    ) or "self.SWEEP_RECORDS_PER_CHUNK" in sweep
    # fas-metoder finns
    for fn in (
        "_sweep_phase_migrate", "_sweep_phase_prepare",
        "_sweep_phase_records", "_sweep_phase_cleanup",
        "_sweep_finish",
    ):
        assert f"def {fn}" in sweep, fn


def test_sweep_reentry_guard():
    sweep = _view_sweep()
    assert 'if getattr(self, "_sweep_running", False):' in sweep
    assert "return  # (beskod 57) redan igång — aldrig dubbelt svep" in sweep
    assert "self._sweep_running = True" in sweep
    assert "self._sweep_running = False" in sweep


def test_sweep_progress_and_status():
    sweep = _view_sweep()
    # progress-logg var 250:e post + slutstatus via tr()
    assert "self._sweep_last_report + 250" in sweep
    assert 'tr("sweep.running")' in sweep
    assert 'tr(\n                "sweep.done"' in sweep
    assert "arkivsvep klart" in sweep
    # per-chunk try/except — en fas kraschar aldrig hela svepet
    assert "arkivsvep fas %s: %s" in sweep


def test_old_monolithic_sweep_gone():
    sweep = _view_sweep()
    # arbetslistan byggs i fas 2 och äts upp cursorvis i fas 3 —
    # ingen raka genomkörning av alla register i ett svep längre
    assert "self._sweep_work.append((engine, rid, rec, archived))" \
        in sweep
    assert "self._sweep_work[self._sweep_cursor:end]" in sweep
    assert "REGISTER-SORT: %d original flyttade till importmapp, " \
        in sweep
    assert "%d betalda årssorterade, %d fel" in sweep  # slutloggen kvar


# ── Cachade mappar i app.py ─────────────────────────────────────────


def test_export_dir_is_cached():
    t = APP.read_text(encoding="utf-8")
    export = t[t.index("def export_dir(self)"):t.index(
        "def _apply_export_base(self)"
    )]
    assert "_export_dir_cache" in export
    assert "_export_dir_ready" in export
    assert "time.monotonic()" in export
    # mkdir EN gång per val; fel → 60 s minne, sedan standard
    assert "self._export_dir_ready = True" in export
    assert "self._export_fail_until = now + 60.0" in export
    assert 'return confine_under("exports", None)' in export


def test_supplier_dir_is_cached():
    """(beskod 59) leverantörsmappen cachas — mkdir EN gång per
    leverantör (beskod 57-vakten)."""
    t = APP.read_text(encoding="utf-8")
    kl = t[t.index("def supplier_paid_dir(self,"):t.index(
        "def export_dir(self)"
    )]
    assert "_supplier_dir_cache" in kl
    assert "if supplier_name in cache:" in kl


def test_caches_reset_on_change_and_startup():
    t = APP.read_text(encoding="utf-8")
    hook = t[t.index("def set_setting(self"):t.index(
        "def export_dir(self)"
    )]
    # set_setting("export_path") nollställer cacherna
    assert 'if key == "export_path":' in hook
    assert "self._export_dir_cache = None" in hook
    assert "self._supplier_dir_cache = {}" in hook
    start = t.index("def _apply_export_base(self)")
    apply_fn = t[start:t.index("\n    def ", start + 1)]
    assert "nollställer mapp-cacherna" in apply_fn
    assert "self._export_dir_ready = False" in apply_fn


# ── i18n ────────────────────────────────────────────────────────────


def test_sweep_status_i18n_keys():
    i = I18N.read_text(encoding="utf-8")
    assert '"sweep.running":' in i
    assert "Arkivsvep startar" in i
    assert "Archive sweep starting" in i
    assert '"sweep.done":' in i
    assert "{n} betalda flyttade till <leverantör>/<år>" in i
    assert "{n} paid moved to <supplier>/<year>" in i


def test_changed_files_still_compile():
    for path in (APP, VIEW, I18N):
        compile(path.read_text(encoding="utf-8"), str(path), "exec")
