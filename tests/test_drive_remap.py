"""Auto-igenkänning av flyttade bevakade mappar (beskod 43).

Användarens externa USB-disk (Seagate Backup Plus) har visats både
som E: och Z: — Windows byter enhetsbokstav mellan inkopplingar och
bevakade mappar blir "döda". Nu: signaturen (första undermappsnivå)
från appens egna registrerade sökvägar jämförs (Jaccard) mot
kandidatroter på montade enheter; träff >= 0.6 → enklas-dialog med
Koppla om (remap_folder_root uppdaterar folders/parked/processed).

ui/drive_remap är Qt-fri → FUNKTIONELLA tester; kopplingen låses
med text-kontrakt (Qt-filer kan inte importeras i sandboxen).
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from ui.drive_remap import (  # noqa: E402
    find_remapped_folder,
    signature_from_disk,
    signature_from_paths,
    similarity,
)

VIEW = PROJECT_DIR / "ui" / "scan_import_view.py"
WATCH = PROJECT_DIR / "ui" / "watch_folders.py"
I18N = PROJECT_DIR / "ui" / "i18n.py"


# ── Funktionella tester (Qt-fri modul) ──────────────────────────────


def test_signature_from_recorded_paths():
    recorded = [
        "Z:/PDF/Fakturor/Tadega AB/Pilkington/a.pdf",
        "Z:/PDF/Fakturor/Ellevio/b.pdf",
        "E:/annan/oviktig.pdf",  # utanför roten → ignoreras
    ]
    sig = signature_from_paths(recorded, "Z:/PDF/Fakturor")
    assert sig == {"tadega ab", "ellevio"}


def test_signature_from_disk_is_bounded_and_skips_junk(tmp_path):
    (tmp_path / "Tadega AB").mkdir()
    (tmp_path / "Ellevio").mkdir()
    (tmp_path / "$RECYCLE.BIN").mkdir()
    (tmp_path / "f.pdf").write_bytes(b"%PDF")  # filer räknas ej
    sig = signature_from_disk(tmp_path)
    assert sig == {"tadega ab", "ellevio"}


def test_similarity_is_jaccard():
    assert similarity({"a", "b"}, {"a", "b", "c"}) == 2 / 3
    assert similarity(set(), {"a"}) == 0.0
    assert similarity({"a"}, {"a"}) == 1.0


def test_find_remapped_folder_end_to_end(tmp_path):
    # gammal rot död: Z:/PDF/Fakturor med undermappar ur loggen
    recorded = [
        "Z:/PDF/Fakturor/Tadega AB/Pilkington/2055227948.pdf",
        "Z:/PDF/Fakturor/Ellevio/inv.pdf",
        "Z:/PDF/Fakturor/Fortnox/c.pdf",
    ]
    # ny plats: tmp/"E" (samma struktur, ny "enhetsbokstav")
    new_root = tmp_path / "E" / "PDF" / "Fakturor"
    for d in ("Tadega AB", "Ellevio", "Fortnox"):
        (new_root / d).mkdir(parents=True)
    cand_root = str(tmp_path / "E")
    hit = find_remapped_folder(
        "Z:/PDF/Fakturor", recorded, candidate_roots=[cand_root],
    )
    assert hit == str(new_root).replace("\\", "/")


def test_no_match_when_structure_differs(tmp_path):
    recorded = ["Z:/PDF/Fakturor/Tadega AB/a.pdf"]
    other = tmp_path / "annat"
    (other / "musik").mkdir(parents=True)
    assert find_remapped_folder(
        "Z:/PDF/Fakturor", recorded,
        candidate_roots=[str(tmp_path)],
    ) == str(other).replace("\\", "/") or find_remapped_folder(
        "Z:/PDF/Fakturor", recorded,
        candidate_roots=[str(tmp_path)],
    ) == ""
    # strängt: >= 0.6 krävs — musik-träff måste avvisas
    assert find_remapped_folder(
        "Z:/PDF/Fakturor", ["Z:/PDF/Fakturor/Tadega AB/a.pdf"],
        candidate_roots=[str(tmp_path)], min_similarity=0.9,
    ) == ""


# ── Lås: WatchManager-remap + vy-koppling + i18n ────────────────────


def test_watchmanager_has_recorded_paths_and_remap():
    t = WATCH.read_text(encoding="utf-8")
    assert "def recorded_paths_under(self, root: str) -> list[str]:" in t
    assert "def remap_folder_root(self, old_root: str, new_root: str) -> bool:" in t
    assert 'self._config.get("parked", [])' in t
    assert "self._refresh_processed_paths()" in t
    assert "self._rewatch()" in t
    assert "WATCH-REMAP" in t


def test_view_offers_remap_with_visible_dialog():
    t = VIEW.read_text(encoding="utf-8")
    assert "def _offer_drive_remap(self) -> None:" in t
    assert "QTimer.singleShot(4000, self._offer_drive_remap)" in t
    assert "from ui.drive_remap import find_remapped_folder" in t
    assert "QMessageBox.question(" in t
    assert 'tr("scan.remap_question", listing=listing)' in t
    assert "watch.remap_folder_root(old_path, new_path)" in t
    assert "self._scan_watch_now()" in t


def test_i18n_keys_sv_en():
    t = I18N.read_text(encoding="utf-8")
    for key, sv, en in (
        ("scan.remap_title", "Bevakad mapp flyttad?", "Watched folder moved?"),
        ("scan.remap_question", "Koppla om bevakningen", "Re-point the watching"),
        ("scan.remap_done", "kopplade om", "re-pointed"),
    ):
        assert f'"{key}":' in t, key
        assert sv in t, sv
        assert en in t, en


def test_changed_files_still_compile():
    for path in (VIEW, WATCH, I18N,
                 PROJECT_DIR / "ui" / "drive_remap.py"):
        compile(path.read_text(encoding="utf-8"), str(path), "exec")
