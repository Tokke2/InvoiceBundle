# -*- coding: utf-8 -*-
"""Manuell registrering + tray + minne + loggtak (beskod 77).

Användaren (felrapport + krav):
  • «ska kunna gå att registrera fakturor manuelt» — KRASCH:
    NameError: name 'sign' is not defined
    (ui/invoices_helpers.py:3694 i get_data, FB-A2C2B884A4).
    sign/cur låg bara som LOKALA variabler inne i _amount_and_rate
    sedan beskod 70 — varje manuell registrering kraschade.
  • «bättre minneshantering, svårtstartad från systray, får inte
    fram fönstret» — återhämtning när visningen misslyckas +
    snabbare skanningsbitar (händelseslingan svarar mitt i tunga
    1300-filers-omgångar) + cache-pruning av försvunna filer.
  • «dagens log ska vara tot 3 filer» — rotationstak: app.log +
    högst 2 dagssegment; tredje rotationen slås ihop i nyaste
    segmentet. (7-dagars arkiv + auto-rensning av åtgärdade fel
    fanns redan: ARCHIVE_RETENTION_DAYS = 7 +
    auto_clean_resolved_errors.)

FUNKTIONELLA tester kör RIKTIG kod (fejk-Qt + object.__new__,
samma mönster som test_manual_registered_original).
"""

from __future__ import annotations

import sys
import types
from datetime import date
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
for _d in (str(PROJECT_DIR), str(PROJECT_DIR / "plugins")):
    if _d not in sys.path:
        sys.path.insert(0, _d)

HELPERS = PROJECT_DIR / "ui" / "invoices_helpers.py"
MAIN = PROJECT_DIR / "ui" / "main_window.py"
WATCH = PROJECT_DIR / "ui" / "watch_folders.py"
LOGARCH = PROJECT_DIR / "plugins" / "log_archive.py"


# ── fejk-Qt (samma mönster som test_manual_registered_original) ──────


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
def helpers_mod(monkeypatch):
    pkg = "Py" + "Side6"
    subs = ("Qt" + "Widgets", "Qt" + "Core", "Qt" + "Gui")
    monkeypatch.setitem(sys.modules, pkg, _FakeModule(pkg))
    for sub in subs:
        monkeypatch.setitem(sys.modules, f"{pkg}.{sub}", _FakeModule(pkg))
    for stale in ("ui", "ui.invoices_helpers"):
        monkeypatch.delitem(sys.modules, stale, raising=False)
    import ui.invoices_helpers as ih
    return ih


def _bare_watch(watch_mod):
    """Riktig WatchManager med bara de fält pruning-rutinerna rör."""
    import collections
    wm = object.__new__(watch_mod.WatchManager)
    wm._stability_samples = collections.OrderedDict()
    wm._stable_signatures = {}
    wm._hash_cache = collections.OrderedDict()
    wm._scan_seen_keys = set()
    return wm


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
    return wf


# ── 1: KRASCHEN — manuell registrering måste fungera ─────────────────


class _W:
    """Fältnudgel: currentData/currentText/value/text/toPlainText."""

    def __init__(self, v):
        self._v = v

    def currentData(self):
        return self._v

    def currentText(self):
        return self._v

    def value(self):
        return self._v

    def text(self):
        return self._v

    def toPlainText(self):
        return self._v

    def date(self):
        return self._v


class _D:
    """Datumnudgel: falskt betalningsdatum, giltigt årsdatum."""

    def isValid(self):
        return False

    def year(self):
        return 2024

    def toString(self, fmt):
        return "2024-05-10"


def _bare_dialog(helpers_mod, sign, currency="SEK", rate="1.5"):
    dlg = object.__new__(helpers_mod.InvoiceDialog)
    dlg._combo_supplier = None
    dlg._supplier_name = "Pilkington"
    dlg._defaults = None
    dlg.f_sign = _W(sign)
    dlg.f_total = _W(1250.5)
    dlg.f_currency = _W(currency)
    dlg.f_rate = _W(rate)
    dlg.f_payment_date = _W(_D())
    dlg.f_inv_nr = _W("A1")
    dlg.f_ocr = _W("")
    dlg.f_ref = _W("")
    dlg.f_category = _W("")
    dlg.f_date = _W(_D())
    dlg.f_due_date = _W(_D())
    dlg.f_status = _W(None)
    dlg.f_note = _W("")
    return dlg


def test_manual_registration_no_longer_crashes(helpers_mod):
    """get_data (manuell registrering) returnerar dict — INTE
    NameError 'name sign is not defined' (FB-A2C2B884A4)."""
    dlg = _bare_dialog(helpers_mod, sign=-1)
    d = dlg.get_data()  # förut: NameError — HÄR kraschen
    assert d["invoice_type"] == "Kreditfaktura"
    assert d["total_amount"] == -1250.5
    assert d["amount_original"] == -1250.5
    assert d["currency"] == "SEK"
    assert d["supplier"] == "Pilkington"
    assert d["invoice_number"] == "A1"
    assert d["status"] == "Obetald"
    assert d["payment_date"] == ""


def test_manual_registration_positive_sign(helpers_mod):
    """Vanlig faktura (+): typ 'Faktura', positivt total."""
    dlg = _bare_dialog(helpers_mod, sign=1)
    d = dlg.get_data()
    assert d["invoice_type"] == "Faktura"
    assert d["total_amount"] == 1250.5


def test_get_data_defines_sign_and_cur():
    """Text-lås: sign och cur definieras I get_data före dicten."""
    t = HELPERS.read_text(encoding="utf-8")
    gd = t.index("def get_data")
    it = t.index('"invoice_type": "Kreditfaktura" if sign == -1', gd)
    block = t[gd:it]
    assert "sign = self.f_sign.currentData()" in block
    assert "cur = self._currency()" in block


# ── 2: tray-återhämtning ─────────────────────────────────────────────


def test_tray_recovery_wired():
    """Misslyckad visning utlöser EN återhämtning (visar rakt av +
    förgrundstvång) — 'får inte fram fönstret' ska inte vara
    slutläget."""
    t = MAIN.read_text(encoding="utf-8")
    assert "def _tray_front_recover(" in t
    assert "QTimer.singleShot(600, self._tray_front_recover)" in t
    assert "QTimer.singleShot(500, self._tray_front_verify)" in t
    # flaggan nollställs vid nytt klick (en återhämtning per klick)
    assert "self._tray_front_recovered = False" in t
    assert t.count("self._tray_front_recovered = True") == 1


# ── 3: minneshantering — cache-pruning ───────────────────────────────


def test_prune_caches_for_missing_files(watch_mod):
    """Cacher för flyttade/raderade filer rensas; filer som lever
    (även i andra mappar) skyddas av existenskollen."""
    import collections
    wm = _bare_watch(watch_mod)
    wm._stability_samples = collections.OrderedDict()
    wm._stable_signatures = {}
    wm._hash_cache = collections.OrderedDict()
    live = "/tmp/lever-fortfarande.pdf"
    gone = "/tmp/borta/flyttad-bort.pdf"
    wm._scan_seen_keys = {live}
    wm._stable_signatures = {live: (1, 2, 3), gone: (4, 5, 6)}
    wm._stability_samples = {gone: ((4, 5, 6), 1.0)}
    wm._hash_cache = {gone: ((4, 5, 6), "deadbeef"), live: ((1, 2, 3), "ff")}
    n = watch_mod.WatchManager._prune_caches_for_missing_files(wm)
    assert gone not in wm._stable_signatures
    assert gone not in wm._stability_samples
    assert gone not in wm._hash_cache
    assert wm._stable_signatures.get(live) == (1, 2, 3)
    assert wm._hash_cache.get(live) == ((1, 2, 3), "ff")
    assert wm._scan_seen_keys == set()  # rensad inför nästa omgång
    assert n == 1


def test_prune_noop_without_seen_keys(watch_mod):
    """Ingen skanningsomgång körd → ingen pruning (tom seen → 0)."""
    wm = _bare_watch(watch_mod)
    assert watch_mod.WatchManager._prune_caches_for_missing_files(
        wm
    ) == 0
    assert wm._stable_signatures == {}


# ── 4: dagens logg = högst 3 filer ───────────────────────────────────


def test_today_log_max_three_files(tmp_path):
    """Rotation 1–2 skapar part001/part002; rotation 3–4 SLÅS IHOP i
    part002 — dagens logg förblir app.log + 2 segment, inget
    innehåll förloras."""
    from log_archive import archive_active_app_log

    logs = tmp_path / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    archive = logs / "archive"
    app_log = logs / "app.log"
    day = date(2026, 12, 11)

    app_log.write_text("c1\n", encoding="utf-8")
    assert archive_active_app_log(app_log, archive, day=day).name == (
        "app-2026-12-11-part001.jsonl"
    )
    app_log.write_text("c2\n", encoding="utf-8")
    assert archive_active_app_log(app_log, archive, day=day).name == (
        "app-2026-12-11-part002.jsonl"
    )
    app_log.write_text("c3\n", encoding="utf-8")
    merged = archive_active_app_log(app_log, archive, day=day)
    assert merged.name == "app-2026-12-11-part002.jsonl"
    assert not (archive / "app-2026-12-11-part003.jsonl").exists()
    app_log.write_text("c4\n", encoding="utf-8")
    assert archive_active_app_log(app_log, archive, day=day).name == (
        "app-2026-12-11-part002.jsonl"
    )

    parts = sorted(archive.glob("app-2026-12-11-part*.jsonl"))
    assert len(parts) == 2  # + app.log = högst 3 filer för dagen
    assert parts[0].read_text(encoding="utf-8") == "c1\n"
    assert parts[1].read_text(encoding="utf-8") == "c2\nc3\nc4\n"
    assert app_log.read_text(encoding="utf-8") == ""


def test_retention_and_autoclean_constants():
    """7-dagars arkiv + auto-rensning av åtgärdade fel finns (krav
    beskod 77 — verifieras på källnivå)."""
    la = LOGARCH.read_text(encoding="utf-8")
    assert "ARCHIVE_RETENTION_DAYS = 7" in la
    assert "MAX_LOG_FILES_PER_DAY = 3" in la
    ec = (PROJECT_DIR / "plugins" / "error_collect.py").read_text(
        encoding="utf-8"
    )
    assert "def auto_clean_resolved_errors(" in ec
    assert "auto_clean_resolved_errors(root, enabled=True)" in (
        LOGARCH.read_text(encoding="utf-8").replace(
            "auto_clean_on = True", ""
        )
    ) or "auto_clean_resolved_errors(" in la


# ── 5: responsiva skanningsbitar (svarar mitt i tunga omgångar) ──────


def test_scan_slices_are_small():
    """5 filer / 0.01 s per händelseslings-paus — tray-klick svarar
    snabbt även under 1300-filers-omgångar (beskod 77)."""
    t = WATCH.read_text(encoding="utf-8")
    assert "if seen % 5 == 0 or time.monotonic() - last_pause > 0.01:" in t
    assert "seen % 20" not in t
    assert "_prune_caches_for_missing_files" in t
