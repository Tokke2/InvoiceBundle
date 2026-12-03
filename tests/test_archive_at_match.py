"""Matchning/registrering flyttar ALDRIG originalet (beskod 45).

Ersätter beskod 32/34 ("arkiv vid match"): obetalda original ligger
kvar lösa i importmappen och får ALDRIG flyttas till årsmappar.
Endast BETALDA original årssorteras — Arkiv/<år>/ i importmappens
rot (beskod 24/44) — vid Betald-markering eller export via
app._sort_paid_original; dubbletter hamnar i dubbletter/<år>/.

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
    assert "note = self._learn_from_match(row, chosen)" in t


def test_registration_flow_moves_nothing():
    t = _src(VIEW)
    assert "archive_processed_file" not in t
    assert "move_registered_original_into_year_folder" not in t
    assert "watch.archive_year_prompt" not in t


def test_paid_flow_hooks_are_untouched():
    """Besked 24/44-flödet (Betald/Arkiverad → Arkiv/<år>/ i
    importmappens rot) ska vara oförändrat av beskod 45."""
    t = _src(APP)
    assert t.count("self._sort_paid_original(") == 3  # 2 anrop + 1 definiering används
    assert "def _sort_paid_original(" in t


def test_backsort_kept_for_paid_only():
    """(beskod 45) Bevakarens backsortering gäller endast BETALDA
    original — målet är Klara/<leverantör>/<år>/ i vald exportmapp
        (beskod 56/58)."""
    w = _src(WATCH)
    assert '"Betald", "Arkiverad"' in w
    assert "base_dir=base_dir or self.root_for_path(path) or None" in w
    # arkiv-/dubbletter-mappar skannas fortfarande aldrig
    assert 'd.lower() not in ("arkiv", DUPLICATE_FOLDER_NAME)' in w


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
