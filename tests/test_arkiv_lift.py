"""Ingen Arkiv-mapp — direkt i importmappen (beskod 51).

Användaren: "Ingen Arkivmapp, direkt i importmappen". Ny regel:
betalda original hamnar i <importmapp>/<år>/ (ingen Arkiv-nivå) och
dubbletter i <importmapp>/dubbletter/ — och gamla Arkiv/-nivåer
(beskod 24/50-era) lyfts UT AUTOMATISKT vid start: svepet 2,5 s
efter start kör lift_arkiv_folder (Arkiv/<år>/* → <år>/*,
Arkiv/dubbletter/** → dubbletter/*, Arkiv/fil → <mtime-år>/) +
migrate_duplicate_folders (dubblett-kedjor) och synkar registren
(processed/parkerade + fakturabilagor via relocate_invoice_
attachment). Idempotent — saknas Arkiv/ görs inget.

lift_arkiv_folder är Qt-fri → FUNKTIONELLA tester; kopplingarna
låses med text-kontrakt enligt etablerat mönster.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from ui.duplicate_archive import (  # noqa: E402
    lift_arkiv_folder,
    migrate_duplicate_folders,
)

VIEW = PROJECT_DIR / "ui" / "scan_import_view.py"


def _mk(p: Path) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"innehall")
    return p


# ── Arkiv-lift (funktionellt) ────────────────────────────────────────


def test_arkiv_year_files_lifted_to_year_folders(tmp_path):
    f = _mk(tmp_path / "Arkiv" / "2021" / "b.pdf")
    moves = lift_arkiv_folder(tmp_path)
    assert len(moves) == 1
    assert Path(moves[0][0]) == f
    assert Path(moves[0][1]) == tmp_path / "2021" / "b.pdf"
    assert Path(moves[0][1]).is_file()
    assert not (tmp_path / "Arkiv").exists()


def test_arkiv_dubbletter_lifted_to_dubbletter(tmp_path):
    _mk(tmp_path / "Arkiv" / "dubbletter" / "2023" / "k.pdf")
    _mk(tmp_path / "Arkiv" / "dubbletter" / "djup" / "k2.pdf")
    moves = lift_arkiv_folder(tmp_path)
    assert len(moves) == 2
    targets = sorted(Path(new).name for _old, new in moves)
    assert targets == ["k.pdf", "k2.pdf"]
    assert all(
        Path(new).parent == tmp_path / "dubbletter"
        for _old, new in moves
    )
    assert not (tmp_path / "Arkiv").exists()


def test_arkiv_loose_file_gets_mtime_year(tmp_path):
    _mk(tmp_path / "Arkiv" / "los.pdf")
    moves = lift_arkiv_folder(tmp_path)
    assert len(moves) == 1
    dest = Path(moves[0][1])
    # direkt under roten i en årsmapp (mtime-fallback)
    assert dest.parent.parent == tmp_path
    assert dest.parent.name.isdigit()
    assert not (tmp_path / "Arkiv").exists()


def test_lift_is_idempotent_and_missing_root_is_noop(tmp_path):
    _mk(tmp_path / "Arkiv" / "2021" / "b.pdf")
    assert len(lift_arkiv_folder(tmp_path)) == 1
    assert lift_arkiv_folder(tmp_path) == []
    assert lift_arkiv_folder(tmp_path / "saknas") == []
    # årsmapparna ligger kvar orörda
    assert (tmp_path / "2021" / "b.pdf").is_file()


def test_unpaid_files_outside_arkiv_untouched(tmp_path):
    _mk(tmp_path / "original.pdf")
    _mk(tmp_path / "undermapp" / "kvar.pdf")
    assert lift_arkiv_folder(tmp_path) == []
    assert (tmp_path / "original.pdf").is_file()
    assert (tmp_path / "undermapp" / "kvar.pdf").is_file()


def test_unknown_arkiv_subfolder_grouping_preserved(tmp_path):
    _mk(tmp_path / "Arkiv" / "Gamla-kopior" / "x.pdf")
    moves = lift_arkiv_folder(tmp_path)
    assert len(moves) == 1
    assert Path(moves[0][1]) == (
        tmp_path / "Gamla-kopior" / "x.pdf"
    )
    assert not (tmp_path / "Arkiv").exists()


def test_full_migration_lift_then_flatten(tmp_path):
    """Hela uppstädningen: Arkiv-lift först, sedan dubblett-kedjor."""
    _mk(tmp_path / "Arkiv" / "dubbletter" / "k.pdf")
    _mk(tmp_path / "dubbletter" / "dubbletter" / "g.pdf")
    lift = lift_arkiv_folder(tmp_path)
    dup = migrate_duplicate_folders(tmp_path)
    assert len(lift) == 1 and len(dup) == 1
    assert (tmp_path / "dubbletter" / "k.pdf").is_file()
    assert (tmp_path / "dubbletter" / "g.pdf").is_file()
    assert not (tmp_path / "Arkiv").exists()
    assert not (tmp_path / "dubbletter" / "dubbletter").exists()


# ── Kopplings-lås (Qt-filer kan inte importeras i sandboxen) ────────


def test_sweep_lifts_arkiv_and_relocates_records():
    t = VIEW.read_text(encoding="utf-8")
    assert "lift_arkiv_folder" in t
    assert "migrate_duplicate_folders" in t
    assert "relocate_invoice_attachment" in t
    assert "sync_moved_paths" in t
    assert "DUBB-FLYTT" in t
    # (beskod 56/57) migreringen lever i fas 1 av det chunkade svepet
    assert "beskod 50/51/56" in t
    assert "Arkiv-/Klara-/dubblett-kedjor" in t


def test_changed_files_still_compile():
    import py_compile

    for f in (
        "ui/duplicate_archive.py",
        "ui/scan_import_view.py",
        "ui/watch_folders.py",
    ):
        py_compile.compile(str(PROJECT_DIR / f), doraise=True)
