"""Ny trädstruktur i exportmappen (beskod 59).

Användaren: «D:\Orginalfakturor\Klara\dubbletter\dubbletter —
D:\Orginalfakturor\*leverantör*\*årsarkiv eller dublett — ej mer
än så» + «när man valt exportmapp så ska allt flyttas till den,
även sånt som redan flyttats till annan mapp» + «kontrollera och
städa alltid exportmappen så allt är som det ska».

Strukturen är EXAKT: <exportmapp>/<leverantör>/<år>/ för betalda,
<exportmapp>/<leverantör>/dublett/ för dubbletter — INGEN
Klara-nivå, ingen kapsling. Varje start (när exportmapp valts)
lyfts Klara bort, dubbletter-kedjor plattas per leverantör och
tomma mappar städas. Qt-fria hjälpare → FUNKTIONELLA tester;
kopplingarna låses med text-kontrakt.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from ui.duplicate_archive import (  # noqa: E402
    DUBLETTE_FOLDER_NAME,
    _inside_duplicate_folder,
    archive_duplicate_copy,
    flatten_export_duplicates,
    lift_klara_level,
    migrate_duplicate_folders,
    prune_empty_dirs,
)

APP = PROJECT_DIR / "app.py"
VIEW = PROJECT_DIR / "ui" / "scan_import_view.py"
WATCH = PROJECT_DIR / "ui" / "watch_folders.py"
I18N = PROJECT_DIR / "ui" / "i18n.py"


def _mk(p: Path) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"innehall")
    return p


# ── Klara-nivån lyfts bort (funktionell) ─────────────────────────────


def test_klara_level_is_lifted_per_supplier(tmp_path):
    klara = tmp_path / "Klara"
    _mk(klara / "Pilkington" / "2024" / "a.pdf")
    _mk(klara / "Pilkington" / "dubbletter" / "b.pdf")
    _mk(klara / "dubbletter" / "dubbletter" / "c.pdf")
    _mk(klara / "los.pdf")
    moves = lift_klara_level(
        tmp_path, supplier_for=lambda p: "Tadega AB"
        if "c.pdf" in p.name else ""
    )
    assert len(moves) == 4, moves
    assert (tmp_path / "Pilkington" / "2024" / "a.pdf").is_file()
    assert (tmp_path / "Pilkington" / DUBLETTE_FOLDER_NAME
            / "b.pdf").is_file()
    assert (tmp_path / "Tadega AB" / DUBLETTE_FOLDER_NAME
            / "c.pdf").is_file()
    # lösa Klara-filer årarkiveras hos leverantören (Okänd → filnamn)
    assert (tmp_path / "Okänd leverantör").exists()
    assert not klara.exists(), "Klara-nivån ska vara helt borta"


def test_klara_lift_is_idempotent_and_bounded(tmp_path):
    _mk(tmp_path / "Klara" / "Pilkington" / "2020" / "x.pdf")
    assert len(lift_klara_level(tmp_path)) == 1
    assert lift_klara_level(tmp_path) == []
    assert len(lift_klara_level(tmp_path, max_files=0)) == 0


# ── dubbletter-kedjor plattas per leverantör (funktionell) ───────────


def test_export_duplicate_chains_flattened_per_supplier(tmp_path):
    _mk(tmp_path / "dubbletter" / "gamla" / "d.pdf")
    _mk(tmp_path / "dubbletter" / "dubbletter" / "e.pdf")
    _mk(tmp_path / "Pilkington" / DUBLETTE_FOLDER_NAME / "kanonisk.pdf")
    moves = flatten_export_duplicates(
        tmp_path, supplier_for=lambda p: "Pilkington"
    )
    assert len(moves) == 2, moves
    assert (tmp_path / "Pilkington" / DUBLETTE_FOLDER_NAME
            / "kanonisk.pdf").is_file()
    assert (tmp_path / "Pilkington" / DUBLETTE_FOLDER_NAME
            / "d.pdf").is_file()
    assert (tmp_path / "Pilkington" / DUBLETTE_FOLDER_NAME
            / "e.pdf").is_file()
    # kanoniska <leverantör>/dublett röras aldrig (ingen kapsling)
    assert not (tmp_path / "Pilkington" / DUBLETTE_FOLDER_NAME
                / DUBLETTE_FOLDER_NAME).exists()


def test_root_level_dublett_is_routed_not_kept(tmp_path):
    _mk(tmp_path / DUBLETTE_FOLDER_NAME / "f.pdf")
    moves = flatten_export_duplicates(
        tmp_path, supplier_for=lambda p: "Tadega AB"
    )
    assert len(moves) == 1
    assert (tmp_path / "Tadega AB" / DUBLETTE_FOLDER_NAME
            / "f.pdf").is_file()


# ── tomma mappar städas (funktionell) ────────────────────────────────


def test_prune_removes_empty_chains_and_year_folders(tmp_path):
    _mk(tmp_path / "dubbletter" / "gamla" / "d.pdf")  # kedja + restnamn
    (tmp_path / "dubbletter" / "gamla" / "d.pdf").unlink()
    (tmp_path / "Tadega AB" / "2023").mkdir(parents=True)
    (tmp_path / "Pilkington" / "2021").mkdir(parents=True)
    _mk(tmp_path / "Pilkington" / "2021" / "kvar.pdf")
    removed = prune_empty_dirs(tmp_path)
    assert removed >= 2, removed
    assert not (tmp_path / "dubbletter").exists()
    assert not (tmp_path / "Tadega AB" / "2023").exists()
    assert (tmp_path / "Pilkington" / "2021" / "kvar.pdf").is_file()


def test_prune_never_touches_filled_folders(tmp_path):
    _mk(tmp_path / "Pilkington" / "2024" / "x.pdf")
    _mk(tmp_path / "Pilkington" / DUBLETTE_FOLDER_NAME / "y.pdf")
    assert prune_empty_dirs(tmp_path) == 0
    assert (tmp_path / "Pilkington" / "2024" / "x.pdf").is_file()


# ── routad migrering ur importmappen (funktionell) ───────────────────


def test_migrate_router_sends_chains_to_right_supplier(tmp_path):
    root = tmp_path / "import"
    _mk(root / "dubbletter" / "e.pdf")
    _mk(root / "dubbletter" / "dubbletter" / "f.pdf")
    export = tmp_path / "export"

    def router(fp):
        d = export / (
            "Pilkington" if "e" in fp.name else "Tadega AB"
        ) / DUBLETTE_FOLDER_NAME
        d.mkdir(parents=True, exist_ok=True)
        return d

    moves = migrate_duplicate_folders(root, router=router)
    assert len(moves) == 2, moves
    assert (export / "Pilkington" / DUBLETTE_FOLDER_NAME
            / "e.pdf").is_file()
    assert (export / "Tadega AB" / DUBLETTE_FOLDER_NAME
            / "f.pdf").is_file()
    assert not (root / "dubbletter").exists()


def test_migrate_router_never_moves_file_into_same_folder(tmp_path):
    root = tmp_path / "export" / "Pilkington"
    _mk(root / DUBLETTE_FOLDER_NAME / "g.pdf")  # redan rätt
    moves = migrate_duplicate_folders(
        root.parent.parent, router=lambda p: root / DUBLETTE_FOLDER_NAME
    )
    assert moves == []
    assert (root / DUBLETTE_FOLDER_NAME / "g.pdf").is_file()


def test_duplicate_copy_creates_supplier_dublett_folder(tmp_path):
    src = _mk(tmp_path / "kopia.pdf")
    dest = archive_duplicate_copy(
        src, "", base_dir=tmp_path / "Pilkington"
    )
    assert Path(dest).parent == (
        tmp_path / "Pilkington" / DUBLETTE_FOLDER_NAME
    )
    assert _inside_duplicate_folder(Path(dest))
    # gamla dubbletter/-träd känns fortfarande igen (aldrig djupare)
    assert _inside_duplicate_folder(
        tmp_path / "dubbletter" / "dubbletter" / "x.pdf"
    )
    assert not _inside_duplicate_folder(
        tmp_path / "Pilkington" / "2021" / "orig.pdf"
    )


# ── kopplings-lås (Qt-filer kan inte importeras i sandboxen) ────────


def test_app_supplier_paid_dir_direct_structure():
    t = APP.read_text(encoding="utf-8")
    assert "def supplier_paid_dir(self" in t
    assert 'self.export_dir() / folder' in t  # <exportmapp>/<leverantör>
    assert '"Klara" / folder' not in t  # nivån (beskod 56) borta
    assert "def supplier_for_file(self" in t
    assert "att.casefold() == target" in t


def test_watch_scans_never_enter_export_folder():
    t = WATCH.read_text(encoding="utf-8")
    assert "def set_scan_export_skip(" in t
    # (beskod 75) alla tre vandringarna skickar med walk-roten:
    # exportrot == bevakad rot («samma som importmapp») får inte
    # hoppas — annars dog bevakningen tyst.
    assert t.count("_is_scan_export_skip(dirpath, root)") == 3
    # dubblett-flödet routar per leverantör (parsed supplier + digest)
    assert 'getattr(self._app, "supplier_paid_dir", None)' in t
    assert 'supplier=str(parsed.get("supplier", "") or ""),' in t
    assert '(_prev or {}).get("supplier", "") or ""' in t


def test_sweep_tides_export_folder_every_start():
    t = VIEW.read_text(encoding="utf-8")
    assert "STÄDA ALLTID exportmappen" in t
    assert "lift_klara_level(" in t
    assert "flatten_export_duplicates(" in t
    assert "prune_empty_dirs(export_root)" in t
    assert "router=_dup_router" in t
    assert 'sup_map.get(str(fp).casefold(), "")' in t


def test_i18n_describes_new_structure():
    i = I18N.read_text(encoding="utf-8")
    assert "<leverantör>/<år>" in i
    assert "<leverantör>/dublett" in i
    # Klara nämns bara som DET SOM STÄDAS BORT — aldrig som mål
    assert "Klara/<leverantör>" not in i
    assert "till Klara" not in i
    assert "<supplier>/dublett" in i


def test_changed_files_still_compile():
    for path in (APP, VIEW, WATCH, I18N):
        compile(path.read_text(encoding="utf-8"), str(path), "exec")
