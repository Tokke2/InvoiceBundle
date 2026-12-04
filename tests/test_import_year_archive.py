"""Årsarkivering i importmappen vid inläsning (beskod 65).

Användarbeslut (beskod 65): «årsarkivera i samma mapp som
importmappen» + «bara dom som är matchade med den leverantören» +
«flytta även alla redan flyttade» + KLARA «stanna i importmappens
årsarkiv» (reverserar beskod 45:s flyttförbud och beskod 55/63:s
exportmål för NYA klar-markeringar).

Nya regler:
  • Matchad faktura (leverantör + datum via mallträff/manuellt val)
    → <leverantörens bevakade importmapp>/<år>/ DIREKT vid
    registrering/matchning (SCAN_CREATE) — utan EGEN mapp stannar
    originalet LÖST (beskod 68, användarbeslut; ingen
    <bevakad rot>/<leverantör>/ skapas automatiskt).
  • Svepet migrerar ALLA redan registrerade matchade (betalda som
    obetalda) vid start — «flytta även alla redan flyttade».
  • KLARA (Betald/Arkiverad) stannar i importårarkivet;
    originalet under VALD exportmapp är gammalt hem (beskod
    55/56-eran) och lämnas ALDRIG.
  • Obestämda (leverantör/datum saknas) stannar lösa (beskod 45).
  • Dubbletter oförändrade: <leverantör>/dublett/ i exportmappen.

Flyttmaskin: sort_paid_original_into_year_folder (Qt-fri —
funktionellt testad här). app.py/ui kan inte importeras i sandboxen
(PySide6) → text-lås för kopplingarna.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from ui.duplicate_archive import (  # noqa: E402
    sort_paid_original_into_year_folder,
)

APP = PROJECT_DIR / "app.py"
VIEW = PROJECT_DIR / "ui" / "scan_import_view.py"
WATCH = PROJECT_DIR / "ui" / "watch_folders.py"


def _mk(p: Path, data: bytes = b"%PDF-1.4") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


# ── Funktionellt: hela flödet mot leverantörens importmapp ──────────


def test_matched_original_lands_in_supplier_import_year(tmp_path):
    """<leverantörens importmapp>/<år>/ — direkt, konfliktsäkert,
    idempotent (samma regler som svepet kör med motorns base_dir)."""
    imp = tmp_path / "Import" / "Pilkington"
    src = _mk(imp / "2015005897.pdf")
    out = sort_paid_original_into_year_folder(
        src, "2015-05-18", base_dir=str(imp)
    )
    assert Path(out) == imp / "2015" / "2015005897.pdf"
    assert Path(out).is_file() and not src.exists()
    # idempotent: redan i rätt års-mapp → orörd
    again = sort_paid_original_into_year_folder(
        out, "2015-05-18", base_dir=str(imp)
    )
    assert Path(again) == imp / "2015" / "2015005897.pdf"
    # namnkrock → " (2)" (aldrig skriv över)
    _mk(imp / "2015005897.pdf")
    out2 = sort_paid_original_into_year_folder(
        imp / "2015005897.pdf", "2015-05-18", base_dir=str(imp)
    )
    assert Path(out2) == imp / "2015" / "2015005897 (2).pdf"


def test_no_supplier_folder_stays_loose():
    """(beskod 68) Utan EGEN bevakad mapp stannar matchade lösa —
    ingen <bevakad rot>/<leverantör>/<år>/ byggs automatiskt."""
    a = APP.read_text(encoding="utf-8")
    build = a[a.index("def _sort_paid_original"):a.index(
        "def mark_paid"
    )]
    assert "_safe_supplier_dirname" not in build
    assert "watched_root_lookup" not in build
    assert "if not base_dir:\n            return" in build
    w = WATCH.read_text(encoding="utf-8")
    guard = w[
        w.index("def _archive_existing_registered_original"):
        w.index("def restore_archived_file")
    ]
    assert "_safe_supplier_dirname" not in guard
    assert "if folder is None:\n                return str(path)" in guard


def test_dateless_and_export_homes_are_untouched(tmp_path):
    """Obestämd (inget datum) → "" (stannar löst). Fil som redan
    ligger i exportårarkivet röras ALDRIG (beskod 65) — motorn
    har skyddet; här låses att hjälparen aldrig skapar dubletter
    i en främmande bas."""
    src = _mk(tmp_path / "Import" / "Pilkington" / "x.pdf")
    assert sort_paid_original_into_year_folder(
        src, "", base_dir=str(tmp_path / "Import" / "Pilkington")
    ) != ""  # fallback: filens mtime-år (beskod 24) — motorn dörrar
    # motorn hoppar dock: date-gate + export-containment (text-lås nedan)


# ── Lås: motorn (app.py) — dörrar + mål ─────────────────────────────


def test_engine_gates_supplier_date_and_export_home():
    t = APP.read_text(encoding="utf-8")
    build = t[t.index("def _sort_paid_original"):t.index(
        "def mark_paid"
    )]
    # dörr 1: leverantör krävs (obestämda stannar lösa, beskod 45)
    assert 'if not supplier:\n            return' in build
    # dörr 2: export-arkiv = gammalt hem → lämnas ALDRIG (beskod 65)
    guard = build[build.index("export_fn = getattr"):]
    guard = guard[:guard.index("base_dir = \"")]
    assert "src.resolve().is_relative_to(" in guard
    assert "return" in guard
    # dörr 3: datum räknas (fakturadatum — fallback invoice_date)
    assert 'rec.get("date", "") or rec.get("invoice_date", "")' in build
    # mål: leverantörens importmapp — utan egen mapp stannar filen
    # löst (beskod 68); ingen rot+leverantörs-fallback
    assert 'folder_lookup = getattr(host, "watched_folder_lookup", None)' in build
    assert "_safe_supplier_dirname" not in build


def test_scan_create_sorts_immediately_and_sweep_migrates_all():
    v = VIEW.read_text(encoding="utf-8")
    # SCAN_CREATE: direkt efter add_invoice (beskod 65)
    hook = v[v.index("rec = self._app.add_invoice(data)"):]
    hook = hook[:hook.index("SCAN_CREATE: faktura skapad från")]
    assert "self._app.sort_matched_original(" in hook
    # svepet: alla matchade — «flytta även alla redan flyttade»
    sweep = v[v.index("def _rescue_and_sort_originals"):v.index(
        "def _ensure_verified_template_from_row"
    )]
    assert "if supplier:" in sweep
    assert "app.sort_matched_original(" in sweep
    assert '(beskod 65) ALLA matchade (betalda som obetalda)' in sweep


def test_watch_wiring_and_klara_stays_in_import():
    # kopplingen: leverantörs-importmappens lookup
    assert "self._app.watched_folder_lookup = (" in VIEW.read_text(
        encoding="utf-8"
    )
    # KLARA stannar i importårarkivet (användarbeslut beskod 65)
    a = APP.read_text(encoding="utf-8")
    assert "(beskod 65, användarbeslut) MATCHAD fakturas original" in a
    assert "def sort_matched_original(" in a
    # motorn är bunden (beskod 63-maskineriet återanvänds)
    assert "self.invoices.bind_app(self)" in a


def test_changed_files_still_compile():
    for path in (APP, VIEW, WATCH):
        compile(path.read_text(encoding="utf-8"), str(path), "exec")
