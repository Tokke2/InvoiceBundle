"""Obetalda original lämnas OSORTERADE i importmappen (beskod 45).

Användarens regel: obetalda fakturors original ligger lösa i
importmappen och ska ALDRIG sorteras (inga årsmappar för obetalda —
oavsett vilken mapp det är: går det att läsa så går det att skriva).
Endast BETALDA original årssorteras — ``Arkiv/<år>/`` i importmappens
rot (beskod 24/44) — vid Betald-markering eller export, och dubbletter
hamnar i ``dubbletter/<år>/``.

Detta ERSÄTTER beskod 32 (arkiv vid match) och beskod 41 (direkt
årsmapp vid registrering): flyttarna vid registrering/matchning är
borttagna, liksom död kod (move_registered_original_into_year_folder).
Qt-filer kan inte importeras i sandboxen → text-kontrakt + kompilering;
betalda-sorteringen testas funktionellt i
test_paid_archive_in_import_folder.py.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

VIEW = PROJECT_DIR / "ui" / "scan_import_view.py"
WATCH = PROJECT_DIR / "ui" / "watch_folders.py"
APP = PROJECT_DIR / "app.py"
DUP = PROJECT_DIR / "ui" / "duplicate_archive.py"


def _src(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_registration_sorts_matched_now():
    """(beskod 65) Matchade årsarkiveras DIREKT vid registrering;
    obestämda stannar lösa (beskod 45) — ingen tyst bortfall."""
    t = _src(VIEW)
    assert "archive_processed_file" not in t
    assert "move_registered_original_into_year_folder" not in t
    assert "watch.archive_year_prompt" not in t
    assert "(beskod 65, användarbeslut) MATCHAD faktura (mall-" in t
    # Själva spar-anropet finns kvar (aldrig tyst bortfall)
    assert "self._app.add_invoice(data)" in t
    hook = t[t.index("rec = self._app.add_invoice(data)"):]
    hook = hook[:hook.index("SCAN_CREATE: faktura skapad från")]
    assert "self._app.sort_matched_original(" in hook


def test_no_archive_at_match():
    t = _src(VIEW)
    assert "_archive_matched_row_original_now" not in t
    assert "beskod 32) matchningen är klar" not in t
    assert "MATCH-ARKIV" not in t
    # Matchningsflödena i övrigt oförändrade (beskod 22/23)
    assert 'row["saved_template_resolved"] = True' in t
    assert "note = self._learn_from_match(row, chosen, rescan=rescan)" in t
    # beskod 81: bulk-vägen kör EN gemensam omprövning i stället
    assert "def _bulk_resolve_uncertain_rows" in t


def test_backsort_targets_import_year_archive():
    """(beskod 65/68) Backsorteringen gäller ALLA matchade — målet
    är importårarkivet; utan egen mapp stannar originalet löst
    (beskod 68) och obestämda obetalda stannar lösa."""
    w = _src(WATCH)
    assert "sort_paid_original_into_year_folder" in w
    assert "(beskod 65/68) målet är IMPORTÅRARKIVET" in w
    assert "if folder is None:\n                return str(path)" in w
    assert "_safe_supplier_dirname" not in w
    guard = w[
        w.index("def _archive_existing_registered_original"):
        w.index("def restore_archived_file")
    ]
    assert 'if status not in ("Betald", "Arkiverad"):' in guard
    assert "def archive_processed_file(" in w
    assert "Anropas inte längre i produktionen" in w


def test_paid_flow_in_app_untouched():
    """Beskod 24/44-flödet: Betald/Arkiverad → Arkiv/<år>/ i
    importmappens rot (app._sort_paid_original) — oförändrat."""
    t = _src(APP)
    assert t.count("self._sort_paid_original(") == 3
    assert "def _sort_paid_original(" in t


def test_move_registered_helper_removed():
    t = _src(DUP)
    assert "def move_registered_original_into_year_folder(" not in t
    assert "def sort_paid_original_into_year_folder(" in t
    assert "def archive_duplicate_copy(" in t
    assert "def find_moved_original(" in t  # beskod 27-exporten


def test_changed_files_still_compile():
    for path in (VIEW, WATCH, APP, DUP):
        compile(_src(path), str(path), "exec")
