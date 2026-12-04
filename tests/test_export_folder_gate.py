"""Ingenting flyttas förrän exportmapp är vald (beskod 58).

Användaren: «ska ej flytta något förens man valt exportmapp» —
fram till dess stannar betalda original och dubbletter där de
ligger (importmappen), oavsett svep, Betald-markering eller
återskanning. Först när settings["export_path"] är vald
(≠ standard "exports") flyttas de till
<exportmappen>/<leverantör>/<år>/ resp.
<exportmappen>/<leverantör>/dublett/ (beskod 59 — ingen Klara).

export_path_chosen är Qt-fri → FUNKTIONELLA tester; spärrarna i
Qt-filerna låses med text-kontrakt enligt etablerat mönster.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from app import DEFAULT_SETTINGS, export_path_chosen  # noqa: E402

APP = PROJECT_DIR / "app.py"
VIEW = PROJECT_DIR / "ui" / "scan_import_view.py"
WATCH = PROJECT_DIR / "ui" / "watch_folders.py"
MAINW = PROJECT_DIR / "ui" / "main_window.py"
I18N = PROJECT_DIR / "ui" / "i18n.py"


# ── Valfunktionen (funktionell) ──────────────────────────────────────


def test_default_and_empty_are_not_chosen():
    assert DEFAULT_SETTINGS.get("export_path") == "exports"
    assert export_path_chosen("") is False
    assert export_path_chosen(None) is False
    assert export_path_chosen("   ") is False
    assert export_path_chosen("exports") is False
    assert export_path_chosen("exports ") is False


def test_picked_folder_is_chosen():
    assert export_path_chosen("E:/PDF/Fakturor") is True
    assert export_path_chosen("/home/user/Arkiv") is True
    assert export_path_chosen("min-mapp") is True  # medveten ändring


# ── app.py-spärrar ───────────────────────────────────────────────────


def test_app_has_gate_methods():
    t = APP.read_text(encoding="utf-8")
    assert "def export_dir_chosen(self)" in t
    assert (
        'return export_path_chosen(self.settings.get("export_path"'
        in t
    )
    assert "def supplier_paid_dir(self" in t
    # supplier_paid_dir spärrar först, skapar sen
    kl = t[t.index("def supplier_paid_dir(self"):t.index(
        "def export_dir(self)"
    )]
    assert "if not self.export_dir_chosen():" in kl
    assert 'self.export_dir() / folder' in kl


def test_paid_sort_needs_no_export_choice_any_more():
    """(beskod 65) Motorns originalflytt går till IMPORTÅRARKIVET —
    ingen exportmapp krävs; dublett-arkiveringen behåller sin
    beskod-58-spärr (test_duplicates_dir_empty_when_unchosen)."""
    t = APP.read_text(encoding="utf-8")
    sort = t[t.index("def _sort_paid_original"):t.index(
        "def mark_paid"
    )]
    assert "if not self.export_dir_chosen():" not in sort
    call = sort.index("new_path = _sort_paid_fn(")
    folder = sort.index("watched_folder_lookup")
    export_guard = sort.index("export_fn = getattr(host")
    assert folder < call and export_guard < folder


def test_duplicates_dir_empty_when_unchosen():
    t = APP.read_text(encoding="utf-8")
    kl = t[t.index("def supplier_paid_dir(self"):t.index(
        "def export_dir(self)"
    )]
    assert kl.index("if not self.export_dir_chosen():") < kl.index(
        'if supplier_name in cache:'
    )


def test_mark_paid_doc_no_stale_arkiv():
    t = APP.read_text(encoding="utf-8")
    assert "Arkiv/<fakturadatumets" not in t
    assert "FÖRST" in t
    assert "när en exportmapp är vald i Inställningar (beskod 58)" in t


# ── watch_folders-spärrar ────────────────────────────────────────────


def test_duplicate_archiving_gated():
    t = WATCH.read_text(encoding="utf-8")
    dup = t[t.index("def _archive_duplicate_copy"):t.index(
        "def _archive_existing_registered_original"
    )]
    assert "if not chosen_fn():" in dup
    assert 'return ""' in dup  # dubbletten lämnas orörd
    assert dup.index("export_dir_chosen") < dup.index(
        "dest = archive_duplicate_copy("
    )


def test_backsort_targets_import_year_archive_ungated():
    """(beskod 65) Backsorteringen kräver ingen exportmapp — målet
    är importårarkivet; export-arkivet lämnas ALDRIG och obestämda
    obetalda stannar lösa (datum-frågan gäller bara betalda)."""
    t = WATCH.read_text(encoding="utf-8")
    back = t[t.index("def _archive_existing_registered_original"):]
    back = back[:back.index("\n    def ", 10)]
    assert "export_dir_chosen" not in back
    assert "(beskod 65/68) målet är IMPORTÅRARKIVET" in back
    assert "supplier_paid_dir" not in back
    assert "if folder is None:\n                return str(path)" in back
    assert "_safe_supplier_dirname" not in back
    assert 'if status not in ("Betald", "Arkiverad"):' in back
    assert "Arkiv/<år>/ i importmappens rot" not in back


# ── sweep-spärren ────────────────────────────────────────────────────


def test_sweep_returns_before_any_phase_when_unchosen():
    t = VIEW.read_text(encoding="utf-8")
    sweep = t[t.index("SWEEP_RECORDS_PER_CHUNK = 25"):t.index(
        "def _ensure_verified_template_from_row"
    )]
    entry = t[t.index("def _rescue_and_sort_originals"):t.index(
        "def _sweep_status"
    )]
    gate = entry.index("if not chosen:")
    guard = entry.index('_sweep_running", False')
    start = entry.index("self._sweep_running = True")
    # spärren efter re-entry-vakten, FÖRE fas-maskinen startar
    assert guard < gate < start
    assert "SPÄRR: INGET flyttas förrän en" in entry
    assert "inget flyttas (Inställningar → Exportmapp)" in sweep
    assert 'tr("sweep.unchosen")' in sweep
    assert "if not chosen:" in sweep


# ── Inställningar-hint + i18n ────────────────────────────────────────


def test_settings_label_shows_hint_when_unchosen():
    t = MAINW.read_text(encoding="utf-8")
    fn = t[t.index("def _refresh_export_dir_label"):t.index(
        "def _pick_export_folder"
    )]
    assert "export_dir_chosen" in fn
    assert 'tr("settings.export_hint")' in fn
    assert 'tr(\n                    "settings.export_current"' in fn


def test_i18n_gate_keys():
    i = I18N.read_text(encoding="utf-8")
    assert '"sweep.unchosen":' in i
    assert "Ingen exportmapp vald — inget arkiveras än" in i
    assert "No export folder chosen — nothing is archived yet" in i
    assert '"settings.export_hint":' in i
    assert (
        "betalda fakturor och dubbletter flyttas inte förrän" in i
    )
    assert "are not moved until you choose a folder" in i


def test_changed_files_still_compile():
    for path in (APP, VIEW, WATCH, MAINW, I18N):
        compile(path.read_text(encoding="utf-8"), str(path), "exec")
