"""Insyn: mallvarianter syns i mall-editorn (beskod 49).

Användarfråga: "varför sparar den ej mallar för flera olika sidor?"
Samma leverantör KAN ha flera mallvarianter (olika layouter — upp
till 15, auto-val per faktura via select_supplier_template), men
editorn visade bara logotypvarianter ("Sparade logotypvariant(er):
2") — fältvarianter var osynliga, så en sparad andra layout kändes
som att den "inte sparades". Nu: titeln visar antalet (>= 2) och
sparstatusen bekräftar antal varianter efter varje sparning.

Qt-filer kan inte importeras i sandboxen (ingen libGL/PySide) →
kontraktet låses med text-lås + kompilering enligt etablerat mönster.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

VIEW = PROJECT_DIR / "ui" / "scan_import_view.py"
I18N = PROJECT_DIR / "ui" / "i18n.py"
PLUGIN = PROJECT_DIR / "plugins" / "scan_import.py"


def _src(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_dialog_title_shows_variant_count():
    t = _src(VIEW)
    assert "self._existing_variant_count = len(existing_variants)" in t
    assert "if self._existing_variant_count >= 2:" in t
    assert 'tr(\n                "tmpl.title_variants"' in t


def test_save_status_confirms_variants():
    t = _src(VIEW)
    assert "supplier, saved_entry, _ = si.store_supplier_template(" in t
    assert "variants_now = (\n                si.template_variants(saved_entry)" in t
    assert '"tmpl.variants_status",' in t
    # bekräftelsen kommer före noten (status bygs i ordning)
    i_var = t.index("tmpl.variants_status")
    i_note = t.index('if note:\n            status += "  ·  " + note')
    assert i_var < i_note


def test_i18n_keys_sv_en():
    t = _src(I18N)
    assert '"tmpl.title_variants":' in t
    assert "({n} mallvarianter)" in t
    assert "({n} template variants)" in t
    assert '"tmpl.variants_status":' in t
    # avsyncat max-värde: 15 är den låsta gränsen
    assert "max 15" in t


def test_plugin_supports_15_variants():
    """(befintligt beskod 22/23-beteende) max 15 varianter per
    leverantör; nya olika layouter läggs som varianter."""
    t = _src(PLUGIN)
    assert "MAX_TEMPLATES_PER_SUPPLIER = 15" in t
    assert "def template_variants(" in t
    assert "variants.append(new_variant)" in t


def test_changed_files_still_compile():
    for path in (VIEW, I18N, PLUGIN):
        compile(_src(path), str(path), "exec")
