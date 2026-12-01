"""Öppna-importmapp-knappen: aldrig känndöd (beskod 40).

Användaren: "öppna importmapp knapp gör inget" — orsak: bevakad
sökväg som inte längre finns (t.ex. bytt enhetsbokstav Z:\ → E:\)
gav bara en statusrad. Nu: SYNLIG dialog som listar saknade
sökvägar (eller "lägg till bevakad mapp"-tipset), openUrl-fail →
explorer-fallback på Windows, fortfarande fel → varningsdialog.

Qt-filer kan inte importeras i sandboxen (ingen libGL/PySide) —
lås med text-kontrakt + kompilering enligt etablerat mönster.
"""

from __future__ import annotations

from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent

VIEW = PROJECT_DIR / "ui" / "scan_import_view.py"
I18N = PROJECT_DIR / "ui" / "i18n.py"


def _src(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_missing_folders_get_visible_dialog():
    t = _src(VIEW)
    assert "missing: list[str] = []" in t
    assert "missing.append(p)" in t
    assert 'QMessageBox.information(' in t
    assert '"scan.import_folder_missing"' in t
    assert '"scan.import_folder_none_hint"' in t


def test_openurl_fallback_and_failure_warning():
    t = _src(VIEW)
    assert "ok = QDesktopServices.openUrl(" in t
    assert 'subprocess.Popen(["explorer", str(Path(target))])' in t
    assert '"scan.import_folder_open_failed"' in t
    assert "QMessageBox.warning(" in t


def test_i18n_keys_sv_en():
    t = _src(I18N)
    for key, sv, en in (
        ("scan.import_folder_missing", "finns inte längre",
         "no longer exists"),
        ("scan.import_folder_none_hint", "Lägg till en bevakad mapp",
         "Add a watched folder"),
        ("scan.import_folder_open_failed", "Kunde inte öppna mappen",
         "Could not open the folder"),
    ):
        assert f'"{key}":' in t, key
        assert sv in t, sv
        assert en in t, en


def test_module_compiles_and_sys_is_defined():
    t = _src(VIEW)
    compile(t, str(VIEW), "exec")
    # _open_import_folder använder sys.platform — importen finns
    assert "import sys" in t.split("def _open_import_folder")[1][:600]
