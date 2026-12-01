"""Direkt årsmapp vid IMPORT (beskod 41).

Användaren: "den skapar ej årsmapp, gör det direkt när fakturan
importerats och flytta den".

ROTORSAK som fixas: arkivering vid registrering no-opade för filer
UTANFÖR bevakade mappar (archive_processed_file kräver bevakad rot —
och användarens bevakade mapp pekar på en död sökväg). Nu: fallback i
_save_invoice som FLYTTAR direkt till ``<mapp>/<år>/`` bredvid filen
(oavsett bevakning), med år-fråga vid saknat datum (interaktivt) och
idempotens (redan rätt årsmapp / fel årsmapp lyfts till rätt).

move_registered_original_into_year_folder är Qt-fri → FUNKTIONELLA
tester här; _save_invoice-kopplingen lås med text-kontrakt.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from ui.duplicate_archive import (  # noqa: E402
    move_registered_original_into_year_folder as move_to_year,
)

VIEW = PROJECT_DIR / "ui" / "scan_import_view.py"


# ── Funktionella tester (Qt-fri modul) ──────────────────────────────


def test_plain_file_moves_into_year_folder(tmp_path):
    f = tmp_path / "faktura.pdf"
    f.write_bytes(b"%PDF")
    out = move_to_year(f, "2024-05-03")
    assert out and Path(out).is_file()
    assert Path(out) == tmp_path / "2024" / "faktura.pdf"
    assert not f.exists()


def test_already_in_correct_year_folder_untouched(tmp_path):
    d = tmp_path / "2024"
    d.mkdir()
    f = d / "faktura.pdf"
    f.write_bytes(b"%PDF")
    out = move_to_year(f, "2024-05-03")
    assert out == str(f)  # oförändrad — aldrig 2024/2024/
    assert f.is_file()


def test_wrong_year_folder_is_lifted_to_correct(tmp_path):
    old = tmp_path / "2023"
    old.mkdir()
    f = old / "faktura.pdf"
    f.write_bytes(b"%PDF")
    out = move_to_year(f, "2024-05-03")
    assert Path(out) == tmp_path / "2024" / "faktura.pdf"
    assert not (old / "faktura.pdf").exists()
    assert not (old / "2024").exists()  # aldrig nästling


def test_name_conflicts_get_counter_suffix(tmp_path):
    (tmp_path / "2024").mkdir()
    (tmp_path / "2024" / "f.pdf").write_bytes(b"a")
    f = tmp_path / "f.pdf"
    f.write_bytes(b"b")
    out = move_to_year(f, "2024-01-01")
    assert Path(out) == tmp_path / "2024" / "f (2).pdf"


def test_missing_file_and_missing_year_do_nothing(tmp_path):
    out = move_to_year(tmp_path / "saknas.pdf", "2024-01-01")
    assert out == str(tmp_path / "saknas.pdf")
    f = tmp_path / "g.pdf"
    f.write_bytes(b"%PDF")
    out2 = move_to_year(f, "")
    # utan datum → mtime-fallback (beskod 24-mönstret) → flyttas
    assert out2 and Path(out2).is_file()


# ── Lås: kopplingen i _save_invoice (alla importvägar) ──────────────


def test_save_invoice_has_direct_year_fallback():
    t = VIEW.read_text(encoding="utf-8")
    assert "(beskod 41) Direkt årsmapp" in t
    assert (
        "move_registered_original_into_year_folder as _year_fn" in t
    )
    # år-fråga när datum saknas (interaktivt; aldrig i tyst auto-import)
    assert "if not archive_date and not silent:" in t
    assert 'tr("watch.archive_year_prompt")' in t
    # flytten uppdaterar archived_attachment → befintlig
    # uppdateringskedja (update_fn + verifikation) tar över
    assert "archived_attachment = moved_direct" in t
    # kör efter bevakar-försöket och före uppdateringen
    i_arch = t.index("archived_attachment = str(")
    i_fb = t.index("(beskod 41) Direkt årsmapp", i_arch)
    i_upd = t.index("if archived_attachment and (", i_fb)
    assert i_arch < i_fb < i_upd


def test_changed_files_still_compile():
    for path in (
        VIEW,
        PROJECT_DIR / "ui" / "duplicate_archive.py",
    ):
        compile(path.read_text(encoding="utf-8"), str(path), "exec")
