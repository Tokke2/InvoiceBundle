# -*- coding: utf-8 -*-
"""
LogView — egen flik för systemloggen (felsökning).

Idén: felsökning ska ta sekunder, inte letande i filer.
Vyn läser logs/app.log (JSONL — samma fil som advanced_logger
skriver), visar även FÖREGÅENDE sessioner (krascher syns!), och ger:

* Felbanner med "visa senaste felet" (hoppa direkt till felet)
* Filter: nivå, fritext, endast-fel, endast-denna-session
* 🔖 Markering: tryck Markera → återskapa felet → "Kopiera efter
  markering" ger exakt de rader som hör till felet
* 📋 Felsökningspaket: ETT klick kopierar version, miljö,
  inställningar, dataräkning, senaste felen med tracebacks och
  loggens slut — redo att klistra in i mejl eller AI-chatt.
* Live-uppdatering (pausbar), auto-scroll, detaljruta med
  traceback, export av visade rader och "öppna loggmapp".

De rena hjälpfunktionerna (parse/filter/format) är testbara utan Qt.
"""
from __future__ import annotations

import json
import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

try:
    from ui.design import (
        FlowLayout, ICON_HEADER_PX, MARGIN, SPACING,
        TABLE_CELL_PADDING_COMFORTABLE_PX, TABLE_ROW_HEIGHT_COMFORTABLE,
        app_icon_pixmap, header_font,
    )
except Exception:  # pragma: no cover
    ICON_HEADER_PX = 28  # type: ignore[no-redef]
    MARGIN = 16  # type: ignore[no-redef]
    SPACING = 10  # type: ignore[no-redef]
    TABLE_ROW_HEIGHT_COMFORTABLE = 42  # type: ignore[no-redef]
    TABLE_CELL_PADDING_COMFORTABLE_PX = 7  # type: ignore[no-redef]
    FlowLayout = QHBoxLayout  # type: ignore[misc, assignment]

    def app_icon_pixmap(size: int = 28):  # type: ignore[no-redef]
        return QPixmap()

    def header_font():  # type: ignore[no-redef]
        return QFont("Segoe UI", 17, QFont.Weight.Bold)

try:
    from ui.typography import (
        make_mono_font, make_tabular_font, set_item_font,
        set_table_default_row_height,
    )
except Exception:  # pragma: no cover
    def make_mono_font(size: int = 10, bold: bool = False) -> QFont:  # type: ignore[no-redef]
        f = QFont("Consolas", size)
        if bold:
            f.setBold(True)
        return f

    def make_tabular_font(size: int = 11, bold: bool = False) -> QFont:  # type: ignore[no-redef]
        f = QFont("Segoe UI", size)
        if bold:
            f.setBold(True)
        return f

    def set_item_font(item: Any, font: Any) -> None:
        item.setFont(font)

    def set_table_default_row_height(table: Any, height: int) -> None:  # type: ignore[no-redef]
        table.verticalHeader().setDefaultSectionSize(height)

try:
    from ui.icons import attach_search_icon, bind_icon, refresh_bound_icons
except Exception:  # pragma: no cover
    def bind_icon(target: Any, *_a: Any, **_kw: Any) -> Any:  # type: ignore[no-redef]
        return target

    def attach_search_icon(target: Any, *_a: Any, **_kw: Any) -> Any:  # type: ignore[no-redef]
        return target

    def refresh_bound_icons(*_a: Any, **_kw: Any) -> None:  # type: ignore[no-redef]
        pass

try:
    from ui.i18n import tr
except Exception:  # pragma: no cover - fristående körning
    try:
        from i18n import tr  # type: ignore[no-redef]
    except Exception:
        def tr(key: str, **_f: object) -> str:  # type: ignore[no-redef]
            return key

log = logging.getLogger("LogView")

#: Max antal rader som läses in från loggfilens slut.
MAX_LINES = 4000
#: Max antal byte som läses vid svansläsning (sparar RAM på stora loggfiler).
MAX_TAIL_BYTES = 768 * 1024

LEVEL_ORDER: dict[str, int] = {
    "TRACE": 5, "DEBUG": 10, "PERF": 10, "INFO": 20,
    "AUDIT": 25, "WARNING": 30, "WARN": 30,
    "ERROR": 40, "CRITICAL": 50, "FATAL": 50,
}

LEVEL_BG: dict[str, str] = {
    "ERROR": "#7a1f1f", "CRITICAL": "#7a1f1f", "FATAL": "#7a1f1f",
    "WARNING": "#6b5410", "WARN": "#6b5410",
    "INFO": "#1d4e2e", "AUDIT": "#274b63", "DEBUG": "#3a3f44",
    "TRACE": "#3a3f44", "PERF": "#4a2d5e",
}

LEVEL_BADGE_LIGHT: dict[str, tuple[str, str]] = {
    "ERROR": ("#fde8ea", "#9f1239"),
    "CRITICAL": ("#fde8ea", "#9f1239"),
    "FATAL": ("#fde8ea", "#9f1239"),
    "WARNING": ("#fef3c7", "#92400e"),
    "WARN": ("#fef3c7", "#92400e"),
    "INFO": ("#dcfce7", "#166534"),
    "AUDIT": ("#e0f2fe", "#075985"),
    "DEBUG": ("#f1f5f9", "#334155"),
    "TRACE": ("#f1f5f9", "#334155"),
    "PERF": ("#f3e8ff", "#6b21a8"),
}

DEFAULT_LOG_FILE = (
    Path(__file__).resolve().parent.parent / "logs" / "app.log"
)


# ═════════════════════════════════════════════════════════════════════
#  RENA HJÄLPARE (testbara utan Qt)
# ═════════════════════════════════════════════════════════════════════

def parse_log_text(text: str) -> list[dict]:
    """JSONL → poster. Icke-JSON-rader behålls som råa INFO-poster."""
    entries: list[dict] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise ValueError("inte ett objekt")
        except Exception:
            entries.append({
                "ts": "", "level": "INFO", "logger": "-",
                "action": "", "msg": line, "raw": line,
            })
            continue
        entries.append({
            "ts": str(obj.get("ts", "") or ""),
            "level": str(obj.get("level", "INFO") or "INFO").upper(),
            "logger": str(obj.get("logger", "-") or "-"),
            "action": str(obj.get("action", "") or ""),
            "msg": str(obj.get("msg", "") or ""),
            "loc": str(obj.get("loc", "") or ""),
            "exc": str(obj.get("exc", "") or ""),
            "ctx": obj.get("ctx") or {},
            "raw": line,
        })
    return entries


def last_session_start(entries: list[dict]) -> str:
    """ts för senaste sessionsstart ('' om ingen hittas)."""
    for e in reversed(entries):
        if e.get("action") == "START" or str(
            e.get("msg", "")
        ).startswith("Programmet startar"):
            return str(e.get("ts", ""))
    return ""


def filter_entries(
    entries: list[dict],
    min_level: str = "ALL",
    search: str = "",
    only_errors: bool = False,
    session_start: str = "",
) -> list[dict]:
    """Filtrerar poster på nivå/sök/fel/session (ISO-ts som sträng)."""
    out: list[dict] = []
    min_no = LEVEL_ORDER.get(str(min_level).upper(), 0) if min_level else 0
    needle = search.strip().lower()
    for e in entries:
        lvl = LEVEL_ORDER.get(str(e.get("level", "INFO")).upper(), 20)
        if only_errors:
            if lvl < LEVEL_ORDER["ERROR"]:
                continue
        elif lvl < min_no:
            continue
        if session_start and str(e.get("ts", "")) < session_start:
            continue
        if needle:
            hay = " ".join([
                str(e.get("msg", "")), str(e.get("logger", "")),
                str(e.get("action", "")), str(e.get("exc", "")),
            ]).lower()
            if needle not in hay:
                continue
        out.append(e)
    return out


def count_levels(entries: list[dict]) -> tuple[int, int]:
    """(antal fel, antal varningar)."""
    errors = sum(
        1 for e in entries
        if LEVEL_ORDER.get(str(e.get("level", "")).upper(), 0)
        >= LEVEL_ORDER["ERROR"]
    )
    warnings = sum(
        1 for e in entries
        if LEVEL_ORDER.get(str(e.get("level", "")).upper(), 0)
        == LEVEL_ORDER["WARNING"]
    )
    return errors, warnings


def format_entry_text(e: dict) -> str:
    """En post som läsbar textrad (+ indenterad traceback)."""
    parts = [
        str(e.get("ts", "")), f"[{e.get('level', 'INFO')}]",
        str(e.get("logger", "-")),
    ]
    if e.get("action"):
        parts.append(str(e["action"]))
    line = "  ".join(p for p in parts if p)
    line += f"  —  {e.get('msg', '')}"
    if e.get("loc"):
        line += f"  ({e['loc']})"
    if e.get("exc"):
        line += "\n" + "\n".join(
            "    " + ln for ln in str(e["exc"]).splitlines()
        )
    return line


def format_entries_text(entries: list[dict]) -> str:
    return "\n".join(format_entry_text(e) for e in entries)


_UI_NOISE_ACTIONS = {"UI_CLICK", "UI_FOCUS", "UI_WHEEL"}


def _is_ui_noise(e: dict) -> bool:
    """Ren UI-trace (klick/fokus/skroll) — buller i ett
    felsökningspaket; den riktiga loggen finns kvar i filen."""
    return (
        str(e.get("logger", "")) == "QtUI"
        and str(e.get("action", "")) in _UI_NOISE_ACTIONS
    )


def _error_key(e: dict) -> str:
    """Gruppnyckel för likadana fel: meddelandets början före
    tillfälliga detaljer (t.ex. temporärfilens slumpnamn i
    "JSON save error (...): [WinError 5] ... 'x.tmp'")."""
    msg = str(e.get("msg", ""))
    head = msg.split(": [", 1)[0]
    return f"{e.get('level', '')}/{e.get('logger', '')}/{head[:110]}"


def _collapse_errors(
    errors: list[dict],
) -> list[tuple[int, dict]]:
    """Slår ihop på varandra följande likadana fel → (antal,
    senaste posten). En felstorm (antivirus-låsning som ger
    samma WinError 5 femton gånger) blir EN rad med ×N i
    paketet i stället för att dränka alla andra fel."""
    groups: list[tuple[str, int, dict]] = []
    for e in errors:
        key = _error_key(e)
        if groups and groups[-1][0] == key:
            k, n, _prev = groups[-1]
            groups[-1] = (k, n + 1, e)
        else:
            groups.append((key, 1, e))
    return [(n, e) for _k, n, e in groups]


def format_diagnostics(
    entries: list[dict], meta: dict[str, Any]
) -> str:
    """
    Felsökningspaketet: miljö + senaste fel + loggslut som ren text.
    Avsett att klistras in i mejl/chatt — bara fakta, inga hemligheter.
    """
    lines: list[str] = []
    lines.append("═══ FAKTURARÄKNAREN — FELSÖKNINGSPAKET ═══")
    for key in (
        "generated", "app", "os", "python", "qt",
        "language", "theme", "log_file", "log_size_kb",
        "suppliers", "invoices", "invoices_active",
        "invoices_archived", "watch_folders",
    ):
        if meta.get(key) not in (None, ""):
            lines.append(f"{key}: {meta[key]}")
    marker = str(meta.get("marker_ts") or "")
    if marker:
        lines.append(f"marker: {marker}")

    if marker:
        scope = [e for e in entries if str(e.get("ts", "")) >= marker]
    else:
        scope = entries

    cleared_before = str(meta.get("errors_cleared_before") or "")
    all_errors = [
        e for e in entries
        if LEVEL_ORDER.get(str(e.get("level", "")).upper(), 0)
        >= LEVEL_ORDER["ERROR"]
        and (not cleared_before or str(e.get("ts", "")) > cleared_before)
    ]
    shown_errors = _collapse_errors(all_errors)[-15:]
    lines.append("")
    lines.append(f"── Senaste fel ({len(shown_errors)}) ──")
    for times, entry in shown_errors:
        text = format_entry_text(entry)
        if times > 1:
            text += f"  (samma fel ×{times})"
        lines.append(text)
    if not shown_errors:
        if cleared_before:
            lines.append(f"(inga olösta fel sedan rensning {cleared_before})")
        else:
            lines.append("(inga ERROR/CRITICAL i inläst logg)")

    watch_lines = [
        str(x) for x in (meta.get("watch_lines") or [])
    ]
    if watch_lines:
        lines.append("")
        lines.append("── Bevakade mappar ──")
        lines.extend(watch_lines)

    scan_entries = [
        e for e in scope
        if "SCAN_WATCH" in str(e.get("msg", ""))
        or "SCAN_WATCH" in str(e.get("action", ""))
    ][-25:]
    lines.append("")
    lines.append("── Skanning bevakade mappar (SCAN_WATCH) ──")
    if scan_entries:
        lines.extend(format_entry_text(e) for e in scan_entries)
    else:
        lines.append(
            "(inga SCAN_WATCH-rader i inläst logg — ingen "
            "bevakningsskanning har loggats i den här loggfilen)"
        )

    learning_lines = [
        str(x) for x in (meta.get("learning_lines") or [])
    ]
    if learning_lines:
        lines.append("")
        lines.append("── Självlärande & malljämförelse ──")
        lines.extend(learning_lines)

    if marker:
        lines.append("")
        lines.append("── Logg efter markering ──")
    else:
        lines.append("")
        lines.append("── Loggens slut (senaste 60) ──")
    tail = scope[-60:]
    cleaned = [e for e in scope if not _is_ui_noise(e)][-60:]
    if cleaned:
        tail = cleaned
    lines.extend(format_entry_text(e) for e in tail)
    lines.append("═══ SLUT ═══")
    return "\n".join(lines)


# ═════════════════════════════════════════════════════════════════════
#  VYN
# ═════════════════════════════════════════════════════════════════════

class LogView(QWidget):
    """Loggflik: historik + live, filter, markering, felsökningspaket."""

    def __init__(
        self,
        app: Any,
        parent: QWidget | None = None,
        log_file: Path | None = None,
    ) -> None:
        super().__init__(parent)
        self._app = app
        self._log_file = Path(log_file) if log_file else DEFAULT_LOG_FILE
        self._all_entries: list[dict] = []
        self._shown: list[dict] = []
        self._marker_ts: str = ""
        self._paused = False
        self._dark = True
        self._current_theme: dict = {}
        self._last_size = -1
        self._last_mtime = 0.0

        self._build_ui()
        self._reload_from_file(scroll_bottom=True)
        self.retranslate()

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.VeryCoarseTimer)
        self._timer.setInterval(1500)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    # ── UI-bygge ──────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN - 4)
        root.setSpacing(SPACING)

        self._lbl_title = QLabel()
        self._lbl_title.setFont(header_font())
        head = QHBoxLayout()
        _pix = app_icon_pixmap(ICON_HEADER_PX)
        if not _pix.isNull():
            _mark = QLabel()
            _mark.setPixmap(_pix)
            _mark.setStyleSheet("background:transparent;")
            head.addWidget(_mark)
        head.addWidget(self._lbl_title)
        head.addStretch()
        root.addLayout(head)

        # Felbanner (dold när inga fel finns)
        banner_row = QHBoxLayout()
        banner_row.setContentsMargins(0, 0, 0, 0)
        banner_row.setSpacing(8)
        self._lbl_banner = QLabel()
        self._lbl_banner.setWordWrap(True)
        self._lbl_banner.setStyleSheet(
            "background:#4c161b; color:#ffd7d7; border:1px solid #f87171;"
            " border-radius:10px; padding:11px 16px; font-weight:600;"
        )
        self._btn_goto_error = QPushButton()
        self._btn_goto_error.setProperty("danger", "true")
        bind_icon(self._btn_goto_error, "alert", size=14, role="on_accent")
        self._btn_goto_error.clicked.connect(self._goto_last_error)
        banner_row.addWidget(self._lbl_banner, stretch=1)
        banner_row.addWidget(self._btn_goto_error)
        self._banner_widget = QWidget()
        self._banner_widget.setLayout(banner_row)
        self._banner_widget.setVisible(False)
        root.addWidget(self._banner_widget)

        # Filterrad (luftig: generös spacing mellan kontroller)
        row1 = QHBoxLayout()
        row1.setSpacing(SPACING)
        self._lbl_level = QLabel()
        row1.addWidget(self._lbl_level)
        self._cmb_level = QComboBox()
        for name in ("ALL", "TRACE", "DEBUG", "INFO", "WARNING",
                     "ERROR", "CRITICAL"):
            self._cmb_level.addItem(name, name)
        self._cmb_level.setCurrentText("INFO")
        self._cmb_level.currentIndexChanged.connect(self._refresh_table)
        row1.addWidget(self._cmb_level)
        self._search = QLineEdit()
        self._search.setMinimumWidth(220)
        self._search.setClearButtonEnabled(True)
        attach_search_icon(self._search, size=14)
        self._search.textChanged.connect(self._refresh_table)
        row1.addWidget(self._search, stretch=1)
        self._chk_errors = QCheckBox()
        self._chk_errors.stateChanged.connect(self._refresh_table)
        row1.addWidget(self._chk_errors)
        self._chk_session = QCheckBox()
        self._chk_session.stateChanged.connect(self._refresh_table)
        row1.addWidget(self._chk_session)
        root.addLayout(row1)

        # Knapprad (FlowLayout så alla knappar bryter snyggt på smal skärm)
        row2 = FlowLayout(spacing=SPACING)
        self._btn_refresh = QPushButton()
        bind_icon(self._btn_refresh, "refresh", size=14)
        self._btn_refresh.clicked.connect(
            lambda: self._reload_from_file(scroll_bottom=True)
        )
        self._btn_pause = QPushButton()
        bind_icon(self._btn_pause, "pause", size=14)
        self._btn_pause.clicked.connect(self._toggle_pause)
        self._btn_mark = QPushButton()
        bind_icon(self._btn_mark, "mark", size=14)
        self._btn_mark.clicked.connect(self._set_marker)
        self._btn_copy_marked = QPushButton()
        bind_icon(self._btn_copy_marked, "duplicate", size=14)
        self._btn_copy_marked.clicked.connect(self._copy_after_marker)
        self._btn_copy_diag = QPushButton()
        self._btn_copy_diag.setProperty("accent", "true")
        bind_icon(self._btn_copy_diag, "diagnostics", size=14, role="on_accent")
        self._btn_copy_diag.clicked.connect(self._copy_diagnostics)
        self._btn_copy_learning = QPushButton()
        bind_icon(self._btn_copy_learning, "learn", size=14)
        self._btn_copy_learning.clicked.connect(self._copy_learning_log)
        self._btn_copy_all = QPushButton()
        bind_icon(self._btn_copy_all, "duplicate", size=14)
        self._btn_copy_all.clicked.connect(self._copy_all)
        self._btn_open_dir = QPushButton()
        bind_icon(self._btn_open_dir, "folder", size=14)
        self._btn_open_dir.clicked.connect(self._open_log_dir)
        self._btn_errors = QPushButton()
        bind_icon(self._btn_errors, "alert", size=14)
        self._btn_errors.clicked.connect(self._collect_all_errors)
        self._btn_clean_errors = QPushButton()
        bind_icon(self._btn_clean_errors, "check", size=14)
        self._btn_clean_errors.clicked.connect(self._on_clean_errors_clicked)
        self._btn_export = QPushButton()
        bind_icon(self._btn_export, "export", size=14)
        self._btn_export.clicked.connect(self._export_shown)
        self._btn_reset = QPushButton()
        bind_icon(self._btn_reset, "clean", size=14)
        self._btn_reset.clicked.connect(self._reset_filters)
        for b in (self._btn_refresh, self._btn_pause, self._btn_mark,
                  self._btn_copy_marked, self._btn_copy_diag,
                  self._btn_copy_learning, self._btn_copy_all,
                  self._btn_open_dir, self._btn_errors,
                  self._btn_clean_errors,
                  self._btn_export, self._btn_reset):
            b.setMinimumHeight(38)
            b.setMinimumWidth(0)
            row2.addWidget(b)
        root.addLayout(row2)

        # Tabell (luftig: bekväm radhöjd + cell-padding)
        self._table = QTableWidget(0, 5)
        self._table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self._table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self._table.verticalHeader().setVisible(False)
        set_table_default_row_height(self._table, TABLE_ROW_HEIGHT_COMFORTABLE)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        self._table.setWordWrap(False)
        self._table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self._table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        hdr = self._table.horizontalHeader()
        hdr.setStretchLastSection(True)
        self._table.setColumnWidth(0, 145)
        self._table.setColumnWidth(1, 86)
        self._table.setColumnWidth(2, 140)
        self._table.setColumnWidth(3, 130)
        self._table.itemSelectionChanged.connect(self._on_select)
        self._table.itemDoubleClicked.connect(
            lambda _i: self._copy_selected()
        )

        # Detaljruta (full post + traceback) i justerbar vertikal delare
        self._detail = QPlainTextEdit()
        self._detail.setReadOnly(True)
        self._detail.setMinimumHeight(96)
        self._detail.setFont(make_mono_font(10))

        self._splitter = QSplitter(Qt.Orientation.Vertical)
        self._splitter.setChildrenCollapsible(False)
        self._splitter.addWidget(self._table)
        self._splitter.addWidget(self._detail)
        self._splitter.setStretchFactor(0, 3)
        self._splitter.setStretchFactor(1, 1)
        self._splitter.setSizes([440, 150])
        root.addWidget(self._splitter, stretch=1)

        row3 = FlowLayout(spacing=SPACING)
        self._btn_copy_row = QPushButton()
        self._btn_copy_row.setMinimumHeight(34)
        bind_icon(self._btn_copy_row, "duplicate", size=14)
        self._btn_copy_row.clicked.connect(self._copy_selected)
        row3.addWidget(self._btn_copy_row)
        self._chk_scroll = QCheckBox()
        self._chk_scroll.setChecked(True)
        row3.addWidget(self._chk_scroll)
        self._chk_auto_clean = QCheckBox()
        try:
            _ac_val = bool(
                self._app.get_setting("auto_clean_resolved_errors", True)
            )
        except Exception:
            _ac_val = True
        self._chk_auto_clean.setChecked(_ac_val)
        self._chk_auto_clean.toggled.connect(self._on_auto_clean_toggled)
        row3.addWidget(self._chk_auto_clean)
        self._lbl_info = QLabel()
        self._lbl_info.setWordWrap(False)
        row3.addWidget(self._lbl_info)
        root.addLayout(row3)

    # ── Data ──────────────────────────────────────────────────────────

    @staticmethod
    def _read_tail_text(path: Path, max_bytes: int = MAX_TAIL_BYTES) -> str:
        """Läser högst *max_bytes* från filens slut för snabb och snål laddning."""
        size = path.stat().st_size
        if size <= max_bytes:
            return path.read_text(encoding="utf-8", errors="replace")
        with path.open("rb") as fh:
            fh.seek(max(0, size - max_bytes))
            raw = fh.read()
        # Hoppa över ev. avhuggen första rad mitt i en UTF-8-sekvens
        nl = raw.find(b"\n")
        if nl >= 0:
            raw = raw[nl + 1:]
        return raw.decode("utf-8", errors="replace")

    def _reload_from_file(self, scroll_bottom: bool = False) -> None:
        try:
            if self._log_file.exists():
                stat = self._log_file.stat()
                prev_size = self._last_size
                if (
                    0 < prev_size < stat.st_size
                    and (stat.st_size - prev_size) <= MAX_TAIL_BYTES
                    and self._all_entries
                ):
                    # Inkrementell tilläggsläsning: parsa bara nya rader!
                    with self._log_file.open("rb") as fh:
                        fh.seek(prev_size)
                        delta = fh.read().decode("utf-8", errors="replace")
                    new_entries = parse_log_text(delta)
                    if new_entries:
                        self._all_entries = (
                            self._all_entries + new_entries
                        )[-MAX_LINES:]
                else:
                    text = self._read_tail_text(self._log_file)
                    self._all_entries = parse_log_text(
                        "\n".join(text.splitlines()[-MAX_LINES:])
                    )
                self._last_size = stat.st_size
                self._last_mtime = stat.st_mtime
            else:
                self._all_entries = []
                self._last_size = -1
                self._last_mtime = 0.0
        except Exception as exc:
            log.warning("LogView: kunde inte läsa loggfil: %s", exc)
            self._all_entries = []
        self._refresh_table(scroll_bottom=scroll_bottom)
        self._update_banner()

    def _fit_columns(self) -> None:
        """Anpassar loggkolumnerna efter aktiv fontstorlek och bredd."""
        try:
            from PySide6.QtGui import QFontMetrics

            tbl = self._table
            vp = tbl.viewport().width()
            if vp < 120:
                return
            fm = QFontMetrics(make_tabular_font(11))
            w_time = max(125, fm.horizontalAdvance("11-23 11:19:42") + 24)
            w_lvl = max(84, fm.horizontalAdvance("CRITICAL") + 26)
            rem = max(240, vp - w_time - w_lvl)
            w_logger = min(180, max(110, int(rem * 0.20)))
            w_action = min(170, max(100, int(rem * 0.18)))
            hdr = tbl.horizontalHeader()
            hdr.blockSignals(True)
            tbl.setColumnWidth(0, w_time)
            tbl.setColumnWidth(1, w_lvl)
            tbl.setColumnWidth(2, w_logger)
            tbl.setColumnWidth(3, w_action)
            hdr.blockSignals(False)
        except Exception:
            pass

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_columns()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._fit_columns()
        if hasattr(self, "_timer") and not self._paused:
            self._tick()
            if not self._timer.isActive():
                self._timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        if hasattr(self, "_timer") and self._timer.isActive():
            self._timer.stop()

    def _tick(self) -> None:
        if self._paused:
            return
        try:
            if not self._log_file.exists():
                return
            stat = self._log_file.stat()
            if (stat.st_size, stat.st_mtime) != (
                self._last_size, self._last_mtime
            ):
                self._reload_from_file(
                    scroll_bottom=self._chk_scroll.isChecked()
                )
        except Exception:
            pass

    def _current_filter_result(self) -> list[dict]:
        session = ""
        if self._chk_session.isChecked():
            session = last_session_start(self._all_entries)
        return filter_entries(
            self._all_entries,
            min_level=str(self._cmb_level.currentData() or "ALL"),
            search=self._search.text(),
            only_errors=self._chk_errors.isChecked(),
            session_start=session,
        )

    def _refresh_table(self, scroll_bottom: bool = False) -> None:
        self._shown = self._current_filter_result()
        tbl = self._table
        tab_font = make_tabular_font(11)
        tbl.setUpdatesEnabled(False)
        try:
            tbl.setRowCount(len(self._shown))
            for r, e in enumerate(self._shown):
                lvl = str(e.get("level", "INFO"))
                values = [
                    str(e.get("ts", ""))[5:19].replace("T", " "),
                    lvl,
                    str(e.get("logger", "-")),
                    str(e.get("action", "")),
                    str(e.get("msg", "")),
                ]
                for c, val in enumerate(values):
                    item = QTableWidgetItem(val)
                    if c == 0:
                        set_item_font(item, tab_font)
                    elif c == 1:
                        if self._dark:
                            bg = LEVEL_BG.get(lvl.upper())
                            if bg:
                                item.setBackground(QColor(bg))
                                item.setForeground(QColor("#ffffff"))
                        else:
                            badge = LEVEL_BADGE_LIGHT.get(lvl.upper())
                            if badge:
                                item.setBackground(QColor(badge[0]))
                                item.setForeground(QColor(badge[1]))
                        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if c == 4 and e.get("exc"):
                        item.setToolTip(str(e["exc"])[:800])
                    tbl.setItem(r, c, item)
        finally:
            tbl.setUpdatesEnabled(True)
        self._fit_columns()
        errors, warnings = count_levels(self._all_entries)
        size_kb = 0
        try:
            if self._log_file.exists():
                size_kb = self._log_file.stat().st_size // 1024
        except Exception:
            pass
        self._lbl_info.setText(tr(
            "log.info_line",
            shown=len(self._shown), total=len(self._all_entries),
            errors=errors, warnings=warnings, size=size_kb,
        ))
        if scroll_bottom and self._shown:
            tbl.scrollToBottom()

    def _error_root(self) -> Path:
        parent = self._log_file.parent
        return parent.parent if parent.name == "logs" else parent

    def _errors_cleared_before(self) -> str:
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "plugins"))
            from error_collect import error_summary

            return str(error_summary(self._error_root()).get("cleared_before", "") or "")
        except Exception:
            return ""

    def _update_banner(self) -> None:
        cleared_before = self._errors_cleared_before()
        errors = [
            e for e in self._all_entries
            if LEVEL_ORDER.get(str(e.get("level", "")).upper(), 0)
            >= LEVEL_ORDER["ERROR"]
            and (not cleared_before or str(e.get("ts", "")) > cleared_before)
        ]
        if not errors:
            self._banner_widget.setVisible(False)
            return
        last = errors[-1]
        raw_msg = str(last.get("msg", "") or "").splitlines()[0].strip()
        if len(raw_msg) > 130:
            raw_msg = raw_msg[:127] + "…"
        self._lbl_banner.setText(tr(
            "log.banner_errors", n=len(errors),
            last=f"{str(last.get('ts', ''))[5:19]} {raw_msg}",
        ))
        self._banner_widget.setVisible(True)

    # ── Aktioner ──────────────────────────────────────────────────────

    def _on_select(self) -> None:
        row = self._table.currentRow()
        if 0 <= row < len(self._shown):
            self._detail.setPlainText(
                format_entry_text(self._shown[row])
            )
        else:
            self._detail.clear()

    def _goto_last_error(self) -> None:
        self._chk_errors.setChecked(True)
        self._refresh_table(scroll_bottom=True)
        if self._shown:
            self._table.selectRow(len(self._shown) - 1)
            self._on_select()

    def _toggle_pause(self) -> None:
        self._paused = not self._paused
        self._btn_pause.setText(
            tr("log.resume") if self._paused else tr("log.pause")
        )
        bind_icon(
            self._btn_pause,
            "play" if self._paused else "pause",
            size=14,
            theme=self._current_theme or None,
        )

    def _reset_filters(self) -> None:
        self._cmb_level.setCurrentText("INFO")
        self._search.clear()
        self._chk_errors.setChecked(False)
        self._chk_session.setChecked(False)
        self._refresh_table()

    def _set_marker(self) -> None:
        self._marker_ts = datetime.now().isoformat(timespec="seconds")
        self._all_entries.append({
            "ts": self._marker_ts, "level": "AUDIT",
            "logger": "LogView", "action": "MARKER",
            "msg": tr("log.marker_text"), "exc": "", "ctx": {},
        })
        try:
            logging.getLogger("FakturaMain").info(
                "🔖 %s", tr("log.marker_text")
            )
        except Exception:
            pass
        self._refresh_table(scroll_bottom=True)
        self._flash(self._btn_mark, tr("log.marker_set"))

    def _entries_after_marker(self) -> list[dict]:
        if not self._marker_ts:
            return list(self._shown)
        return [
            e for e in self._all_entries
            if str(e.get("ts", "")) >= self._marker_ts
        ]

    def _flash(self, button: QPushButton, text: str) -> None:
        old = button.text()
        button.setText(text)
        QTimer.singleShot(1800, lambda: button.setText(old))

    def _copy_to_clipboard(self, text: str, button: QPushButton,
                           done_key: str) -> None:
        QApplication.clipboard().setText(text)
        self._flash(button, tr(done_key))

    def _copy_selected(self) -> None:
        row = self._table.currentRow()
        if 0 <= row < len(self._shown):
            self._copy_to_clipboard(
                format_entry_text(self._shown[row]),
                self._btn_copy_row, "log.copied",
            )

    def _copy_after_marker(self) -> None:
        self._copy_to_clipboard(
            format_entries_text(self._entries_after_marker()),
            self._btn_copy_marked, "log.copied",
        )

    def _entries_today(self) -> list[dict]:
        """Inlägg från idag — tidsstämplar som börjar med dagens datum."""
        today = datetime.now().strftime("%Y-%m-%d")
        return [
            e for e in self._all_entries
            if str(e.get("ts", "")).startswith(today)
        ]

    def _unresolved_errors_today(self) -> list[dict]:
        """Kvarvarande ej åtgärdade fel (ERROR/CRITICAL) från idag —
        sedan senaste felrensning är de fortfarande öppna."""
        today = datetime.now().strftime("%Y-%m-%d")
        cleared_before = self._errors_cleared_before()
        out: list[dict] = []
        for e in self._all_entries:
            ts = str(e.get("ts", ""))
            if not ts.startswith(today):
                continue
            if LEVEL_ORDER.get(str(e.get("level", "")).upper(), 0) < LEVEL_ORDER["ERROR"]:
                continue
            if cleared_before and ts <= cleared_before:
                continue
            out.append(e)
        return out

    def _copy_all(self) -> None:
        """Kopiera all text i loggarna för snabb felsökning — endast
        dagens loggar + alla kvarvarande ej åtgärdade fel."""
        today_entries = self._entries_today()
        unresolved = self._unresolved_errors_today()
        header = (
            f"═══ Logg för {datetime.now():%Y-%m-%d} ═══\n"
            f"{len(today_entries)} rader, {len(unresolved)} kvarvarande fel"
        )
        text = header + "\n" + format_entries_text(today_entries)
        self._copy_to_clipboard(
            text,
            self._btn_copy_all, "log.copied",
        )

    def _diagnostics_meta(self) -> dict[str, Any]:
        meta: dict[str, Any] = {
            "generated": datetime.now().isoformat(timespec="seconds"),
            "marker_ts": self._marker_ts,
        }
        try:
            import app as app_module
            meta["app"] = (
                f"{app_module.APP_NAME} {app_module.APP_VERSION}"
            )
        except Exception:
            meta["app"] = "FakturaRäknaren"
        import platform
        meta["os"] = platform.platform()
        meta["python"] = sys.version.split()[0]
        try:
            import PySide6
            meta["qt"] = f"PySide6 {PySide6.__version__}"
        except Exception:
            pass
        app = self._app
        for key in ("language", "theme"):
            try:
                meta[key] = str(app.get_setting(key, ""))
            except Exception:
                pass
        for key, fn_name in (("suppliers", "get_suppliers"),
                             ("invoices", "get_invoices")):
            try:
                meta[key] = len(getattr(app, fn_name)())
            except Exception:
                pass
        for key, fn_name in (
            ("invoices_active", "get_active_invoices"),
            ("invoices_archived", "get_archived_invoices"),
        ):
            try:
                meta[key] = len(getattr(app, fn_name)())
            except Exception:
                pass
        try:
            from ui.watch_folders import watch_diagnostic_lines

            from app import DATA_DIR as _data_dir

            cfg_path = _data_dir / "watch_folders.json"
            wcfg: dict = {}
            if cfg_path.is_file():
                loaded = json.loads(
                    cfg_path.read_text(encoding="utf-8")
                )
                if isinstance(loaded, dict):
                    wcfg = loaded
            meta["watch_folders"] = len(wcfg.get("folders", []) or [])
            # Malldiagnosen per parkerad fil behöver registret
            # och mallarna (samma underlag som tolkningen).
            _suppliers: list = []
            try:
                _suppliers = list(app.get_suppliers() or [])
            except Exception:
                pass
            _templates: dict = {}
            try:
                import scan_import as _si

                _templates = _si.load_templates(
                    _data_dir / "invoice_templates.json"
                )
            except Exception:
                pass
            meta["watch_lines"] = watch_diagnostic_lines(
                wcfg, suppliers=_suppliers, templates=_templates
            )
            try:
                _learning = _si.load_match_learning(
                    _data_dir / "match_memory.json"
                )
            except Exception:
                _learning = {}
            try:
                from plugins import learning_logger as _ll

                report_txt = _ll.format_learning_report(
                    _learning, _templates, _suppliers,
                    root=self._log_file.parent.parent,
                    max_events=20,
                )
                meta["learning_lines"] = report_txt.splitlines()
            except Exception:
                pass
        except Exception:
            pass
        meta["log_file"] = str(self._log_file)
        cleared_before = self._errors_cleared_before()
        if cleared_before:
            meta["errors_cleared_before"] = cleared_before
        try:
            meta["log_size_kb"] = (
                self._log_file.stat().st_size // 1024
                if self._log_file.exists() else 0
            )
        except Exception:
            pass
        return meta

    def _copy_diagnostics(self) -> None:
        self._copy_to_clipboard(
            format_diagnostics(
                self._all_entries, self._diagnostics_meta()
            ),
            self._btn_copy_diag, "log.copied",
        )

    def _copy_learning_log(self) -> None:
        """Sammanställer och kopierar den avancerade självlärandeloggen
        för enkel delning i chatten."""
        try:
            import scan_import as _si
        except Exception:
            try:
                from plugins import scan_import as _si  # type: ignore
            except Exception:
                _si = None
        try:
            from plugins import learning_logger as _ll
        except Exception:
            sys.path.insert(
                0, str(Path(__file__).resolve().parent.parent / "plugins")
            )
            import learning_logger as _ll  # type: ignore

        suppliers: list = []
        try:
            suppliers = list(self._app.get_suppliers() or [])
        except Exception:
            pass
        templates: dict = {}
        learning: dict = {}
        try:
            from app import DATA_DIR as _data_dir
            if _si is not None:
                templates = _si.load_templates(
                    _data_dir / "invoice_templates.json"
                )
                learning = _si.load_match_learning(
                    _data_dir / "match_memory.json"
                )
        except Exception:
            pass
        report = _ll.format_learning_report(
            learning, templates, suppliers,
            root=self._log_file.parent.parent,
            max_events=60,
        )
        self._detail.setPlainText(report[-20000:])
        self._copy_to_clipboard(
            report, self._btn_copy_learning, "log.copied",
        )

    def _open_log_dir(self) -> None:
        QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(self._log_file.parent))
        )

    def _collect_all_errors(self) -> None:
        """Samlar ALLA fel från alla loggar till logs/felsamling.log
        och visar resultatet — snabbaste vägen vid felsökning."""
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "plugins"))
            from error_collect import collect_errors, error_log_path

            root = self._error_root()
            report = collect_errors(root)
            path = error_log_path(root)
            content = ""
            try:
                content = path.read_text(
                    encoding="utf-8", errors="replace"
                )
            except OSError:
                pass
            # Visa senaste delen i detaljrutans stora yta
            self._detail.setPlainText(content[-20000:])
            self._lbl_info.setText(
                tr(
                    "log.collect_done",
                    total=report.get("total", 0),
                    added=report.get("added", 0),
                )
            )
        except Exception as exc:
            self._lbl_info.setText(f"⚠ {exc}")

    def _on_auto_clean_toggled(self, checked: bool) -> None:
        """Sparar om åtgärdade fel ska rensas automatiskt och kör direkt om PÅ."""
        try:
            if hasattr(self._app, "set_setting"):
                self._app.set_setting("auto_clean_resolved_errors", bool(checked))
        except Exception:
            pass
        if checked:
            try:
                sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "plugins"))
                from error_collect import auto_clean_resolved_errors

                res = auto_clean_resolved_errors(self._error_root(), enabled=True)
                if res.get("removed_blocks", 0) > 0:
                    self._lbl_info.setText(
                        tr(
                            "log.clean_done",
                            removed=res.get("removed_blocks", 0),
                            remaining=res.get("remaining", 0),
                        )
                    )
                    self._update_banner()
            except Exception as exc:
                log.debug("auto_clean toggle: %s", exc)

    def _on_clean_errors_clicked(self) -> None:
        """Klick på 'Rensa åtgärdade fel' — frågar vid aktiva/öppna fel."""
        self.clean_resolved_errors(include_open=None, prompt_if_open=True)

    def clean_resolved_errors(
        self,
        *,
        include_open: bool | None = None,
        prompt_if_open: bool = True,
    ) -> dict[str, Any]:
        """Rensar bort åtgärdade fel ur logs/felsamling.log och uppdaterar Logg-fliken."""
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "plugins"))
            from error_collect import (
                collect_errors,
                error_log_path,
                error_summary,
                purge_resolved_errors,
            )

            root = self._error_root()
            collect_errors(root)
            summary = error_summary(root)
            cleared_before = str(summary.get("cleared_before", "") or "")
            banner_open = sum(
                1 for e in self._all_entries
                if LEVEL_ORDER.get(str(e.get("level", "")).upper(), 0)
                >= LEVEL_ORDER["ERROR"]
                and (not cleared_before or str(e.get("ts", "")) > cleared_before)
            )
            open_count = max(int(summary.get("open", 0) or 0), banner_open)
            resolved_count = int(summary.get("likely_resolved", 0) or 0)

            chosen_include_open = include_open
            if chosen_include_open is None:
                if open_count > 0 and prompt_if_open:
                    box = QMessageBox(self)
                    box.setIcon(QMessageBox.Icon.Question)
                    box.setWindowTitle(tr("log.clean_dialog_title"))
                    box.setText(
                        tr(
                            "log.clean_dialog_body",
                            open_n=open_count,
                            resolved_n=resolved_count,
                        )
                    )
                    btn_only = box.addButton(
                        tr("log.clean_only_resolved"),
                        QMessageBox.ButtonRole.ActionRole,
                    )
                    btn_all = box.addButton(
                        tr("log.clean_mark_all"),
                        QMessageBox.ButtonRole.AcceptRole,
                    )
                    btn_cancel = box.addButton(
                        tr("log.clean_cancel"),
                        QMessageBox.ButtonRole.RejectRole,
                    )
                    box.setDefaultButton(btn_only if resolved_count > 0 else btn_all)
                    box.exec()
                    clicked = box.clickedButton()
                    if clicked is btn_cancel or clicked is None:
                        return {"cancelled": True}
                    chosen_include_open = clicked is btn_all
                else:
                    chosen_include_open = False

            result = purge_resolved_errors(
                root,
                include_likely_resolved=True,
                include_open=bool(chosen_include_open),
                min_resolved_age=None,
                archive_removed=True,
            )
            path = error_log_path(root)
            try:
                content = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                content = ""
            self._detail.setPlainText(content[-20000:])
            removed = int(result.get("removed_blocks", 0) or 0)
            remaining = int(result.get("remaining", 0) or 0)
            if chosen_include_open and remaining == 0:
                self._lbl_info.setText(
                    tr("log.clean_done_empty", removed=removed)
                )
            elif removed > 0:
                self._lbl_info.setText(
                    tr("log.clean_done", removed=removed, remaining=remaining)
                )
            else:
                self._lbl_info.setText(tr("log.clean_nothing"))
            self._update_banner()
            return result
        except Exception as exc:
            self._lbl_info.setText(f"⚠ {exc}")
            return {"error": str(exc)}

    def _export_shown(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, tr("log.export_title"), "logg-export.txt",
            "Text (*.txt);;JSONL (*.jsonl)",
        )
        if not path:
            return
        try:
            if path.endswith(".jsonl"):
                content = "\n".join(
                    str(e.get("raw", ""))
                    or json.dumps(e, ensure_ascii=False)
                    for e in self._shown
                )
            else:
                content = format_entries_text(self._shown)
            Path(path).write_text(content, encoding="utf-8")
            self._flash(self._btn_export, tr("log.copied"))
        except Exception as exc:
            log.warning("LogView export: %s", exc)

    # ── Tema / språk ──────────────────────────────────────────────────

    def apply_theme(self, theme: dict | None = None) -> None:
        t = dict(theme or {})
        self._current_theme = t
        name = str(t.get("name", "")).lower()
        self._dark = name != "light"
        muted = t.get(
            "text_muted",
            t.get("muted", "#9eb2c9" if self._dark else "#4f5b69"),
        )
        text_strong = t.get(
            "text_strong", "#f4f7fb" if self._dark else "#0d1218"
        )
        accent = t.get("accent", "#3d8bfd" if self._dark else "#0b5cab")
        header_bg = t.get(
            "header_bg", "#162d49" if self._dark else "#16335b"
        )
        row_normal = t.get(
            "row_normal", "#0f1720" if self._dark else "#ffffff"
        )
        row_alt = t.get("row_alt", "#162231" if self._dark else "#eef4fb")
        border = t.get("border", "#263649" if self._dark else "#d6cec0")
        input_bg = t.get("input_bg", "#0f1720" if self._dark else "#ffffff")
        grid_c = "#243447" if self._dark else "#e2dbd0"

        if self._dark:
            self._lbl_banner.setStyleSheet(
                "background:#4c161b; color:#ffd7d7; border:1px solid #f87171;"
                " border-radius:10px; padding:11px 16px; font-weight:600;"
            )
        else:
            self._lbl_banner.setStyleSheet(
                "background:#fde8ea; color:#9f1239; border:1px solid #e11d48;"
                " border-radius:10px; padding:11px 16px; font-weight:600;"
            )
        self._table.setStyleSheet(f"""
            QTableWidget {{
                background-color           : {row_normal};
                color                      : {text_strong};
                font-weight                : 500;
                font-size                  : 13px;
                gridline-color             : {grid_c};
                alternate-background-color : {row_alt};
                selection-background-color : {accent};
                selection-color            : #ffffff;
                border                     : 1px solid {border};
                border-radius              : 8px;
                outline                    : none;
            }}
            QTableWidget:focus {{ border: 2px solid {accent}; }}
            QHeaderView::section {{
                background-color : {header_bg};
                color            : #ffffff;
                font-weight      : 700;
                font-size        : 12px;
                padding          : 9px 12px;
                border           : none;
                border-right     : 1px solid rgba(255, 255, 255, 0.18);
                border-bottom    : 1px solid {border};
            }}
            QTableWidget::item {{
                padding : 7px 10px;
                color   : {text_strong};
            }}
            QTableWidget::item:selected {{
                background-color : {accent};
                color            : #ffffff;
            }}
        """)
        self._detail.setStyleSheet(
            f"QPlainTextEdit {{ background-color:{input_bg}; color:{text_strong};"
            f" border:1px solid {border}; border-radius:10px; padding:12px; }}"
            f"QPlainTextEdit:focus {{ border:2px solid {accent}; }}"
        )
        self._lbl_info.setStyleSheet(
            f"color:{muted}; background:transparent; font-weight:600;"
        )
        attach_search_icon(self._search, size=14, theme=t)
        refresh_bound_icons(t)
        self._refresh_table()

    def retranslate(self) -> None:
        self._lbl_title.setText(tr("log.title"))
        self._table.setHorizontalHeaderLabels([
            tr("log.col_time"), tr("log.col_level"),
            tr("log.col_logger"), tr("log.col_action"),
            tr("log.col_message"),
        ])
        self._lbl_level.setText(tr("log.level"))
        self._search.setPlaceholderText(tr("log.search_ph"))
        attach_search_icon(
            self._search, size=14,
            theme=getattr(self, "_current_theme", None) or None,
        )
        self._chk_errors.setText(tr("log.only_errors"))
        self._chk_session.setText(tr("log.only_session"))
        self._chk_scroll.setText(tr("log.auto_scroll"))
        self._chk_auto_clean.setText(tr("log.auto_clean_errors"))
        self._btn_goto_error.setText(tr("log.goto_error"))
        self._btn_refresh.setText(tr("log.refresh"))
        self._btn_pause.setText(
            tr("log.resume") if self._paused else tr("log.pause")
        )
        self._btn_mark.setText(tr("log.mark"))
        self._btn_copy_marked.setText(tr("log.copy_marked"))
        self._btn_copy_diag.setText(tr("log.copy_diag"))
        self._btn_copy_learning.setText(tr("log.copy_learning"))
        self._btn_copy_all.setText(tr("log.copy_all"))
        self._btn_open_dir.setText(tr("log.open_dir"))
        self._btn_errors.setText(tr("log.collect_errors"))
        self._btn_clean_errors.setText(tr("log.clean_resolved_btn"))
        self._btn_export.setText(tr("log.export_shown"))
        self._btn_reset.setText(tr("log.reset_filters"))
        self._btn_copy_row.setText(tr("log.copy_row"))
        self._update_banner()
        self._refresh_table()
