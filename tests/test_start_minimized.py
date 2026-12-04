# -*- coding: utf-8 -*-
"""Startläge (beskod 53): manuell start visar fönstret DIREKT;
autostart/omstart (--minimized) minimeras i systemfältet."""
from __future__ import annotations

import os
import sys
import types
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
PROJECT_DIR = Path(__file__).resolve().parent.parent
for _d in (str(PROJECT_DIR), str(PROJECT_DIR / "ui"),
           str(PROJECT_DIR / "plugins")):
    if _d not in sys.path:
        sys.path.insert(0, _d)


class _Tray:
    def __init__(self):
        self.messages = []

    def showMessage(self, *args):  # noqa: N802
        self.messages.append(args)

    def isVisible(self):  # noqa: N802
        return True


class _Window:
    def __init__(self, tray=True):
        self.calls: list[str] = []
        if tray:
            self.tray = _Tray()

    def hide(self):
        self.calls.append("hide")

    def show(self):
        self.calls.append("show")

    def showNormal(self):  # noqa: N802
        self.calls.append("showNormal")

    def raise_(self):
        self.calls.append("raise")

    def activateWindow(self):  # noqa: N802
        self.calls.append("activate")


class _Core:
    def __init__(self, start_minimized=True):
        # False deliberately simulates a legacy user settings.json.
        self.settings = {"start_minimized": start_minimized}


def _install_qt_stub(monkeypatch, tray_available=True):
    class _MessageIcon:
        Information = 1

    class _SystemTrayIcon:
        MessageIcon = _MessageIcon

        @staticmethod
        def isSystemTrayAvailable():  # noqa: N802
            return tray_available

    package = types.ModuleType("PySide6")
    package.__path__ = []
    widgets = types.ModuleType("PySide6.QtWidgets")
    widgets.QSystemTrayIcon = _SystemTrayIcon

    class _Screen:
        def availableGeometry(self):  # noqa: N802
            return None

    class _Application:
        @staticmethod
        def primaryScreen():  # noqa: N802
            return None

    widgets.QApplication = _Application
    monkeypatch.setitem(sys.modules, "PySide6", package)
    monkeypatch.setitem(sys.modules, "PySide6.QtWidgets", widgets)


def _run(monkeypatch, window, core, autostart, tray_available=True):
    _install_qt_stub(monkeypatch, tray_available)
    import main as app_main

    # Timers are irrelevant to this unit test; exercise the startup branch.
    monkeypatch.setattr(app_main, "_verify_window_hidden", lambda _w: None)
    monkeypatch.setattr(app_main, "_verify_window_visible", lambda _w: None)
    app_main._start_minimized_or_show(window, core, autostart)


def test_manual_start_shows_window_immediately(monkeypatch):
    """(beskod 53) Manuell start visar fönstret direkt — även när
    tray finns; ingen hide, ingen tray-ballong."""
    win = _Window()
    _run(monkeypatch, win, _Core(False), autostart=False)
    assert "showNormal" in win.calls
    assert "activate" in win.calls
    assert "hide" not in win.calls
    assert "show" not in win.calls  # showNormal används, inte show
    assert not getattr(win.tray, "messages", [])
    assert getattr(win, "_startup_minimized_to_taskbar", False) is False
    assert getattr(win, "_startup_hide_guard_active", False) is False


def test_manual_start_without_tray_shows_window(monkeypatch):
    win = _Window(tray=False)
    _run(monkeypatch, win, _Core(True), autostart=False,
         tray_available=False)
    assert "showNormal" in win.calls
    assert "hide" not in win.calls


def test_autostart_is_minimized_with_tray(monkeypatch):
    win = _Window()
    _run(monkeypatch, win, _Core(True), autostart=True)
    assert "hide" in win.calls
    assert "show" not in win.calls
    assert win.tray.messages


def test_no_tray_keeps_window_visible(monkeypatch):
    """(beskod 53) manuell start utan tray → showNormal direkt."""
    win = _Window()
    _run(monkeypatch, win, _Core(False), autostart=False,
         tray_available=False)
    assert "showNormal" in win.calls
    assert "hide" not in win.calls
    assert "activate" in win.calls


def test_window_without_tray_object_stays_visible(monkeypatch):
    win = _Window(tray=False)
    _run(monkeypatch, win, _Core(True), autostart=True)
    assert "show" in win.calls
    assert "hide" not in win.calls


def test_invisible_tray_keeps_window_visible(monkeypatch):
    win = _Window()
    win.tray.isVisible = lambda: False
    _run(monkeypatch, win, _Core(True), autostart=True)
    assert "show" in win.calls
    assert "hide" not in win.calls


def test_hidden_start_guard_does_not_hide_after_explicit_focus(monkeypatch):
    _install_qt_stub(monkeypatch)
    core = types.ModuleType("PySide6.QtCore")

    class _Timer:
        @staticmethod
        def singleShot(_delay, callback):  # noqa: N802
            callback()

    core.QTimer = _Timer
    monkeypatch.setitem(sys.modules, "PySide6.QtCore", core)
    import main as app_main
    monkeypatch.setattr(app_main, "_get_alog", lambda: None)

    class _FocusedWindow:
        _startup_hide_guard_active = False

        def isVisible(self):  # noqa: N802
            return True

        def hide(self):
            raise AssertionError("deliberately focused window was hidden")

    app_main._verify_window_hidden(_FocusedWindow())


def test_autostart_command_carries_minimized_flag():
    import app as app_core

    manager = app_core.AutostartManager("auto")
    assert "--minimized" in manager._app_command()
    assert manager.starts_minimized() is True


def test_main_keeps_autostart_flag_for_compatibility():
    import main as app_main

    assert app_main.AUTOSTART_LAUNCH is ("--minimized" in sys.argv)


def test_settings_cannot_disable_always_minimized_start():
    main_window = (PROJECT_DIR / "ui" / "main_window.py").read_text(
        encoding="utf-8"
    )
    i18n = (PROJECT_DIR / "ui" / "i18n.py").read_text(encoding="utf-8")
    assert "_act_start_minimized" not in main_window
    assert "_toggle_start_minimized" not in main_window
    assert '"menu.start_minimized"' not in i18n
    # (beskod 53) README beskriver startregeln: manuell start synlig
    # direkt, autostart minimerad — beskod 67: minimal README-text.
    readme = (PROJECT_DIR / "README.md").read_text(encoding="utf-8")
    assert "Manual start opens the window directly" in readme
    assert "Manuell start öppnar fönstret direkt" in readme
    assert "autostart starts minimized in the system tray" in readme
    assert "autostart börjar minimerad i systemfältet" in readme


def test_no_tray_still_minimizes_real_window_to_taskbar(monkeypatch):
    class _MinimizableWindow(_Window):
        def showMinimized(self):  # noqa: N802
            self.calls.append("showMinimized")

    for tray, tray_avail in ((True, False), (False, True), (True, True)):
        win = _MinimizableWindow(tray=tray)
        if tray and tray_avail:
            win.tray.isVisible = lambda: False
        # (beskod 53) aktivitetsfältet-gällde nu AUTOSTART: manuell
        # start visar alltid fönstret.
        _run(monkeypatch, win, _Core(False), autostart=True, tray_available=tray_avail)
        assert "showMinimized" in win.calls
        assert "hide" not in win.calls
        assert "show" not in win.calls
        assert "activate" not in win.calls
        assert getattr(win, "_startup_minimized_to_taskbar", False) is True
        assert getattr(win, "_startup_hide_guard_active", False) is True


def test_verify_window_visible_preserves_startup_minimized_state(monkeypatch):
    _install_qt_stub(monkeypatch)
    sys.modules["PySide6.QtWidgets"].QApplication = object
    core = types.ModuleType("PySide6.QtCore")

    class _Timer:
        @staticmethod
        def singleShot(_delay, callback):  # noqa: N802
            callback()

    core.QTimer = _Timer
    monkeypatch.setitem(sys.modules, "PySide6.QtCore", core)
    import main as app_main

    class _MinimizedWindow:
        _startup_minimized_to_taskbar = True
        _startup_hide_guard_active = True

        def isMinimized(self):  # noqa: N802
            return True

        def showNormal(self):  # noqa: N802
            raise AssertionError("startup-minimized window must stay minimized")

    app_main._verify_window_visible(_MinimizedWindow())

