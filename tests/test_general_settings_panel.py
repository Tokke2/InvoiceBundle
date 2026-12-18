# -*- coding: utf-8 -*-
"""Tester för Inställningar-panelens «Allmänna inställningar» (beskod 84).

Användarkrav: inställningsfliken ska visa mer information/val — de
inställningar som tidigare enbart fanns i meny/tray ska nu ha
kontroller i panelen. Dessa tester verifierar att de nya
metodhanterare (_save_numeric_settings, _save_company_settings)
sparar till settings korrekt.
"""
from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
for _d in (str(PROJECT_DIR), str(PROJECT_DIR / "ui"),
           str(PROJECT_DIR / "plugins")):
    if _d not in sys.path:
        sys.path.insert(0, _d)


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

    return _FakeMeta(name, (object,), {"__init__": _init})


class _FakeModule(types.ModuleType):
    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        return _fake_class(name)


@pytest.fixture()
def main_mod(monkeypatch):
    pkg = "Py" + "Side6"
    subs = ("Qt" + "Widgets", "Qt" + "Core", "Qt" + "Gui")
    monkeypatch.setitem(sys.modules, pkg, _FakeModule(pkg))
    for sub in subs:
        monkeypatch.setitem(
            sys.modules, f"{pkg}.{sub}", _FakeModule(pkg)
        )
    for stale in ("ui", "ui.main_window", "ui.i18n", "app"):
        monkeypatch.delitem(sys.modules, stale, raising=False)
    import ui.main_window as m
    return m


class _Settings:
    def __init__(self) -> None:
        self._d = {}

    def get(self, key, default=None):
        return self._d.get(key, default)

    def set(self, key, value) -> bool:
        self._d[key] = value
        return True


class _Spin:
    def __init__(self, v=0) -> None:
        self._v = v

    def value(self) -> int:
        return self._v

    def setValue(self, v) -> None:
        self._v = v


class _Combo:
    def __init__(self, data) -> None:
        self._data = data

    def currentIndex(self) -> int:
        return 0

    def itemData(self, i) -> str:
        return self._data


def _bare_main(main_mod):
    """Skapar en MiniMainWindow-lik objekt med stub-attribut."""
    mw = object.__new__(main_mod.MainWindow)
    mw._settings = _Settings()
    mw._spin_notify = _Spin(7)
    mw._combo_rounding = _Combo("hel")
    mw._spin_backup_keep = _Spin(12)
    mw._spin_archive_exp = _Spin(5)
    mw._spin_archive_bak = _Spin(2)
    mw._spin_cache_keep = _Spin(4)
    mw._edit_company = type("E", (), {
        "text": lambda self: "Acme AB",
    })()
    mw._edit_org = type("E", (), {
        "text": lambda self: "556677-8899",
    })()
    mw._combo_currency = _Combo("EUR")
    mw.set_status = lambda *_a, **_k: None
    return mw


def test_save_numeric_settings(main_mod):
    mw = _bare_main(main_mod)
    mw._save_numeric_settings()
    s = mw._settings
    assert s.get("notify_due_days") == 7
    assert s.get("pdf_rounding") == "hel"
    assert s.get("backup_keep") == 12
    assert s.get("archive_exports_days") == 5
    assert s.get("archive_backups_days") == 2
    assert s.get("pycache_keep_days") == 4


def test_save_company_settings(main_mod):
    mw = _bare_main(main_mod)
    mw._save_company_settings()
    s = mw._settings
    assert s.get("company_name") == "Acme AB"
    assert s.get("org_number") == "556677-8899"
    assert s.get("currency") == "EUR"


def test_save_numeric_setting_single(main_mod):
    mw = _bare_main(main_mod)
    mw._save_numeric_setting("notify_due_days", 9)
    assert mw._settings.get("notify_due_days") == 9


def test_general_i18n_keys():
    from ui.i18n import tr
    for k in (
        "settings.general", "settings.theme", "settings.autostart",
        "settings.autostart_method", "settings.update_auto",
        "settings.auto_batch", "settings.trace_log",
        "settings.clean_cache_exit", "settings.notify_due_days",
        "settings.pdf_rounding", "settings.backup_keep",
        "settings.archive_exports_days", "settings.archive_backups_days",
        "settings.cache_keep_days", "settings.company_name",
        "settings.org_number", "settings.currency",
    ):
        v = tr(k)
        assert v and v.strip(), k
