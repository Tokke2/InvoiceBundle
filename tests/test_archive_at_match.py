"""Årsarkivering i importmappen — beskod 65 (användarbeslut).

REVERSERAR beskod 45:s del om "aldrig flyttas": MATCHAD faktura
(leverantör + datum kända via mallträff eller manuellt val)
årsarkiveras DIREKT vid registrering/matchning i IMPORTÅRARKIVET:
<leverantörens bevakade importmapp>/<år>/ — utan EGEN mapp stannar
originalet löst (beskod 68, användarbeslut). Obestämda (ingen
leverantör/datum) stannar lösa i importmappen. Originalet under
VALD exportmapp är gammalt hem (beskod 55/56-eran) och lämnas
ALDRIG. Dubbletter hamnar fortfarande i <leverantör>/dublett/
(beskod 59). Flyttmaskin: sort_paid_original_into_year_folder
(konfliktsäker, idempotent, lyfter ur gamla Arkiv-nivåer).

Qt-filer kan inte importeras i sandboxen (ingen libGL/PySide) —
kontraktet låses med text-lås + kompilering, enligt etablerat mönster.
"""

from __future__ import annotations

from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent

VIEW = PROJECT_DIR / "ui" / "scan_import_view.py"
WATCH = PROJECT_DIR / "ui" / "watch_folders.py"
APP = PROJECT_DIR / "app.py"


def _src(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_match_flow_moves_nothing():
    """(beskod 45) Ingen arkivering vid matchning — originalet stannar
    löst i importmappen tills fakturan markeras Betald."""
    t = _src(VIEW)
    assert "_archive_matched_row_original_now" not in t
    assert "archive_processed_file" not in t
    assert "MATCH-ARKIV" not in t
    # Matchningsflödena i övrigt oförändrade (beskod 22/23)
    assert 'row["saved_template_resolved"] = True' in t
    assert "note = self._learn_from_match(row, chosen, rescan=rescan)" in t
    # beskod 81: bulk-vägen kör EN gemensam omprövning i stället
    assert "def _bulk_resolve_uncertain_rows" in t


def test_registration_sorts_matched_now():
    """(beskod 65) SCAN_CREATE årsarkiverar matchade original DIREKT
    efter add_invoice — misslyckad flytt stoppar aldrig registrer-
    ingen. Gamla beskod-32/34-ingångarna finns fortfarande inte."""
    t = _src(VIEW)
    assert "archive_processed_file" not in t
    assert "move_registered_original_into_year_folder" not in t
    assert "watch.archive_year_prompt" not in t
    hook = t[t.index("rec = self._app.add_invoice(data)"):]
    hook = hook[:hook.index("SCAN_CREATE: faktura skapad från")]
    assert "self._app.sort_matched_original(" in hook
    assert "SCAN_CREATE årsarkivering: %s" in hook


def test_paid_flow_hooks_are_untouched():
    """Besked 24/44-flödet (Betald/Arkiverad → Arkiv/<år>/ i
    importmappens rot) ska vara oförändrat av beskod 45."""
    t = _src(APP)
    assert t.count("self._sort_paid_original(") == 3  # 2 anrop + 1 definiering används
    assert "def _sort_paid_original(" in t


def test_backsort_targets_import_year_archive():
    """(beskod 65) Bevakarens backsortering gäller ALLA matchade
    original — målet är importårarkivet (<leverantörens
    importmapp>/<år>/; utan EGEN mapp stannar originalet löst,
    beskod 68). Originalet under VALD exportmapp lämnas ALDRIG;
    obestämda obetalda (ingen datum) stannar lösa."""
    w = _src(WATCH)
    assert "(beskod 65/68) målet är IMPORTÅRARKIVET" in w
    assert "self.watched_folder_for_supplier(sup_name)" in w
    assert "if folder is None:\n                return str(path)" in w
    assert "_safe_supplier_dirname" not in w
    assert "base_dir=base_dir or None," in w
    # export-arkivet lämnas aldrig (gammalt hem)
    assert "SCAN_WATCH: ingen exportmapp vald" not in w.split(
        "def _archive_duplicate_copy"
    )[0].split("def _archive_existing_registered_original")[-1]
    guard = w[
        w.index("def _archive_existing_registered_original"):
        w.index("def restore_archived_file")
    ]
    assert 'if status not in ("Betald", "Arkiverad"):' in guard
    assert "return str(path)" in guard.split(
        'if status not in ("Betald", "Arkiverad"):'
    )[1]
    # arkiv-/dubbletter-mappar skannas fortfarande aldrig
    assert 'd.lower() not in ("arkiv", DUPLICATE_FOLDER_NAME, DUBLETTE_FOLDER_NAME)' in w


def test_paid_sort_lands_in_year_folder_and_lifts_arkiv(tmp_path):
    """(beskod 51) ingen Arkiv-nivå: betalda direkt i
    <mapp>/<aar>/; fil i gamla Arkiv/<aar>/ lyfts UT; redan-rätt
    fil oforandrad (aldrig " (2)" pa sig sjalv)."""
    import sys

    sys.path.insert(0, str(PROJECT_DIR))
    from ui.duplicate_archive import (
        sort_paid_original_into_year_folder,
    )

    root = tmp_path / "importmappen"
    root.mkdir()
    # 1) vanlig fil: flyttas till <aar>/ direkt i rotmappen
    f = root / "faktura.pdf"
    f.write_bytes(b"%PDF")
    out = sort_paid_original_into_year_folder(f, "2023-06-16")
    assert out and Path(out).is_file()
    assert Path(out) == root / "2023" / "faktura.pdf"
    # 2) redan i ratt arsmapp: oforandrad
    again = sort_paid_original_into_year_folder(out, "2023-06-16")
    assert again == str(out)
    assert sorted(p.name for p in (root / "2023").iterdir()) == [
        "faktura.pdf",
    ]
    # 3) fil i gamla Arkiv/<aar>/ lyfts ut (beskod 51)
    g = root / "Arkiv" / "2021" / "gammal.pdf"
    g.parent.mkdir(parents=True)
    g.write_bytes(b"%PDF")
    out3 = sort_paid_original_into_year_folder(g, "2021-03-17")
    assert out3 and Path(out3) == root / "2021" / "gammal.pdf"
    # filen borta ur Arkiv (tomma mappar städas av migreringen)
    assert not (root / "Arkiv" / "2021" / "gammal.pdf").exists()
    # 4) utan giltigt datum: fallback till filens mtime-ar (beskod 24)
    h = root / "h.pdf"
    h.write_bytes(b"%PDF")
    out4 = sort_paid_original_into_year_folder(h, "")
    assert out4 and Path(out4).is_file()
    assert Path(out4).parent.name.isdigit()


def test_open_import_folder_button_and_handler():
    """beskod 33: knapp 'Oppna importmapp' i Bevakade mappar-panelen
    + hanterare med vald-rads-mapp-forst + i18n nycklar (sv/en)."""
    t = _src(VIEW)
    assert "self._btn_open_import_folder = QPushButton(" in t
    assert 'tr("scan.open_import_folder")' in t
    assert "self._btn_open_import_folder.clicked.connect(" in t
    assert "self._open_import_folder" in t
    assert 'bind_icon(self._btn_open_import_folder, "folder", size=14)' in t
    assert "def _open_import_folder(self) -> None:" in t
    assert "QDesktopServices.openUrl(" in t
    assert "scan.import_folder_opened" in t
    assert "scan.no_import_folder" in t
    i18n = _src(PROJECT_DIR / "ui" / "i18n.py")
    assert '"scan.open_import_folder":' in i18n
    assert "Öppna importmapp" in i18n
    assert "Open import folder" in i18n
    assert '"scan.import_folder_opened":' in i18n
    assert '"scan.no_import_folder":' in i18n
    assert "Ingen importmapp konfigurerad" in i18n


def test_changed_files_still_compile():
    for path in (
        VIEW, WATCH, APP,
        PROJECT_DIR / "ui" / "i18n.py",
        PROJECT_DIR / "ui" / "duplicate_archive.py",
    ):
        compile(_src(path), str(path), "exec")
