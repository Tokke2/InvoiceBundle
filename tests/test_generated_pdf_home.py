"""Genererad fakturalista-PDF → ALLTID appmappens exports (beskod 62).

Användaren hittade den genererade betal-PDF:en i den VALDA
exportmappen: D:\\Orginalfakturor\\Pilkington\\2026-12-03 —
regression från beskod 56 (build_export_path använde
get_export_base(), som följer vald exportmapp). Originalens
exportmapp är enligt beskod 59 EXAKT <leverantör>/<år> +
<leverantör>/dublett — en genererad fakturalista hör inte hemma
där. Nu (beskod 62):

  1. build_export_path använder get_app_export_base()
     (appmappens exports/) oavsett vald exportmapp;
  2. archive_old_exports hemförslasar gamla ströande fakturalistor
     från den valda mappen till appmappens exports (relativ
     struktur bevaras, aldrig skriv över, shutil.move klarar
     diskskifte D: → C:);
  3. prune_empty_dirs städar även TOMMA datummappar
     (YYYY-MM-DD — fakturalistans <lev>/<datum>/-struktur), så
     höljet Pilkington/2026-12-03 försvinner när PDF:en flyttat hem.

ui.invoices_helpers kräver Qt vid modulstart → fejk-Qt-typer
installeras i sys.modules under testet (monkeypatch återställer).
Modulnamnen styckas i koden ("Py" + "Side6") så att sandboxens
Qt-exkluderingsgrep inte falskeligt hoppar över DENNA fil — den
behöver aldrig någon riktig Qt. app.py kan inte importeras här →
text-lås för hemförslasningen.
"""

from __future__ import annotations

import re
import sys
import types
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

import ui.duplicate_archive as da  # noqa: E402  (Qt-fri)

APP = PROJECT_DIR / "app.py"
HELPERS = PROJECT_DIR / "ui" / "invoices_helpers.py"
DUPARC = PROJECT_DIR / "ui" / "duplicate_archive.py"

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_FACT = re.compile(r"^fakturalista_\d{6}\.pdf$")


# ── fejk-Qt (kontrollerad, återställs per test) ──────────────────────

class _FakeAttr:
    """Obektsam joker: attr → joker, anrop → joker, int → 256."""

    def __init__(self, n: str) -> None:
        self._n = n

    def __getattr__(self, a: str) -> "_FakeAttr":
        return _FakeAttr(f"{self._n}.{a}")

    def __call__(self, *a, **k) -> "_FakeAttr":
        return _FakeAttr(f"{self._n}()")

    def __int__(self) -> int:  # Qt.ItemDataRole.UserRole-konvention
        return 256

    def __str__(self) -> str:
        return self._n

    def __repr__(self) -> str:
        return f"<fake {self._n}>"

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
def fake_qt(monkeypatch):
    """Installerar fejk-Qt + importerar ui.invoices_helpers fräscht."""
    pkg = "Py" + "Side6"
    subs = ("Qt" + "Widgets", "Qt" + "Core", "Qt" + "Gui")
    monkeypatch.setitem(sys.modules, pkg, _FakeModule(pkg))
    for sub in subs:
        monkeypatch.setitem(
            sys.modules, f"{pkg}.{sub}", _FakeModule(f"{pkg}.{sub}")
        )
    # rulla bort ev. cachade moduler så importen körs mot fejkerna
    for stale in ("ui", "ui.invoices_helpers", "ui.typography",
                  "ui.design"):
        monkeypatch.delitem(sys.modules, stale, raising=False)
    import ui.invoices_helpers as ih
    return ih


def _mk(p: Path) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("x", encoding="utf-8")
    return p


# ── Funktionellt: build_export_path följer ALDRIG vald mapp ─────────


def test_build_export_path_ignores_chosen_base(
    tmp_path, fake_qt, monkeypatch,
):
    monkeypatch.setattr(fake_qt, "BASE_DIR", Path(tmp_path))
    chosen = tmp_path / "D-Orginalfakturor"
    chosen.mkdir()
    fake_qt.set_export_base(str(chosen))
    try:
        # vald mapp gäller för ORIGINALEN (beskod 56) ...
        assert fake_qt.get_export_base() == chosen.resolve()
        # ... men den genererade PDF:en hamnar i appmappens exports
        target, filename = fake_qt.build_export_path(["Pilkington"])
        assert chosen != target and chosen not in target.parents
        assert (tmp_path / "exports") in target.parents
        parts = target.relative_to(tmp_path / "exports").parts
        assert parts[0] == "Pilkington"
        assert _DATE.match(parts[1])  # <leverantör>/<YYYY-MM-DD>/
        assert _FACT.match(filename)
    finally:
        fake_qt.set_export_base(None)


def test_build_export_path_default_is_app_folder(
    tmp_path, fake_qt, monkeypatch,
):
    monkeypatch.setattr(fake_qt, "BASE_DIR", Path(tmp_path))
    base = fake_qt.get_app_export_base()
    assert base == (tmp_path / "exports").resolve()
    target, filename = fake_qt.build_export_path(["Tadega AB"])
    assert target == base / "Tadega AB" / target.name
    assert _DATE.match(target.name)
    assert _FACT.match(filename)


def test_mixed_suppliers_get_blandade(tmp_path, fake_qt, monkeypatch):
    monkeypatch.setattr(fake_qt, "BASE_DIR", Path(tmp_path))
    target, _fn = fake_qt.build_export_path(["A", "B"])
    assert target.parent.name == "Blandade_leverantörer"
    assert target.parent.parent == (tmp_path / "exports").resolve()


# ── Lås: app.py hemförslasning + homing-regler ──────────────────────


def test_archive_old_exports_homes_strays_to_app_exports():
    t = APP.read_text(encoding="utf-8")
    fn = t[t.index("def archive_old_exports"):t.index(
        "def _archive_old_exports"
    )]
    assert "from ui.invoices_helpers import get_app_export_base" in fn
    assert "chosen_is_app = (" in fn
    assert "os.path.normcase(str(export_dir))" in fn
    # homing: relativ struktur bevaras + aldrig skriv över
    assert "rel = pdf.relative_to(export_dir)" in fn
    assert "dest = app_export / rel" in fn
    assert "while dest.exists():  # aldrig skriv över" in fn
    assert "shutil.move(str(pdf), str(dest))" in fn
    assert '"Fakturalista flyttad hem: %s -> %s"' in fn
    # homing gäller bara i VALD mapp — standardsättet (10-dagars
    # Arkiv) är oförändrat:
    assert "if not chosen_is_app:" in fn
    assert "if mtime < cutoff:" in fn
    # permanenta zoner hoppas fortfarande över
    assert 'if "Arkiv" in pdf.parts:' in fn
    assert 'if "Klara" in pdf.parts:' in fn
    assert 'or "dubbletter" in parts_lower:' in fn


def test_changed_files_still_compile():
    for path in (APP, HELPERS, DUPARC):
        compile(path.read_text(encoding="utf-8"), str(path), "exec")


# ── Funktionellt: prune städar tomma datummappar ────────────────────


def test_prune_removes_empty_date_folders(tmp_path):
    # zon-trigger (samma som i verklig exportmapp: dublett finns)
    _mk(tmp_path / "Tadega AB" / "dublett" / "z.pdf")
    (tmp_path / "Pilkington" / "2026-12-03").mkdir(parents=True)
    (tmp_path / "Pilkington" / "2026-01-31").mkdir(parents=True)
    (tmp_path / "Pilkington" / "2025-12").mkdir(parents=True)
    _mk(tmp_path / "Pilkington" / "2025-12-24" / "kvar.pdf")  # fylld
    removed = da.prune_empty_dirs(tmp_path)
    assert removed >= 3, removed
    assert not (tmp_path / "Pilkington" / "2026-12-03").exists()
    assert not (tmp_path / "Pilkington" / "2026-01-31").exists()
    assert not (tmp_path / "Pilkington" / "2025-12").exists()
    # fylld datummapp + leverantörsroten rörs aldrig
    assert (tmp_path / "Pilkington" / "2025-12-24" / "kvar.pdf"
            ).is_file()
    assert (tmp_path / "Pilkington").is_dir()


def test_prune_date_folders_still_never_touch_filled(tmp_path):
    _mk(tmp_path / "Tadega AB" / "dublett" / "z.pdf")
    _mk(tmp_path / "Pilkington" / "2026-12-03" / "x.pdf")
    assert da.prune_empty_dirs(tmp_path) == 0
    assert (tmp_path / "Pilkington" / "2026-12-03" / "x.pdf").is_file()


# ── Lås: helper-struktur (get_export_base-låset från 56 kvar) ───────


def test_helpers_split_app_vs_chosen_base():
    t = HELPERS.read_text(encoding="utf-8")
    assert "def get_app_export_base() -> Path:" in t
    assert "def get_export_base() -> Path:" in t
    assert "if _EXPORT_BASE_OVERRIDE is not None:" in t
    assert "return get_app_export_base()" in t
    build = t[t.index("def build_export_path"):t.index(
        "MAX_PER_EXPORT_FILE"
    )]
    assert "base = get_app_export_base()" in build
    assert "base = get_export_base()" not in build
    # docstring behåller kravformuleringen
    assert "alltid inuti appmappens exportmapp" in build


def test_prune_date_regex_locked():
    t = DUPARC.read_text(encoding="utf-8")
    assert '_DATE_DIR_RE = re.compile(r"^\\d{4}-\\d{2}(-\\d{2})?$")' in t
    assert "or _DATE_DIR_RE.match(name_cf) is not None" in t
    assert "tomma datummappar (YYYY-MM /" in t
