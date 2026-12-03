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


def test_paid_sort_targets_klara_in_export_folder():
    t = _src(APP)
    build = t[t.index("def _sort_paid_original"):t.index(
        "def mark_paid"
    )]
    # (beskod 59) basen lever i supplier_paid_dir (spärrad)
    assert "self.supplier_paid_dir(" in build
    assert "<leverantör>/<år>/ (beskod 59" in build
    # fallback till bevakad rot (beskod 51) när Klara-basen saknas
    assert "watched_root_lookup" in build


def test_archive_old_exports_never_eats_klara():
    t = _src(APP)
    old_exp = t[t.index("def archive_old_exports"):t.index(
        "def confine_export_file"
    )] if "def confine_export_file" in t[t.index(
        "def archive_old_exports"
    ):] else t[t.index("def archive_old_exports"):]
    assert 'if "Klara" in pdf.parts:' in old_exp
    assert "permanent" in old_exp


def test_sweep_never_rescues_completed_invoices():
    t = _src(VIEW)
    sweep = t[t.index("def _rescue_and_sort_originals"):t.index(
        "def _ensure_verified_template_from_row"
    )]
    assert "KLARA (Betald/Arkiverad) återbryts" in sweep
    assert 'if status not in ("Betald", "Arkiverad")' in sweep
    # status läses FÖRE återbrytningen (churn-vakten)
    i_status = sweep.index('status = str(rec.get("status"')
    i_folder = sweep.index("folder = (")
    assert i_status < i_folder
    # (beskod 59) per-leverantör-router + export-städning varje start
    assert "router=_dup_router" in sweep
    assert "prune_empty_dirs(export_root)" in sweep


def test_changed_files_still_compile():
    for path in (APP, VIEW):
        compile(_src(path), str(path), "exec")
