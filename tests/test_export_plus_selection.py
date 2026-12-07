"""Markera + tryck plus: valda rader i exporten (beskod 39).

Användaren: "ska kunna kryssa i vilka fakturor som ska vara med på
exporten, eller markera och tryck plus". Kryssrutan finns sedan
beskod 26 — NYTT är plus-/minus-flödet:

* **＋ Markera valda** (eller tangenten ``+``): rader som valts i
  tabellen (radmarkering) kryssas in för export — samma tak
  (EXPORT_MARK_LIMIT = 10) och samma statusmeddelanden som
  kryssrutorna; överflöd sägs tydligt, aldrig tyst.
* **－ Avmarkera valda** (eller ``-``): valda rader avkryssas.

Qt-filer kan inte importeras i sandboxen (ingen libGL/PySide) —
lås med text-kontrakt + kompilering enligt etablerat mönster
(samma stil som tests/test_export_mark_limit.py).
"""

from __future__ import annotations

from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent

VIEW = PROJECT_DIR / "ui" / "invoices_view.py"
I18N = PROJECT_DIR / "ui" / "i18n.py"


def _src(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_plus_minus_buttons_in_export_panel():
    t = _src(VIEW)
    assert "self._btn_mark_plus = make_btn(" in t
    assert 'tr("invoices.mark_plus")' in t
    assert 'bind_icon(self._btn_mark_plus, "add", size=13)' in t
    assert (
        "self._btn_mark_plus.clicked.connect(\n"
        "            self._mark_selected_for_export\n"
        "        )" in t
    )
    assert "self._btn_unmark_minus = make_btn(" in t
    assert (
        "self._btn_unmark_minus.clicked.connect(\n"
        "            self._unmark_selected_for_export\n"
        "        )" in t
    )
    # layouten: plus/minus före Markera visade/Avmarkera
    assert (
        t.index("addWidget(self._btn_mark_plus, stretch=1)")
        < t.index("addWidget(self._btn_mark_shown, stretch=1)")
    )


def test_plus_minus_shortcuts_wired():
    t = _src(VIEW)
    assert 'QShortcut(QKeySequence("+"), self)' in t
    assert 'QShortcut(QKeySequence("-"), self)' in t
    assert (
        "self._sc_mark_plus.activated.connect(\n"
        "            self._mark_selected_for_export\n"
        "        )" in t
    )
    assert (
        "self._sc_unmark_minus.activated.connect(\n"
        "            self._unmark_selected_for_export\n"
        "        )" in t
    )
    # samma kortkommandokontext som övriga vygenvägar
    assert "self._sc_mark_plus, self._sc_unmark_minus," in t


def test_methods_use_selection_cap_and_status():
    t = _src(VIEW)
    assert "def _mark_selected_for_export(self) -> None:" in t
    assert "def _unmark_selected_for_export(self) -> None:" in t
    # återanvänder radvals-accessorn (markera = radmarkering)
    assert "ids = self._selected_ids()" in t
    # (beskod 72) samma MJUKA tak som kryssrutorna: alla valda
    # markeras efter ja-bekräftelse (dialog vid över 10)
    assert "self._confirm_over_mark_limit(" in t
    assert '"invoices.export_mark_limit", n=EXPORT_MARK_LIMIT))' in t
    # tydlig status — aldrig tyst
    assert 'tr("invoices.mark_plus_done", n=len(ids))' in t
    assert 'tr("invoices.mark_plus_select_one")' in t
    assert '"invoices.unmark_minus_done", n=removed' in t
    # tabellen uppdateras (kryssrutorna syns direkt)
    assert t.count("self._apply_table_selection()") >= 3


def test_retranslate_covers_new_buttons():
    t = _src(VIEW)
    assert 'self._btn_mark_plus.setText(tr("invoices.mark_plus"))' in t
    assert (
        'self._btn_unmark_minus.setText(tr("invoices.unmark_minus"))'
        in t
    )


def test_i18n_keys_sv_en():
    t = _src(I18N)
    for key, sv, en in (
        ("invoices.mark_plus", "＋  Markera valda", "＋  Mark selected"),
        ("invoices.unmark_minus", "－  Avmarkera valda", "－  Unmark selected"),
        ("invoices.mark_plus_done", "kryssade in för export", "checked for export"),
        ("invoices.mark_plus_select_one", "tryck sedan +", "then press +"),
    ):
        assert f'"{key}":' in t, key
        assert sv in t, sv
        assert en in t, en
    # befintliga #26-nycklar kvar
    assert '"invoices.mark_shown":' in t
    assert '"invoices.export_mark_limit":' in t


def test_changed_files_still_compile():
    for path in (VIEW, I18N):
        compile(_src(path), str(path), "exec")
