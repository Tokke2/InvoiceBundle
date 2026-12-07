# -*- coding: utf-8 -*-
"""Qt-fri FUNKTIONELL exekvering av tray-visningsspåret (beskod 69).

Syster till tests/test_tray_show_trace.py (offscreen-Qt, körs i CI):
denna fil EXEKVERAR de RIKTIGA metoderna ur ui/main_window.py
(ast-extraherade ur MainWindow, exakt som produktionen kör dem) mot
en fejkfönster-yta — samma mönster som test_beslut68_functional_move.

Verifieras här, utan Qt:
  • _bring_to_front väljer RÄTT väg (återställ minimerat / visa gömt
    / redan synligt), anropar skärmvakten + raise + activate och
    schemalägger andraförsök (120 ms) + eftersyn (400 ms);
  • eftersynens SEMANTIK: synlig+aktiv → TRAY_SHOW_VERIFY, syns men
    inaktiv → TRAY_SHOW_FAILED «fokus nekades (förgrundslås)»,
    inte synlig → TRAY_SHOW_FAILED «INTE synligt»;
  • andraförsöket hoppar när fönstret redan är aktivt, försöker
    igen + Windows-tvång när det inte är det;
  • Windows-tvånget är guardat till win32 (ingen OS-kod här);
  • _trace kraschar ALDRIG även när alog felar;
  • _window_diag rapporterar alla tillståndsnycklar.
"""

from __future__ import annotations

import ast
import logging
import sys
import types
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

MAIN = PROJECT_DIR / "ui" / "main_window.py"

METHODS = (
    "_window_diag", "_bring_to_front", "_force_windows_foreground",
    "_tray_front_retry", "_tray_front_verify",
)


def _extract():
    """Plockar de riktiga metoderna ur MainWindow (ast) + hjälparna
    _trace/_get_alog på modulnivå."""
    src = MAIN.read_text(encoding="utf-8")
    tree = ast.parse(src)
    out: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "MainWindow":
            for item in node.body:
                if isinstance(
                    item, (ast.FunctionDef, ast.AsyncFunctionDef)
                ) and item.name in METHODS:
                    out[item.name] = ast.get_source_segment(src, item)
        if isinstance(node, ast.Module):
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name in (
                    "_trace", "_get_alog",
                ):
                    out[item.name] = ast.get_source_segment(src, item)
    missing = [m for m in (*METHODS, "_trace", "_get_alog") if m not in out]
    assert not missing, f"saknas i main_window.py: {missing}"
    return out


def _build_ns(records: list):
    """Namespace med de globaler metoderna refererar — fejk-QTimer
    spelar in singleShot-anrop så testet kan köra dem själv."""

    class _FakeQTimer:
        @staticmethod
        def singleShot(ms, cb):
            records.append(("timer", int(ms), cb))

    def _fake_ensure(window):
        return False  # skärmvakten: inget att flytta

    ns: dict = {
        "QTimer": _FakeQTimer,
        "ensure_window_on_screen": _fake_ensure,
        "sys": sys,
        "logging": logging,
        "Any": object,
        "log": logging.getLogger("beskod69-funktionell"),
    }

    def _capture_alog(action, msg, level=logging.INFO, logger="", **ctx):
        records.append(("log", action, msg, level, dict(ctx)))

    def _get_alog():
        return _capture_alog

    code = "\n\n".join(_extract().values())
    exec(compile(code, str(MAIN), "exec"), ns)
    # (efter exec) — den extraherade _get_alog ersätts av fångsten så
    # att _trace-loggning hamnar i testets records-lista.
    ns["_get_alog"] = lambda: _capture_alog
    return ns


class _Geom:
    """Spegla QRect-ytan (x/y/width/height är METODER i Qt)."""

    def __init__(self, x=0, y=0, w=640, h=480):
        self._x, self._y = x, y
        self._w, self._h = w, h

    def x(self):
        return self._x

    def y(self):
        return self._y

    def width(self):
        return self._w

    def height(self):
        return self._h


class _Screen:
    def name(self):
        return ":fake"


class _Tray:
    def __init__(self, visible=True):
        self._v = bool(visible)

    def isVisible(self):
        return self._v


class FakeWindow:
    """Ytan _bring_to_front-spåret läser/rör — inget Qt."""

    def __init__(self):
        self._minimized = False
        self._maximized = False
        self._visible = False
        self._active = False
        self.calls: list[str] = []
        self.tray = _Tray(True)
        self._startup_hide_guard_active = True
        self._startup_minimized_to_taskbar = True
        self._tray_disable_windows_force = False

    # Qt-yta ────────────────────────────────────────────────────────
    def isMinimized(self):
        return self._minimized

    def isMaximized(self):
        return self._maximized

    def isVisible(self):
        return self._visible

    def isActiveWindow(self):
        return self._active

    def windowState(self):
        st = 0
        if self._minimized:
            st |= 0x00000001
        if self._maximized:
            st |= 0x00000002
        return st

    def geometry(self):
        return _Geom()

    def screen(self):
        return _Screen()

    def show(self):
        self._visible = True
        self._minimized = False
        self.calls.append("show")

    def showNormal(self):
        self._visible = True
        self._minimized = False
        self._maximized = False
        self.calls.append("showNormal")

    def showMaximized(self):
        self._visible = True
        self._minimized = False
        self._maximized = True
        self.calls.append("showMaximized")

    def raise_(self):
        self.calls.append("raise")

    def activateWindow(self):
        self.calls.append("activate")
        self._active = True  # simulerar att aktivering lyckas här

    # hjälp i test ──────────────────────────────────────────────────
    def actions(self, records):
        return [r[1] for r in records if r[0] == "log"]


def _make(records):
    """Riktiga metoder bundna på en FakeWindow-instans — instans-
    attributsättning (t.ex. obj._visible = True) träffar vinnet,
    exakt som i produktionen."""
    ns = _build_ns(records)
    win = FakeWindow()
    for name in METHODS:
        setattr(win, name, ns[name].__get__(win))
    return ns, win


# ── diagnos ──────────────────────────────────────────────────────────


def test_window_diag_reports_all_keys():
    records: list = []
    ns, obj = _make(records)
    d = obj._window_diag()
    for key in ("minimized", "maximized", "visible", "active", "state",
                "geom", "screen", "tray"):
        assert key in d, key
    assert d["visible"] is False and d["active"] is False
    assert d["tray"] is True
    assert d["screen"] == ":fake"


# ── _bring_to_front: vägar + spår + schemaläggning ───────────────────


def test_bring_to_front_shows_hidden_and_traces():
    records: list = []
    ns, obj = _make(records)
    obj._bring_to_front()
    assert obj.isVisible()
    assert "show" in obj.calls
    msgs = [r[2] for r in records if r[0] == "log" and r[1] == "TRAY_SHOW"]
    assert any("Visade gömt fönster" in m for m in msgs)
    # skärmvakten + aktivering kördes
    assert "raise" in obj.calls and "activate" in obj.calls
    # andraförsök + eftersyn schemalagda
    timers = [e for e in records if e[0] == "timer"]
    assert sorted(e[1] for e in timers) == [120, 400]


def test_bring_to_front_restores_minimized_and_traces():
    records: list = []
    ns, obj = _make(records)
    obj._minimized = True
    obj._bring_to_front()
    assert not obj.isMinimized() and obj.isVisible()
    assert "showNormal" in obj.calls
    msgs = [r[2] for r in records if r[0] == "log" and r[1] == "TRAY_SHOW"]
    assert any("Återställde minimerat fönster" in m for m in msgs)


def test_bring_to_front_restores_maximized_as_maximized():
    records: list = []
    ns, obj = _make(records)
    obj._minimized = True
    obj._maximized = True
    obj._bring_to_front()
    assert obj._maximized and "showMaximized" in obj.calls


def test_timers_run_and_report_final_state():
    records: list = []
    ns, obj = _make(records)
    obj._bring_to_front()
    timers = [e for e in records if e[0] == "timer"]
    for e in sorted(timers, key=lambda e: e[1]):
        e[2]()  # kör uppskjutna kontroller (120 ms + 400 ms)
    actions = obj.actions(records)
    assert any(
        a.startswith("TRAY_SHOW") for a in actions
    )
    # eftersyn rapporterade slutläget (activateWindow satte _active)
    assert any(a == "TRAY_SHOW_VERIFY" for a in actions)


def test_screen_guard_failure_still_shows():
    """Skärmvakten som KASTAR får aldrig stoppa visningen."""
    records: list = []
    ns, obj = _make(records)
    ns["ensure_window_on_screen"] = lambda w: (_ for _ in ()).throw(
        RuntimeError("skärmvakten sprängdes")
    )
    obj._bring_to_front()
    assert obj.isVisible()
    assert any(a == "TRAY_SHOW" for a in obj.actions(records))


# ── eftersynens semantik ─────────────────────────────────────────────


def test_verify_ok_when_visible_and_active():
    records: list = []
    ns, obj = _make(records)
    obj._visible = obj._active = True
    obj._tray_front_verify()
    ok = [r for r in records if r[0] == "log"
          and r[1] == "TRAY_SHOW_VERIFY"]
    assert ok and "synligt och aktivt" in ok[0][2]


def test_verify_failed_visible_but_not_active():
    records: list = []
    ns, obj = _make(records)
    obj._visible = True
    obj._active = False
    obj._tray_front_verify()
    failed = [r for r in records if r[0] == "log"
              and r[1] == "TRAY_SHOW_FAILED"]
    assert failed and "fokus nekades" in failed[0][2]
    assert failed[0][3] == logging.WARNING


def test_verify_failed_not_visible():
    records: list = []
    ns, obj = _make(records)
    obj._visible = False
    obj._active = False
    obj._tray_front_verify()
    failed = [r for r in records if r[0] == "log"
              and r[1] == "TRAY_SHOW_FAILED"]
    assert failed and "INTE synligt" in failed[0][2]
    assert failed[0][3] == logging.WARNING


# ── andraförsöket ────────────────────────────────────────────────────


def test_retry_skips_when_active():
    records: list = []
    ns, obj = _make(records)
    obj._active = True
    obj._tray_front_retry()
    assert records == []  # redan aktivt → ingenting


def test_retry_when_focus_denied():
    records: list = []
    ns, obj = _make(records)
    obj._active = False
    obj._tray_front_retry()
    assert "raise" in obj.calls and "activate" in obj.calls
    retries = [r for r in records if r[0] == "log"
               and r[1] == "TRAY_SHOW_RETRY"]
    assert retries  # spårat


def test_force_is_noop_off_windows():
    """På icke-Windows är tvånget en ren no-op (ingen OS-kod körs)."""
    records: list = []
    ns, obj = _make(records)
    assert sys.platform != "win32"
    assert obj._force_windows_foreground() is False


def test_force_gated_to_win32_in_source():
    """Text-lås: riktigt tvång bara på win32 + Alt-släppet + API:et,
    och andraförsöket använder det."""
    src = MAIN.read_text(encoding="utf-8")
    force = src[src.index("def _force_windows_foreground"):src.index(
        "def _tray_front_retry"
    )]
    assert 'sys.platform != "win32"' in force
    assert "keybd_event(0x12, 0, 0, 0)" in force
    assert "keybd_event(0x12, 0, 0x02, 0)" in force
    assert "SetForegroundWindow(hwnd)" in force
    retry = src[src.index("def _tray_front_retry"):src.index(
        "def _tray_front_verify"
    )]
    assert "_force_windows_foreground()" in retry
    assert "_tray_disable_windows_force" in src


# ── robusthet ────────────────────────────────────────────────────────


def test_trace_never_raises_when_alog_fails():
    records: list = []
    ns = _build_ns(records)
    captured_ns = dict(ns)

    def _boom(*a, **k):
        raise RuntimeError("ogiltig loggare")

    captured_ns["_get_alog"] = lambda: _boom
    code = "\n\n".join(_extract().values())
    exec(compile(code, str(MAIN), "exec"), captured_ns)
    captured_ns["_trace"]("TRAY_TEST", "ska fångas", err="x")  # kastar ej


def test_trace_falls_back_to_plain_log_without_alog():
    records: list = []
    ns = _build_ns(records)
    ns["_get_alog"] = lambda: None
    ns["log"] = types.SimpleNamespace(
        log=lambda level, *a, **k: records.append(("plain", a))
    )
    code = "\n\n".join(_extract().values())
    exec(compile(code, str(MAIN), "exec"), ns)
    ns["_trace"]("TRAY_FALLBACK", "fallback funkar", err=1)
    assert records and records[0][0] == "plain"


def test_old_guarantees_still_stand():
    """(beskod 53/54/58) Skärmvakt + raise + activate + den raka
    fallbacken i _tray_activated står kvar."""
    src = MAIN.read_text(encoding="utf-8")
    b = src[src.index("def _bring_to_front"):src.index(
        "def _force_windows_foreground"
    )]
    assert "ensure_window_on_screen(self)" in b
    assert "self.raise_()" in b and "self.activateWindow()" in b
    assert "showMaximized()" in b and "showNormal()" in b
    act = src[src.index("def _tray_activated"):src.index(
        "def _bring_to_front"
    )]
    assert "Trigger" in act and "DoubleClick" in act
    assert "self.show()" in act and "self.activateWindow()" in act


def test_main_window_compiles():
    compile(MAIN.read_text(encoding="utf-8"), str(MAIN), "exec")
