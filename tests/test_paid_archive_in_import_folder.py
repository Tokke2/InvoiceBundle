"""Appens egna mappar ligger ALWAYS direkt i importmappen (beskod 51).

Regel: års-mappar (<år>/) för betalda original och dubbletter/
ska skapas DIREKT i samma mapp som importmappen — INGEN Arkiv-
nivå — oavsett vilken mapp det är ("går det att läsa så går det
att skriva"). För filer i en bevakad mapp gäller bevakade mappens
rot; för filer utanför gäller filens egen mapp (den de lästes
från). Gamla Arkiv/-nivåer lyfts UT (beskod 51 + migrationen).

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


# ── Betald-arkivering: <år>/ direkt i importmappens rot ──────────────


def test_paid_uses_year_folder_directly_in_import_root(tmp_path):
    base = tmp_path / "import"
    src = _mkfile(base / "under" / "f.pdf")
    out = sort_paid_original_into_year_folder(
        src, "2021-03-17", base_dir=base
    )
    assert Path(out) == base / "2021" / "f.pdf"
    # (beskod 51) INGEN Arkiv-mapp:
    assert not (base / "Arkiv").exists()


def test_paid_subfolder_file_goes_to_import_root(tmp_path):
    base = tmp_path / "import"
    src = _mkfile(base / "undermapp" / "f.pdf")
    out = sort_paid_original_into_year_folder(
        src, "2022-01-05", base_dir=base
    )
    assert Path(out) == base / "2022" / "f.pdf"
    assert not (base / "undermapp" / "Arkiv").exists()


def test_paid_without_import_folder_next_to_file(tmp_path):
    src = _mkfile(tmp_path / "valda" / "f.pdf")
    out = sort_paid_original_into_year_folder(src, "2020-02-02")
    assert Path(out) == tmp_path / "valda" / "2020" / "f.pdf"
    assert not (tmp_path / "valda" / "Arkiv").exists()


def test_paid_already_in_year_folder_untouched(tmp_path):
    src = _mkfile(tmp_path / "valda" / "2021" / "f.pdf")
    out = sort_paid_original_into_year_folder(src, "2021-03-17")
    # redan rätt: ingen flytt, ingen " (2)" på sig själv
    assert out == str(src)
    assert sorted(
        p.name for p in (tmp_path / "valda" / "2021").iterdir()
    ) == ["f.pdf"]


def test_paid_lifts_out_of_old_arkiv(tmp_path):
    base = tmp_path / "import"
    src = _mkfile(base / "Arkiv" / "2021" / "f.pdf")
    out = sort_paid_original_into_year_folder(
        src, "2021-03-17", base_dir=base
    )
    # (beskod 51) Arkiv-nivån lyfts UT:
    assert Path(out) == base / "2021" / "f.pdf"
    assert not (base / "Arkiv" / "2021" / "f.pdf").exists()


def test_paid_lifts_out_of_arkiv_without_base(tmp_path):
    src = _mkfile(tmp_path / "valda" / "Arkiv" / "2020" / "f.pdf")
    out = sort_paid_original_into_year_folder(src, "2020-02-02")
    assert Path(out) == tmp_path / "valda" / "2020" / "f.pdf"
    # filen borta ur Arkiv (tomma mappar städas av migreringen)
    assert not (tmp_path / "valda" / "Arkiv" / "2020" / "f.pdf").exists()


# ── Dubbletter: dubbletter/ direkt i importmappens rot ───────────────


def test_duplicate_uses_dubbletter_directly_in_import_root(tmp_path):
    base = tmp_path / "import"
    src = _mkfile(base / "under" / "kopia.pdf")
    out = archive_duplicate_copy(src, "2023-06-01", base_dir=base)
    # (beskod 51) EN mapp direkt i importmappens rot:
    assert Path(out) == base / "dublett" / "kopia.pdf"  # beskod 59
    assert not (base / "under" / "dubbletter").exists()
    assert not (base / "Arkiv").exists()


def test_duplicate_without_base_next_to_file(tmp_path):
    src = _mkfile(tmp_path / "valda" / "kopia.pdf")
    out = archive_duplicate_copy(src, "2023-06-01")
    assert Path(out) == (
        tmp_path / "valda" / "dublett" / "kopia.pdf"  # beskod 59
    )


def test_duplicate_already_archived_untouched_with_base(tmp_path):
    base = tmp_path / "import"
    src = _mkfile(base / "dubbletter" / "kopia.pdf")
    assert archive_duplicate_copy(src, "2023-06-01", base_dir=base) == str(src)


# ── Kopplings-lås (Qt-filer kan inte importeras här) ─────────────────


def test_watch_manager_has_root_for_path_and_uses_it():
    wf = Path(PROJECT_DIR / "ui" / "watch_folders.py").read_text(
        encoding="utf-8"
    )
    assert "def root_for_path(" in wf
    assert "base_dir = self.root_for_path(path) or None" in wf


def test_app_paid_sort_uses_supplier_folder_lookup():
    """(beskod 68) Motorns originalflytt slår ENDAST upp leverantörens
    bevakade mapp — bevakad-rot-fallbacken är borttagen."""
    app_src = Path(PROJECT_DIR / "app.py").read_text(encoding="utf-8")
    assert 'getattr(host, "watched_folder_lookup", None)' in app_src
    assert "watched_root_lookup" not in app_src
    assert "base_dir=base_dir or None" in app_src


def test_scan_view_bridges_supplier_folder_lookup():
    sv = Path(PROJECT_DIR / "ui" / "scan_import_view.py").read_text(
        encoding="utf-8"
    )
    assert "self._app.watched_folder_lookup = (" in sv
    assert "watched_root_lookup" not in sv


def test_modules_compile():
    import py_compile

    for f in (
        "ui/duplicate_archive.py",
        "ui/watch_folders.py",
        "ui/scan_import_view.py",
        "app.py",
    ):
        py_compile.compile(str(PROJECT_DIR / f), doraise=True)
