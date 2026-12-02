"""EN dubblett-mapp: Arkiv/dubbletter + migrering vid start (beskod 50).

Användaren: "Z:\\...\\dubbletter\\dubbletter\\… ×16 — varför" (gamla
versioner kapslade) och "Arkiv\\*dubblet* — dubbla fakturor, skapa
endast 1 mapp" samt "flytta allt och sortera så redan nu".

Ny regel: dubbletter hamnar i EN enda mapp — <importmappen>/Arkiv/
dubbletter (inga årsundermappar, aldrig kapsling) — och alla gamla
dubbletter/dubbletter/…-kedjor plattas ut AUTOMATISKT vid start
(svepet 2,5 s efter start) med registersynk (processed/parkerade).

migrate_duplicate_folders är Qt-fri → FUNKTIONELLA tester; koppling-
arna låses med text-kontrakt enligt etablerat mönster.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from ui.duplicate_archive import (  # noqa: E402
    migrate_duplicate_folders,
)

VIEW = PROJECT_DIR / "ui" / "scan_import_view.py"
WATCH = PROJECT_DIR / "ui" / "watch_folders.py"


def _mk(p: Path) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"innehall")
    return p


# ── Migrering: plattar ut kedjor (funktionellt) ──────────────────────


def test_nested_chain_flattened_into_single_folder(tmp_path):
    deep = tmp_path / "dubbletter"
    for _ in range(5):
        deep = deep / "dubbletter"
    f = _mk(deep / "kopia.pdf")
    moves = migrate_duplicate_folders(tmp_path)
    assert len(moves) == 1
    old, new = moves[0]
    assert Path(old) == f
    # (beskod 51) direkt i importmappen — ingen Arkiv-parent
    assert Path(new) == tmp_path / "dubbletter" / "kopia.pdf"
    assert Path(new).read_bytes() == b"innehall"
    # hela kedjan kollapsad — målmappen finns, kapslingen inte
    assert not (tmp_path / "dubbletter" / "dubbletter").exists()


def test_year_subfolder_content_moved_and_dirs_removed(tmp_path):
    _mk(tmp_path / "dubbletter" / "2023" / "k.pdf")
    moves = migrate_duplicate_folders(tmp_path)
    assert len(moves) == 1
    assert Path(moves[0][1]).name == "k.pdf"
    assert Path(moves[0][1]).parent == tmp_path / "dubbletter"
    assert not (tmp_path / "dubbletter" / "2023").exists()


def test_collisions_never_overwrite(tmp_path):
    _mk(tmp_path / "dubbletter" / "a" / "k.pdf")
    _mk(tmp_path / "dubbletter" / "b" / "k.pdf")
    moves = migrate_duplicate_folders(tmp_path)
    assert len(moves) == 2
    names = sorted(Path(new).name for _old, new in moves)
    assert names == ["k (2).pdf", "k.pdf"]
    # båda innehållet kvar
    target = tmp_path / "dubbletter"
    assert len(list(target.iterdir())) == 2


def test_migration_is_idempotent(tmp_path):
    # fil i en KEDJA — filer direkt i målmappen är redan rätt
    _mk(tmp_path / "dubbletter" / "dubbletter" / "k.pdf")
    first = migrate_duplicate_folders(tmp_path)
    assert len(first) == 1
    second = migrate_duplicate_folders(tmp_path)
    assert second == []
    # målmappen rörs aldrig
    third = migrate_duplicate_folders(tmp_path)
    assert third == []
    assert len(list((tmp_path / "dubbletter").iterdir())) == 1


def test_unpaid_files_in_import_root_untouched(tmp_path):
    _mk(tmp_path / "original.pdf")
    _mk(tmp_path / "undermapp" / "kvar.pdf")
    assert migrate_duplicate_folders(tmp_path) == []
    assert (tmp_path / "original.pdf").is_file()
    assert (tmp_path / "undermapp" / "kvar.pdf").is_file()
    assert not (tmp_path / "dubbletter").exists() or (
        not any((tmp_path / "dubbletter").iterdir())
    )


def test_missing_root_is_noop(tmp_path):
    assert migrate_duplicate_folders(tmp_path / "saknas") == []


# ── Kopplings-lås (Qt-filer kan inte importeras i sandboxen) ────────


def test_sweep_runs_migration_and_syncs_registry():
    t = Path(PROJECT_DIR / "ui" / "scan_import_view.py").read_text(
        encoding="utf-8"
    )
    assert "migrate_duplicate_folders" in t
    assert "DUBB-FLYTT" in t
    assert "sync_moved_paths" in t
    assert "sync = getattr(watch, \"sync_moved_paths\", None)" in t


def test_watch_manager_has_sync_moved_paths():
    w = Path(PROJECT_DIR / "ui" / "watch_folders.py").read_text(
        encoding="utf-8"
    )
    assert "def sync_moved_paths(" in w
    assert "def remove_parked(" in w  # reparationen bevarad


def test_row_folder_menu_uses_the_robust_chain():
    t = Path(PROJECT_DIR / "ui" / "scan_import_view.py").read_text(
        encoding="utf-8"
    )
    row = t[t.index("def _open_folder_row"):t.index(
        "def _reveal_row_file"
    )]
    assert "beskod 36/50" in row
    assert "self._open_import_folder()" in row
    assert "QDesktopServices.openUrl" not in row


def test_changed_files_still_compile():
    import py_compile

    for f in (
        "ui/duplicate_archive.py",
        "ui/watch_folders.py",
        "ui/scan_import_view.py",
    ):
        py_compile.compile(str(PROJECT_DIR / f), doraise=True)
