"""Klara-arkivet i exportmappen (beskod 55).

Användarens fråga: "blir det enklare att skapa en ny mapp på
exportmapp dit alla som är klara flyttas och årsarkiveras?" — ja,
det är enklare: EN mapp för alla klara (Betald/Arkiverad) original
— <exportmappen>/Klara/<år>/ — oavsett leverantör/importmapp, bredvid
de exporterade PDF:erna. _sort_paid_original (markering/export/svep)
riktar dit; svepets återbrytning (A-delen) får aldrig dra klara
filer TILLBAKA till importmappen (flytt-churn); archive_old_exports
får aldrig flytta Klara-PDF:er till gamla-exporter-Arkiv.

app.py + scan_import_view är Qt-bundna (kan inte importeras i
sandboxen) → kontrakt låses med text-lås + kompilering; dest-logiken
<base>/Klara/<år> täcks funktionellt av befintliga
test_paid_archive_in_import_folder-testerna (base_dir-kontraktet
oförändrat).
"""

from __future__ import annotations

from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent

APP = PROJECT_DIR / "app.py"
VIEW = PROJECT_DIR / "ui" / "scan_import_view.py"


def _src(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_paid_sort_targets_import_year_archive():
    """(beskod 65, användarbeslut) KLARA original stannar i
    IMPORTÅRARKIVET (<leverantörens importmapp>/<år>/) —
    exportmappens årsarkiv är gammalt hem och lämnas ALDRIG."""
    t = _src(APP)
    build = t[t.index("def _sort_paid_original"):t.index(
        "def mark_paid"
    )]
    assert 'folder_lookup = getattr(host, "watched_folder_lookup", None)' in build
    # (beskod 68) ingen rot+leverantörs-fallback: utan egen mapp
    # stannar originalet löst
    assert "_safe_supplier_dirname" not in build
    assert "watched_root_lookup" not in build
    # export-arkivet lämnas aldrig (gammalt hem, beskod 65)
    assert 'export_fn = getattr(host, "export_dir", None)' in build
    assert "lämnas orörd" in build or "lämnas ALDRIG" in build


def test_archive_old_exports_never_eats_klara():
    t = _src(APP)
    old_exp = t[t.index("def archive_old_exports"):t.index(
        "def confine_export_file"
    )] if "def confine_export_file" in t[t.index(
        "def archive_old_exports"
    ):] else t[t.index("def archive_old_exports"):]
    assert 'if "Klara" in pdf.parts:' in old_exp
    assert "permanent" in old_exp


def test_sweep_sorts_all_matched_into_import_archive():
    """(beskod 65) Svepet räddar + årsarkiverar ALLA matchade
    (betalda som obetalda) i importmappens årsarkiv; motorn har
    export-arkiv-skyddet."""
    t = _src(VIEW)
    sweep = t[t.index("def _rescue_and_sort_originals"):t.index(
        "def _ensure_verified_template_from_row"
    )]
    assert "(beskod 65) ALLA matchade (betalda som obetalda)" in sweep
    assert 'if status not in ("Betald", "Arkiverad")' not in sweep
    assert "watch.rescue_file_into_supplier_folder(" in sweep
    assert "app.sort_matched_original(" in sweep
    assert "if supplier:" in sweep
    # (beskod 59) per-leverantör-router + export-städning varje start
    assert "router=_dup_router" in sweep
    assert "prune_empty_dirs(export_root)" in sweep


def test_changed_files_still_compile():
    for path in (APP, VIEW):
        compile(_src(path), str(path), "exec")
