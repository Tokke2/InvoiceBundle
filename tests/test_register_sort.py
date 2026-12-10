"""Registersortering (beskod 35): felplacerade original + betalda ur JSON.

Användaren: "+ dom som ligger som betalda i json filen" (årssorteras
som betalda) och "om det ligger en faktura fel och det finns en
importmapp för den leverantören så ska filen flyttas till rätt mapp".

Implementering:
* ``WatchManager.watched_folder_for_supplier`` — leverantörens
  bevakade mapp (skiftläges-okänslig, specifika sökvägen vinner).
* ``WatchManager.rescue_file_into_supplier_folder`` — flyttar
  felplacerat original till importmappen (konfliktsäkert, med
  watcher-försvaret) och markeras i processed-registret (sha256)
  så bevakningen ALDRIG registrerar den igen + sökvägssynk.
* ``ScanImportView._rescue_and_sort_originals`` — sveper HUVUD- +
  ARKIV-registret (JSON): A) felplacerade → importmapp,
  B) Betald/Arkiverad → årssortering via ``app._sort_paid_original``
  (Arkiv/<fakturadatumets år>/ bredvid filen, beskod 24, idempotent
  med Arkiv-nästlingsvakten). Körs strax efter vyn startat.

Qt-filer kan inte importeras i sandboxen (ingen libGL/PySide) —
lås med text-kontrakt + kompilering enligt etablerat mönster.
"""

from __future__ import annotations

from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent

WATCH = PROJECT_DIR / "ui" / "watch_folders.py"
VIEW = PROJECT_DIR / "ui" / "scan_import_view.py"
APP = PROJECT_DIR / "app.py"


def _src(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ── WatchManager: leverantörsmapp + räddningsflytt ──────────────────


def test_watched_folder_for_supplier_exists():
    t = _src(WATCH)
    assert (
        "def watched_folder_for_supplier(self, supplier: str)"
        in t
    )
    assert 'entry.get("supplier", "")' in t
    assert "root.is_dir()" in t
    assert "best is None or len(str(root)) > len(str(best))" in t


def test_rescue_moves_and_marks_processed():
    t = _src(WATCH)
    assert (
        "def rescue_file_into_supplier_folder("
        "self, raw_path: str | Path, supplier: str," in t
    ) or (
        "def rescue_file_into_supplier_folder("
        "\n        self, raw_path: str | Path, supplier: str," in t
    ) or (
        "def rescue_file_into_supplier_folder(" in t
    )
    # konfliktsäker flytt
    assert 'dest = folder / f"{source.stem} ({counter}){source.suffix}"' in t
    # watcher-försvaret under flytten
    assert "self._ignoring_watcher = True" in t
    assert "QTimer.singleShot(250, self._clear_ignoring_watcher)" in t
    # processed-registret: sha256-markering så bevakningen aldrig
    # registrerar filen igen + sökvägssynk
    assert 'info["result"] = "imported"' in t
    assert "self._file_digest(dest)" in t
    assert "self._processed_path_keys.add(_norm_path_key(new_path))" in t
    assert "self._save()" in t
    assert "self.changed.emit()" in t


# ── View-svepet: båda registren + årssortering av betalda ───────────


def test_sweep_covers_main_and_archive_registers():
    t = _src(VIEW)
    assert "def _rescue_and_sort_originals(self) -> None:" in t
    assert '(getattr(app, "invoices", None), False),' in t
    assert '(getattr(app, "_archive", None), True),' in t
    assert "app.relocate_invoice_attachment(" in t
    # (beskod 65) ALLA matchade i båda registren årssorteras till
    # importmappens årsarkiv (betalda som obetalda)
    assert "app.sort_matched_original(" in t
    assert "if supplier:" in t
    assert '(beskod 65) ALLA matchade (betalda som obetalda)' in t
    # fel stoppar aldrig — per post (beskod 57: stats-räknare i chunk)
    assert 'stats["errors"] += 1' in t


def test_sweep_runs_soon_after_view_start():
    t = _src(VIEW)
    assert "QTimer.singleShot(2500, self._rescue_and_sort_originals)" in t
    assert "self._init_watch()" in t
    assert "REGISTER-SORT" in t


def test_paid_flow_and_dirs_filter_unchanged():
    app_t = _src(APP)
    assert "def _sort_paid_original(" in app_t
    w = _src(WATCH)
    # arkiv-/dubblett-/dublett-mappar skannas fortfarande aldrig
    assert (
        'd.lower() not in ("arkiv", DUPLICATE_FOLDER_NAME, '
        'DUBLETTE_FOLDER_NAME)' in w
    )
    # årsarkiv <importmapp>/<årtal>/ (beskod 34) oförändrat
    assert 'archive_dir = matching_root / f"{year:04d}"' in w


def test_changed_files_still_compile():
    for path in (WATCH, VIEW, APP):
        compile(_src(path), str(path), "exec")
