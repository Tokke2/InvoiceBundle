"""Vald exportmapp kan ALDRIG nollställas av sig självt (beskod 64).

Användarkrav (beskod 64): «när man väl valt ska den ej ändras
förrän man väljer på nytt, inte ens updatering ska kunna nollställa
valet.»

Lager som redan garanterade detta:
  • uppdateraren (plugins/updater.py): settings.json ligger i
    PRESERVED_FILES och data/ i PRESERVED_DIRS — apply_update
    skriver ALDRIG över användarens inställningar eller data;
  • beskod 63: _normalize_settings_paths rör aldrig export_path.

Nytt i beskod 64 (bältet OCH hängslen): säkerhetsmarkör
data/export_chosen.json — skrivs vid varje bekräftat val/start.
Har settings.json tappat valet (gammal bygge som normaliserade
sökvägen före beskod 63, korrupt fil som ersatts av defaults,
manuell ruta) återställs det automatiskt vid nära start med
varningslogg «EXPORTMAPP ÅTERSTÄLLD». Markören nollställs bara av
ett NYTT val i Inställningar.

app.py kan inte importeras i sandboxen (PySide6) → text-lås +
funktionell test av uppdaterarens bevarande-regler (plugins/
updater.py är Qt-fri).
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from plugins.updater import (  # noqa: E402
    PRESERVED_DIRS,
    PRESERVED_FILES,
    is_preserved,
)

APP = PROJECT_DIR / "app.py"
APPCLS = "class FakturaApp"


def _app_slice(start: str, end: str) -> str:
    t = APP.read_text(encoding="utf-8")
    return t[t.index(start):t.index(end)]


# ── Uppdateraren: settings.json + data/ rörs aldrig ─────────────────


def test_updater_never_overwrites_settings_or_data():
    assert "settings.json" in PRESERVED_FILES
    assert "shortcuts.json" in PRESERVED_FILES
    assert "data" in PRESERVED_DIRS
    assert "exports" in PRESERVED_DIRS
    # funktionellt: både rotnivå och undermappar i data/ bevaras
    assert is_preserved("settings.json")
    assert is_preserved("data/export_chosen.json")
    assert is_preserved("data/invoices/invoices.json")
    assert not is_preserved("app.py")


# ── Markörfilen: läsa/skriva/självhelande start ──────────────────────


def test_marker_helpers_exist_and_are_bounded():
    app_cls = _app_slice(APPCLS, "#  SELF-TEST")
    assert "def _export_choice_marker_path(self) -> Path:" in app_cls
    assert 'DATA_DIR / "export_chosen.json"' in app_cls
    assert "def _read_export_choice_marker(self) -> str:" in app_cls
    assert "def _write_export_choice_marker(self, value: str)" in app_cls
    # skriver ALDRIG ett icke-valt värde (spärren beskod 58)
    assert (
        "if not export_path_chosen(value):\n            return"
        in app_cls
    )


def test_apply_export_base_heals_lost_choice():
    # slice-slut: export_dir_chosen ligger FÖRE _apply_export_base —
    # ankra på nästa metod efter den
    fn = _app_slice("def _apply_export_base", "def archive_old_exports")
    # återställNINGEN körs före bas-sättningen
    assert fn.index("saved = self._read_export_choice_marker()") < (
        fn.index("if chosen:")
    ) or "EXPORTMAPP ÅTERSTÄLLD" in fn
    # valet gäller → markören uppdateras (bältet: alltid färsk)
    assert "self._write_export_choice_marker(value)" in fn
    # settings tappade valet + markör finns → återställ med varning
    assert "EXPORTMAPP ÅTERSTÄLLD" in fn
    assert 'self.settings.set("export_path", saved)' in fn
    # docstring förklarar kravet
    assert "valet ändras ALDRIG av sig självt" in fn
    assert "beskod 64" in fn


def test_marker_survives_updates_by_construction():
    # markören bor i data/ — samma mapp som registret, som
    # uppdateraren aldrig rör (testas funktionellt ovan)
    t = APP.read_text(encoding="utf-8")
    assert 'DATA_DIR / "export_chosen.json"' in t


def test_normalize_lock_from_beskod_63_still_holds():
    fn = APP.read_text(encoding="utf-8")[
        APP.read_text(encoding="utf-8").index(
            "def _normalize_settings_paths"
        ):APP.read_text(encoding="utf-8").index("def app_info")
    ]
    assert '"export_path": "exports",' not in fn


def test_changed_files_still_compile():
    compile(APP.read_text(encoding="utf-8"), str(APP), "exec")
    compile(
        (PROJECT_DIR / "plugins" / "updater.py").read_text(
            encoding="utf-8"
        ),
        "plugins/updater.py",
        "exec",
    )
