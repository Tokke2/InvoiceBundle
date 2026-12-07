# -*- coding: utf-8 -*-
"""Manuellt registrerad faktura får sitt original (beskod 73).

Krav: «lägger man in fakturanummer manuellt ska importen känna av
det att det är registrerat i json filen, och flutta dom filerna».

FLÖDET FÖRUT: en inkommande fil med samma leverantör + fakturanummer
som en MANUELLT registrerad post (ingen bilaga) behandlades som
DUBLETT → <exportmapp>/<leverantör>/dublett/. Nu: filen är postens
ORIGINAL — den LÄNKAS till posten (attachment uppdateras) och
årsarkiveras i leverantörens importmapp (<importmapp>/<år>/), enligt
beskod 65/68-reglerna:
  • med egen mapp + giltigt datum → <importmapp>/<år>/
  • utan egen mapp → stannar löst men LÄNKAD (beskod 68)
  • obestämd obetald (inget datum) → löst men LÄNKAD (beskod 45)
  • en post som REDAN har en bilaga rörs ej (dubblettvägen gäller)

FUNKTIONELLA tester kör RIKTIG WatchManager-kod (fejk-Qt import +
object.__new__, samma mönster som test_beslut68_functional_move) —
inte bara text-lås.
"""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

WATCH = PROJECT_DIR / "ui" / "watch_folders.py"


# ── fejk-Qt (samma mönster som test_beslut68_functional_move) ────────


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


class _App:
    def __init__(self, records):
        self._records = [dict(r) for r in records]
        self.updates: list = []
        self.export_dir = None  # inte anropbar-guard: export-guarden hoppar

    def get_invoices(self):
        return [dict(r) for r in self._records]

    def update_invoice(self, rid, data):
        for r in self._records:
            if r.get("id") == rid:
                r.update(data)
                self.updates.append((rid, dict(data)))
                return dict(r)
        return None


def _bare_watch(watch_mod, folders: dict, records, tmp_path):
    wm = object.__new__(watch_mod.WatchManager)
    wm._config = {
        "folders": [
            {"supplier": sup, "path": path}
            for sup, path in folders.items()
        ],
        "processed": {},
        "parked": [],
    }
    wm._app = _App(records)
    wm._scan_running = True
    return wm


def _mk(p: Path, data: bytes = b"%PDF-1.4") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def _rec(rid, sup, nr, status="Obetald", date_="2024-05-10", att=""):
    return {
        "id": rid, "supplier": sup, "invoice_number": nr,
        "status": status, "date": date_, "attachment": att,
        "payment_date": "",
    }


# ── Funktionellt: manuell registrering + inkommande fil ──────────────


def test_manual_registration_gets_its_original(tmp_path, watch_mod):
    """Manuell post (A1, ingen fil) + inkommande A1 → länkad +
    årsarkiverad i <importmapp>/<år>/ — INTE dublett."""
    imp = tmp_path / "Import" / "Pilkington"
    src = _mk(imp / "2015005897.pdf")
    wm = _bare_watch(
        watch_mod, {"Pilkington": str(imp)},
        [_rec("r1", "Pilkington", "2015005897",
              date_="2015-05-18")],
        tmp_path,
    )
    out = wm._attach_scanned_original(
        src, {"supplier": "Pilkington", "invoice_number": "2015005897",
              "date": ""},
    )
    dest = imp / "2015" / "2015005897.pdf"
    assert Path(out) == dest
    assert dest.is_file() and not src.exists()
    # posten länkad till nya vägen
    recs = wm._app.get_invoices()
    assert recs[0]["attachment"] == str(dest)
    assert wm._app.updates == [
        ("r1", {"attachment": str(dest)})
    ]


def test_record_date_wins_over_parsed_date(tmp_path, watch_mod):
    """Postens datum styr årsmappen (t.ex. OCR läst fel år)."""
    imp = tmp_path / "Import" / "Pilkington"
    src = _mk(imp / "f.pdf")
    wm = _bare_watch(
        watch_mod, {"Pilkington": str(imp)},
        [_rec("r1", "Pilkington", "A1", date_="2022-01-15")],
        tmp_path,
    )
    out = wm._attach_scanned_original(
        src, {"supplier": "Pilkington", "invoice_number": "A1",
              "date": "2019-01-01"},
    )
    assert Path(out) == imp / "2022" / "f.pdf"


def test_parsed_date_used_when_record_has_none(tmp_path, watch_mod):
    """Obestämd registrering (obetald utan datum) + fil med datum →
    filens datum arkiverar + posten länkas."""
    imp = tmp_path / "Import" / "Pilkington"
    src = _mk(imp / "f.pdf")
    wm = _bare_watch(
        watch_mod, {"Pilkington": str(imp)},
        [_rec("r1", "Pilkington", "A1", date_="")],
        tmp_path,
    )
    out = wm._attach_scanned_original(
        src, {"supplier": "Pilkington", "invoice_number": "A1",
              "date": "2023-08-02"},
    )
    assert Path(out) == imp / "2023" / "f.pdf"
    assert wm._app.get_invoices()[0]["attachment"] == str(out)


def test_no_date_stays_loose_but_linked(tmp_path, watch_mod):
    """Varken post eller fil har datum (obetald) → löst i importmappen
    men LÄNKAD — matchningens hem kommer när datumet fylls i."""
    imp = tmp_path / "Import" / "Pilkington"
    src = _mk(imp / "los.pdf")
    wm = _bare_watch(
        watch_mod, {"Pilkington": str(imp)},
        [_rec("r1", "Pilkington", "A1", date_="")],
        tmp_path,
    )
    out = wm._attach_scanned_original(
        src, {"supplier": "Pilkington", "invoice_number": "A1",
              "date": ""},
    )
    assert Path(out) == src  # kvar löst
    assert wm._app.get_invoices()[0]["attachment"] == str(src)


def test_no_supplier_folder_stays_loose_but_linked(tmp_path, watch_mod):
    """(beskod 68) Utan egen mapp: ingen rot+leverantör byggs —
    filen stannar löst men posten LÄNKAS."""
    root = tmp_path / "Import"
    src = _mk(root / "los.pdf")
    wm = _bare_watch(
        watch_mod, {},  # ingen mapp för leverantören
        [_rec("r1", "Okänd AB", "N1", date_="2024-02-01")],
        tmp_path,
    )
    out = wm._attach_scanned_original(
        src, {"supplier": "Okänd AB", "invoice_number": "N1",
              "date": "2024-02-01"},
    )
    assert Path(out) == src
    assert wm._app.get_invoices()[0]["attachment"] == str(src)
    assert not (root / "Okänd AB").exists()


def test_record_with_attachment_not_touched(tmp_path, watch_mod):
    """Post som REDAN har en bilaga → inget matchar → "" (dublett-
    vägen tar filen som förut)."""
    imp = tmp_path / "Import" / "Pilkington"
    src = _mk(imp / "kopia.pdf")
    wm = _bare_watch(
        watch_mod, {"Pilkington": str(imp)},
        [_rec("r1", "Pilkington", "A1",
              att=str(imp / "2015" / "orig.pdf"))],
        tmp_path,
    )
    out = wm._attach_scanned_original(
        src, {"supplier": "Pilkington", "invoice_number": "A1",
              "date": "2015-05-18"},
    )
    assert out == ""  # inte vår väg
    assert src.is_file()  # orörd — dublettsorteringen tar den
    assert wm._app.updates == []


def test_number_mismatch_or_supplier_mismatch_ignored(
    tmp_path, watch_mod,
):
    imp = tmp_path / "Import" / "Pilkington"
    src = _mk(imp / "annan.pdf")
    wm = _bare_watch(
        watch_mod, {"Pilkington": str(imp)},
        [_rec("r1", "Pilkington", "A999")],
        tmp_path,
    )
    assert wm._attach_scanned_original(
        src, {"supplier": "Pilkington", "invoice_number": "A1"},
    ) == ""
    assert wm._attach_scanned_original(
        src, {"supplier": "Martin", "invoice_number": "A999"},
    ) == ""
    assert src.is_file()


def test_collision_free_and_idempotent(tmp_path, watch_mod):
    """Namnkrock → " (2)" (skriver aldrig över); andra körningen →
    redan länkad post matchar inte längre (har attachment)."""
    imp = tmp_path / "Import" / "Pilkington"
    _mk(imp / "2015" / "2015005897.pdf", b" gammal")
    src = _mk(imp / "2015005897.pdf", b" ny")
    wm = _bare_watch(
        watch_mod, {"Pilkington": str(imp)},
        [_rec("r1", "Pilkington", "2015005897",
              date_="2015-05-18")],
        tmp_path,
    )
    out = wm._attach_scanned_original(
        src, {"supplier": "Pilkington", "invoice_number": "2015005897"},
    )
    assert Path(out) == imp / "2015" / "2015005897 (2).pdf"
    assert (imp / "2015" / "2015005897 (2).pdf").read_bytes() == b" ny"
    assert (imp / "2015" / "2015005897.pdf").read_bytes() == b" gammal"


# ── Lås: dubblettgrenen prövar länkning FÖRST ────────────────────────


def test_duplicate_branch_tries_attach_first():
    t = WATCH.read_text(encoding="utf-8")
    assert "final_path = self._attach_scanned_original(" in t
    assert '"result": (\n                    "registered-original"' in t
    assert '"verified_duplicate": not linked_registered' in t
    # dublettsorteringen körs bara när länkning inte tog filen
    assert "if not linked_registered:" in t
    assert "self._archive_duplicate_copy(" in t


def test_modules_compile():
    compile(WATCH.read_text(encoding="utf-8"), str(WATCH), "exec")
