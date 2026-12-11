# -*- coding: utf-8 -*-
"""Fastnade osäkra filer trots manuella matcher (beskod 78).

Använderloggen 2026-12-11 visade tre mekaniska loopar:

  1. 2075223798 / 2075223799 / 2075224411 fastade som
     uncertain:region_ambiguous (mall=-) genom MÅNGA omgångar trots
     manuella matcher. Orsak: leverantörens mall hade många varianter
     och ≥2 av dem läste "komplett men olika" (fakturanr/belopp) på
     samma fil → region_ambiguous för evigt. Redigeringsflödet rensar
     sådana varianter (_reconcile_contradicting_variants, prune=True)
     men MANUELL-matchningsflödet gjorde det aldrig — varje matchning
     lade till EN variant till (13→14) i stället för att rensa den
     felaktiga. Fix: manuell matchning rekoncilerar nu också.

  2. bekräftelser=74->74 två gånger på samma leverantör: samma fil
     räknas EN gång (stabilt ID per sökväg) — användaren matchade om
     SAMMA fastnade dokument. Även fix 1 + fix 3 tar bort loopen.

  3. Registrerade filer låg kvar på sin plats (beskod 45: originalet
     flyttas aldrig vid registrering) men bevakningen hade aldrig
     markera innehållet som bearbetat — vid varje omprov av parkerade
     filer tolkades originalet OM och parkerades/frågades på nytt
     (region_ambiguous/multipage). Fix: vy-registrering markera
     sha256-innehållet som importerat i bevakningens register
     (WatchManager.mark_registered) — samma innehåll importeras
     aldrig två gånger, oavsett vart originalet senare flyttas.

Tester kör RIKTIG logik: plugins.scan_import (Qt-fri) för
rekoncilieringen, fejk-Qt + object.__new__ för vyn (samma mönster
som tests/test_beskod77_manual_and_logs.py).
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


# ── 1: Riktig rekoncilering — felaktig variant rensas ────────────────


def _tpl_entry_with_two_variants() -> dict:
    """Pilkington-lik mall: variant A läser rätt total, variant B
    läser delsumman som total — exakt kombon som ger
    cand_outcomes > 1 → region_ambiguous."""
    good = {
        "fields": {
            "invoice_number": {"label": "Fakturanr"},
            "total_amount": {"label": "Att betala"},
        }
    }
    bad = {
        "fields": {
            "invoice_number": {"label": "Fakturanr"},
            "total_amount": {"label": "Delsumma"},
        }
    }
    return {
        "fields": dict(good["fields"]),
        "variants": [dict(good), dict(bad)],
    }


TEXT = (
    "Pilkington ABC\n"
    "Fakturanr: 2075223798\n"
    "Delsumma: 9 500,00\n"
    "Att betala: 11 000,00\n"
)


def test_contradicting_variant_pruned_on_manual_confirmation():
    """Rekonciliering (prune=True) rensar varianten som bevisligen
    läser fel belopp på den bekräftade fakturan — nästa tolkning av
    SAMMA fil matchar en enda variant i stället för region_ambiguous."""
    templates = {"Pilkington ABC": _tpl_entry_with_two_variants()}
    variants = si.template_variants(templates["Pilkington ABC"])
    assert len(variants) == 2
    good, bad = variants[0], variants[1]
    good_sig = si.template_confirmation_signature(good)
    bad_sig = si.template_confirmation_signature(bad)
    assert good_sig and bad_sig and good_sig != bad_sig

    # Båda läser "komplett" på texten — med olika belopp:
    assert si.apply_template(TEXT, good)["total_amount"] == pytest.approx(
        11000.0
    )
    assert si.apply_template(TEXT, bad)["total_amount"] == pytest.approx(
        9500.0
    )

    replaced, _unconfirmed, _n = si._reconcile_contradicting_variants(
        templates, {}, "Pilkington ABC",
        text=TEXT, path="",
        want_nr="2075223798", want_total=11000.0,
        keep_sig=good_sig, prune=True,
    )
    assert replaced == [bad_sig]
    left_sigs = {
        si.template_confirmation_signature(v)
        for v in si.template_variants(templates["Pilkington ABC"])
    }
    assert left_sigs == {good_sig}
    # Rätt variant läses fortfarande korrekt:
    assert si.apply_template(
        TEXT, si.template_variants(templates["Pilkington ABC"])[0]
    )["total_amount"] == pytest.approx(11000.0)


def test_region_ambiguous_loop_resolves_after_reconcile():
    """Änd-till-änd: före rekoncilieringen ger tolkningen
    region_ambiguous-liknande osäkerhet (två kompletta men olika
    varianter); efter rekoncilieringen läser bara rätt variant."""
    templates = {"Pilkington ABC": _tpl_entry_with_two_variants()}
    learning: dict = {}
    text2 = TEXT  # varianterna blockar varandra

    def _complete_reads(entry: dict) -> set[tuple[str, float]]:
        outs: set[tuple[str, float]] = set()
        for v in si.template_variants(entry):
            found = si.apply_template(text2, v)
            nr = str(found.get("invoice_number", "")).strip()
            try:
                amt = round(float(found.get("total_amount") or 0), 2)
            except (TypeError, ValueError):
                amt = 0.0
            if nr and amt > 0:
                outs.add((nr, amt))
        return outs

    assert len(_complete_reads(templates["Pilkington ABC"])) == 2

    good = si.template_variants(templates["Pilkington ABC"])[0]
    si._reconcile_contradicting_variants(
        templates, learning, "Pilkington ABC",
        text=text2, path="",
        want_nr="2075223798", want_total=11000.0,
        keep_sig=si.template_confirmation_signature(good),
        prune=True,
    )
    assert _complete_reads(templates["Pilkington ABC"]) == {
        ("2075223798", 11000.0)
    }


def test_genuine_variant_for_other_layout_is_never_pruned():
    """En variant som INTE läser kompletta fält på den här fakturan
    (annan layout) är aldrig 'motstridig' — den berörs inte."""
    templates = {"Pilkington ABC": _tpl_entry_with_two_variants()}
    other_layout = {
        "fields": {
            "invoice_number": {"label": "OCR-nummer"},
            "total_amount": {"label": "Totalt att betala"},
        }
    }
    templates["Pilkington ABC"]["variants"].append(dict(other_layout))
    good = si.template_variants(templates["Pilkington ABC"])[0]
    si._reconcile_contradicting_variants(
        templates, {}, "Pilkington ABC",
        text=TEXT, path="",
        want_nr="2075223798", want_total=11000.0,
        keep_sig=si.template_confirmation_signature(good),
        prune=True,
    )
    left = si.template_variants(templates["Pilkington ABC"])
    # Bara den felaktiga Delsumma-varianten rensades; den genuina
    # andra-layout-varianten finns kvar:
    assert len(left) == 2
    left_labels = {
        spec.get("label")
        for v in left for spec in (v.get("fields") or {}).values()
    }
    assert "Delsumma" not in left_labels
    assert "Totalt att betala" in left_labels


# ── 2: Vyn kör rekoncileringen vid manuell matchning ─────────────────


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


def _install_fake_qt(monkeypatch) -> None:
    pkg = "Py" + "Side6"
    subs = ("Qt" + "Widgets", "Qt" + "Core", "Qt" + "Gui")
    monkeypatch.setitem(sys.modules, pkg, _FakeModule(pkg))
    for sub in subs:
        monkeypatch.setitem(sys.modules, f"{pkg}.{sub}", _FakeModule(pkg))


class _FakeSI:
    """Fejk av plugins.scan_import med RIKTIG signatur- +
    rekoncilieringssemantik inspelad."""

    MAX_TEMPLATES_PER_SUPPLIER = si.MAX_TEMPLATES_PER_SUPPLIER

    def __init__(self) -> None:
        self.reconcile_calls: list[dict] = []
        self.saves = 0
        self.store_calls: list[dict] = []
        self.derive_used = False

    # — vy-flödets anrop —
    def find_template(self, templates, name, suppliers=None):
        names = self.template_candidate_names(templates, name)
        return templates.get(names[0]) if len(names) == 1 else None

    def template_candidate_names(self, templates, name):
        key = str(name or "").strip()
        if key in templates:
            return [key]
        return [
            k for k in templates
            if k.lower().startswith(key.lower().split()[0:1][0] if key.split() else "\0")
        ]

    def supplier_template_candidate_names(self, templates, name, suppliers=None):
        return self.template_candidate_names(templates, name)

    def select_supplier_template(self, text, existing, **kw):
        return {"ambiguous": True}  # tvinga fram härledningsvägen

    def _builtin_format_extracts_confirmed(self, *a, **k):
        return False

    def template_variants(self, template, **kw):
        return si.template_variants(template, **kw)

    def template_confirmation_signature(self, template):
        return si.template_confirmation_signature(template)

    def _template_has_core_fields(self, entry):
        return bool(isinstance(entry, dict) and entry.get("fields"))

    def derive_template_from_confirmation(self, text, nr, total, **kw):
        self.derive_used = True
        return {
            "fields": {
                "invoice_number": {"label": "Fakturanr"},
                "total_amount": {"label": "Att betala"},
            }
        }

    def store_supplier_template(self, templates, supplier, candidate, **kw):
        key = str(supplier or "").strip()
        entry = templates.setdefault(key, {})
        entry.setdefault("variants", []).append(dict(candidate))
        entry["fields"] = dict(candidate.get("fields") or {})
        self.store_calls.append({"key": key})
        return key, entry, True

    def save_templates(self, path, templates):
        self.saves += 1
        return True

    def confirmed_template_fields(self, template, found, row):
        return si.confirmed_template_fields(template, found, row)

    def _reconcile_contradicting_variants(
        self, templates, learning, supplier_key, **kw
    ):
        self.reconcile_calls.append(
            {"key": supplier_key, **kw}
        )
        # RIKTIG rensning på fejk-minnet (samma semantik):
        return si._reconcile_contradicting_variants(
            templates, learning, supplier_key, **kw
        )


def _view_with_fake_si(monkeypatch, fake_si, templates, tmp_path):
    _install_fake_qt(monkeypatch)
    for stale in ("ui", "ui.scan_import_view"):
        monkeypatch.delitem(sys.modules, stale, raising=False)
    import ui.scan_import_view as sview

    monkeypatch.setattr(sview, "_scan_module", lambda: fake_si)
    view = object.__new__(sview.ScanImportView)
    view._get_templates = lambda: templates
    view._get_match_learning = lambda: {}
    view._suppliers = lambda: []
    view._templates_file = lambda: tmp_path / "invoice_templates.json"
    view._refresh_templates_btn = lambda: None
    return view


def test_manual_match_reconciles_contradicting_variants(
    monkeypatch, tmp_path
):
    """Manuell matchning (härledd variant) MÅSTE rekonciliera: den
    felaktiga varianten rensas + mallen sparas om. Förut stod den
    kvar och filen fastnade som region_ambiguous för evigt."""
    fake_si = _FakeSI()
    templates = {"Pilkington ABC": _tpl_entry_with_two_variants()}
    view = _view_with_fake_si(monkeypatch, fake_si, templates, tmp_path)
    bad_sig_before = si.template_confirmation_signature(
        si.template_variants(templates["Pilkington ABC"])[1]
    )
    row = {
        "invoice_number": "2075223798",
        "total_amount": 11000.0,
        "date": "2026-12-11",
        "due_date": "",
        "ocr": "",
        "_path": str(tmp_path / "2075223798.pdf"),
        "_text": TEXT,
        "template": "Pilkington ABC",
    }
    name, matched, _fields, derived = (
        view._ensure_verified_template_from_row(row, "Pilkington ABC")
    )
    assert name == "Pilkington ABC"
    assert derived is True and matched is not None
    assert len(fake_si.reconcile_calls) == 1
    call = fake_si.reconcile_calls[0]
    assert call["key"] == "Pilkington ABC"
    assert call["prune"] is True
    assert call["want_nr"] == "2075223798"
    assert call["want_total"] == pytest.approx(11000.0)
    assert call["keep_sig"] == si.template_confirmation_signature(matched)
    assert call["text"] == TEXT
    # Den felaktiga varianten är borta ur minnet:
    left_sigs = {
        si.template_confirmation_signature(v)
        for v in si.template_variants(templates["Pilkington ABC"])
    }
    assert bad_sig_before not in left_sigs
    # Mallen sparades (härledning + rensning):
    assert fake_si.saves >= 2


def test_confirmed_variant_match_also_reconciles(monkeypatch, tmp_path):
    """Äl den ANDRA vägen (befintlig variant matchar de bekräftade
    värdena direkt) rekoncilieras felaktiga grannvarianter bort."""
    fake_si = _FakeSI()
    templates = {"Pilkington ABC": _tpl_entry_with_two_variants()}
    view = _view_with_fake_si(monkeypatch, fake_si, templates, tmp_path)

    class _Sel(_FakeSI):
        def select_supplier_template(self, text, existing, **kw):
            good = si.template_variants(existing)[0]
            return {
                "ambiguous": False,
                "variant": good,
                "found": si.apply_template(TEXT, good),
                "claimed": True,
            }

    sel = _Sel()
    for attr in (
        "find_template", "template_candidate_names",
        "supplier_template_candidate_names", "_builtin_format_extracts_confirmed",
        "template_variants", "template_confirmation_signature",
        "_template_has_core_fields", "store_supplier_template",
        "save_templates", "_reconcile_contradicting_variants",
        "confirmed_template_fields",
    ):
        setattr(sel, attr, getattr(fake_si, attr))
    monkeypatch.setattr(
        "ui.scan_import_view._scan_module", lambda: sel, raising=False
    )
    row = {
        "invoice_number": "2075223798",
        "total_amount": 11000.0,
        "_path": str(tmp_path / "2075223798.pdf"),
        "_text": TEXT,
        "template": "Pilkington ABC",
    }
    _name, matched, _fields, derived = (
        view._ensure_verified_template_from_row(row, "Pilkington ABC")
    )
    assert derived is False and matched is not None
    # Rekoncilieringen spelas in på fake_si (den inspelade metoden
    # delas mellan fejkobjekten) men körs med RIKTIG rensning:
    assert len(fake_si.reconcile_calls) == 1
    assert fake_si.reconcile_calls[0]["prune"] is True
    left_sigs = {
        si.template_confirmation_signature(v)
        for v in si.template_variants(templates["Pilkington ABC"])
    }
    good_sig = si.template_confirmation_signature(
        si.template_variants(templates["Pilkington ABC"])[0]
    )
    assert left_sigs == {good_sig}


# ── 3: mark_registered — registrerat innehåll tolkas aldrig om ───────


class _SignalStub:
    def __init__(self) -> None:
        self.emitted = 0

    def emit(self, *a):
        self.emitted += 1


@pytest.fixture()
def watch_mod(monkeypatch):
    _install_fake_qt(monkeypatch)
    for stale in ("ui", "ui.watch_folders"):
        monkeypatch.delitem(sys.modules, stale, raising=False)
    import ui.watch_folders as wf
    return wf


def _bare_watch(watch_mod, tmp_path):
    import collections
    wm = object.__new__(watch_mod.WatchManager)
    wm._config = {"processed": {}, "parked": []}
    wm._processed_path_keys = set()
    wm._stability_samples = collections.OrderedDict()
    wm._stable_signatures = {}
    wm._hash_cache = collections.OrderedDict()
    wm._scan_seen_keys = set()
    wm._config_file = tmp_path / "watch.json"
    wm.changed = _SignalStub()
    wm._save = lambda: None  # diskraden täcks av semantiktesterna ovan
    return wm


def test_mark_registered_marks_digest_and_path(watch_mod, tmp_path):
    wm = _bare_watch(watch_mod, tmp_path)
    wm.mark_registered(
        "ABCD1234", path="Z:/PDF/Fakturor/inv.pdf",
        invoice_number="2075223798",
    )
    info = wm._config["processed"]["ABCD1234"]
    assert info["result"] == "imported"
    assert info["invoice_number"] == "2075223798"
    assert info["file"] == "inv.pdf"
    assert wm._processed_path_keys


def test_mark_registered_is_idempotent(watch_mod, tmp_path):
    """Befintliga bearbetningsposter (t.ex. bevakningens egna)
    skrivs inte över — bara result bekräftas."""
    wm = _bare_watch(watch_mod, tmp_path)
    wm._config["processed"]["H1"] = {
        "hash": "H1", "path": "Z:/orig.pdf", "file": "orig.pdf",
        "result": "imported", "invoice_number": "X1", "ts": "2026-12-11",
    }
    wm.mark_registered("H1", path="Z:/orig.pdf", invoice_number="X1")
    info = wm._config["processed"]["H1"]
    assert info["ts"] == "2026-12-11"
    assert info["result"] == "imported"


def test_mark_registered_ignores_empty_digest(watch_mod, tmp_path):
    wm = _bare_watch(watch_mod, tmp_path)
    wm.mark_registered("", path="x", invoice_number="X")
    assert wm._config["processed"] == {}
    assert wm.changed.emitted == 0


def test_registered_file_control_check_finds_its_invoice(
    watch_mod, tmp_path,
):
    """Nyckelseam: en vy-registrerad fil som bevakningen ser igen
    (samma sha256) hittas av kontrolläsningsgatlen via fakturanumret
    — filen unprocessas INTE och läses ALDRIG in som 'ny' igen."""
    wm = _bare_watch(watch_mod, tmp_path)
    wm.mark_registered(
        "DIGEST-1", path="Z:/PDF/Fakturor/inv.pdf",
        invoice_number="2075223798",
    )
    wm._invoices = lambda: [
        {
            "supplier": "Pilkington ABC", "invoice_number": "2075223798",
            "attachment": "",
        }
    ]
    wm._resolve_register_supplier = lambda name: str(name or "")
    wm._file_digest = lambda p: "ANNAN"
    entry = {"supplier": "Pilkington ABC"}
    info = wm._config["processed"]["DIGEST-1"]
    inv = wm._find_invoice_for_file(
        entry, tmp_path / "varannan_kopia.pdf", "DIGEST-1", info
    )
    assert inv is not None
    assert inv["invoice_number"] == "2075223798"
