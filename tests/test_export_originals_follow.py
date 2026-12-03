"""Originalen följer ALLTID med vid export (beskod 60).

Användaren: «varför följer inte orginalfakturorna med vid export?»

ROT-ORSAK: archive_old_exports (gamla-exporter-Arkiv, standard 10
dagar) gjorde rglob("*.pdf") över HELA valda exportmappen — sedan
beskod 59 ligger de betalda originalen i
<exportmapp>/<leverantör>/<år>/ med GAMLA datum → de flyttades
till <exportmappen>/Arkiv/ UTAN registersync → exportens
"inkludera original" hittade ingen fil på den sparade vägen och
självhelningen (beskod 27) sökte aldrig i exportmappen.

Fix: (1) archive_old_exports arkiverar ENDAST äkta exporter
(fakturalista_*.pdf / -delNavN — build_export_path-mönstret),
aldrig leverantörsarkivet, aldrig skriv över (krocknamn " (2)");
(2) svepet bygger ett namnindex över exportmappen och SJÄLVHELAR
saknade bilagor (registret rätas, betalda årssorteras om, obetalda
räddas till importmappen); (3) exportens självhelning söker även i
vald exportmapp; (4) find_moved_original hoppar dublett/-mappar.
Qt-filerna låses med text-kontrakt; duplicate_archive är funktionell.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from ui.duplicate_archive import find_moved_original  # noqa: E402

APP = PROJECT_DIR / "app.py"
VIEW = PROJECT_DIR / "ui" / "invoices_view.py"
SWEEP = PROJECT_DIR / "ui" / "scan_import_view.py"
DUP = PROJECT_DIR / "ui" / "duplicate_archive.py"


def _mk(p: Path) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"innehall")
    return p


def _mk_old(p: Path) -> Path:
    _mk(p)
    import os

    old = 1_000_000_000  # ~2001 — äldre än cutoff
    os.utime(p, (old, old))
    return p


# ── (4) find_moved_original (funktionell) ────────────────────────────


def test_find_moved_original_finds_in_arkiv(tmp_path):
    src = tmp_path / "borta" / "faktura2794.pdf"
    moved = _mk(tmp_path / "Arkiv" / "2020" / "faktura2794.pdf")
    assert find_moved_original(str(src), [tmp_path]) == str(moved)


def test_find_moved_original_skips_dublett_folders(tmp_path):
    src = tmp_path / "borta" / "f.pdf"
    _mk(tmp_path / "Arkiv" / "2021" / "f.pdf")
    _mk(tmp_path / "Pilkington" / "dublett" / "f.pdf")
    hit = find_moved_original(str(src), [tmp_path])
    assert Path(hit).parent.name == "2021"  # aldrig ur dublett/


# ── (1) archive_old_exports: endast äkta exporter (text-lås) ────────


def test_archive_old_exports_only_real_exports():
    t = APP.read_text(encoding="utf-8")
    fn = t[t.index("def archive_old_exports"):t.index(
        "def _archive_old_exports"
    )]
    assert 'pdf.name.startswith("fakturalista_")' in fn
    assert "LEVERANTÖRSARKIVET" in fn
    assert "att originalen följde inte med vid export" in fn
    # dublett/dubbletter-skydd + Klara + Arkiv oförändrade
    assert '"dublett" in parts_lower or "dubbletter" in parts_lower' in fn
    assert 'if "Arkiv" in pdf.parts:' in fn
    assert 'if "Klara" in pdf.parts:' in fn
    assert "permanent" in fn
    # krocknamn — aldrig skriv över
    assert "while dest.exists():" in fn
    assert '"{pdf.stem} ({counter}){pdf.suffix}"' in fn


# ── (2) svepets självhelning via namnindex (text-lås) ───────────────


def test_sweep_builds_name_index_and_heals():
    t = SWEEP.read_text(encoding="utf-8")
    sweep = t[t.index("SWEEP_RECORDS_PER_CHUNK = 25"):t.index(
        "def _ensure_verified_template_from_row"
    )]
    # fas 1: index byggs efter export-städningen
    assert "self._sweep_name_index = {}" in sweep
    assert 'Path(export_root).rglob("*.pdf")' in sweep
    assert "namnindex %d filer i" in sweep
    # init: healed-räknare + tom index (init + fas 1 + except-fallback)
    assert '"healed": 0' in sweep
    assert sweep.count("self._sweep_name_index = {}") == 3
    # fas 3: helning FÖRE continue — registret rätas, flödet fortsätter
    heal = t[t.index("if not src.is_file():"):t.index(
        "supplier = str(rec.get(\"supplier\", \"\") or \"\").strip()"
    )]
    assert "self._sweep_find_missing(src)" in heal
    assert "relocate_invoice_attachment" in heal
    assert 'stats["healed"] += 1' in heal
    assert 'rec["attachment"] = healed_path' in heal
    assert "src = Path(healed_path)" in heal
    assert "SJÄLVHELNING: %s -> %s (registret rätat)" in sweep
    # hjälparen: exakt filnamn, leverantörs-mapp vinner över Arkiv
    helper = t[t.index("def _sweep_find_missing"):t.index(
        "def _sweep_phase_cleanup"
    )]
    assert 'index.get(Path(str(src)).name.casefold(), [])' in helper
    assert '"arkiv" not in' in helper
    assert "return hits[0]" in helper
    # finish: helningen rapporteras
    assert "saknade bilagor återfunna" in sweep


# ── (3) exportens självhelning söker i exportmappen (text-lås) ──────


def test_ensure_export_originals_searches_export_folder():
    t = VIEW.read_text(encoding="utf-8")
    fn = t[t.index("def _ensure_export_originals"):t.index(
        "def _export_invoices"
    )]
    assert 'getattr(self._app, "export_dir", None)' in fn
    assert "originalen bor nu" in fn
    # find_moved_original + relocate (beskod 27-flödet) oförändrat
    assert "find_moved_original(raw, tuple(search_roots))" in fn
    assert "relocate_invoice_attachment" in fn


def test_changed_files_still_compile():
    for path in (APP, VIEW, SWEEP, DUP):
        compile(path.read_text(encoding="utf-8"), str(path), "exec")
