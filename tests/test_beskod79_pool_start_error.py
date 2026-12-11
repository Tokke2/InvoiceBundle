# -*- coding: utf-8 -*-
"""Skanningspoolens startfel levereras utan NameError (beskod 79).

Användaren svarade «ja» till att fixa den definierade buggen i
bevakningen (pyflakes: undefined name 'exc'): i _submit_analysis
refererade singleShot-lambdan except-aliaset ``exc`` — och Python
RADERAR ett except-alias när blocket slutar (PEP 3118/3134-semantik;
«the exception is deleted when the except block ends»). Lambdan körs
via QTimer.singleShot(0, …) LÅNGT EFTER blocket → NameError i stället
för att felet levererades till _drive_scan. Eftersom watchdog redan
stoppats hängde skanningen som «körande» för evigt (sällsynt väg:
trådpoolen vägrar starta, t.ex. vid avstängning).

Fix: felobjektet byggs INUTI blocket till en vanlig lokal variabel;
lambdan stänger över den (vanliga lokaler lever vidare i closuren).

Tester kör RIKTIG WatchManager-metodkod med fejk-Qt (samma mönster
som tests/test_beskod78_stuck_uncertain.py).
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
for _d in (str(PROJECT_DIR), str(PROJECT_DIR / "plugins")):
    if _d not in sys.path:
        sys.path.insert(0, _d)


class _FakeAttr:
    def __init__(self, n: str) -> None:
        self._n = n

    def __getattr__(self, a: str) -> "_FakeAttr":
        return _FakeAttr(f"{self._n}.{a}")

    def __call__(self, *a, **k) -> "_FakeAttr":
        return _FakeAttr(f"{self._n}()")

    def __eq__(self, o: object) -> bool:
        return getattr(o, "_n", None) == self._n

    def __hash__(self) -> int:
        return hash(self._n)


class _FakeMeta(type):
    def __getattr__(cls, name: str) -> _FakeAttr:
        return _FakeAttr(name)


def _fake_class(name: str) -> type:
    def _init(self, *a, **k) -> None:
        pass

    return _FakeMeta(name, (object,), {"__init__": _init})


class _FakeModule(types.ModuleType):
    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        return _fake_class(name)


@pytest.fixture()
def watch_mod(monkeypatch):
    pkg = "Py" + "Side6"
    subs = ("Qt" + "Widgets", "Qt" + "Core", "Qt" + "Gui")
    monkeypatch.setitem(sys.modules, pkg, _FakeModule(pkg))
    for sub in subs:
        monkeypatch.setitem(sys.modules, f"{pkg}.{sub}", _FakeModule(pkg))
    for stale in ("ui", "ui.watch_folders"):
        monkeypatch.delitem(sys.modules, stale, raising=False)
    import ui.watch_folders as wf
    # _AnalyzeFileTask.__init__ anropar QRunnable.setAutoDelete —
    # fejk-basklassen behöver metoden (annars AttributeError i
    # _submit_analysis innan felvägen nås).
    monkeypatch.setattr(
        wf.QRunnable, "setAutoDelete", lambda self, auto: None,
        raising=False,
    )
    return wf


class _BrokenPool:
    """Trådpool som vägrar starta (den sällsynta felvägen)."""

    def __init__(self) -> None:
        self.tasks: list[object] = []

    def start(self, task) -> None:
        self.tasks.append(task)
        raise RuntimeError("pool is shutting down")


class _WatchdogStub:
    def __init__(self) -> None:
        self.stopped = 0

    def stop(self) -> None:
        self.stopped += 1


def _bare_submit_view(watch_mod, monkeypatch):
    """Riktig WatchManager-instans med bara de fält
    _submit_analysis rör."""
    wm = object.__new__(watch_mod.WatchManager)
    wm._scan_token = 0
    wm._scan_pending_token = 0
    wm._scan_context = {}
    wm._analysis_signals = object()
    wm._arm_scan_watchdog = lambda: None
    wm._watchdog = _WatchdogStub()
    wm._scan_pool = _BrokenPool()
    driven: list[tuple] = []
    wm._drive_scan = lambda *a, **k: driven.append(a)
    # singleShot: fånga callbacken i stället för att köra den direkt —
    # exakt vad som gör buggen (callbacken körs SENARE).
    captured: dict = {}
    monkeypatch.setattr(
        watch_mod.QTimer, "singleShot",
        staticmethod(lambda ms, fn: captured.setdefault("fn", fn)),
    )
    return wm, driven, captured


def test_pool_start_failure_delivers_error_without_nameerror(
    watch_mod, monkeypatch,
):
    """Trådpoolen vägrar starta → felet (RuntimeError) MÅSTE nå
    _drive_scan när callbacken anropas efteråt. Gammal kod: NameError
    (except-aliaset raderat) → skanningen hängde (watchdog stoppad)."""
    wm, driven, captured = _bare_submit_view(watch_mod, monkeypatch)
    wm._submit_analysis({"path": "Z:/PDF/Fakturor/inv.pdf", "entry": {}})
    # Vaktläget: token nollställs, watchdog stoppas, inget fel ÄN.
    assert wm._scan_pending_token == 0
    assert wm._watchdog.stopped == 1
    assert driven == []
    callback = captured.get("fn")
    assert callback is not None
    # Callbacken körs EFTER except-blocket (det är just det läget som
    # kraschade med NameError förut):
    callback()
    assert len(driven) == 1
    send_value, throw_exc = driven[0][0], driven[0][1]
    assert send_value is None
    assert isinstance(throw_exc, RuntimeError)
    assert "tolkningen kunde inte startas" in str(throw_exc)
    assert "pool is shutting down" in str(throw_exc)


def test_submit_analysis_counts_token_and_arms_watchdog(
    watch_mod, monkeypatch,
):
    """Lyckligt startspår: token ökar, pending sätts, watchoden armas —
    fixen rör inte den normala vägen."""
    wm, driven, captured = _bare_submit_view(watch_mod, monkeypatch)

    class _GoodPool:
        def __init__(self) -> None:
            self.started: list[object] = []

        def start(self, task) -> None:
            self.started.append(task)

    wm._scan_pool = _GoodPool()
    armed: list[bool] = []
    wm._arm_scan_watchdog = lambda: armed.append(True)
    before = wm._scan_token
    wm._submit_analysis({"path": "x.pdf", "entry": {}})
    assert wm._scan_token == before + 1
    assert wm._scan_pending_token == wm._scan_token
    assert armed == [True]
    assert len(wm._scan_pool.started) == 1
    assert captured == {} and driven == []  # inget fel, ingen callback


def test_no_except_alias_referenced_from_later_callback(watch_mod):
    """Text-lås: lambdan i _submit_analysis stänger aldrig över
    except-aliaset — felobjektet byggs till en vanlig lokal."""
    import ast
    source = Path(watch_mod.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    checked: list[ast.Lambda] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        if node.name != "_submit_analysis":
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Lambda):
                checked.append(sub)
        # Aliaset är raderat efter blocket: lambdan får inte referera
        # till ett except-alias inuti funktionen.
        except_aliases = set()
        for sub in ast.walk(node):
            if isinstance(sub, ast.ExceptHandler) and isinstance(
                sub.name, str
            ):
                except_aliases.add(sub.name)
        assert except_aliases == {"exc"}
        for lam in checked:
            names = {
                n.id for n in ast.walk(lam)
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
            }
            assert not (names & except_aliases), (
                "lambdan refererar except-alias som Python redan raderat"
            )
    assert checked  # lambdan finns och kontrollerades
