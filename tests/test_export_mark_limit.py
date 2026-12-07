"""Exportens markeringstak och standardval.

Qt-fria tester som låser:

1. (beskod 72, användarbeslut) TAKET ÄR MJUKT: fler än 10 valda
   får markeras och följer ALLTID med i beräkningen och exporten
   som EN PDF (ingen uppdelning i delar). När markeringen passerar
   taket visas EN bekräftelse (ja/nej) — ja släpper igenom och
   frågar inte igen under sessionen; nej avbryter den nya
   kryssningen. (Beskod 19:s hårda avslag är borttaget.)
2. "Export med original" är standardvalet: utan sparad inställning
   gäller all_pages (export_include_originals=True default), och
   komboboxen väljer alltid den sparade/beräknade moden vid start.
3. chunk-hjälparna (MAX_PER_EXPORT_FILE) lever kvar i helpers-modulen
   men vyn använder dem inte längre — exporten är EN fil.

Qt-sviterna (test_export_chunking, test_invoices_layout) täcker
detaljbeteendet i CI med riktig Qt.
"""

from __future__ import annotations

from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
VIEW = PROJECT_DIR / "ui" / "invoices_view.py"
HELPERS = PROJECT_DIR / "ui" / "invoices_helpers.py"
I18N = PROJECT_DIR / "ui" / "i18n.py"


def _src(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_export_mark_limit_is_ten_and_single_sourced():
    h = _src(HELPERS)
    assert "EXPORT_MARK_LIMIT = 10" in h
    assert "MAX_PER_EXPORT_FILE = 10" in h
    view = _src(VIEW)
    # Importerad i båda importvarianterna (relativ + fallback)
    assert view.count("        EXPORT_MARK_LIMIT,\n") == 2


def test_marking_cap_is_soft_with_yes_no_confirm():
    view = _src(VIEW)
    # (beskod 72) grinden finns men släpper igenom på ja:
    assert (
        "len(self._marked_export_ids) >= EXPORT_MARK_LIMIT" in view
    )
    assert "def _confirm_over_mark_limit" in view
    assert '"invoices.export_over_limit_body"' in view
    assert "self._over_limit_ok = True" in view  # ja → fråga ej igen
    # ingen hård avslag-return längre: ja lägger till raden
    assert "self._marked_export_ids.add(str(rid))" in view
    # Markera visade/valda: ALLA markeras efter bekräftelse
    assert "self._marked_export_ids |= set(shown)" in view
    assert "self._marked_export_ids |= set(ids)" in view
    assert "shown[:room]" not in view
    assert "EXPORT_MARK_LIMIT - len(self._marked_export_ids)" not in view
    # flaggan initieras
    assert "self._over_limit_ok: bool = False" in view
    # statusen vid ja: allt exporteras som EN fil
    assert '"invoices.export_over_limit_ok"' in view


def test_export_is_one_file_no_splitting():
    """(beskod 72) -delXavN-uppdelningen borttagen ur vyn: chunk-
    hjälparna importeras men kallas inte; EN fil med ALLA rader."""
    view = _src(VIEW)
    assert "chunks = [list(exportable)]" in view
    assert "-del{idx" not in view
    assert "chunk_settlement_rows(settlement)" not in view
    assert "chunk_export_rows(exportable)" not in view


def test_export_with_originals_is_the_default_choice():
    view = _src(VIEW)
    # Default utan sparad inställning: original med, alla sidor
    assert '"export_include_originals", True' in view
    assert '"export_original_first_page_only", False' in view
    # Comboboxen väljer alltid den beräknade/sparade moden
    assert "findData(\n                self._original_export_mode" in view
    # all_pages är första alternativet i combon
    assert '("all_pages", "invoices.export_originals_all_pages")' in view


@pytest.mark.parametrize("key", ["invoices.export_mark_limit",
                                 "invoices.export_originals_all_pages"])
def test_i18n_keys_exist_sv_en(key):
    import importlib

    i18n = importlib.import_module("ui.i18n")
    entry = i18n._STRINGS[key]
    assert entry.get("sv") and entry.get("en"), key


def test_changed_files_still_compile():
    for path in (VIEW, HELPERS, I18N):
        compile(_src(path), str(path), "exec")


def test_marking_ergonomics_counter_and_column():
    """Besked 26: kryssa enkelt i Fakturor — kryssruta per rad
    (☑-kolumn med hjälp-text), 'Markera visade'/'Avmarkera',
    live-summering och räknare 'Markerade: n av 10'."""
    view = _src(VIEW)
    # Kryssruta per rad + tillgänglighetsnamn (modellen)
    model = _src(PROJECT_DIR / "ui" / "invoice_table_model.py")
    assert "CheckStateRole" in model
    assert 'tr("invoices.export_check_accessible")' in model
    assert "set_marked_export_ids" in model
    # Markera/avmarkera-knappar + live-summering
    assert "self._btn_mark_shown.clicked.connect(self._mark_all_shown)" in view
    assert "self._btn_clear_marked.clicked.connect(" in view
    assert "self._lbl_marked_inv" in view
    # Räknaren n/10 i summeringsrubriken (besked 26)
    assert '"invoices.marked_cap_count"' in view
    assert "n=len(selected)," in view
    assert "cap=EXPORT_MARK_LIMIT," in view
    # Markeringen styr exporten (ej alla)
    assert "in self._marked_export_ids" in view
    assert "def _get_selected_exportable" in view


def test_marked_cap_count_i18n_sv_en():
    import importlib

    i18n = importlib.import_module("ui.i18n")
    entry = i18n._STRINGS["invoices.marked_cap_count"]
    assert "{n} av {cap}" in entry["sv"]
    assert "{n} of {cap}" in entry["en"]
