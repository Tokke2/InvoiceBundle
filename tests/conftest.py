"""Shared test helpers for behavior that is unrelated to filesystem timing."""
from __future__ import annotations

import sys
import types

import pytest


_WATCH_TEST_MODULES = {
    "test_watch_folders",
    "test_invoice_payment_details",
    "test_match_ask_wheel",
    "test_multipage_confirm_learn",
}


def _ensure_qt_importable() -> None:
    """Falsa PySide6 endast när den verkliga inte kan importeras.

    CI har PySide6 + libGL — då görs ingenting. I sandboxar utan
    libGL.so.1 (eller utan PySide6) laddas Qt-moduler med stubbar så
    Qt-logiktester kan köras; tester som behöver riktiga widgets
    failar som förväntat på falska attribut.
    """
    try:
        import PySide6.QtCore  # noqa: F401
        import PySide6.QtGui  # noqa: F401
        import PySide6.QtWidgets  # noqa: F401
        return
    except Exception:
        pass

    class _FakeAttr:
        def __init__(self, n: str) -> None:
            self._n = n

        def __getattr__(self, a: str) -> "_FakeAttr":
            return _FakeAttr(f"{self._n}.{a}")

        def __call__(self, *a, **k) -> "_FakeAttr":
            return _FakeAttr(f"{self._n}()")

        def __int__(self) -> int:
            return 256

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

        def _getattr(self, attr: str):
            # Instanser av fake-klasser accepterar alla attribute-anrop
            # (t.ex. action.setCheckable(True)) genom en dynamisk stub.
            return _FakeAttr(f"{name}.{attr}")

        return _FakeMeta(
            name, (object,), {"__init__": _init, "__getattr__": _getattr}
        )

    class _FakeModule(types.ModuleType):
        def __getattr__(self, name: str):
            if name.startswith("__"):
                raise AttributeError(name)
            return _fake_class(name)

    pkg = "PySide6"
    for sub in (
        "", ".QtWidgets", ".QtCore", ".QtGui", ".QtSvg",
        ".QtPrintSupport", ".QtNetwork", ".QtWebEngineWidgets",
    ):
        sys.modules.setdefault(f"{pkg}{sub}", _FakeModule(f"{pkg}{sub}"))


_ensure_qt_importable()


@pytest.fixture(autouse=True)
def _skip_watch_quiet_wait_in_unrelated_tests(monkeypatch, request):
    """Keep existing invoice-parsing tests deterministic and fast.

    The dedicated stability test opts back into a nonzero quiet interval.
    """
    module_name = request.module.__name__.rsplit(".", 1)[-1]
    if module_name not in _WATCH_TEST_MODULES:
        return
    try:
        import ui.watch_folders as watch_folders
    except (ImportError, OSError):
        return
    monkeypatch.setattr(watch_folders, "FILE_STABILITY_SECONDS", 0.0)
