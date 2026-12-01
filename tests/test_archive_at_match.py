"""Arkivering vid lyckad matchning (beskod 32).

Användaren valde: originalet ska till årsmappen SÅ SNART matchningen
är klar — inte först när raden sparas/importeras eller markeras
Betald. Implementeringen återanvänder bevakarens
``archive_processed_file`` (samma maskineri som vid spara: flytt till
``<bevakad mapp>/<åår>/``, synk av processed/parkerade-registren,
idempotensvakt för redan arkiverade filer).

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


def test_view_has_archive_at_match_method():
    t = _src(VIEW)
    assert "def _archive_matched_row_original_now(self, row: dict) -> bool:" in t
    assert "MATCH-ARKIV: originalet årssorterat vid matchning" in t
    assert "getattr(watch, \"archive_processed_file\", None)" in t
    assert "MATCH-ARKIV: originalet årssorterat vid matchning" in t
    # Registret följer med: radens sökväg uppdateras efter flytten
    assert 'row["_path"] = new_path' in t
    assert 'row["attachment"] = new_path' in t
    # Fel får aldrig stoppa matchningen
    assert "raden påverkas ej" in t


def test_both_match_confirmation_paths_call_the_hook():
    t = _src(VIEW)
    # 1) manuell bekräftelse i matchningsdialogen
    # 2) sparad mall som träffar före frågan (beskod 23-flödet)
    assert t.count("self._archive_matched_row_original_now(row)") == 2
    # Ordning i filen: mallvägen ligger före dialogvägen
    tmpl_i = t.index('row["saved_template_resolved"] = True')
    hook2_i = t.index("# (beskod 32) matchningen är klar", tmpl_i)
    learn_i = t.index("note = self._learn_from_match(row, chosen)")
    hook1_i = t.index("# (beskod 32) matchningen är klar", learn_i)
    assert tmpl_i < hook2_i < learn_i < hook1_i


def test_watcher_machinery_is_reused_with_idempotency_and_registry_sync():
    t = _src(WATCH)
    # Idempotens: redan i exakt mål-årsmapp → ingen ny flytt
    assert (
        "if source.parent.resolve() == archive_dir.resolve():"
        in t
    )
    # Registret synkas (processed + parkerade) vid flytten
    assert 'for info in self._config.get("processed", {}).values():' in t
    assert 'for parked in self._config.get("parked", []):' in t


def test_paid_flow_hooks_are_untouched():
    """Besked 24-flödet (Betald/Arkiverad → Arkiv/<år>/ bredvid
    filen) ska vara oförändrat av besked 32."""
    t = _src(APP)
    assert t.count("self._sort_paid_original(") == 3  # 2 anrop + 1 definiering används
    assert "def _sort_paid_original(" in t


def test_match_hook_targets_import_folder_year_folder():
    """beskod 34: match-arkivet är <importmapp>/<årtal>/ — års-mappen
    direkt i importmappen, ingen Arkiv-nivå (användarens beslut)."""
    t = _src(VIEW)
    assert "new_path = fn(path, date[:10])" in t
    assert "archive_subfolder" not in t
    assert "<importmapp>/<årtal>/" in t
    w = _src(WATCH)
    assert 'archive_dir = matching_root / f"{year:04d}"' in w
    assert "archive_subfolder" not in w
    # docknaren (idempotens) jämför mot exakt <importmapp>/<årtal>/
    assert (
        "if source.parent.resolve() == archive_dir.resolve():"
        in w
    )


def test_paid_sort_never_nests_arkiv_folders(tmp_path):
    """beskod 33: Betald-markering av fil som redan ligger i
    Arkiv/<aar>/ skapar ALDRIG Arkiv/<aar>/Arkiv/<aar>/."""
    import sys

    sys.path.insert(0, str(PROJECT_DIR))
    from ui.duplicate_archive import (
        sort_paid_original_into_year_folder,
    )

    root = tmp_path / "importmappen"
    root.mkdir()
    # 1) vanlig fil: flyttas till Arkiv/<aar>
    f = root / "faktura.pdf"
    f.write_bytes(b"%PDF")
    out = sort_paid_original_into_year_folder(f, "2023-06-16")
    assert out and Path(out).is_file()
    assert Path(out) == root / "Arkiv" / "2023" / "faktura.pdf"
    # 2) fil som redan ligger under Arkiv/: oforandrad
    again = sort_paid_original_into_year_folder(out, "2023-06-16")
    assert again == str(out)
    assert not (root / "Arkiv" / "2023" / "Arkiv").exists()
    # 3) utan giltigt datum: fallback till filens mtime-ar (beskod 24)
    g = root / "gammal.pdf"
    g.write_bytes(b"%PDF")
    out3 = sort_paid_original_into_year_folder(g, "")
    assert out3 and Path(out3).is_file()
    assert Path(out3).parent.parent.name.lower() == "arkiv"
    assert not (root / "Arkiv" / "Arkiv").exists()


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
