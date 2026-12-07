# -*- coding: utf-8 -*-
"""Avancerat tray-visningsspår (beskod 69).

Användarloggen (2026-12-07) visar problemet: TRAY_CLICK (Trigger) →
WINDOW_ACTIVATE men ibland direkt WINDOW_DEACTIVATE igen — fönstret
blir aktivt en bråkdel och skallet återtar förgrunden, eller Windows
nekar SetForegroundWindow helt (förgrundslåset). Qt-loggen ser
"aktiverat" men användaren ser inget fönster.

Nu låser testerna:
  • _bring_to_front loggar VILKEN väg som tog (återställ minimerat /
    visa gömt / redan synligt) + hela tillståndsdiagnosen;
  • uppskjutet ANDRAFÖRSÖK (120 ms) + EFTERSYN (400 ms) rapporterar
    slutläget — TRAY_SHOW_VERIFY (ok) eller TRAY_SHOW_FAILED (varning
    med diagnos = svaret på «varför syns inte fönstret»);
  • Windows-förgrundstvång (Alt + SetForegroundWindow) finns som
    sista utväg i andraförsöket, guardat till win32 och avstängt
    under test via _tray_disable_windows_force;
  • alla nya vägar kraschar aldrig — try/except med spår.

Offscreen-Qt: körs i CI:s «Autostart and tray UI»-jobb; i sandboxen
utan PySide6 hoppas filen över av det etablerade grep-filtret.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_DIR = Path(__file__).resolve().parent.parent
for _d in (
    str(PROJECT_DIR),
    str(PROJECT_DIR / "ui"),
    str(PROJECT_DIR / "plugins"),
):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import pytest  # noqa: E402

MAIN = PROJECT_DIR / "ui" / "main_window.py"


class _Tray:
    def __init__(self, visible: bool) -> None:
        self._visible = bool(visible)

    def isVisible(self):  # noqa: N802  (Qt-konvention)
        return self._visible


class _Settings:
    def __init__(self, data=None):
        self.data = dict(data or {})

    def get(self, key, default=None):
        return self.data.get(key, default)


class Capture:
    """Fångar _trace-utgången (alog-anrop) i testet."""

    def __init__(self) -> None:
        self.records: list[tuple] = []

    def __call__(self, action, msg, level=20, logger="", **ctx):
        self.records.append((action, msg, level, dict(ctx)))


@pytest.fixture()
def cap(monkeypatch):
    c = Capture()
    import ui.main_window as mw

    monkeypatch.setattr(mw, "_get_alog", lambda: c)
    return c


def _qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _make_window(cap: Capture):
    """Riktig MainWindow-kod (utan full __init__) med trace-fångst
    och avstängt Windows-tvång (inget OS-API i tester)."""
    _qapp()
    from PySide6.QtWidgets import QMainWindow

    from ui.main_window import MainWindow

    class _Win(MainWindow):
        def __init__(self):
            QMainWindow.__init__(self)
            self._settings = _Settings()
            self._dark = False
            self.tray = _Tray(True)
            self._tray_disable_windows_force = True

        def _force_windows_foreground(self):  # stubbas i mocka tester
            return False

    w = _Win()
    return w


# ── Funktionellt: visning + vägspår ──────────────────────────────────


def test_diag_reports_state(cap):
    _qapp()
    from PySide6.QtWidgets import QMainWindow

    from ui.main_window import MainWindow

    class _Win(MainWindow):
        def __init__(self):
            QMainWindow.__init__(self)
            self._settings = _Settings()
            self.tray = _Tray(True)

    w = _Win()
    d = w._window_diag()
    for key in ("minimized", "maximized", "visible", "active",
                "state", "geom", "screen", "tray"):
        assert key in d, key
    assert d["visible"] is False
    assert d["tray"] is True
    w.show()
    d2 = w._window_diag()
    assert d2["visible"] is True


def test_bring_to_front_shows_hidden_and_traces(cap):
    w = _make_window(cap)
    w.hide()
    w._bring_to_front()
    assert w.isVisible()
    actions = [r[0] for r in cap.records]
    assert "TRAY_SHOW" in actions
    msgs = [r[1] for r in cap.records if r[0] == "TRAY_SHOW"]
    assert any("Visade gömt fönster" in m for m in msgs)


def test_bring_to_front_restores_minimized_and_traces(cap):
    w = _make_window(cap)
    w.show()
    w.showMinimized()
    assert w.isMinimized()
    w._bring_to_front()
    assert not w.isMinimized()
    assert w.isVisible()
    msgs = [r[1] for r in cap.records if r[0] == "TRAY_SHOW"]
    assert any("Återställde minimerat fönster" in m for m in msgs)


def test_timers_fire_and_report_final_state(cap):
    """singleShot(120/400) får verkligen köras i händelseloopen —
    slutläget rapporteras alltid (VERIFY ok eller FAILED-varning)."""
    from PySide6.QtTest import QTest

    w = _make_window(cap)
    w._bring_to_front()
    QTest.qWait(500)
    actions = [r[0] for r in cap.records]
    assert (
        "TRAY_SHOW_VERIFY" in actions or "TRAY_SHOW_FAILED" in actions
    ), actions


def test_verify_semantics(cap):
    """Synlig + aktiv → VERIFY. Annars FAILED med förklarande text:
    syns men fokus nekades (förgrundslås) respektive inte syns."""
    w = _make_window(cap)

    w._window_diag = lambda: {
        "visible": True, "active": True, "minimized": False,
    }
    w._tray_front_verify()
    assert any(
        a == "TRAY_SHOW_VERIFY" and "synligt och aktivt" in m
        for a, m, *_ in cap.records
    )

    cap.records.clear()
    w._window_diag = lambda: {
        "visible": True, "active": False, "minimized": False,
    }
    w._tray_front_verify()
    failed = [(a, m) for a, m, *_ in cap.records if a == "TRAY_SHOW_FAILED"]
    assert failed and "fokus nekades" in failed[0][1]

    cap.records.clear()
    w._window_diag = lambda: {
        "visible": False, "active": False, "minimized": False,
    }
    w._tray_front_verify()
    failed = [(a, m) for a, m, *_ in cap.records if a == "TRAY_SHOW_FAILED"]
    assert failed and "INTE synligt" in failed[0][1]


def test_retry_skips_when_already_active(cap):
    w = _make_window(cap)
    w.isActiveWindow = lambda: True
    w._tray_front_retry()
    assert cap.records == []  # aktiv → inget spår, inga omförsök


def test_retry_when_focus_denied(cap):
    w = _make_window(cap)
    w.isActiveWindow = lambda: False
    w._tray_front_retry()
    actions = [r[0] for r in cap.records]
    assert "TRAY_SHOW_RETRY" in actions


# ── Windows-förgrundstvånget: guardat, avstängt i tester ─────────────


def test_force_is_noop_off_windows(monkeypatch):
    _qapp()
    from PySide6.QtWidgets import QMainWindow

    from ui.main_window import MainWindow

    monkeypatch.setattr(sys, "platform", "linux")

    class _Win(MainWindow):
        def __init__(self):
            QMainWindow.__init__(self)

    w = _Win()
    assert w._force_windows_foreground() is False


def test_force_disabled_flag_stops_windows_call():
    """Under test är tvånget avstängt — inga OS-tangenthändelser."""
    _qapp()
    from PySide6.QtWidgets import QMainWindow

    from ui.main_window import MainWindow

    class _Win(MainWindow):
        def __init__(self):
            QMainWindow.__init__(self)
            self._tray_disable_windows_force = True

    w = _Win()
    assert w._force_windows_foreground() is False


def test_real_force_path_is_w32_only_and_gated():
    """Text-lås: riktigt tvång bara på win32, använder Alt-släppet +
    SetForegroundWindow, och andraförsöket använder det."""
    t = MAIN.read_text(encoding="utf-8")
    force = t[t.index("def _force_windows_foreground"):t.index(
        "def _tray_front_retry"
    )]
    assert 'sys.platform != "win32"' in force
    assert "keybd_event(0x12, 0, 0, 0)" in force
    assert "keybd_event(0x12, 0, 0x02, 0)" in force
    assert "SetForegroundWindow(hwnd)" in force
    assert "_tray_disable_windows_force" in t
    retry = t[t.index("def _tray_front_retry"):t.index(
        "def _tray_front_verify"
    )]
    assert "_force_windows_foreground()" in retry


# ── Lås: gamla garantier består ──────────────────────────────────────


def test_bring_to_front_still_uses_screen_guard_and_activation():
    """Beskod 53/54/58-garantierna: skärmvakten + raise + activate
    står kvar i _bring_to_front."""
    t = MAIN.read_text(encoding="utf-8")
    b = t[t.index("def _bring_to_front"):t.index(
        "def _force_windows_foreground"
    )]
    assert "ensure_window_on_screen(self)" in b
    assert "self.raise_()" in b
    assert "self.activateWindow()" in b
    assert "showMaximized()" in b and "showNormal()" in b


def test_tray_click_fallback_untouched():
    """(beskod 54) Klicket får aldrig vara dödsilent — den raka
    fallbacken (show + raise + activate) står kvar."""
    t = MAIN.read_text(encoding="utf-8")
    act = t[t.index("def _tray_activated"):t.index("def _bring_to_front")]
    assert "Trigger" in act and "DoubleClick" in act
    assert "self.show()" in act and "self.activateWindow()" in act


def test_trace_never_raises():
    """Loggning får ALDRIG krascha appen — trasig alog fångas."""
    import ui.main_window as mw

    def _boom(*a, **k):
        raise RuntimeError("kall ogiltig")

    old = mw._get_alog
    mw._get_alog = lambda: _boom
    try:
        mw._trace("TRAY_TEST", "ska fångas", err="x")
    finally:
        mw._get_alog = old


def test_modules_compile():
    compile(MAIN.read_text(encoding="utf-8"), str(MAIN), "exec")
