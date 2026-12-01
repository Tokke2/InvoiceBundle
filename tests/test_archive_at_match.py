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


def test_changed_files_still_compile():
    for path in (VIEW, WATCH, APP):
        compile(_src(path), str(path), "exec")
