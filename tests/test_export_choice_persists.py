"""Vald exportmapp består + original flyttas vid «markerad klar»
(beskod 63).

Två fel rapporterades (beskod 63, skärmdump Inställningar):

1. «När man valt en exportmapp så ska den sparas i en settings» —
   valet SPARADES visserligen i settings.json, men
   _normalize_settings_paths (portabilitets-regeln från tiden före
   beskod 58) skrev vid VARJE start om export_path till "exports" —
   en vald mapp (t.ex. D:\Orginalfakturor) försvann i smyg vid
   omstart, och ingenting flyttades dit längre.

2. «Fakturorna från importmappen ska flyttas till
   D:\Orginalfakturor\<leverantör>\<år> efter att dom blivit
   matchade och satta till markerad klar» — rot-orsak:
   InvoiceEngine._sort_paid_original anropade
   export_dir_chosen/supplier_paid_dir som bor på FakturaApp, men
   motorn hade ingen referens dit → AttributeError inne i
   mark_paid (tyst uppflammad av _safe_mark_paid's except) och i
   svepet (app._sort_paid_original fanns inte på FakturaApp) →
   originalen flyttades ALDRIG vid markering.

Nu (beskod 63):
  • _normalize_settings_paths rör ALDRIG export_path (vald mapp
    består omstart); db_path/backup_path portabilitet kvarstår;
  • InvoiceEngine.bind_app + delegater (export_dir_chosen,
    supplier_paid_dir) → motorns mark_paid/mark_exported_paid
    flyttar originalen; FakturaApp._sort_paid_original-delegat
    tar emot svepets anrop; watched_root_lookup kan även sitta
    på app-kopplingen;
  • statusmenyn (Betald/Arkiverad) flyttar originalen SAMTIDIGT
    (PAID_ARCHIVE_STATUSES), samma spärr som «Markera som betald».

app.py/ui kan inte importeras i sandboxen (PySide6) → text-lås +
funktionalitet för den Qt-fria konstanten (fejk-Qt-import).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

APP = PROJECT_DIR / "app.py"
VIEW = PROJECT_DIR / "ui" / "invoices_view.py"
HELPERS = PROJECT_DIR / "ui" / "invoices_helpers.py"
SWEEP = PROJECT_DIR / "ui" / "scan_import_view.py"

_ENGINE = "class InvoiceEngine"
_PAYMENT = "class PaymentEngine"
_APPCLS = "class FakturaApp"


def _app_slice(start: str, end: str) -> str:
    t = APP.read_text(encoding="utf-8")
    return t[t.index(start):t.index(end)]


# ── 1) Vald exportmapp skrivs ALDRIG över vid start ─────────────────


def test_normalize_never_touches_chosen_export_path():
    t = APP.read_text(encoding="utf-8")
    fn = t[t.index("def _normalize_settings_paths"):t.index(
        "def app_info"
    )]
    assert '"db_path": "data",' in fn
    assert '"backup_path": "bak",' in fn
    # rot-orsaken: export_path fanns i portabilitets-omskrivningen
    assert '"export_path": "exports",' not in fn
    assert "(beskod 63) export_path RÖRS ALDRIG här" in fn
    assert "UNDANTAG: export_path är användarens VALD" in fn
    assert "försvann alltså i smyg vid omstart" in fn


def test_chosen_path_still_persisted_via_settings():
    # valet sparas via set_setting → SettingsManager.set → save()
    # (FakturaApp-slizen — motorn har nu en egen export_dir_chosen)
    t = APP.read_text(encoding="utf-8")
    appcls = t[t.index(_APPCLS):]
    setfn = appcls[appcls.index("def set_setting"):appcls.index(
        "def export_dir_chosen"
    )]
    assert 'self.settings.set(key, value)' in setfn
    assert 'key == "export_path"' in setfn
    # och Exportmapp-väljaren sparar till settings (beskod 56)
    mw = (PROJECT_DIR / "ui" / "main_window.py").read_text(
        encoding="utf-8"
    )
    # rindex: _open_export_folder finns två gånger — den som ligger
    # DIREKT efter _pick_export_folder är den rätta
    pick = mw[mw.index("def _pick_export_folder"):mw.rindex(
        "def _open_export_folder"
    )]
    assert 'setter("export_path", picked)' in pick


def test_startup_applies_chosen_base():
    t = APP.read_text(encoding="utf-8")
    assert "self._apply_export_base()" in t  # vid start (beskod 56/57)


# ── 2) Motorn når FakturaApp (rot-orsak: AttributeError) ────────────


def test_invoice_engine_binds_app_and_delegates():
    eng = _app_slice(_ENGINE, _PAYMENT)
    assert "self._app_host: Any | None = None" in eng
    assert "def bind_app(self, app_host: Any) -> None:" in eng
    assert "self._app_host = app_host" in eng
    # delegater: ingen koppling → False/"" (beskod 58-spärren kvarstår)
    assert "def export_dir_chosen(self) -> bool:" in eng
    assert 'getattr(self._app_host, "export_dir_chosen", None)' in eng
    assert "def supplier_paid_dir(self, supplier_name: str) -> str:" in eng
    assert 'getattr(self._app_host, "supplier_paid_dir", None)' in eng
    # (beskod 65) motorns originalflytt riktar om till
    # IMPORTÅRARKIVET: leverantörens importmapp först, bevakad rot
    # + leverantörsnamn som fallback, export-arkivet lämnas ALDRIG.
    assert 'folder_lookup = getattr(host, "watched_folder_lookup", None)' in eng
    assert 'Path(root) / _safe_supplier_dirname(supplier)' in eng
    assert "new_path = _sort_paid_fn(src, date, base_dir=base_dir or None)" in eng
    assert 'export_fn = getattr(host, "export_dir", None)' in eng
    assert "if not base_dir:\n            return" in eng


def test_faktura_app_binds_engine_and_serves_sweep():
    app_cls = APP.read_text(encoding="utf-8")[
        APP.read_text(encoding="utf-8").index(_APPCLS):
    ]
    assert "self.invoices.bind_app(self)" in app_cls
    # svepet anropar app._sort_paid_original → delegaten tar emot
    assert "def _sort_paid_original(" in app_cls
    assert (
        "self.invoices._sort_paid_original(rid, rec, archived=archived)"
        in app_cls
    )
    # (beskod 65) svepet + statusmenyn går via sort_matched_original
    sweep = SWEEP.read_text(encoding="utf-8")
    assert "app.sort_matched_original(" in sweep
    assert "if supplier:" in sweep


def test_engine_mark_paid_still_sorts_original():
    eng = _app_slice(_ENGINE, _PAYMENT)
    mark = eng[eng.index("def mark_paid"):eng.index(
        "def mark_archived"
    )]
    assert "self._sort_paid_original(rid, rec)" in mark


# ── 3) Statusmenyn «markerad klar» flyttar originalen direkt ────────


def test_status_menu_moves_original_for_paid_statuses():
    t = VIEW.read_text(encoding="utf-8")
    fn = t[t.index("def _set_status_selected"):t.index(
        "def _refresh_selection_label"
    )]
    assert "paid = status in PAID_ARCHIVE_STATUSES" in fn
    assert "rec = self._app.get_invoice(rid) if paid else None" in fn
    assert 'if not self._app.update_invoice(rid, {"status": status}):' in fn
    assert "self._app._sort_paid_original(" in fn
    assert 'archived=status == "Arkiverad",' in fn


def test_paid_archive_statuses_imported_in_both_blocks():
    t = VIEW.read_text(encoding="utf-8")
    assert t.count("        PAID_ARCHIVE_STATUSES,") == 2


def test_paid_archive_statuses_constant():
    t = HELPERS.read_text(encoding="utf-8")
    assert (
        'PAID_ARCHIVE_STATUSES: frozenset[str] = frozenset('
        '{"Betald", "Arkiverad"})' in t
    )
    assert "(beskod 63) KLARA-statusar" in t


# ── 4) Funktionalitet (fejk-Qt-import av helpers) ────────────────────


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

    def __repr__(self) -> str:
        return f"<fake {self._n}>"


class _FakeMeta(type):
    def __getattr__(cls, name: str) -> _FakeAttr:
        return _FakeAttr(name)


def _fake_class(name: str) -> type:
    def _init(self, *a, **k) -> None:
        pass

    return _FakeMeta(name, (object,), {"__init__": _init})


class _FakeModule(types_Module := __import__("types").ModuleType):
    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        return _fake_class(name)


@pytest.fixture()
def fake_qt_helpers(monkeypatch):
    pkg = "Py" + "Side6"
    monkeypatch.setitem(sys.modules, pkg, _FakeModule(pkg))
    for sub in ("Qt" + "Widgets", "Qt" + "Core", "Qt" + "Gui"):
        monkeypatch.setitem(
            sys.modules, f"{pkg}.{sub}", _FakeModule(f"{pkg}.{sub}")
        )
    for stale in ("ui", "ui.invoices_helpers", "ui.typography",
                  "ui.design"):
        monkeypatch.delitem(sys.modules, stale, raising=False)
    import ui.invoices_helpers as ih
    return ih


def test_paid_archive_statuses_values(fake_qt_helpers):
    assert fake_qt_helpers.PAID_ARCHIVE_STATUSES == frozenset(
        {"Betald", "Arkiverad"}
    )
    # KLARA-statusarna är riktiga statusar i appen
    for s in fake_qt_helpers.PAID_ARCHIVE_STATUSES:
        assert s in fake_qt_helpers.INVOICE_STATUSES
        assert s not in fake_qt_helpers.HIDDEN_STATUSES or s == (
            "Arkiverad"
        )


def test_changed_files_still_compile():
    for path in (APP, VIEW, HELPERS, SWEEP):
        compile(path.read_text(encoding="utf-8"), str(path), "exec")
