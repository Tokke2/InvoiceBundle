"""Granska-listan fylls på löpande — max 10 rader (beskod 48).

Användarens regel: "fyll på granska listan hela tiden, men max 10
per gång, sen fyll på när 1 försvinner". Granska-listan (Import)
visar MAX 10 rader; för varje rad som försvinner (registrerad,
raderad, flyttad till Fakturor, felrad återhämtad) hämtas nästa
parkerade original AUTOMATISKT från parkeringen — inget klick
behövs. Tidigare lades stora lass parkerade original in i sin
helhet (hundratals rader).

Qt-filer kan inte importeras i sandboxen (ingen libGL/PySide) →
kontraktet låses med text-lås + kompilering enligt etablerat
mönster; beteendet låses dessutom av tests/test_parked_table_batches.py
och tests/test_watch_skip_safe_match_progress.py (uppdaterade).
"""

from __future__ import annotations

from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent

VIEW = PROJECT_DIR / "ui" / "scan_import_view.py"


def _src(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_cap_ten_rows_in_parked_insert():
    t = _src(VIEW)
    # _insert_parked_infos (progressiva omgångar + små lass)
    assert t.count("if len(self._rows) >= SCAN_REFILL_BATCH_SIZE:") == 2
    assert "Granska-listan visar MAX 10 rader" in t
    assert "max 10 rader i granska-listan" in t


def test_refill_review_list_pulls_next_parked():
    t = _src(VIEW)
    assert "def _refill_review_list(self) -> None:" in t
    assert "Granska-listan hålls fylld — hela tiden" in t
    # Takvakt: bara fyll när det finns plats
    assert "deficit = SCAN_REFILL_BATCH_SIZE - len(self._rows)" in t
    assert "if deficit <= 0:\n            return" in t
    # Hämtar från parkeringen, allt (även no-template) — taket
    # begränsar själv till deficiten
    assert "parked[:PARKED_INSERT_CHUNK], force_all=True" in t
    # Pågående skanning vinner alltid
    assert 'getattr(self, "_scanning_files", False)' in t


def test_refill_runs_when_a_row_disappears():
    t = _src(VIEW)
    # 1) _top_up_scan_batch (anropas efter registrering/radering/
    #    flytt — de tre befintligacall-ställena) + port-klikket
    topup = t[t.index("def _top_up_scan_batch"):t.index(
        "def _update_next_batch_button"
    )]
    assert "self._refill_review_list()" in topup
    # 2) återhämtad felrad
    recovered = t[t.index("def _on_watch_file_recovered"):t.index(
        "def _show_parked_dialog"
    )]
    assert "self._refill_review_list()" in recovered
    # 3) om-tolkningsrensningen (watch-registrering)
    assert "# (beskod 48) men granska-listan fylls på från" in t
    assert t.count("self._refill_review_list()") == 3


def test_startup_collect_fills_the_list():
    t = _src(VIEW)
    collect = t[t.index("def _collect_uncertain_parked"):t.index(
        "def _ask_uncertain_parked"
    )]
    assert "force_all=True" in collect
    assert "max 10 rader syns, resten fylls" in collect


def test_changed_files_still_compile():
    compile(_src(VIEW), str(VIEW), "exec")
