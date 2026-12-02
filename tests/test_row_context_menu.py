"""Högerklicksmeny på importfaktura: Öppna mapp + Markera filen (beskod 36).

Användaren: "kunna högerklicka på en importfaktura och välja att
öppna mapp och markera den" — två nya val i Import-vyns befintliga
högerklicksmeny:
* ``scan.open_row_folder`` — öppnar radens originalmapp i filhanteraren.
* ``scan.reveal_row_file`` — öppnar mappen med FILEN MARKERAD
  (Windows: ``explorer /select,`` · macOS: ``open -R`` · övriga:
  mappen). Statusmeddelanden återanvänder befintliga nycklar
  (``scan.select_row`` / ``scan.open_missing``).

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


def test_menu_has_both_new_actions():
    t = _src(VIEW)
    assert 'tr("scan.open_row_folder"), self._open_folder_row' in t
    assert 'tr("scan.reveal_row_file"), self._reveal_row_file' in t
    # i befintlig meny, bredvid "Öppna original"
    assert (
        t.index('tr("scan.open_original")')
        < t.index('tr("scan.open_row_folder")')
        < t.index('tr("scan.reveal_row_file")')
    )
    assert 'bind_icon(act_fold, "folder", size=14)' in t
    assert 'bind_icon(act_reveal, "search", size=14)' in t


def test_handlers_and_platform_reveal():
    t = _src(VIEW)
    assert "def _open_folder_row(self) -> None:" in t
    assert "def _reveal_row_file(self) -> None:" in t
    assert "def _reveal_path(self, path: str) -> None:" in t
    assert "def _row_path_or_status(self)" in t
    # plattformsvälj: Windows explorer /select, macOS open -R
    assert '["explorer", "/select,", str(p)]' in t
    assert '["open", "-R", str(p)]' in t
    # övriga plattformar: mappen via QDesktopServices
    assert "QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))" in t
    # (beskod 50) _open_folder_row kör samma robusta kedja som
    # knappen (beskod 47): startfile -> openUrl -> explorer ->
    # varning — aldrig enbart openUrl (strander tyst mot mappar).
    row = t[t.index("def _open_folder_row"):t.index(
        "def _reveal_row_file"
    )]
    assert "self._open_import_folder()" in row
    assert "QDesktopServices.openUrl" not in row


def test_i18n_keys_sv_en():
    t = _src(I18N)
    assert '"scan.open_row_folder":' in t
    assert "Öppna mapp" in t
    assert "Open folder" in t
    assert '"scan.reveal_row_file":' in t
    assert "Markera filen i mappen" in t
    assert "Reveal file in folder" in t
    assert '"scan.reveal_done":' in t
    assert "Filen markerad i mappen" in t
    # återanvända nycklar finns kvar (status vid saknad rad/fil)
    assert '"scan.select_row":' in t
    assert '"scan.open_missing":' in t


def test_changed_files_still_compile():
    for path in (VIEW, I18N):
        compile(_src(path), str(path), "exec")
