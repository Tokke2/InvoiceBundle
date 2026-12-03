"""Tray-ikonen svarar på klick — menyn lever (beskod 54).

Användaren: "systray svarar ej höger/vänsterklick". Rotorsak:
_build_tray_menu skapade QMenu() UTAN parent — PySide6:s GC kunde
förstöra menyn efter att funktionen returnerat (setContextMenu tar
inte ägarskap) → högerklick dött. Nu: QMenu(self) + Python-referens
(self._tray_menu) + klick-vakt i _tray_activated (aldrig dödsilent;
fallback visar fönstret rakt av).

ui/main_window är Qt-bunden (kan inte importeras i sandboxen) →
kontraktet låses med text-lås + kompilering enligt etablerat mönster.
"""

from __future__ import annotations

from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent

MAIN = PROJECT_DIR / "ui" / "main_window.py"


def _src() -> str:
    return MAIN.read_text(encoding="utf-8")


def test_tray_menu_is_parented_and_kept_alive():
    t = _src()
    build = t[t.index("def _build_tray_menu"):t.index(
        "def _tray_check_updates"
    )]
    assert "m = QMenu(self)" in build
    assert "self._tray_menu = m" in build
    assert "QMenu()" not in build
    assert "GC-vakt" in build


def test_both_setcontextmenu_sites_use_the_builder():
    """Menyn byggs ALLTID via _build_tray_menu (sparar referensen)
    — både vid tray-uppsättning och vid språkbyte."""
    t = _src()
    assert t.count("setContextMenu(self._build_tray_menu())") >= 2
    assert "QMenu(" in t


def test_tray_click_never_dead_silent():
    t = _src()
    act = t[t.index("def _tray_activated"):t.index(
        "def _bring_to_front"
    )]
    assert "Trigger" in act and "DoubleClick" in act
    assert "try:\n                self._bring_to_front()" in act
    assert "TRAY_CLICK" in act
    assert "self.show()" in act
    assert "self.activateWindow()" in act


def test_activated_is_connected_at_creation():
    t = _src()
    # kopplas exakt en gång — vid skapandet (if tray is None-vägen)
    assert t.count("tray.activated.connect(self._tray_activated)") == 1


def test_changed_files_still_compile():
    compile(_src(), str(MAIN), "exec")
