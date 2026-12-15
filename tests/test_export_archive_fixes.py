# -*- coding: utf-8 -*-
"""Export/arkivering-fixar (användarrapport, efter beskod 87/88/105):

  1. USD-fakturor ingår i exporten — ingen valutautsluss finns i
     exportpipelinen; regressions-lås för att USD-fakturor
     (currency="USD") exporteras som vanliga fakturor.
  2. Fakturor utan fakturanummer försvinner inte —
     InvoiceNumberGuard._key("", sup) kollidrade för ALLA
     tom-nummer-fakturor från samma leverantör, så
     check_duplicates_in_batch flaggade alla utom den första som
     dubblett och check_batch kunde utslussa dem. Nu: tomt nummer =
     aldrig dubblett, aldrig redan-exporterad.
  4. Manuellt registrerade fakturor arkiveras bara efter att HELA
     exporten lyckades — de märks med manually_registered vid
     manuell registrering och skjuts upp från per-chunk-arkivering.
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
for _d in (str(PROJECT_DIR), str(PROJECT_DIR / "ui"),
           str(PROJECT_DIR / "plugins")):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import pytest

from plugins.pdf_export_helpers import InvoiceNumberGuard


_id_counter = 0


def _inv(nr="", supplier="Hans H", amount=100.0, **kw):
    global _id_counter
    _id_counter += 1
    rec = {
        "id": kw.pop("id", f"id-{_id_counter}"),
        "supplier": supplier,
        "invoice_number": nr,
        "total_amount": amount,
        "invoice_type": kw.pop("invoice_type", "Faktura"),
        "status": kw.pop("status", "Obetald"),
    }
    rec.update(kw)
    return rec


# ── #1: USD-fakturor ingår i exporten ────────────────────────────────


def test_usd_invoices_are_not_filtered_by_currency(tmp_path):
    """Exportpipelinen har ingen valutautsluss — en USD-faktura
    är en vanlig faktura i exportunderlaget och i PDF-tabellen."""
    # InvoiceNumberGuard (export-skydd) ser bara på nummer+leverantör:
    guard = InvoiceNumberGuard(tmp_path)
    usd = _inv("F-100", supplier="Pilkington", amount=1150.0,
               currency="USD", exchange_rate=11.5)
    new_invs, already = guard.check_batch([usd])
    assert new_invs == [usd] and already == []
    assert not guard.check_duplicates_in_batch([usd])
    guard.mark_exported(usd)
    assert guard.is_already_exported("F-100", "Pilkington")


def test_mixed_currency_batch_exported_together(tmp_path):
    """En batch med SEK + USD + EUR-fakturor exporteras som ett —
    inga valutor utesluts."""
    guard = InvoiceNumberGuard(tmp_path)
    rows = [
        _inv("F-1", "Lev A", 100.0, currency="SEK"),
        _inv("F-2", "Lev A", 200.0, currency="USD"),
        _inv("F-3", "Lev B", 300.0, currency="EUR"),
    ]
    dupes = guard.check_duplicates_in_batch(rows)
    assert dupes == []
    new_invs, already = guard.check_batch(rows)
    assert len(new_invs) == 3 and already == []
    count, already = guard.mark_batch_exported(rows)
    assert count == 3 and already == []


# ── #2: fakturor utan fakturanummer ────────────────────────────────


def test_missing_number_invoices_never_duplicates(tmp_path):
    """Fakturor utan fakturanummer är aldrig dubbletter — varje
    tom-nummer-faktura är unik (NaN != NaN-princip)."""
    guard = InvoiceNumberGuard(tmp_path)
    rows = [
        _inv("", "Hans H", 100.0, id="i1"),
        _inv("", "Hans H", 250.0, id="i2"),
        _inv("", "Hans H", 400.0, id="i3"),
    ]
    assert guard.check_duplicates_in_batch(rows) == []


def test_missing_number_invoices_never_skipped_as_exported(tmp_path):
    """Fakturor utan fakturanummer klassas alltid som NYA —
    de utslussas inte som redan-exporterade."""
    guard = InvoiceNumberGuard(tmp_path)
    rows = [_inv("", "Hans H", 100.0, id="i1")]
    # Exporter fem gånger — ingen utsluss, ingen kollisión:
    for _ in range(5):
        new_invs, already = guard.check_batch(rows)
        assert new_invs == rows and already == []
        count, _ = guard.mark_batch_exported(rows)
        assert count == 1


def test_missing_number_does_not_block_real_duplicate(tmp_path):
    """Tomma numret kontrolleras inte alls — en verklig dubblett
    med nummer flaggas som förr; tomma numret är opåverkat.
    (check_batch delar NYA/ALREDY-EXPORTERAD, inte in-batch-dubblet —
    dubblett-flaggan kommer från check_duplicates_in_batch.)"""
    guard = InvoiceNumberGuard(tmp_path)
    rows = [
        _inv("F-9", "Hans H", 100.0, id="i1"),
        _inv("F-9", "Hans H", 100.0, id="i2"),
        _inv("", "Hans H", 100.0, id="i3"),
    ]
    dupes = guard.check_duplicates_in_batch(rows)
    assert [d["id"] for d in dupes] == ["i2"]
    # Ingen har exporterats ännu — alla klassas som NYA (inklusive
    # tomma numret):
    new_invs, already = guard.check_batch(rows)
    assert [r["id"] for r in new_invs] == ["i1", "i2", "i3"]
    assert already == []
    # …och efter export av tomma numret förblir det ny på nytt:
    guard.mark_exported(rows[2])
    new_invs, already = guard.check_batch([rows[2]])
    assert new_invs == [rows[2]] and already == []


# ── #4: manuella fakturor arkiveras bara vid full export ───────────


def test_manually_registered_flag_survives_add(tmp_path):
    """En manuell registrering märks med manually_registered och
    sparas med flaggan i registret."""
    import app as appmod

    changelog = appmod.ChangeLog(tmp_path / "changelog.json")
    store = appmod.DataStore(
        "invoices", tmp_path, appmod.INVOICE_SCHEMA, changelog
    )
    archive = appmod.SupplierArchiveStore(tmp_path, changelog)
    engine = appmod.InvoiceEngine(store, archive)
    rec = engine.add(
        _inv("F-1", "Hans H", 100.0, manually_registered=True)
    )
    assert rec.get("manually_registered") is True


def test_archive_exported_splits_manual_from_batch(tmp_path):
    """_archive_exported delar ut manuella fakturor till defererad
    arkivering — batch-invocationsvägen (chunk-list) arkiverar bara
    de icke-manuella."""
    import types

    from plugins.pdf_export_helpers import (  # noqa: F401
        InvoiceNumberGuard,
    )

    class _FakeAttr:
        def __init__(self, n):
            self._n = n

        def __getattr__(self, a):
            return _FakeAttr(f"{self._n}.{a}")

        def __call__(self, *a, **k):
            return _FakeAttr(f"{self._n}()")

        def __int__(self):
            return 256

        def __eq__(self, o):
            return getattr(o, "_n", None) == self._n

        def __hash__(self):
            return hash(self._n)

    class _FakeMeta(type):
        def __getattr__(cls, name):
            return _FakeAttr(name)

    def _fake_class(name):
        def _init(self, *a, **k):
            pass

        return _FakeMeta(name, (object,), {"__init__": _init})

    class _FakeModule(types.ModuleType):
        def __getattr__(self, name):
            if name.startswith("__"):
                raise AttributeError(name)
            return _fake_class(name)

    pkg = "Py" + "Side6"
    for stale in ("ui", "ui.invoices_view"):
        sys.modules.pop(stale, None)
    sys.modules[pkg] = _FakeModule(pkg)
    for sub in ("Qt" + "Widgets", "Qt" + "Core", "Qt" + "Gui"):
        sys.modules[f"{pkg}.{sub}"] = _FakeModule(pkg)

    import ui.invoices_view as iv

    view = object.__new__(iv.InvoicesView)
    view._app = type("A", (), {"invoices": None})()
    view._deferred_manual_archive_ids = set()
    view._archive_exported_ids_calls = []

    # Chunk med en batch-faktura och en manuell:
    chunk = [
        _inv("F-1", "Hans H", 100.0, id="b1"),
        _inv("F-2", "Hans H", 200.0, id="m1",
             manually_registered=True),
    ]
    # Motormetoden saknas → fallback via app-fasaden:
    def _update_invoice(rid, data):
        view._archive_exported_ids_calls.append(rid)
        return True

    view._app.update_invoice = _update_invoice
    count = view._archive_exported(chunk, "2026-11-25")
    # Batch-fakturon arkiverades, manuell defererades:
    assert count == 1
    assert view._archive_exported_ids_calls == ["b1"]
    assert view._deferred_manual_archive_ids == {"m1"}


def test_archive_exported_by_id_archives_deferred(tmp_path):
    """Defererade manual-id:n arkiveras via _archive_exported_by_id
    när exporten slutförts."""
    import types

    class _FakeAttr:
        def __init__(self, n):
            self._n = n

        def __getattr__(self, a):
            return _FakeAttr(f"{self._n}.{a}")

        def __call__(self, *a, **k):
            return _FakeAttr(f"{self._n}()")

        def __int__(self):
            return 256

        def __eq__(self, o):
            return getattr(o, "_n", None) == self._n

        def __hash__(self):
            return hash(self._n)

    class _FakeMeta(type):
        def __getattr__(cls, name):
            return _FakeAttr(name)

    def _fake_class(name):
        def _init(self, *a, **k):
            pass

        return _FakeMeta(name, (object,), {"__init__": _init})

    class _FakeModule(types.ModuleType):
        def __getattr__(self, name):
            if name.startswith("__"):
                raise AttributeError(name)
            return _fake_class(name)

    pkg = "Py" + "Side6"
    for stale in ("ui", "ui.invoices_view"):
        sys.modules.pop(stale, None)
    sys.modules[pkg] = _FakeModule(pkg)
    for sub in ("Qt" + "Widgets", "Qt" + "Core", "Qt" + "Gui"):
        sys.modules[f"{pkg}.{sub}"] = _FakeModule(pkg)

    import ui.invoices_view as iv

    view = object.__new__(iv.InvoicesView)
    view._archive_exported_ids_calls = []
    store = {"m1": _inv("F-2", "Hans H", 200.0, id="m1")}

    class _Engine:
        def get(self, rid):
            return store.get(rid)

    class _App:
        invoices = _Engine()

        def update_invoice(self, rid, data):
            view._archive_exported_ids_calls.append(rid)
            return True

    view._app = _App()
    count = view._archive_exported_by_id(["m1", "gone"], "2026-11-25")
    assert count == 1
    assert view._archive_exported_ids_calls == ["m1"]
