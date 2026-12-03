"""Klara per leverantör + valbar exportmapp (beskod 56).

Användaren: "varje leverantör ska få sin egen mapp och inuti den
arkiveras per år", "ska kunna välja exportmapp i inställningar",
"även alla tidigare markerade som betalda ska flyttas + dubbleter
ska flyttas till egen mapp".

Ny struktur: <exportmapp>/Klara/<leverantör>/<år>/ (alla klara,
per leverantör, årsarkiverade) + <exportmapp>/Klara/dubbletter/
(alla dubbletter, EN mapp). Exportmappen väljs i Inställningar
(settings["export_path"], valfri mapp) och används av PDF-export,
data-export och Klara-arkivet. Svepet flyttar alla tidigare
betalda (B-delen) och plattar gamla dubblett-kedjor till
Klara/dubbletter (target_dir); tomma årsmappar städas bort.

supplier_archive_folder_name + migrate(target_dir) +
remove_empty_year_folders är Qt-fria → FUNKTIONELLA tester;
kopplingarna låses med text-kontrakt enligt etablerat mönster.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from ui.duplicate_archive import (  # noqa: E402
    migrate_duplicate_folders,
    remove_empty_year_folders,
    supplier_archive_folder_name,
)

APP = PROJECT_DIR / "app.py"
VIEW = PROJECT_DIR / "ui" / "scan_import_view.py"
WATCH = PROJECT_DIR / "ui" / "watch_folders.py"
HELP = PROJECT_DIR / "ui" / "invoices_helpers.py"
MAINW = PROJECT_DIR / "ui" / "main_window.py"
I18N = PROJECT_DIR / "ui" / "i18n.py"


def _mk(p: Path) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"innehall")
    return p


# ── Leverantörs-mappnamn (funktionell) ───────────────────────────────


def test_supplier_folder_name_sanitizes():
    assert supplier_archive_folder_name("Pilkington") == "Pilkington"
    assert supplier_archive_folder_name("Tadega AB") == "Tadega AB"
    assert supplier_archive_folder_name('A/B"C') == "A_B_C"
    assert supplier_archive_folder_name("  x  ") == "x"
    assert supplier_archive_folder_name("...") == "Okänd leverantör"
    assert supplier_archive_folder_name("") == "Okänd leverantör"


# ── Migrering till EXTERN target (funktionell) ───────────────────────


def test_chains_flatten_into_external_target(tmp_path):
    root = tmp_path / "import"
    deep = root / "dubbletter"
    for _ in range(3):
        deep = deep / "dubbletter"
    _mk(deep / "k.pdf")
    target = tmp_path / "export" / "Klara" / "dubbletter"
    moves = migrate_duplicate_folders(root, target_dir=target)
    assert len(moves) == 1
    assert Path(moves[0][1]) == target / "k.pdf"
    assert Path(moves[0][1]).is_file()
    # gamla kedjor borta ur importmappen
    assert not (root / "dubbletter").exists()


def test_external_target_is_idempotent(tmp_path):
    root = tmp_path / "import"
    _mk(root / "dubbletter" / "dubbletter" / "k.pdf")
    target = tmp_path / "export" / "Klara" / "dubbletter"
    first = migrate_duplicate_folders(root, target_dir=target)
    assert len(first) == 1
    assert migrate_duplicate_folders(root, target_dir=target) == []
    assert len(list(target.iterdir())) == 1


def test_external_target_collisions_safe(tmp_path):
    root = tmp_path / "import"
    _mk(root / "dubbletter" / "a" / "k.pdf")
    _mk(root / "dubbletter" / "b" / "k.pdf")
    target = tmp_path / "export" / "Klara" / "dubbletter"
    moves = migrate_duplicate_folders(root, target_dir=target)
    names = sorted(Path(new).name for _o, new in moves)
    assert names == ["k (2).pdf", "k.pdf"]


def test_default_target_still_import_root(tmp_path):
    root = tmp_path / "import"
    # fil i en KEDJA — filer direkt i målmappen är redan rätt
    _mk(root / "dubbletter" / "dubbletter" / "k.pdf")
    moves = migrate_duplicate_folders(root)
    assert Path(moves[0][1]).parent == root / "dubbletter"


# ── Tomma årsmappar (funktionell) ────────────────────────────────────


def test_empty_year_folders_removed(tmp_path):
    (tmp_path / "2021").mkdir()
    (tmp_path / "2020" / "2020").mkdir(parents=True)
    # kollapsar kaskadvis: 2020/2020 -> 2020 -> (samt 2021)
    assert remove_empty_year_folders(tmp_path) == 3
    assert not (tmp_path / "2021").exists()
    assert not (tmp_path / "2020").exists()


def test_non_empty_year_folders_kept(tmp_path):
    _mk(tmp_path / "2021" / "obetalda-ligger-aldrig-har.pdf")
    _mk(tmp_path / "2022" / "under" / "x.pdf")
    assert remove_empty_year_folders(tmp_path) == 0
    assert (tmp_path / "2021" / "obetalda-ligger-aldrig-har.pdf").is_file()


def test_regular_folders_untouched(tmp_path):
    _mk(tmp_path / "Pilkington" / "x.pdf")
    _mk(tmp_path / "dubbletter" / "y.pdf")
    _mk(tmp_path / "Arkiv" / "z.pdf")
    assert remove_empty_year_folders(tmp_path) == 0
    assert (tmp_path / "Pilkington" / "x.pdf").is_file()


# ── Kopplings-lås (Qt-filer kan inte importeras i sandboxen) ────────


def test_app_uses_klara_per_supplier_and_export_dir():
    t = APP.read_text(encoding="utf-8")
    assert "def export_dir(self)" in t
    assert 'self.export_dir() / "Klara" / folder' in t
    assert "_supplier_folder(supplier_name)" in t
    assert "<leverantör>/<år>/ (beskod 56" in t
    assert "def klara_duplicates_dir(self)" in t
    assert 'self.export_dir() / "Klara" / "dubbletter"' in t
    assert "def _apply_export_base(self)" in t
    assert 'if key == "export_path":' in t
    # gamla confine-under-export-vägarna borta
    assert 'confine_under("exports", self.settings.get' not in t


def test_helpers_get_set_export_base():
    t = HELP.read_text(encoding="utf-8")
    assert "def set_export_base(" in t
    assert "_EXPORT_BASE_OVERRIDE" in t
    assert "if _EXPORT_BASE_OVERRIDE is not None:" in t


def test_watch_targets_klara_dubbletter_with_fallback():
    t = WATCH.read_text(encoding="utf-8")
    dup = t[t.index("def _archive_duplicate_copy"):t.index(
        "def _archive_existing_registered_original"
    )]
    assert 'getattr(self._app, "klara_duplicates_dir", None)' in dup
    assert "self.root_for_path(path) or None" in dup


def test_sweep_passes_target_and_cleans_years():
    t = VIEW.read_text(encoding="utf-8")
    assert "target_dir=dup_target or None" in t
    assert 'getattr(app, "klara_duplicates_dir", None)' in t
    assert "cleaned_dirs += remove_empty_year_folders(root_path)" in t


def test_settings_ui_and_i18n():
    t = MAINW.read_text(encoding="utf-8")
    assert "def _pick_export_folder" in t
    assert "def _refresh_export_dir_label" in t
    assert "def _open_export_folder" in t
    assert 'QFileDialog.getExistingDirectory' in t
    assert 'setter("export_path", picked)' in t
    i = I18N.read_text(encoding="utf-8")
    for key, sv, en in (
        ("settings.export_group", "Exportmapp", "Export folder"),
        ("settings.export_pick", "Välj mapp", "Choose folder"),
        ("settings.export_open", "Öppna", "Open"),
        ("settings.export_saved", "Exportmapp sparad",
         "Export folder saved"),
    ):
        assert f'"{key}":' in i, key
        assert sv in i, sv
        assert en in i, en


def test_changed_files_still_compile():
    for path in (APP, VIEW, WATCH, HELP, MAINW, I18N):
        compile(path.read_text(encoding="utf-8"), str(path), "exec")
