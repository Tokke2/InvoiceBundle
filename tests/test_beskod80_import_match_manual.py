# -*- coding: utf-8 -*-
"""Förbättrad import/matchning + manuell registrering (beskod 80).

Tre leveranser:

  1. STAVFEL-TOLERANTA LEVERANTÖRSKANDIDATER: när den vanliga
     matchningen hittar INGEN signal alls jämförs OCR-/stavfelstörade
     namn ("Nordlis Energi" mot registrets "Nordlys Energi AB")
     radvis/ordvis mot register- och aliasnamn och ger FÖRSLAG som
     OSÄKRA kandidater — användaren får bekräfta, appen kopplar
     aldrig självt (samma filosofi som övrig matchning).

  2. STÄDAD PARKERING: parkerade poster vars fil försvunnit (med
     bevakad rotmapp kvar) städas vid skanningsomgångens slut —
     posten kan aldrig kunna hanteras och frågar bara i evighet.
     Nätverksdisk-skydd: är rotmappen borta (disk nere) sparas ALLT.

  3. DUBBLETTSKYDD VID REDIGERING: en nummerändning i Fakturor
     varnas nu likt ny registrering (samma leverantör + nummer,
     den egna posten exkluderad) i stället för att tyst skapa en
     dublett. Dessutom: latent NameError-bugg i logotypinlärningen
     (obefintligt namn _source_path_key) rättad till
     _confirmation_path_key.

Tester kör RIKTIG logik (plugins.scan_import Qt-fri + fejk-Qt för
vy/vakt, samma mönster som test_beskod78/79).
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

from plugins import scan_import as si  # Qt-fri


# ── 1: stavfel-toleranta kandidater ──────────────────────────────────


def test_typo_line_gives_candidate_not_none():
    """«Nordlis Energi» (stavfel) hittar registrets «Nordlys Energi AB»
    som OSÄKER kandidat — förut: status none, ingen hjälp alls."""
    suppliers = [{"name": "Nordlys Energi AB"}]
    r = si.assess_supplier_match(
        "Fakturanr 9750408460\nNordlis Energi\nAtt betala: 500,00",
        suppliers,
    )
    assert r["status"] == "uncertain"
    assert r["uncertain"] is True
    assert r["supplier"] == ""  # ALDRIG ett självmat val
    assert r["reason"].startswith("typo_candidate")
    assert [c["name"] for c in r["candidates"]] == ["Nordlys Energi AB"]


def test_typo_token_gives_candidate():
    """Ordstavfel («Pilkigton») träffar via token-jämförelsen."""
    r = si.assess_supplier_match(
        "Pilkigton\nAtt betala: 99,00",
        [{"name": "Pilkington Sverige AB"}],
    )
    assert r["status"] == "uncertain"
    assert r["reason"].startswith("typo_candidate")
    assert r["candidates"][0]["name"] == "Pilkington Sverige AB"


def test_exact_match_unaffected_by_typo_fallback():
    """Full namnträff matchar som förut — fallbacken körs bara vid
    tom signaluppsättning."""
    r = si.assess_supplier_match(
        "Nordlys Energi AB\nAtt betala: 500,00",
        [{"name": "Nordlys Energi AB"}],
    )
    assert r["status"] == "matched"
    assert r["supplier"] == "Nordlys Energi AB"


def test_unrelated_text_still_none():
    """Olik namnbild ger fortfarande ingen kandidat (inga falska
    frågor på ren nonsens)."""
    r = si.assess_supplier_match(
        "Sida 1\nAtt betala: 100,00\nXyzzy Qwux 12345",
        [{"name": "Nordlys Energi AB"}],
    )
    assert r["status"] == "none"
    assert r["candidates"] == []
    assert r["uncertain"] is False


def test_two_similar_suppliers_both_proposed():
    """Flera lika stava kandidater = alla i frågan, aldrig första bästa."""
    r = si.assess_supplier_match(
        "Nordlis Energi\nAtt betala: 500,00",
        [
            {"name": "Nordlys Energi AB"},
            {"name": "Nordlys Energi 2 AB"},
        ],
    )
    assert r["status"] == "uncertain"
    names = {c["name"] for c in r["candidates"]}
    assert names == {"Nordlys Energi AB", "Nordlys Energi 2 AB"}
    assert r["reason"] == "typo_candidates"


def test_parse_invoice_text_flags_typo_candidate_uncertain():
    """Integration: tolkningen flaggar match_uncertain med kandidaten
    → bevakningen parkerar som uncertain-supplier och Import FRÅGAR."""
    parsed = si.parse_invoice_text(
        "Fakturanr 100\nNordlis Energi\nAtt betala: 500,00",
        [{"name": "Nordlys Energi AB"}],
    )
    assert parsed["match_uncertain"] is True
    assert parsed["match_kind"] == "supplier"
    assert "Nordlys Energi AB" in parsed["match_candidates"]


# ── 2: latent NameError i logotypinlärningen ─────────────────────────


def test_no_undefined_source_path_key_left():
    """Text-lås: det obefintliga namnet _source_path_key är borta;
    rätt normalisering (_confirmation_path_key) används."""
    src = Path(si.__file__).read_text(encoding="utf-8")
    assert "_source_path_key(" not in src
    assert "_confirmation_path_key(str(pdf_path))" in src
    assert si._confirmation_path_key("Z:/PDF/Fakturor/inv.pdf").endswith(
        "inv.pdf"
    )


# ── 3: parkerade poster för försvunna filer städas ───────────────────


class _SignalStub:
    def __init__(self) -> None:
        self.emitted = 0

    def emit(self, *a):
        self.emitted += 1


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


def _bare_watch(watch_mod, tmp_path):
    import collections
    wm = object.__new__(watch_mod.WatchManager)
    root1 = tmp_path / "leverantor"
    root1.mkdir()
    (root1 / "finns.pdf").write_bytes(b"%PDF-1.4 a")
    offline_root = tmp_path / "offline_disk"  # SKAPAS EJ (disk nere)
    wm._config = {
        "folders": [
            {"path": str(root1), "supplier": "A"},
            {"path": str(offline_root), "supplier": "B"},
        ],
        "parked": [],
    }
    wm._scan_stats = {"imported": 0, "duplicate": 0, "parked": 0,
                      "already": 0}
    wm._processed_path_keys = set()
    wm._stability_samples = collections.OrderedDict()
    wm._stable_signatures = {}
    wm._hash_cache = collections.OrderedDict()
    wm._scan_seen_keys = set()
    wm._config_file = tmp_path / "watch.json"
    wm.changed = _SignalStub()
    wm._save = lambda: None
    return wm, root1, offline_root


def test_parked_missing_file_pruned_when_root_alive(watch_mod, tmp_path):
    """Fil saknas + bevakad rot läsbar → posten städas (den kan
    aldrig kunna hanteras längre)."""
    wm, root1, offline_root = _bare_watch(watch_mod, tmp_path)
    e_keep = {"path": str(root1 / "finns.pdf"), "hash": "H1"}
    e_prune = {"path": str(root1 / "bort.pdf"), "hash": "H2"}
    e_offline = {"path": str(offline_root / "gone.pdf"), "hash": "H3"}
    e_outside = {"path": str(tmp_path / "annan" / "x.pdf"), "hash": "H4"}
    wm._config["parked"] = [e_keep, e_prune, e_offline, e_outside]
    pruned = wm._prune_parked_missing_files()
    assert pruned == 1
    assert wm._config["parked"] == [e_keep, e_offline, e_outside]
    assert wm._scan_stats["parked_pruned"] == 1
    assert wm.changed.emitted == 1


def test_parked_pruning_keeps_offline_disk_entirely(watch_mod, tmp_path):
    """Nätverksdisk-skydd: rotmappen borta (disk nere) → INGEN post
    rörs, ingen tolkning förloras."""
    wm, root1, offline_root = _bare_watch(watch_mod, tmp_path)
    e_offline = {"path": str(offline_root / "gone.pdf"), "hash": "H3"}
    wm._config["parked"] = [e_offline]
    assert wm._prune_parked_missing_files() == 0
    assert wm._config["parked"] == [e_offline]
    assert wm.changed.emitted == 0


def test_parked_pruning_wired_into_complete_scan(watch_mod):
    """Text-lås: städningen anropas i _complete_scan."""
    src = Path(watch_mod.__file__).read_text(encoding="utf-8")
    assert "self._prune_parked_missing_files()" in src


# ── 4: dubblettskydd vid redigering ──────────────────────────────────


@pytest.fixture()
def view_mod(monkeypatch):
    pkg = "Py" + "Side6"
    subs = ("Qt" + "Widgets", "Qt" + "Core", "Qt" + "Gui")
    monkeypatch.setitem(sys.modules, pkg, _FakeModule(pkg))
    for sub in subs:
        monkeypatch.setitem(sys.modules, f"{pkg}.{sub}", _FakeModule(pkg))
    for stale in ("ui", "ui.invoices_view", "ui.invoices_helpers",
                  "ui.i18n"):
        monkeypatch.delitem(sys.modules, stale, raising=False)
    import ui.invoices_view as iv
    return iv


class _QMBStub:
    """Fejk av QMessageBox med styrbar frågeutgång."""

    class StandardButton:
        Yes = 1
        No = 2

    answer = 2
    asked = 0

    @classmethod
    def question(cls, *a, **k):
        cls.asked += 1
        return cls.answer


class _QDialogStub:
    class DialogCode:
        Accepted = 1


class _AppStub:
    def __init__(self) -> None:
        self.updates: list[tuple] = []

    def update_invoice(self, inv_id, data):
        self.updates.append((inv_id, data))


def _fake_dialog(data_payload) -> type:
    """Fejk av InvoiceDialog: accept-accept, givna fält tillbaka."""

    class _D:
        def __init__(self, *a, **k) -> None:
            pass

        def exec(self):
            return _QDialogStub.DialogCode.Accepted

        def get_data(self):
            return dict(data_payload)

    return _D


def _bare_view(view_mod, inv, all_data, qmb_answer):
    view = object.__new__(view_mod.InvoicesView)
    view._selected_invoice = lambda: dict(inv)
    view._supplier_names_list = lambda: ["A", "B"]
    view._default_currency = lambda: "SEK"
    view._all_data = list(all_data)
    view._app = _AppStub()
    view._learn_from_edited_invoice = lambda b, d: ""
    view._do_refresh = lambda: None
    view._status = lambda s: None
    _QMBStub.answer = qmb_answer
    _QMBStub.asked = 0
    return view


def test_edit_into_existing_number_warns_and_aborts_on_no(
    view_mod, monkeypatch, tmp_path,
):
    """Redigering till ett nummer som redan finns (annan post) FRÅGAR;
    Nej = uppdateringen görs inte."""
    inv = {"id": "I1", "invoice_number": "GAMMAL", "supplier": "A"}
    other = {"id": "I2", "invoice_number": "NY1", "supplier": "a"}
    view = _bare_view(view_mod, inv, [inv, other], 2)
    data_payload = {"invoice_number": "NY1", "supplier": "A"}
    monkeypatch.setattr(
        view_mod, "InvoiceDialog",
        _fake_dialog(data_payload),
        raising=False,
    )
    monkeypatch.setattr(view_mod, "QMessageBox", _QMBStub, raising=False)
    monkeypatch.setattr(view_mod, "QDialog", _QDialogStub, raising=False)
    view._edit_invoice()
    assert _QMBStub.asked == 1
    assert view._app.updates == []  # Nej → aldrig uppdatera


def test_edit_duplicate_confirmed_on_yes_updates(view_mod, monkeypatch):
    """Ja = användaren medveten → uppdateringen går igenom."""
    inv = {"id": "I1", "invoice_number": "GAMMAL", "supplier": "A"}
    other = {"id": "I2", "invoice_number": "NY1", "supplier": "a"}
    view = _bare_view(view_mod, inv, [inv, other], 1)
    data_payload = {"invoice_number": "NY1", "supplier": "A"}
    monkeypatch.setattr(
        view_mod, "InvoiceDialog",
        _fake_dialog(data_payload),
        raising=False,
    )
    monkeypatch.setattr(view_mod, "QMessageBox", _QMBStub, raising=False)
    monkeypatch.setattr(view_mod, "QDialog", _QDialogStub, raising=False)
    view._edit_invoice()
    assert _QMBStub.asked == 1
    assert view._app.updates == [("I1", data_payload)]


def test_edit_own_row_is_excluded(view_mod, monkeypatch):
    """Redigering UTAN nummerbyte frågar inte — den egna posten är
    exkluderad (casefold-jämförelsen gör inte heller skillnad på
    «a» och «A»)."""
    inv = {"id": "I1", "invoice_number": "X1", "supplier": "A"}
    view = _bare_view(view_mod, inv, [inv], 2)
    data_payload = {"invoice_number": "x1", "supplier": "a"}
    monkeypatch.setattr(
        view_mod, "InvoiceDialog",
        _fake_dialog(data_payload),
        raising=False,
    )
    monkeypatch.setattr(view_mod, "QMessageBox", _QMBStub, raising=False)
    monkeypatch.setattr(view_mod, "QDialog", _QDialogStub, raising=False)
    view._edit_invoice()
    assert _QMBStub.asked == 0
    assert view._app.updates == [("I1", data_payload)]


def test_duplicate_helper_casefold_and_exclude(view_mod):
    """Hjälparen direkt: casefold + exclude_id + tomma värden = nej."""
    row = {"id": "I1", "invoice_number": "A1", "supplier": "S"}
    only_self = _bare_view(view_mod, dict(row), [dict(row)], 2)
    # Den egna posten exkluderas — inga andra rader, ingen krock:
    assert only_self._duplicate_number_except_self("A1", "S", "I1") is False
    # Casefold-krock med ANNAN post («a1»/«s»):
    other = {"id": "I2", "invoice_number": "a1", "supplier": "s"}
    two_rows = _bare_view(
        view_mod, dict(row), [dict(row), dict(other)], "NO"
    )
    assert two_rows._duplicate_number_except_self("A1", "S", "I1") is True
    assert two_rows._duplicate_number_except_self("", "", "I1") is False
