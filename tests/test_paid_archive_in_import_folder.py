"""Appens egna arkivmappar ligger ALWAYS i importmappen (beskod 44).

Regel: Arkiv/<år>/ och Arkiv/dubbletter/ ska skapas i samma mapp som
importmappen — oavsett vilken mapp det är ("går det att läsa så
går det att skriva"). För filer i en bevakad mapp gäller bevakade
mappens rot; för filer utanför gäller filens egen mapp (den de
lästes från). Tidigare lades Arkiv/ bredvid originalfilen — en
betald fil i importmappens årsmapp hamnade i
<importmapp>/<år>/Arkiv/<år>/ (nästlat) — det är borta.

ui/duplicate_archive är Qt-fri → FUNKTIONELLA tester; kopplingarna
låses med text-kontrakt (Qt-filer kan inte importeras i sandboxen).
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from ui.duplicate_archive import (  # noqa: E402
    archive_duplicate_copy,
    sort_paid_original_into_year_folder,
)


def _mkfile(p: Path) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"innehall")
    return p


# ── Betald-arkivering: Arkiv/ i importmappens rot ────────────────────


def test_paid_uses_import_folder_root_not_nested(tmp_path):
    base = tmp_path / "import"
    src = _mkfile(base / "2021" / "f.pdf")
    out = sort_paid_original_into_year_folder(
        src, "2021-03-17", base_dir=base
    )
    assert Path(out) == base / "Arkiv" / "2021" / "f.pdf"
    # ALDRIG nästlat inne i årsmappen (det gamla felet):
    assert not (base / "2021" / "Arkiv").exists()


def test_paid_subfolder_file_goes_to_import_root(tmp_path):
    base = tmp_path / "import"
    src = _mkfile(base / "undermapp" / "f.pdf")
    out = sort_paid_original_into_year_folder(
        src, "2022-01-05", base_dir=base
    )
    assert Path(out) == base / "Arkiv" / "2022" / "f.pdf"
    assert not (base / "undermapp" / "Arkiv").exists()


def test_paid_without_import_folder_next_to_file(tmp_path):
    src = _mkfile(tmp_path / "valda" / "f.pdf")
    out = sort_paid_original_into_year_folder(src, "2020-02-02")
    assert Path(out) == tmp_path / "valda" / "Arkiv" / "2020" / "f.pdf"


def test_paid_without_base_lifts_out_of_year_folder(tmp_path):
    src = _mkfile(tmp_path / "valda" / "2021" / "f.pdf")
    out = sort_paid_original_into_year_folder(src, "2021-03-17")
    assert Path(out) == tmp_path / "valda" / "Arkiv" / "2021" / "f.pdf"
    assert not (tmp_path / "valda" / "2021" / "Arkiv").exists()


def test_paid_already_in_arkiv_untouched_even_with_base(tmp_path):
    base = tmp_path / "import"
    src = _mkfile(base / "Arkiv" / "2021" / "f.pdf")
    assert sort_paid_original_into_year_folder(
        src, "2021-03-17", base_dir=base
    ) == str(src)


# ── Dubbletter: dubbletter/ i importmappens rot ──────────────────────


def test_duplicate_uses_arkiv_dubbletter_in_import_root(tmp_path):
    base = tmp_path / "import"
    src = _mkfile(base / "under" / "kopia.pdf")
    out = archive_duplicate_copy(src, "2023-06-01", base_dir=base)
    # (beskod 50) EN mapp: Arkiv/dubbletter i importmappens rot
    assert Path(out) == base / "Arkiv" / "dubbletter" / "kopia.pdf"
    assert not (base / "under" / "dubbletter").exists()
    assert not (base / "dubbletter").exists()


def test_duplicate_without_base_arkiv_next_to_file(tmp_path):
    src = _mkfile(tmp_path / "valda" / "kopia.pdf")
    out = archive_duplicate_copy(src, "2023-06-01")
    assert Path(out) == (
        tmp_path / "valda" / "Arkiv" / "dubbletter" / "kopia.pdf"
    )


def test_duplicate_already_archived_untouched_with_base(tmp_path):
    base = tmp_path / "import"
    src = _mkfile(base / "Arkiv" / "dubbletter" / "kopia.pdf")
    assert archive_duplicate_copy(src, "2023-06-01", base_dir=base) == str(src)


# ── Kopplings-lås (Qt-filer kan inte importeras här) ─────────────────


def test_watch_manager_has_root_for_path_and_uses_it():
    wf = Path(PROJECT_DIR / "ui" / "watch_folders.py").read_text(
        encoding="utf-8"
    )
    assert "def root_for_path(" in wf
    assert "base_dir = self.root_for_path(path) or None" in wf


def test_app_paid_sort_uses_lookup():
    app_src = Path(PROJECT_DIR / "app.py").read_text(encoding="utf-8")
    assert app_src.count("watched_root_lookup") >= 2
    assert "base_dir=base_dir or None" in app_src


def test_scan_view_bridges_lookup():
    sv = Path(PROJECT_DIR / "ui" / "scan_import_view.py").read_text(
        encoding="utf-8"
    )
    assert "watched_root_lookup" in sv
    assert "root_for_path" in sv


def test_modules_compile():
    import py_compile

    for f in (
        "ui/duplicate_archive.py",
        "ui/watch_folders.py",
        "ui/scan_import_view.py",
        "app.py",
    ):
        py_compile.compile(str(PROJECT_DIR / f), doraise=True)
