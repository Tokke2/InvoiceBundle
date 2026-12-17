from __future__ import annotations

"""
Fakturabunten — Import-vy för skannade fakturor
======================================================
Fil    : Fakturabunten_/ui/scan_import_view.py
Författare : Fakturabunten
År     : Dynamiskt (auto)

Import-fliken: läser in skannade fakturor (PDF/bild), visar vad som
tolkades och låter användaren kontrollera värdena.

Kärnan i appen är oförändrad — ange fakturor, räkna ihop ATT BETALA.
Den här vyn är bara en snabbväg in till samma registrering.

Flöde
─────
    1. Dra in filer / välj filer / klistra in text
    2. "Läs in och tolka"  → visar tabell med kandidater
    3. Användaren väljer själv leverantör vid osäker matchning;
       kompletta rader registreras då direkt och visas i Fakturor
    4. Övriga rader kan markeras och skapas med "Skapa fakturor"

Allt loggas som SCAN_IMPORT / SCAN_CREATE i logs/app.log.

Copyright © dynamiskt år Fakturabunten
"""

import copy
import datetime
import html
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QGroupBox, QTextEdit, QMessageBox, QFileDialog, QFrame,
    QLineEdit, QCheckBox, QApplication, QInputDialog,
    QDialog, QListWidget, QPlainTextEdit, QComboBox, QMenu,
    QGridLayout, QScrollArea, QBoxLayout, QProgressBar,
    QSplitter, QStackedWidget,
)
from PySide6.QtCore import (
    Qt, QTimer, QUrl, Signal, QRectF, QSizeF, QSize, QEventLoop,
)
from PySide6.QtGui import (
    QColor, QDesktopServices, QFont, QIcon, QImage, QKeySequence,
    QPixmap, QPainter, QPen, QShortcut,
)

try:
    from PySide6.QtPrintSupport import QPrintDialog, QPrinter
except Exception:  # pragma: no cover - skrivarstöd saknas
    QPrintDialog = QPrinter = None  # type: ignore[assignment]

try:
    from ui.design import (
        FlowLayout, ICON_HEADER_PX, SPACING, app_icon_pixmap,
        effective_dpr, fit_dialog_to_screen, header_font,
    )
except Exception:  # pragma: no cover - fristående körning
    try:
        from design import (  # type: ignore[no-redef]
            FlowLayout, ICON_HEADER_PX, SPACING, app_icon_pixmap,
            effective_dpr, fit_dialog_to_screen, header_font,
        )
    except Exception:
        ICON_HEADER_PX = 28  # type: ignore[no-redef]
        SPACING = 10  # type: ignore[no-redef]
        FlowLayout = QHBoxLayout  # type: ignore[misc, assignment]
        fit_dialog_to_screen = None  # type: ignore[assignment]

        def effective_dpr(widget: Any = None) -> float:  # type: ignore[no-redef]
            return 1.0

        def app_icon_pixmap(size: int = 28):  # type: ignore[no-redef]
            from PySide6.QtGui import QPixmap as _QP
            return _QP()

        def header_font():  # type: ignore[no-redef]
            return QFont("Segoe UI", 17, QFont.Weight.Bold)

try:
    from ui.icons import bind_icon, refresh_bound_icons
except Exception:  # pragma: no cover
    try:
        from icons import bind_icon, refresh_bound_icons  # type: ignore[no-redef]
    except Exception:
        def bind_icon(target: Any, *_a: Any, **_kw: Any) -> Any:  # type: ignore[no-redef]
            return target

        def refresh_bound_icons(*_a: Any, **_kw: Any) -> None:  # type: ignore[no-redef]
            pass

log = logging.getLogger("ScanImportView")

#: Hur många parkerade original som läggs in i Import-tabellen per
#: omgång när listan är stor. Med tusentals parkerade filer får
#: inläsningen aldrig låsa fönstret i minuter.
PARKED_INSERT_CHUNK = 40

#: Hur många nya fakturor som skannas/läses in åt gången innan appen
#: väntar på att de matchas och flyttas till Fakturor — sedan läses
#: 10 nya in automatiskt så datorn aldrig låser sig på stora lass.
SCAN_INITIAL_BATCH_SIZE = 10
SCAN_REFILL_BATCH_SIZE = 10

#: Hur många osäkra rader som frågas om direkt när ett stort lass
#: parkerade original läses in. Resten ligger kvar i tabellen.
PARKED_ASK_LIMIT = 8

try:
    from ui.typography import make_tabular_font, set_item_font
except ImportError:
    from typography import (  # type: ignore[no-redef]
        make_tabular_font, set_item_font,
    )

try:
    from ui.i18n import tr, tr_list, tr_missing
except Exception:  # pragma: no cover
    try:
        from i18n import tr, tr_list, tr_missing  # type: ignore[no-redef]
    except Exception:
        def tr(key: str, **_fmt: object) -> str:  # type: ignore[no-redef]
            return key

        def tr_list(key: str) -> list:  # type: ignore[no-redef]
            return []

        def tr_missing(fields: list) -> str:  # type: ignore[no-redef]
            return ", ".join(map(str, fields))

COPYRIGHT_YEAR: int = datetime.date.today().year

#: Kolumner i tolkningstabellen: (rubrik, nyckel, bredd, justering)
COLUMNS: list[tuple[str, str, int, Any]] = [
    ("Kryssa",         "_marked",         44, Qt.AlignmentFlag.AlignCenter),
    ("Fil",            "file",           170, Qt.AlignmentFlag.AlignLeft),
    ("Leverantör",      "supplier",       140, Qt.AlignmentFlag.AlignLeft),
    ("Fakturanr",      "invoice_number", 100, Qt.AlignmentFlag.AlignLeft),
    ("Datum",          "date",            90, Qt.AlignmentFlag.AlignLeft),
    ("Förfaller",      "due_date",        90, Qt.AlignmentFlag.AlignLeft),
    ("OCR",            "ocr",            110, Qt.AlignmentFlag.AlignLeft),
    ("Belopp",         "total_amount",   100, Qt.AlignmentFlag.AlignRight),
    ("Metod",          "method",         120, Qt.AlignmentFlag.AlignLeft),
    ("Status",         "status",         110, Qt.AlignmentFlag.AlignLeft),
]

#: Kolumnindex för kryskolumnen (kolumn 0) — används för att
#: uppdatera kryssen direkt utan att återiterera COLUMNS.
MARK_COL = 0


#: Radfärger för matchningssäkerhet i importtabellen:
#: (mörkt tema, ljust tema). OSÄKER matchning = röd rad, SÄKER
#: matchning = grön rad — samma röda/gröna princip och palett
#: som Fakturor-flikens radfärger (Förfallen/Betald). Rader utan
#: någon matchning alls (okänt format) lämnas neutrala — de får
#: i stället mall-dialogen direkt.
ROW_BG_MATCH_UNCERTAIN = ("#3b1113", "#fdecea")
ROW_BG_MATCH_SECURE = ("#0f2e17", "#e8f5e9")

#: Textfärger till radfärgerna ovan: (mörkt tema, ljust tema).
#: De sätts EXPLICIT på varje färgad rad — radtexten får aldrig
#: ärva palettens textfärg, för då kan en mörk radbakgrund möta
#: mörk text (oläsligt tills raden markeras). Paren håller
#: WCAG-AA-kontrast (≥ 4,5:1) mot sina bakgrunder.
ROW_FG_MATCH_UNCERTAIN = ("#ffd9d6", "#8a1a12")
ROW_FG_MATCH_SECURE = ("#d9f4e2", "#14532d")


def _tentry_supplier(tname: str, templates: dict) -> str:
    """Leverantörsnamnet för en sparad mall (fältet 'supplier')."""
    entry = templates.get(tname) if isinstance(templates, dict) else None
    if isinstance(entry, dict):
        return str(entry.get("supplier", "") or "").strip()
    return ""


def _fmt_amount(value: float) -> str:
    """45546.0 → '45 546,00' (svenskt format)."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return ""
    if v <= 0:
        return ""
    kr = int(v)
    frac = int(round((v - kr) * 100))
    return f"{kr:,}".replace(",", " ") + f",{frac:02d}"


def _parse_amount(text: str) -> float:
    """Tolerant parsning av '45 546,00' / '45546.50' → float."""
    t = (text or "").replace(" ", "").replace("\u00a0", "")
    t = t.replace("kr", "").replace("SEK", "").replace(",", ".")
    try:
        return abs(float(t))
    except ValueError:
        return 0.0


def _norm_number(text: str) -> str:
    """Normalisera ett fakturanummer för tolerant sökning.

    Tar bort mellanslag, bindestreck och andra separatorer så att
    '123 456-78' och '12345678' jämförs som samma nummer vid
    scanna-efter-fakturanummret. Används även för OCR-text.
    """
    t = str(text or "")
    drop = set(" \t\r\n\u00a0-_/\\.:,;*#()[]")
    return "".join(ch for ch in t if ch not in drop).lower()


def _scan_module():
    """Laddar plugins/scan_import.py (samma sökvägstrick som vyn)."""
    import sys

    plugins_dir = str(Path(__file__).resolve().parent.parent / "plugins")
    if plugins_dir not in sys.path:
        sys.path.insert(0, plugins_dir)
    import scan_import as si

    return si


def print_invoice_document(path: Any, printer: Any) -> int:
    """Skriver ut en fakturafils alla sidor på vald skrivare.

    Sidorna renderas som bilder (samma rendering som
    malldialogen använder) och RITAS mot sidans utskriftsyta
    med bibehållna proportioner, centrerat — bilden skalas
    aldrig upp till skrivarens fulla enhetsupplösning (en
    1200-dpi-skrivare skulle annars få en gigantisk bild och
    utskriften kan hänga sig eller komma ut tom). Returnerar
    antalet utskrivna sidor — 0 om filen inte kan visas.
    """
    if printer is None:
        return 0
    si = _scan_module()
    pages = si.page_image_count(path)
    if pages <= 0:
        return 0
    painter = QPainter(printer)
    printed = 0
    try:
        if not painter.isActive():
            return 0
        painter.setRenderHint(
            QPainter.RenderHint.SmoothPixmapTransform, True
        )
        rect = QRectF(
            printer.pageLayout().paintRectPixels(printer.resolution())
        )
        for idx in range(pages):
            data = si.render_page_image(path, idx, dpi=200)
            if not data:
                continue
            img = QImage.fromData(data)
            if img.isNull():
                continue
            if printed and not printer.newPage():
                break
            size = QSizeF(img.size()).scaled(
                rect.size(), Qt.AspectRatioMode.KeepAspectRatio
            )
            target = QRectF(
                rect.x() + (rect.width() - size.width()) / 2,
                rect.y() + (rect.height() - size.height()) / 2,
                size.width(), size.height(),
            )
            painter.drawImage(target, img)
            printed += 1
    finally:
        painter.end()
    return printed


#: Fält i malldialogen (ordning = visning).
_TEMPLATE_FIELDS = (
    "invoice_number", "total_amount", "date", "due_date", "ocr",
)


def _infer_label(text_before: str) -> str:
    """
    Härleder etiketten före en markering: sista textbiten på raden,
    max 5 ord / 40 tecken, utan avslutande kolon.
    """
    line = (text_before or "").rsplit("\n", 1)[-1]
    cand = re.split(r"\s{2,}", line)[-1].strip()
    cand = cand.strip(":# \t").strip()
    words = cand.split()
    cand = " ".join(words[-5:])[:40].rstrip(":# ").strip()
    return cand


#: Fältfärger i bildmarkeringsdialogen.
_FIELD_COLORS = {
    "invoice_number": "#2563eb",
    "date": "#059669",
    "due_date": "#d97706",
    "total_amount": "#dc2626",
    "ocr": "#7c3aed",
    "supplier_logo": "#0f766e",
}


class _RegionImageView(QWidget):
    """Fakturabild där användaren drar rutor runt värden.

    En sida i taget; rutorna hanteras som andelar (0–1) av
    sidans bredd/höjd och ritas i fältens färger. Signalen
    region_drawn(fält, sidindex, (x0, y0, x1, y1)) avges när
    en ruta är färdigritad.
    """

    region_drawn = Signal(str, int, tuple)
    region_remove_requested = Signal(str)
    page_clear_requested = Signal()
    zoom_changed = Signal(float)

    def __init__(
        self, parent: QWidget | None = None, *, read_only: bool = False
    ) -> None:
        super().__init__(parent)
        # The editor can be opened on compact/high-DPI displays. Keep the
        # canvas useful but let the dialog scroll instead of enforcing a
        # 350×420 minimum that can push the footer off screen.
        self.setMinimumSize(220, 200)
        self._read_only = bool(read_only)
        self._pixmap: QPixmap | None = None
        self._page = 0
        self._regions: dict[str, tuple[int, tuple]] = {}
        self._active = ""
        self._empty_text = ""
        self._canvas_bg = "#dde2e8"
        self._empty_text_color = "#5b6470"
        self._drag_a: tuple[float, float] | None = None
        self._drag_b: tuple[float, float] | None = None
        # Zoom: 1.0 = hela sidan anpassad; _focus = bildandelen
        # i vycentret. Panorera med höger musknapp (eller vänster i förhandsvisning).
        self._zoom = 1.0
        self._focus: tuple[float, float] = (0.5, 0.5)
        self._pan_last = None
        self._pan_start = None
        self._pan_moved = False

    def set_empty_text(self, text: str) -> None:
        self._empty_text = str(text or "")
        self.update()

    def set_theme_colors(self, canvas_bg: str, empty_color: str) -> None:
        self._canvas_bg = canvas_bg
        self._empty_text_color = empty_color
        self.update()

    def set_page(self, pixmap: QPixmap | None, page: int) -> None:
        self._pixmap = pixmap
        self._page = page
        self._drag_a = self._drag_b = None
        self._pan_last = None
        self._pan_start = None
        self._pan_moved = False
        self._zoom = 1.0
        self._focus = (0.5, 0.5)
        self.zoom_changed.emit(self._zoom)
        self.update()

    def set_regions(self, regions: dict) -> None:
        self._regions = dict(regions or {})
        self.update()

    def set_active(self, field: str) -> None:
        self._active = field or ""
        self.update()

    # ── Koordinater ───────────────────────────────────────────
    def _img_rect(self) -> QRectF | None:
        if self._pixmap is None or self._pixmap.isNull():
            return None
        area = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        size = self._pixmap.size().scaled(
            area.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio
        )
        w = float(size.width()) * self._zoom
        h = float(size.height()) * self._zoom
        center = area.center()
        if w <= area.width():
            left = center.x() - w / 2
        else:
            left = min(
                max(center.x() - self._focus[0] * w,
                    area.right() - w),
                area.left(),
            )
        if h <= area.height():
            top = center.y() - h / 2
        else:
            top = min(
                max(center.y() - self._focus[1] * h,
                    area.bottom() - h),
                area.top(),
            )
        return QRectF(left, top, w, h)

    # ── Zoom / panorering ────────────────────────────────────
    def set_zoom(self, zoom: float) -> None:
        self._zoom = min(max(float(zoom), 1.0), 8.0)
        self.zoom_changed.emit(self._zoom)
        self.update()

    def zoom_in(self) -> None:
        self.set_zoom(self._zoom * 1.3)

    def zoom_out(self) -> None:
        self.set_zoom(self._zoom / 1.3)

    def zoom_fit(self) -> None:
        self._focus = (0.5, 0.5)
        self.set_zoom(1.0)

    def wheelEvent(self, event) -> None:  # noqa: N802 (Qt-namn)
        if self._pixmap is None or self._pixmap.isNull():
            return
        delta = event.angleDelta().y()
        if not delta:
            return
        frac = self._fraction(event.position())
        if frac is not None:
            self._focus = frac  # zooma mot pekaren
        self.set_zoom(self._zoom * (1.25 if delta > 0 else 1 / 1.25))
        event.accept()

    def _fraction(self, pos) -> tuple[float, float] | None:
        rect = self._img_rect()
        if rect is None:
            return None
        x = min(max(pos.x(), rect.left()), rect.right())
        y = min(max(pos.y(), rect.top()), rect.bottom())
        return (
            (x - rect.left()) / rect.width(),
            (y - rect.top()) / rect.height(),
        )

    def _rect_px(self, frac: tuple) -> QRectF:
        img = self._img_rect()
        x0, y0, x1, y1 = frac
        return QRectF(
            img.left() + x0 * img.width(),
            img.top() + y0 * img.height(),
            (x1 - x0) * img.width(),
            (y1 - y0) * img.height(),
        )

    @staticmethod
    def _norm(
        a: tuple[float, float], b: tuple[float, float]
    ) -> tuple[float, float, float, float]:
        return (
            min(a[0], b[0]), min(a[1], b[1]),
            max(a[0], b[0]), max(a[1], b[1]),
        )

    # ── Rita ──────────────────────────────────────────────────
    def paintEvent(self, _event) -> None:  # noqa: N802 (Qt-namn)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.setRenderHint(
            QPainter.RenderHint.SmoothPixmapTransform, True
        )
        painter.fillRect(self.rect(), QColor(self._canvas_bg))
        img = self._img_rect()
        if img is None:
            painter.setPen(QColor(self._empty_text_color))
            painter.drawText(
                self.rect(), Qt.AlignmentFlag.AlignCenter,
                self._empty_text or tr("tmpl.no_image"),
            )
            return
        painter.fillRect(img, QColor("white"))
        painter.drawPixmap(
            img,
            self._pixmap,
            QRectF(0.0, 0.0, float(self._pixmap.width()), float(self._pixmap.height())),
        )
        painter.setPen(QPen(QColor("#8a939e"), 1))
        painter.drawRect(img)
        font = QFont()
        font.setPointSize(8)
        font.setBold(True)
        for field, (page, frac) in self._regions.items():
            if page != self._page:
                continue
            color = QColor(_FIELD_COLORS.get(field, "#333333"))
            rubrik = self._rect_px(frac)
            fill = QColor(color)
            fill.setAlpha(45)
            painter.fillRect(rubrik, fill)
            painter.setPen(QPen(color, 2.5))
            painter.drawRect(rubrik)
            label = tr(f"tmpl.field_{field}")
            painter.setFont(font)
            tw = painter.fontMetrics().horizontalAdvance(label) + 8
            tag = QRectF(
                rubrik.left(), max(img.top(), rubrik.top() - 16),
                float(tw), 16.0,
            )
            painter.fillRect(tag, color)
            painter.setPen(QColor("white"))
            painter.drawText(
                tag, Qt.AlignmentFlag.AlignCenter, label
            )
        if self._drag_a and self._drag_b and self._active:
            color = QColor(_FIELD_COLORS.get(self._active, "#333333"))
            rubrik = self._rect_px(
                self._norm(self._drag_a, self._drag_b)
            )
            painter.setPen(QPen(color, 2, Qt.PenStyle.DashLine))
            painter.drawRect(rubrik)

    def _hit_region_field(self, pos) -> str:
        """Returnerar fältet vars ruta på aktuell sida innehåller ``pos``."""
        if self._img_rect() is None:
            return ""
        for field, (page, frac) in reversed(list(self._regions.items())):
            if page != self._page:
                continue
            try:
                rect = self._rect_px(frac)
            except Exception:
                continue
            if rect.contains(pos):
                return field
        return ""

    # ── Mus ───────────────────────────────────────────────────
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self._read_only:
            if (
                event.button() in (
                    Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton
                )
                and self._zoom > 1.0
            ):
                self._pan_last = event.position()
                self._pan_start = event.position()
                self._pan_moved = False
                self.setCursor(Qt.CursorShape.SizeAllCursor)
            return
        if event.button() == Qt.MouseButton.RightButton:
            self._pan_last = event.position()
            self._pan_start = event.position()
            self._pan_moved = False
            self.setCursor(Qt.CursorShape.SizeAllCursor)
            return
        if not self._active:
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        frac = self._fraction(event.position())
        if frac is not None:
            self._drag_a = self._drag_b = frac
            self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._pan_last is not None:
            pos = event.position()
            if (
                self._pan_start is not None
                and (pos - self._pan_start).manhattanLength() > 4.0
            ):
                self._pan_moved = True
            rect = self._img_rect()
            if rect is not None:
                dx = (pos.x() - self._pan_last.x()) / max(
                    rect.width(), 1.0)
                dy = (pos.y() - self._pan_last.y()) / max(
                    rect.height(), 1.0)
                self._focus = (
                    min(max(self._focus[0] - dx, 0.0), 1.0),
                    min(max(self._focus[1] - dy, 0.0), 1.0),
                )
            self._pan_last = pos
            self.update()
            return
        if self._read_only or self._drag_a is None:
            return
        frac = self._fraction(event.position())
        if frac is not None:
            self._drag_b = frac
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._read_only:
            if self._pan_last is not None:
                self._pan_last = None
                self._pan_start = None
                self._pan_moved = False
                self.unsetCursor()
            return
        if (
            event.button() == Qt.MouseButton.RightButton
            and self._pan_last is not None
        ):
            was_moved = bool(self._pan_moved)
            self._pan_last = None
            self._pan_start = None
            self._pan_moved = False
            self.unsetCursor()
            if not was_moved:
                page_fields = [
                    f for f, (pg, _r) in self._regions.items()
                    if pg == self._page
                ]
                hit = self._hit_region_field(event.position())
                if hit or page_fields:
                    menu = QMenu(self)
                    act_hit = None
                    if hit:
                        act_hit = menu.addAction(
                            tr(
                                "tmpl.canvas_remove_mark",
                                field=tr(f"tmpl.field_{hit}"),
                            )
                        )
                    act_clear = None
                    if page_fields:
                        if act_hit is not None:
                            menu.addSeparator()
                        act_clear = menu.addAction(
                            tr("tmpl.canvas_clear_page_marks")
                        )
                    chosen = menu.exec(
                        self.mapToGlobal(event.position().toPoint())
                    )
                    if chosen is not None:
                        if chosen is act_hit and hit:
                            self.region_remove_requested.emit(hit)
                        elif chosen is act_clear:
                            self.page_clear_requested.emit()
            return
        if self._drag_a is None or self._drag_b is None:
            return
        rect = self._norm(self._drag_a, self._drag_b)
        self._drag_a = self._drag_b = None
        if rect[2] - rect[0] > 0.004 and rect[3] - rect[1] > 0.003:
            self.region_drawn.emit(self._active, self._page, rect)
        self.update()


class _SupplierComboBox(QComboBox):
    """Leverantörsväljare med ``text()``-kompatibilitet mot äldre vytester."""

    def text(self) -> str:
        return self.currentText()

    def setText(self, text: str) -> None:  # noqa: N802
        self.setCurrentText(str(text or ""))


class TemplateDialog(QDialog):
    """
    Skapa/redigera en leverantörsmall mot fakturans BILD.

    Flöde: välj ett fält → dra en ruta runt värdet på bilden →
    värdet i rutan visas direkt (samma läsning som skanningen
    använder: textlager i rutan, annars OCR). Rutorna sparas
    som andelar av sidan + sidnummer:

        {"supplier": namn,
         "fields": {fält: {"region": [x0, y0, x1, y1], "page": n}}}

    Gamla etikettfält i en befintlig mall bevaras oförändrade
    för fält som inte markeras om på bilden.
    """

    def __init__(
        self,
        parent: QWidget | None,
        text: str = "",
        supplier: str = "",
        existing: dict | None = None,
        path: Any = None,
        suppliers: list[dict] | None = None,
        templates: dict | None = None,
        logo_only: bool = False,
        suggest_logo_match: bool = True,
    ) -> None:
        super().__init__(parent)
        self._text = text or ""
        self._path = Path(path) if path else None
        self._original_supplier = str(supplier or "").strip()
        self._logo_only = bool(logo_only)
        self._suggest_logo_match = bool(suggest_logo_match)
        if suppliers is None:
            supplier_loader = getattr(parent, "_suppliers", None)
            try:
                suppliers = (
                    list(supplier_loader() or [])
                    if callable(supplier_loader) else []
                )
            except Exception:
                suppliers = []
        self._suppliers = list(suppliers or [])
        template_loader = getattr(parent, "_get_templates", None)
        try:
            self._templates = (
                dict(templates or {}) if templates is not None
                else (dict(template_loader() or [])
                      if callable(template_loader) else {})
            )
        except Exception:
            self._templates = {}
        self.result_template: dict | None = None
        si = _scan_module()
        self._page_count = (
            si.page_image_count(self._path) if self._path else 0
        )
        self._page = 0
        self._pixmaps: dict[int, QPixmap] = {}
        self._existing_fields: dict = dict(
            (existing or {}).get("fields", {}) or {}
        )
        self._regions: dict[str, tuple[int, tuple]] = {}
        for field, spec in self._existing_fields.items():
            if not isinstance(spec, dict):
                continue
            region = spec.get("region")
            if (
                isinstance(region, (list, tuple))
                and len(region) == 4
            ):
                try:
                    page = int(spec.get("page", 0) or 0)
                except (TypeError, ValueError):
                    page = 0
                try:
                    self._regions[field] = (
                        page,
                        tuple(float(v) for v in region),
                    )
                except (TypeError, ValueError):
                    continue
        self._logo_specs = si.supplier_logo_specs(existing)
        self._logo_new_specs: list[dict] = []
        self._pending_logo_candidate: dict | None = None
        self._logo_region: tuple[int, tuple] | None = None
        self._logo_hash = ""
        self._fields_removed = False
        self._logo_removed = False
        self._had_existing_logos = bool(self._logo_specs)
        for logo_spec in self._logo_specs:
            logo_region = logo_spec.get("region")
            if not isinstance(logo_region, (list, tuple)) \
                    or len(logo_region) != 4:
                continue
            try:
                logo_page = max(0, int(logo_spec.get("page", 0) or 0))
                logo_rect = tuple(float(v) for v in logo_region)
                if not all(0.0 <= v <= 1.0 for v in logo_rect):
                    continue
                self._logo_region = (logo_page, logo_rect)
                self._logo_hash = str(logo_spec.get("dhash", ""))
                break
            except (TypeError, ValueError):
                continue
        self._active = ""

        # (beskod 49) Insyn: samma leverantör kan ha upp till 15
        # mallvarianter (olika layouter/sidor) — visa antalet i
        # titeln så användaren ser att fler än en sparats.
        try:
            existing_variants = (
                si.template_variants(existing)
                if isinstance(existing, dict) and existing else []
            )
        except Exception:
            existing_variants = []
        self._existing_variant_count = len(existing_variants)
        if self._existing_variant_count >= 2:
            self.setWindowTitle(tr(
                "tmpl.title_variants",
                supplier=supplier or "…",
                n=self._existing_variant_count,
            ))
        else:
            self.setWindowTitle(tr("tmpl.title", supplier=supplier or "…"))
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        row_sup = QHBoxLayout()
        row_sup.addWidget(QLabel(tr("tmpl.supplier")))
        self._supplier_edit = _SupplierComboBox()
        supplier_options: list[str] = []
        supplier_seen: set[str] = set()
        for record in self._suppliers:
            name = str(record.get("name", "") or "").strip()
            key = name.casefold()
            if name and key not in supplier_seen:
                supplier_options.append(name)
                supplier_seen.add(key)
        for name in sorted(self._templates, key=str.casefold):
            value = str(name or "").strip()
            key = value.casefold()
            if value and key not in supplier_seen:
                supplier_options.append(value)
                supplier_seen.add(key)
        initial_supplier = str(supplier or "").strip()
        if initial_supplier and initial_supplier.casefold() not in supplier_seen:
            supplier_options.append(initial_supplier)
            supplier_seen.add(initial_supplier.casefold())
        self._supplier_edit.addItems(supplier_options)
        # Template creation may introduce a new supplier; logo-only marking
        # must bind the real image to an explicit existing dropdown choice.
        self._supplier_edit.setEditable(not self._logo_only)
        self._supplier_edit.setCurrentIndex(-1)
        if initial_supplier:
            current_name = next(
                (name for name in supplier_options
                 if name.casefold() == initial_supplier.casefold()),
                initial_supplier,
            )
            self._supplier_edit.setCurrentText(current_name)
        row_sup.addWidget(self._supplier_edit, stretch=1)
        self._btn_match_bg = QPushButton(tr("tmpl.match_identifiers"))
        self._btn_match_bg.clicked.connect(self._match_supplier_by_identifiers)
        row_sup.addWidget(self._btn_match_bg)
        root.addLayout(row_sup)

        intro = QLabel(tr(
            "tmpl.logo_only_intro" if self._logo_only
            else "tmpl.intro_image"
        ))
        intro.setWordWrap(True)
        root.addWidget(intro)

        middle_widget = QWidget(self)
        middle_widget.setObjectName("templateEditorBody")
        middle = QHBoxLayout(middle_widget)
        middle.setContentsMargins(2, 2, 2, 2)
        middle.setSpacing(10)
        self._middle_layout = middle

        left = QVBoxLayout()
        nav = QHBoxLayout()
        self._btn_prev = QPushButton("")
        self._btn_prev.setMinimumWidth(34)
        bind_icon(self._btn_prev, "chevron_left", size=14)
        self._btn_prev.clicked.connect(
            lambda: self._goto_page(self._page - 1)
        )
        nav.addWidget(self._btn_prev)
        self._lbl_page = QLabel()
        self._lbl_page.setAlignment(Qt.AlignmentFlag.AlignCenter)
        nav.addWidget(self._lbl_page, stretch=1)
        self._btn_next = QPushButton("")
        self._btn_next.setMinimumWidth(34)
        bind_icon(self._btn_next, "chevron_right", size=14)
        self._btn_next.clicked.connect(
            lambda: self._goto_page(self._page + 1)
        )
        nav.addWidget(self._btn_next)
        nav.addSpacing(12)
        self._btn_zoom_out = QPushButton("−")
        self._btn_zoom_out.setToolTip(tr("tmpl.zoom_out"))
        self._btn_zoom_out.setMaximumWidth(34)
        nav.addWidget(self._btn_zoom_out)
        self._lbl_zoom = QLabel("100 %")
        self._lbl_zoom.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_zoom.setMinimumWidth(46)
        nav.addWidget(self._lbl_zoom)
        self._btn_zoom_in = QPushButton("+")
        self._btn_zoom_in.setToolTip(tr("tmpl.zoom_in"))
        self._btn_zoom_in.setMaximumWidth(34)
        nav.addWidget(self._btn_zoom_in)
        self._btn_zoom_fit = QPushButton(tr("tmpl.zoom_fit"))
        nav.addWidget(self._btn_zoom_fit)
        left.addLayout(nav)
        self._view = _RegionImageView()
        self._view.setMinimumHeight(240)
        self._view.region_drawn.connect(self._on_region_drawn)
        self._view.region_remove_requested.connect(self._remove_mark)
        self._view.page_clear_requested.connect(self._clear_page_marks)
        self._btn_zoom_out.clicked.connect(self._view.zoom_out)
        self._btn_zoom_in.clicked.connect(self._view.zoom_in)
        self._btn_zoom_fit.clicked.connect(self._view.zoom_fit)
        self._view.zoom_changed.connect(self._on_zoom_changed)
        left.addWidget(self._view, stretch=1)
        lbl_zoom_hint = QLabel(tr("tmpl.zoom_hint"))
        lbl_zoom_hint.setWordWrap(True)
        left.addWidget(lbl_zoom_hint)
        middle.addLayout(left, stretch=3)

        right = QVBoxLayout()
        right.addWidget(QLabel(tr("tmpl.fields_header")))
        self._previews: dict[str, QLabel] = {}
        self._mark_buttons: dict[str, QPushButton] = {}
        self._remove_buttons: dict[str, QPushButton] = {}
        for field in _TEMPLATE_FIELDS:
            row = QHBoxLayout()
            chip = QLabel("■")
            chip.setStyleSheet(
                f"color:{_FIELD_COLORS.get(field, '#333')};"
                "font-size:15px;background:transparent;"
            )
            row.addWidget(chip)
            texts = QVBoxLayout()
            name_lbl = QLabel(tr(f"tmpl.field_{field}"))
            name_lbl.setWordWrap(True)
            name_lbl.setStyleSheet(
                "font-weight:bold;background:transparent;"
            )
            texts.addWidget(name_lbl)
            prev = QLabel()
            prev.setMinimumWidth(80)
            prev.setWordWrap(True)
            texts.addWidget(prev)
            row.addLayout(texts, stretch=1)
            btn = QPushButton(tr("tmpl.mark"))
            btn.clicked.connect(
                lambda _c=False, f=field: self._set_active(f)
            )
            row.addWidget(btn)
            btn_rem = QPushButton("")
            btn_rem.setFixedWidth(32)
            bind_icon(btn_rem, "clear", size=12)
            btn_rem.setToolTip(tr(
                "tmpl.remove_field_tip", field=tr(f"tmpl.field_{field}")
            ))
            btn_rem.clicked.connect(
                lambda _c=False, f=field: self._remove_field_mark(f)
            )
            row.addWidget(btn_rem)
            right.addLayout(row)
            self._previews[field] = prev
            self._mark_buttons[field] = btn
            self._remove_buttons[field] = btn_rem

        logo_row = QHBoxLayout()
        logo_chip = QLabel("■")
        logo_chip.setStyleSheet(
            f"color:{_FIELD_COLORS['supplier_logo']};"
            "font-size:15px;background:transparent;"
        )
        logo_row.addWidget(logo_chip)
        logo_texts = QVBoxLayout()
        logo_title = QLabel(tr("tmpl.field_supplier_logo"))
        logo_title.setWordWrap(True)
        logo_title.setStyleSheet("font-weight:bold;background:transparent;")
        logo_texts.addWidget(logo_title)
        self._logo_preview = QLabel()
        self._logo_preview.setMinimumWidth(80)
        self._logo_preview.setWordWrap(True)
        logo_texts.addWidget(self._logo_preview)
        logo_row.addLayout(logo_texts, stretch=1)
        self._btn_suggest_logo = QPushButton(tr("tmpl.suggest_logo"))
        self._btn_suggest_logo.setToolTip(tr("tmpl.logo_suggest_help"))
        self._btn_suggest_logo.setEnabled(bool(
            self._path and self._page_count
            and self._path.suffix.casefold() == ".pdf"
        ))
        self._btn_suggest_logo.clicked.connect(
            lambda _c=False: self._suggest_logo_regions()
        )
        logo_row.addWidget(self._btn_suggest_logo)
        self._btn_mark_logo = QPushButton(tr("tmpl.mark"))
        self._btn_mark_logo.setToolTip(tr("tmpl.logo_help"))
        self._btn_mark_logo.clicked.connect(
            lambda _c=False: self._set_active("supplier_logo")
        )
        logo_row.addWidget(self._btn_mark_logo)
        self._btn_remove_logo = QPushButton("")
        self._btn_remove_logo.setFixedWidth(32)
        bind_icon(self._btn_remove_logo, "clear", size=12)
        self._btn_remove_logo.setToolTip(tr("tmpl.remove_logo_tip"))
        self._btn_remove_logo.clicked.connect(
            lambda _c=False: self._clear_logo_marks()
        )
        logo_row.addWidget(self._btn_remove_logo)
        right.addLayout(logo_row)
        self._lbl_hint = QLabel()
        self._lbl_hint.setWordWrap(True)
        right.addWidget(self._lbl_hint)
        right.addStretch(1)
        middle.addLayout(right, stretch=2)

        # The editor's image and field controls live in a scroll area. On
        # short screens the footer stays fixed while the body scrolls, so
        # neither the last field nor Save/Cancel is pushed off-screen.
        editor_scroll = QScrollArea(self)
        editor_scroll.setObjectName("templateEditorScrollArea")
        editor_scroll.setWidgetResizable(True)
        editor_scroll.setFrameShape(QFrame.Shape.NoFrame)
        editor_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        editor_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        editor_scroll.setWidget(middle_widget)
        root.addWidget(editor_scroll, stretch=1)

        row_btn = QGridLayout()
        row_btn.setContentsMargins(0, 0, 0, 0)
        row_btn.setHorizontalSpacing(6)
        btn_clear = QPushButton(tr("tmpl.clear_marks"))
        btn_clear.clicked.connect(self._clear_marks)
        btn_test = QPushButton(tr("tmpl.test"))
        btn_test.clicked.connect(self._test_all)
        btn_suggest = QPushButton(tr("tmpl.suggest_fields"))
        btn_suggest.setToolTip(tr("tmpl.suggest_fields_tip"))
        btn_suggest.setEnabled(bool(self._text))
        btn_suggest.clicked.connect(self._suggest_fields_from_text)
        btn_cancel = QPushButton(f"✖  {tr('common.cancel')}")
        btn_cancel.setObjectName("templateCancelButton")
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton(tr("tmpl.save"))
        btn_save.setObjectName("templateSaveButton")
        btn_save.setProperty("success", True)
        btn_save.clicked.connect(self._save)
        self._footer_layout = row_btn
        self._footer_buttons = (
            btn_clear, btn_test, btn_suggest, btn_cancel, btn_save,
        )
        self._layout_template_footer(compact=False)
        if self._logo_only:
            for mark_button in self._mark_buttons.values():
                mark_button.setEnabled(False)
            for rem_button in self._remove_buttons.values():
                rem_button.setEnabled(False)
                rem_button.hide()
            btn_clear.hide()
            btn_test.hide()
            btn_suggest.hide()
        root.addLayout(row_btn)

        self._view.set_regions(self._all_regions())
        self._set_logo_preview()
        self._reload_page()
        self._set_active(
            "supplier_logo" if self._logo_only else next(
                (f for f in _TEMPLATE_FIELDS if f not in self._regions),
                _TEMPLATE_FIELDS[0],
            )
        )
        self._test_all()
        self._fit_to_available_screen()

    def _layout_template_footer(self, *, compact: bool) -> None:
        """Placera knapparna så även smala fönster behåller åtkomst."""
        clear, test, suggest, cancel, save = self._footer_buttons
        for button in self._footer_buttons:
            self._footer_layout.removeWidget(button)
        for column in range(6):
            self._footer_layout.setColumnStretch(column, 0)

        if compact:
            if self._logo_only:
                self._footer_layout.addWidget(cancel, 0, 0)
                self._footer_layout.addWidget(save, 0, 1)
                self._footer_layout.setColumnStretch(2, 1)
            else:
                self._footer_layout.addWidget(clear, 0, 0)
                self._footer_layout.addWidget(test, 0, 1)
                self._footer_layout.addWidget(suggest, 0, 2)
                self._footer_layout.addWidget(cancel, 1, 1)
                self._footer_layout.addWidget(save, 1, 2)
                self._footer_layout.setColumnStretch(3, 1)
        else:
            self._footer_layout.addWidget(clear, 0, 0)
            self._footer_layout.addWidget(test, 0, 1)
            self._footer_layout.addWidget(suggest, 0, 2)
            self._footer_layout.setColumnStretch(3, 1)
            self._footer_layout.addWidget(cancel, 0, 4)
            self._footer_layout.addWidget(save, 0, 5)

    def _fit_to_available_screen(self) -> None:
        """Storleksanpassa editorn efter skärmen som dialogen öppnas på."""
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            self.resize(1100, 760)
            return
        available = screen.availableGeometry()
        margin = 16
        max_width = max(1, available.width() - margin * 2)
        max_height = max(1, available.height() - margin * 2)
        if callable(fit_dialog_to_screen):
            fit_dialog_to_screen(
                self,
                1240,
                820,
                minimum_width=min(480, max_width),
                minimum_height=min(420, max_height),
            )
        else:
            min_width = min(480, max_width)
            min_height = min(420, max_height)
            self.setMinimumSize(min_width, min_height)
            self.setMaximumSize(max_width, max_height)
            self.resize(min(1240, max_width), min(820, max_height))
        self._layout_template_footer(compact=self.width() < 760)

        # På smala skärmar läggs bild och fält under varandra i scroll-ytan;
        # annars visas de sida vid sida som tidigare.
        self._middle_layout.setDirection(
            QBoxLayout.Direction.TopToBottom
            if self.width() < 860
            else QBoxLayout.Direction.LeftToRight
        )
        frame = self.frameGeometry()
        frame.moveCenter(available.center())
        self.move(frame.topLeft())

    # ── Sidor ─────────────────────────────────────────────────
    def _on_zoom_changed(self, zoom: float) -> None:
        self._lbl_zoom.setText(f"{int(round(zoom * 100))} %")

    def _goto_page(self, page: int) -> None:
        self._page = min(max(page, 0), max(self._page_count - 1, 0))
        self._reload_page()

    def _reload_page(self) -> None:
        pixmap = self._pixmaps.get(self._page)
        if pixmap is None and self._path is not None:
            si = _scan_module()
            dpr = effective_dpr(widget=self)
            render_dpi = min(320, max(200, int(round(180 * dpr))))
            data = si.render_page_image(
                self._path, self._page, dpi=render_dpi
            )
            pixmap = QPixmap()
            if data:
                pixmap.loadFromData(data)
                if not pixmap.isNull() and dpr > 1.0:
                    pixmap.setDevicePixelRatio(dpr)
            self._pixmaps[self._page] = pixmap
            # Begränsa sidcachen för lägre minnesförbrukning på stora PDF:er
            while len(self._pixmaps) > 6:
                oldest = next(
                    (k for k in self._pixmaps if k != self._page),
                    None,
                )
                if oldest is None:
                    break
                self._pixmaps.pop(oldest, None)
        self._view.set_page(pixmap, self._page)
        self._lbl_page.setText(
            tr(
                "tmpl.page", n=self._page + 1,
                total=max(self._page_count, 1),
            )
        )
        self._btn_prev.setEnabled(self._page > 0)
        self._btn_next.setEnabled(self._page + 1 < self._page_count)

    # ── Matchning av leverantör och fältmarkering ─────────────
    def _all_regions(self) -> dict:
        regions = dict(self._regions)
        if self._logo_region is not None:
            regions["supplier_logo"] = self._logo_region
        return regions

    def _set_logo_preview(self) -> None:
        if self._pending_logo_candidate:
            text = tr(
                "tmpl.logo_candidate_selected",
                page=int(self._pending_logo_candidate.get("page", 0)) + 1,
            )
        elif self._logo_specs:
            text = tr(
                "tmpl.logo_variants_saved", n=len(self._logo_specs)
            )
        elif self._logo_region is None:
            text = tr("tmpl.logo_not_marked")
        else:
            text = tr("tmpl.logo_unusable")
        self._logo_preview.setText(text)

    @staticmethod
    def _logo_candidate_place(region: list[float] | tuple) -> str:
        try:
            x0, y0, x1, _y1 = (float(value) for value in region)
        except (TypeError, ValueError):
            return "tmpl.logo_place_unknown"
        center_x = (x0 + x1) / 2.0
        if y0 < 0.5:
            return (
                "tmpl.logo_place_top_left" if center_x < 0.5
                else "tmpl.logo_place_top_right"
            )
        return (
            "tmpl.logo_place_left" if center_x < 0.5
            else "tmpl.logo_place_right"
        )

    def _suggest_logo_regions(self) -> None:
        """Låt användaren granska PDF-baserade logoområdesförslag."""
        if self._path is None:
            self._lbl_hint.setText(tr("tmpl.logo_candidates_none"))
            return
        si = _scan_module()
        try:
            candidates = si.supplier_logo_region_candidates(self._path)
        except Exception as exc:
            log.debug("supplier logo region suggestions: %s", exc)
            candidates = []
        if not candidates:
            self._lbl_hint.setText(tr("tmpl.logo_candidates_none"))
            return
        labels: list[str] = []
        source_keys = {
            "embedded_image": "tmpl.logo_source_image",
            "vector_art": "tmpl.logo_source_vector",
            "header_area": "tmpl.logo_source_header",
        }
        for index, candidate in enumerate(candidates, start=1):
            source_key = source_keys.get(
                str(candidate.get("source", "")),
                "tmpl.logo_source_unknown",
            )
            labels.append(tr(
                "tmpl.logo_candidate_choice",
                n=index,
                page=int(candidate.get("page", 0) or 0) + 1,
                source=tr(source_key),
                place=tr(self._logo_candidate_place(
                    candidate.get("region", [])
                )),
                score=int(candidate.get("score", 0) or 0),
            ))
        choice, accepted = QInputDialog.getItem(
            self, tr("tmpl.suggest_logo"),
            tr("tmpl.logo_candidates_prompt"), labels, 0, False,
        )
        if not accepted or choice not in labels:
            return
        self._use_logo_region_candidate(candidates[labels.index(choice)])

    def _use_logo_region_candidate(self, candidate: dict) -> bool:
        """Preview one suggested PDF region; saving remains a separate act."""
        if self._path is None or not isinstance(candidate, dict):
            return False
        try:
            page = int(candidate.get("page", 0))
            region = tuple(float(value) for value in candidate["region"])
            if (
                page < 0 or page >= max(self._page_count, 1)
                or len(region) != 4
                or not (0 <= region[0] < region[2] <= 1)
                or not (0 <= region[1] < region[3] <= 1)
            ):
                return False
        except (KeyError, TypeError, ValueError):
            return False
        self._pending_logo_candidate = None
        self._goto_page(page)
        self._logo_region = (page, region)
        self._logo_hash = _scan_module().supplier_logo_signature(
            self._path, page, region
        )
        if self._logo_hash:
            self._pending_logo_candidate = {
                "page": page,
                "region": [round(value, 4) for value in region],
                "dhash": self._logo_hash,
            }
            self._lbl_hint.setText(tr(
                "tmpl.logo_candidate_selected_hint", page=page + 1
            ))
        else:
            self._lbl_hint.setText(tr("tmpl.logo_unusable"))
        self._set_active("supplier_logo")
        self._view.set_regions(self._all_regions())
        self._set_logo_preview()
        self._update_mark_buttons()
        return bool(self._logo_hash)

    def _match_supplier_by_identifiers(self) -> None:
        """Matcha mallen mot exakt org.nr och/eller etiketterat BG."""
        si = _scan_module()
        matches = si.suppliers_matching_identifiers(
            self._text, self._suppliers
        )
        org_numbers = si.invoice_org_number_values(self._text)
        bankgiros = si.invoice_bankgiro_values(self._text)

        def evidence(item: dict[str, str]) -> str:
            parts: list[str] = []
            if item.get("org_number"):
                parts.append(tr(
                    "tmpl.identifier_org_number",
                    value=item["org_number"],
                ))
            if item.get("bankgiro"):
                parts.append(tr(
                    "tmpl.identifier_bankgiro",
                    value=item["bankgiro"],
                ))
            return " · ".join(parts)

        if not matches:
            if not org_numbers and not bankgiros:
                self._lbl_hint.setText(tr("tmpl.identifier_not_found"))
                return
            found: list[str] = []
            if org_numbers:
                found.append(tr(
                    "tmpl.identifier_org_number",
                    value=", ".join(org_numbers),
                ))
            if bankgiros:
                found.append(tr(
                    "tmpl.identifier_bankgiro",
                    value=", ".join(bankgiros),
                ))
            self._lbl_hint.setText(tr(
                "tmpl.identifier_unregistered",
                identifiers=" · ".join(found),
            ))
            return
        if len(matches) == 1:
            picked = matches[0]
        else:
            choices = [
                tr(
                    "tmpl.identifier_choice_item",
                    name=item["name"], identifiers=evidence(item),
                )
                for item in matches
            ]
            choice, ok = QInputDialog.getItem(
                self, tr("tmpl.match_identifiers"),
                tr("tmpl.identifier_choose"), choices, -1, False,
            )
            if not ok or choice not in choices:
                return
            picked = matches[choices.index(choice)]
        self._supplier_edit.setText(picked["name"])
        self.setWindowTitle(
            tr("tmpl.title", supplier=picked["name"] or "…")
        )
        self._lbl_hint.setText(tr(
            "tmpl.identifier_match_found",
            identifiers=evidence(picked), supplier=picked["name"],
        ))

    def _match_supplier_by_bankgiro(self) -> None:
        """Bakåtkompatibelt alias; matchningen omfattar nu org.nr och BG."""
        self._match_supplier_by_identifiers()

    def _logo_match_candidates(self, signature: str) -> list[dict]:
        """Existing saved logo signatures close to this marked PDF crop."""
        if not signature:
            return []
        si = _scan_module()
        candidates: list[dict] = []
        for name, template in self._templates.items():
            best_distance: int | None = None
            for spec in si.supplier_logo_specs(template):
                distance = si.supplier_logo_distance(
                    signature, str(spec.get("dhash", ""))
                )
                if (
                    distance is not None
                    and distance <= si.SUPPLIER_LOGO_CANDIDATE_MAX_DISTANCE
                    and (best_distance is None or distance < best_distance)
                ):
                    best_distance = distance
            if best_distance is not None:
                candidates.append({
                    "name": str(name), "distance": best_distance,
                })
        return sorted(
            candidates,
            key=lambda item: (item["distance"], item["name"].casefold()),
        )

    def _match_supplier_by_logo(self, signature: str) -> None:
        """Use the selected real PDF logo to suggest saved suppliers.

        Even a single visual match is explicitly confirmed; competing
        candidates are always shown as a user choice.
        """
        candidates = self._logo_match_candidates(signature)
        if not candidates:
            self._lbl_hint.setText(tr("tmpl.logo_no_match"))
            return
        if len(candidates) == 1:
            picked = candidates[0]
            current = self._supplier_edit.text().strip()
            si = _scan_module()
            body_key = (
                "tmpl.logo_conflict_confirm"
                if current and not si._names_match(current, picked["name"])
                else "tmpl.logo_confirm"
            )
            answer = QMessageBox.question(
                self, tr("tmpl.match_logo"),
                tr(
                    body_key, supplier=picked["name"], current=current
                ),
            )
            if answer != QMessageBox.StandardButton.Yes:
                self._lbl_hint.setText(tr("tmpl.logo_not_selected"))
                return
        else:
            choices = [
                f"{item['name']} — d={item['distance']}"
                for item in candidates
            ]
            choice, ok = QInputDialog.getItem(
                self, tr("tmpl.match_logo"), tr("tmpl.logo_choose"),
                choices, -1, False,
            )
            if not ok or choice not in choices:
                return
            picked = candidates[choices.index(choice)]
        self._supplier_edit.setText(picked["name"])
        self.setWindowTitle(
            tr("tmpl.title", supplier=picked["name"] or "…")
        )
        self._lbl_hint.setText(tr(
            "tmpl.logo_matched", supplier=picked["name"],
            distance=picked["distance"],
        ))

    def _has_field_mark(self, field: str) -> bool:
        if field in self._regions:
            return True
        spec = self._existing_fields.get(field)
        return bool(
            isinstance(spec, dict)
            and (str(spec.get("label", "")).strip() or spec.get("region"))
        )

    def _has_logo_mark(self) -> bool:
        return bool(
            self._logo_specs
            or self._logo_new_specs
            or self._logo_region is not None
            or self._pending_logo_candidate
        )

    def _update_mark_buttons(self) -> None:
        field = getattr(self, "_active", "")
        for f, btn in self._mark_buttons.items():
            btn.setText(
                tr("tmpl.marked") if self._has_field_mark(f)
                else tr("tmpl.mark")
            )
            btn.setStyleSheet(
                "font-weight:bold;" if f == field else ""
            )
            rem = self._remove_buttons.get(f)
            if rem is not None and not self._logo_only:
                rem.setEnabled(self._has_field_mark(f))
        self._btn_mark_logo.setText(
            tr("tmpl.add_logo_variant")
            if self._logo_specs else tr("tmpl.mark")
        )
        self._btn_mark_logo.setStyleSheet(
            "font-weight:bold;" if field == "supplier_logo" else ""
        )
        if hasattr(self, "_btn_remove_logo"):
            self._btn_remove_logo.setEnabled(self._has_logo_mark())

    def _set_active(self, field: str) -> None:
        self._active = field
        self._view.set_active(field)
        self._update_mark_buttons()

    def _remove_mark(self, field: str) -> None:
        if field == "supplier_logo":
            self._clear_logo_marks()
        elif field in _TEMPLATE_FIELDS:
            self._remove_field_mark(field)

    def _remove_field_mark(self, field: str) -> None:
        if self._logo_only or field not in _TEMPLATE_FIELDS:
            return
        had = self._has_field_mark(field)
        self._regions.pop(field, None)
        self._existing_fields.pop(field, None)
        if had:
            self._fields_removed = True
        self._view.set_regions(self._all_regions())
        self._preview_field(field)
        self._set_active(field)
        if had:
            self._lbl_hint.setText(tr(
                "tmpl.mark_removed", field=tr(f"tmpl.field_{field}")
            ))

    def _clear_logo_marks(self) -> None:
        had = self._has_logo_mark()
        self._logo_specs = []
        self._logo_new_specs = []
        self._pending_logo_candidate = None
        self._logo_region = None
        self._logo_hash = ""
        if had or getattr(self, "_had_existing_logos", False):
            self._logo_removed = True
        self._view.set_regions(self._all_regions())
        self._set_logo_preview()
        self._update_mark_buttons()
        if had:
            self._lbl_hint.setText(tr(
                "tmpl.mark_removed", field=tr("tmpl.field_supplier_logo")
            ))

    def _clear_page_marks(self) -> None:
        page = int(getattr(self, "_page", 0) or 0)
        removed_any = False
        if not self._logo_only:
            for field in list(self._regions):
                pg, _rect = self._regions[field]
                if pg == page:
                    self._regions.pop(field, None)
                    self._existing_fields.pop(field, None)
                    self._fields_removed = True
                    removed_any = True
        if self._logo_region is not None and self._logo_region[0] == page:
            self._logo_specs = [
                spec for spec in self._logo_specs
                if int(spec.get("page", 0) or 0) != page
            ]
            self._logo_new_specs = [
                spec for spec in self._logo_new_specs
                if int(spec.get("page", 0) or 0) != page
            ]
            if (
                self._pending_logo_candidate is not None
                and int(self._pending_logo_candidate.get("page", 0) or 0) == page
            ):
                self._pending_logo_candidate = None
            self._logo_region = None
            self._logo_hash = ""
            for spec in self._logo_specs:
                region = spec.get("region")
                if isinstance(region, (list, tuple)) and len(region) == 4:
                    self._logo_region = (
                        max(0, int(spec.get("page", 0) or 0)),
                        tuple(float(v) for v in region),
                    )
                    self._logo_hash = str(spec.get("dhash", ""))
                    break
            self._logo_removed = True
            removed_any = True
        if removed_any:
            self._view.set_regions(self._all_regions())
            self._set_logo_preview()
            self._test_all()
            self._update_mark_buttons()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (
            Qt.Key.Key_Delete, Qt.Key.Key_Backspace
        ):
            focus_w = QApplication.focusWidget()
            combo_edit = self._supplier_edit.lineEdit()
            if focus_w is not self._supplier_edit and (
                combo_edit is None or focus_w is not combo_edit
            ):
                active = getattr(self, "_active", "")
                if active == "supplier_logo" and self._has_logo_mark():
                    self._clear_logo_marks()
                    event.accept()
                    return
                if active in _TEMPLATE_FIELDS and self._has_field_mark(active):
                    self._remove_field_mark(active)
                    event.accept()
                    return
        super().keyPressEvent(event)

    def _on_region_drawn(
        self, field: str, page: int, rect: tuple
    ) -> None:
        if field == "supplier_logo":
            si = _scan_module()
            # A deliberate manual redraw replaces the unsaved suggestion.
            self._pending_logo_candidate = None
            self._logo_region = (page, tuple(rect))
            self._logo_hash = si.supplier_logo_signature(
                self._path, page, rect
            ) if self._path else ""
            if self._logo_hash:
                spec = {
                    "page": int(page),
                    "region": [round(float(v), 4) for v in rect],
                    "dhash": self._logo_hash,
                }
                identity = (
                    spec["page"], tuple(spec["region"]), spec["dhash"]
                )
                duplicate = False
                for old in self._logo_specs:
                    if not isinstance(old, dict):
                        continue
                    try:
                        old_identity = (
                            int(old.get("page", 0) or 0),
                            tuple(
                                round(float(value), 4)
                                for value in old.get("region", ())
                            ),
                            str(old.get("dhash", "")),
                        )
                    except (TypeError, ValueError):
                        continue
                    if old_identity == identity:
                        duplicate = True
                        break
                if not duplicate:
                    self._logo_specs.append(spec)
                    self._logo_new_specs.append(spec)
            self._view.set_regions(self._all_regions())
            self._set_logo_preview()
            if self._logo_hash and self._suggest_logo_match:
                self._match_supplier_by_logo(self._logo_hash)
            elif self._logo_hash:
                self._lbl_hint.setText(tr(
                    "tmpl.logo_variant_saved", n=len(self._logo_specs)
                ))
            else:
                self._lbl_hint.setText(tr("tmpl.logo_unusable"))
            nxt = next(
                (f for f in _TEMPLATE_FIELDS if f not in self._regions),
                _TEMPLATE_FIELDS[0],
            )
            self._set_active(
                "supplier_logo" if self._logo_only else nxt
            )
            return
        self._regions[field] = (page, tuple(rect))
        self._view.set_regions(self._all_regions())
        self._preview_field(field)
        nxt = next(
            (f for f in _TEMPLATE_FIELDS if f not in self._regions),
            field,
        )
        self._set_active(nxt)

    def _clear_marks(self) -> None:
        if self._regions or self._existing_fields:
            self._fields_removed = True
        if self._has_logo_mark() or getattr(self, "_had_existing_logos", False):
            self._logo_removed = True
        self._regions = {}
        self._existing_fields = {}
        self._logo_specs = []
        self._logo_new_specs = []
        self._pending_logo_candidate = None
        self._logo_region = None
        self._logo_hash = ""
        self._view.set_regions(self._all_regions())
        self._set_logo_preview()
        self._set_active(
            "supplier_logo" if self._logo_only else _TEMPLATE_FIELDS[0]
        )
        self._test_all()
        self._update_mark_buttons()

    # ── Förhandsvisning / spara ───────────────────────────────
    def _rules(self) -> dict:
        rules: dict[str, dict] = {}
        for field in _TEMPLATE_FIELDS:
            if field in self._regions:
                page, rect = self._regions[field]
                page_idx = int(page or 0)
                rule: dict[str, Any] = {
                    "region": [round(float(v), 4) for v in rect],
                    "page": page_idx,
                }
                total_pages = int(getattr(self, "_page_count", 0) or 0)
                if total_pages >= 2:
                    rule["page_count"] = total_pages
                    rule["from_end"] = max(0, total_pages - 1 - page_idx)
                rules[field] = rule
            else:
                spec = self._existing_fields.get(field)
                if (
                    isinstance(spec, dict)
                    and str(spec.get("label", "")).strip()
                ):
                    rule = {"label": str(spec["label"]).strip()}
                    if spec.get("below"):
                        rule["below"] = True
                    rules[field] = rule
        return rules

    def _preview_field(self, field: str) -> None:
        si = _scan_module()
        if field in self._regions:
            page, rect = self._regions[field]
            template = {
                "fields": {
                    field: {"region": list(rect), "page": page}
                }
            }
            found = si.template_values_from_regions(
                template,
                si.extract_region_texts(self._path, template),
            )
            self._set_preview(field, found.get(field), page)
            return
        spec = self._existing_fields.get(field)
        if isinstance(spec, dict) and spec.get("label"):
            found = si.apply_template(
                self._text, {"fields": {field: spec}}
            )
            self._set_preview(field, found.get(field))
            return
        self._set_preview(field, None)

    def _test_all(self) -> None:
        for field in _TEMPLATE_FIELDS:
            self._preview_field(field)

    def _suggest_fields_from_text(self) -> None:
        """Föreslå fält; olika värden kräver ett uttryckligt val."""
        if not self._text:
            self._lbl_hint.setText(tr("tmpl.suggest_fields_none"))
            return
        si = _scan_module()
        existing_rules = {"fields": self._rules()}
        current_values = si.apply_template(self._text, existing_rules)
        suggestions = si.suggest_template_fields(
            self._text, existing_rules
        )
        summary: list[str] = []
        applied: set[str] = set()

        def _apply_suggestion(suggestion: dict) -> None:
            field = str(suggestion.get("field", "") or "")
            if field not in _TEMPLATE_FIELDS or field in self._regions:
                return
            spec = {"label": str(suggestion.get("label", "") or "")}
            if suggestion.get("below"):
                spec["below"] = True
            self._existing_fields[field] = spec
            applied.add(field)
            value = suggestion.get("value", "")
            shown = (
                _fmt_amount(float(value))
                if field == "total_amount"
                else str(value)
            )
            summary.append(
                f"{tr(f'tmpl.field_{field}')}: "
                f"{spec['label']} → {shown}"
            )

        for suggestion in suggestions:
            _apply_suggestion(suggestion)

        # When known labels point to different values, let the user choose
        # explicitly. The first option is always Skip, never a default guess.
        for field in _TEMPLATE_FIELDS:
            if field in applied or field in self._regions \
                    or field in current_values:
                continue
            candidates = si.template_field_label_candidates(
                self._text, field
            )
            value_keys = {
                (
                    f"{float(item['value']):.2f}"
                    if field == "total_amount"
                    else str(item["value"]).strip().casefold()
                )
                for item in candidates
            }
            if len(value_keys) <= 1:
                continue
            skip = tr("tmpl.suggest_skip")
            choices = [skip]
            by_choice: dict[str, dict] = {}
            for index, candidate in enumerate(candidates, start=1):
                value = candidate.get("value", "")
                shown = (
                    _fmt_amount(float(value))
                    if field == "total_amount"
                    else str(value)
                )
                below = f" · {tr('tmpl.below_label')}" \
                    if candidate.get("below") else ""
                choice = (
                    f"{candidate['label']} → {shown}{below} "
                    f"[{index}]"
                )
                choices.append(choice)
                by_choice[choice] = candidate
            choice, ok = QInputDialog.getItem(
                self,
                tr("tmpl.suggest_choose_title"),
                tr(
                    "tmpl.suggest_choose_body",
                    field=tr(f"tmpl.field_{field}"),
                ),
                choices,
                0,
                False,
            )
            if not ok:
                break
            candidate = by_choice.get(choice)
            if candidate is not None:
                _apply_suggestion(candidate)

        if not summary:
            self._lbl_hint.setText(tr("tmpl.suggest_fields_none"))
            return
        self._test_all()
        self._update_mark_buttons()
        self._lbl_hint.setText(tr(
            "tmpl.suggest_fields_applied",
            fields="; ".join(summary),
        ))

    def _set_preview(
        self, field: str, value: Any, page: int | None = None
    ) -> None:
        lbl = self._previews[field]
        if value in (None, "", 0, 0.0):
            lbl.setText(tr("tmpl.not_found"))
            lbl.setStyleSheet(
                "color:#d29922;background:transparent;"
            )
        else:
            shown = (
                _fmt_amount(float(value))
                if field == "total_amount"
                else str(value)
            )
            text = tr("tmpl.found", value=shown)
            if page:
                text += " · " + tr("tmpl.page_note", n=page + 1)
            lbl.setText(text)
            lbl.setStyleSheet(
                "color:#3fb950;background:transparent;"
            )

    def _save(self) -> None:
        supplier = self._supplier_edit.text().strip()
        if not supplier:
            self._lbl_hint.setText(tr("tmpl.need_supplier"))
            self._supplier_edit.setFocus()
            return
        rules = self._rules()
        si = _scan_module()
        same_supplier = bool(
            self._original_supplier
            and si._names_match(supplier, self._original_supplier)
        )
        logo_specs = (
            list(self._logo_specs) if same_supplier
            else list(self._logo_new_specs)
        )
        pending = self._pending_logo_candidate
        if isinstance(pending, dict) and pending.get("dhash"):
            pending_identity = (
                int(pending.get("page", 0) or 0),
                tuple(round(float(v), 4) for v in pending.get("region", [])),
                str(pending.get("dhash", "")),
            )
            known = set()
            for spec in logo_specs:
                try:
                    known.add((
                        int(spec.get("page", 0) or 0),
                        tuple(round(float(v), 4) for v in spec.get("region", [])),
                        str(spec.get("dhash", "")),
                    ))
                except (TypeError, ValueError):
                    continue
            if pending_identity not in known:
                logo_specs.append(dict(pending))
        has_logo = bool(logo_specs)
        if self._logo_only and not has_logo:
            self._lbl_hint.setText(tr("tmpl.need_logo"))
            return
        if not rules and not has_logo:
            self._lbl_hint.setText(tr("tmpl.need_field"))
            return
        self.result_template = {
            "supplier": supplier, "fields": rules
        }
        if getattr(self, "_logo_removed", False) or (
            getattr(self, "_had_existing_logos", False) and not logo_specs
        ):
            self.result_template["replace_logos"] = True
        if logo_specs:
            normalized_specs = [dict(spec) for spec in logo_specs]
            self.result_template["supplier_logos"] = normalized_specs
            self.result_template["supplier_logo"] = dict(
                normalized_specs[0]
            )
        self.accept()


class TemplatesManagerDialog(QDialog):
    """Lista sparade mallar; radera/redigera/skapa via callbacks."""

    def __init__(
        self, parent: QWidget | None, templates: dict,
        on_delete: Any, on_edit: Any = None, on_create: Any = None,
        on_selftest: Any = None,
    ) -> None:
        super().__init__(parent)
        self._templates = templates
        self._on_delete = on_delete
        self._on_edit = on_edit
        self._on_create = on_create
        self._on_selftest = on_selftest
        self.setWindowTitle(tr("tmpl.manager_title"))
        self.setSizeGripEnabled(True)
        if callable(fit_dialog_to_screen):
            fit_dialog_to_screen(
                self, 620, 440, minimum_width=380, minimum_height=300,
            )
        else:
            self.setMinimumSize(380, 300)
        root = QVBoxLayout(self)
        self._list = QListWidget()
        self._list.itemDoubleClicked.connect(
            lambda _item: self._edit_selected()
        )
        root.addWidget(self._list, stretch=1)
        row = FlowLayout(spacing=8)
        if on_create is not None:
            btn_new = QPushButton(tr("tmpl.new"))
            btn_new.setProperty("accent", True)
            bind_icon(btn_new, "add", size=14, role="on_accent")
            btn_new.clicked.connect(self._create_new)
            row.addWidget(btn_new)
        if on_edit is not None:
            btn_edit = QPushButton(tr("tmpl.edit"))
            bind_icon(btn_edit, "edit", size=14)
            btn_edit.clicked.connect(self._edit_selected)
            row.addWidget(btn_edit)
        btn_del = QPushButton(tr("tmpl.delete"))
        btn_del.setProperty("danger", True)
        bind_icon(btn_del, "delete", size=14, role="on_accent")
        btn_del.clicked.connect(self._delete_selected)
        row.addWidget(btn_del)
        btn_close = QPushButton(tr("common.cancel"))
        bind_icon(btn_close, "clear", size=14)
        btn_close.clicked.connect(self.accept)
        row.addWidget(btn_close)
        # (förslag 105) Självtest-knapp — kör leverantörens alla
        # varianter mot de senaste registrerade fakturorna och flaggar
        # «läser komplett men fel».
        if on_selftest is not None:
            btn_selftest = QPushButton(tr("tmpl.selftest"))
            btn_selftest.setProperty("accent", True)
            bind_icon(btn_selftest, "check", size=14, role="on_accent")
            btn_selftest.clicked.connect(self._run_selftest)
            row.addWidget(btn_selftest)
        root.addLayout(row)
        self._refresh_list()

    def _run_selftest(self) -> None:
        """(förslag 105) Kör självtest för den valda leverantören."""
        name = self._selected_name()
        if not name or self._on_selftest is None:
            return
        try:
            self._on_selftest(name)
        except Exception as exc:
            log.warning("självtest mallvarianter %s: %s", name, exc)

    def _selected_name(self) -> str:
        row = self._list.currentRow()
        names = sorted(self._templates)
        if row < 0 or row >= len(names):
            return ""
        return names[row]

    def _edit_selected(self) -> None:
        if self._on_edit is None:
            return
        name = self._selected_name()
        if not name:
            return
        self._on_edit(name)
        self._refresh_list()

    def _create_new(self) -> None:
        if self._on_create is None:
            return
        self._on_create()
        self._refresh_list()

    def _refresh_list(self) -> None:
        self._list.clear()
        if not self._templates:
            self._list.addItem(tr("tmpl.manager_empty"))
            return
        si = _scan_module()
        for name in sorted(self._templates):
            template = self._templates[name] or {}
            fields = template.get("fields", {}) or {}
            field_names = list(fields.keys())
            logo_count = len(si.supplier_logo_specs(template))
            if logo_count:
                field_names.append(tr(
                    "tmpl.logo_label_count", n=logo_count
                ))
            variants = si.template_variants(template)
            entry_text = tr(
                "tmpl.manager_entry", supplier=name,
                n=len(field_names), fields=", ".join(field_names),
            )
            if len(variants) > 1:
                entry_text += " · " + tr(
                    "tmpl.variant_count",
                    n=len(variants),
                    max=si.MAX_TEMPLATES_PER_SUPPLIER,
                )
            self._list.addItem(entry_text)

    def _delete_selected(self) -> None:
        row = self._list.currentRow()
        if row < 0 or not self._templates:
            return
        names = sorted(self._templates)
        if row >= len(names):
            return
        self._on_delete(names[row])
        self._refresh_list()


_PAGE_COUNT_CACHE: dict[tuple[str, int, int], int] = {}


class ScanImportView(QWidget):
    """
    Import-vy för skannade fakturor.

    Integritet: läser bara filer användaren själv väljer och skickar
    aldrig något över nätet. En osäker matchning registreras först
    efter användarens uttryckliga val och när obligatoriska fält finns.
    """

    _file_scan_step = Signal()

    def __init__(
        self, app: Any = None, parent: QWidget | None = None,
        templates_path: Path | None = None,
    ):
        super().__init__(parent)
        self._app = app
        self._rows: list[dict] = []       # tolkade rader
        self._paths: list[Path] = []      # valda filer
        self._dark = True
        self._current_theme: dict = {}
        self._templates_path = (
            Path(templates_path) if templates_path else None
        )
        self._templates_cache: dict | None = None
        self._learning_cache: dict | None = None
        self._automatic_registering = False
        self._scanning_files = False
        self._scan_cancel_requested = False
        self._pending_scan_queue: list[Path] = []
        self._populating_table = False
        self._watch_list_signature: tuple | None = None
        self._watch = None
        self._preview_cache: dict[tuple[str, int, int, int], QPixmap] = {}
        self._preview_row_index: int = -1
        self._preview_page_index: int = 0
        self._preview_page_count: int = 0
        self._preview_visible: bool = self._load_preview_visible()
        self._build_ui()
        self._sc_move_ready = QShortcut(QKeySequence("Ctrl+Return"), self)
        self._sc_move_ready.setContext(
            Qt.ShortcutContext.WidgetWithChildrenShortcut
        )
        self._sc_move_ready.activated.connect(
            self._mark_ready_and_move_selected
        )
        self._sc_move_ready_numpad = QShortcut(
            QKeySequence("Ctrl+Enter"), self
        )
        self._sc_move_ready_numpad.setContext(
            Qt.ShortcutContext.WidgetWithChildrenShortcut
        )
        self._sc_move_ready_numpad.activated.connect(
            self._mark_ready_and_move_selected
        )
        self._init_watch()
        # (beskod 35) registersortering: felplacerade original till
        # leverantörens importmapp + betalda ur JSON-filerna
        # årssorterade — körs strax efter att vyn startat.
        QTimer.singleShot(2500, self._rescue_and_sort_originals)
        # (beskod 43) USB-diskar byter bokstav: erbjud omkoppling av
        # bevakade mappar när samma struktur hittats på ny rot.
        QTimer.singleShot(4000, self._offer_drive_remap)
        self._log_status()

    # ══════════════════════════════════════════════════════════════════
    #  UI
    # ══════════════════════════════════════════════════════════════════

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 10, 16, 10)
        root.setSpacing(6)

        hdr = QLabel(tr("scan.title"))
        self._hdr_label = hdr
        hdr.setFont(header_font())
        head = QHBoxLayout()
        head.setSpacing(8)
        _pix = app_icon_pixmap(ICON_HEADER_PX)
        if not _pix.isNull():
            mark = QLabel()
            mark.setPixmap(_pix)
            mark.setStyleSheet("background:transparent;")
            head.addWidget(mark)
        head.addWidget(hdr)
        head.addStretch()
        root.addLayout(head)

        info = QLabel(tr("scan.info"))
        self._info_label = info
        info.setWordWrap(True)
        info.setProperty("muted", True)
        info.setStyleSheet("background:transparent;")
        root.addWidget(info)
        root.addWidget(self._hline())

        # ── 1. Bevakade mappar + Välj fakturafiler sida vid sida ──────
        top_row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        top_row.setSpacing(10)
        self._top_cards_layout = top_row

        box_watch = QGroupBox(tr("watch.title"))
        self._box_watch = box_watch
        bw = QVBoxLayout()
        bw.setContentsMargins(10, 6, 10, 6)
        bw.setSpacing(4)
        lbl_winfo = QLabel(tr("watch.info"))
        self._lbl_watch_info = lbl_winfo
        lbl_winfo.setWordWrap(True)
        lbl_winfo.setProperty("muted", True)
        lbl_winfo.setStyleSheet("background:transparent;")
        bw.addWidget(lbl_winfo)
        self._lst_watch = QListWidget()
        self._lst_watch.setMaximumHeight(46)
        bw.addWidget(self._lst_watch)
        wr = FlowLayout(spacing=6)
        self._btn_add_folder = QPushButton(tr("watch.add_folder"))
        bind_icon(self._btn_add_folder, "add", size=14)
        self._btn_add_folder.clicked.connect(self._add_watch_folder)
        self._btn_remove_folder = QPushButton(tr("watch.remove_folder"))
        bind_icon(self._btn_remove_folder, "delete", size=14)
        self._btn_remove_folder.clicked.connect(self._remove_watch_folder)
        self._chk_auto_watch = QCheckBox(tr("watch.auto_create"))
        self._chk_auto_watch.setChecked(True)
        self._chk_auto_watch.stateChanged.connect(self._toggle_watch_auto)
        wr.addWidget(self._btn_add_folder)
        wr.addWidget(self._btn_remove_folder)
        wr.addWidget(self._chk_auto_watch)
        bw.addLayout(wr)
        wr2 = FlowLayout(spacing=6)
        self._lbl_watch_parked = QLabel()
        self._lbl_watch_parked.setProperty("muted", True)
        self._lbl_watch_parked.setStyleSheet("background:transparent;")
        self._lbl_watch_parked.setVisible(False)
        self._btn_review_parked = QPushButton(tr("watch.review"))
        bind_icon(self._btn_review_parked, "eye", size=14)
        self._btn_review_parked.clicked.connect(self._review_parked)
        wr2.addWidget(self._btn_review_parked)
        self._btn_teach_folder = QPushButton(tr("watch.learn"))
        bind_icon(self._btn_teach_folder, "learn", size=14)
        self._btn_teach_folder.clicked.connect(
            self._teach_from_folder_clicked
        )
        wr2.addWidget(self._btn_teach_folder)
        self._btn_scan_watch = QPushButton(tr("watch.scan_now"))
        bind_icon(self._btn_scan_watch, "search", size=14)
        self._btn_scan_watch.clicked.connect(self._scan_watch_now)
        wr2.addWidget(self._btn_scan_watch)
        self._btn_open_import_folder = QPushButton(
            tr("scan.open_import_folder")
        )
        bind_icon(self._btn_open_import_folder, "folder", size=14)
        self._btn_open_import_folder.clicked.connect(
            self._open_import_folder
        )
        wr2.addWidget(self._btn_open_import_folder)
        self._btn_control_scan = QPushButton(tr("watch.control_scan"))
        bind_icon(self._btn_control_scan, "check", size=14)
        self._btn_control_scan.clicked.connect(self._control_scan_now)
        wr2.addWidget(self._btn_control_scan)
        wr2.addWidget(self._lbl_watch_parked)
        bw.addLayout(wr2)
        self._watch_progress = QProgressBar()
        self._watch_progress.setTextVisible(True)
        self._watch_progress.setVisible(False)
        bw.addWidget(self._watch_progress)
        box_watch.setLayout(bw)
        top_row.addWidget(box_watch, stretch=1)

        box_files = QGroupBox(tr("scan.step1"))
        self._box_files = box_files
        bf = QVBoxLayout(box_files)
        bf.setContentsMargins(10, 8, 10, 8)
        bf.setSpacing(6)

        row1 = FlowLayout(spacing=8)
        btn_pick = QPushButton(tr("scan.pick"))
        self._btn_pick = btn_pick
        bind_icon(btn_pick, "folder", size=14)
        btn_pick.clicked.connect(self._pick_files)
        btn_clear = QPushButton(tr("scan.clear"))
        self._btn_clear = btn_clear
        bind_icon(btn_clear, "clear", size=14)
        btn_clear.clicked.connect(self._clear_paths)
        self._lbl_files = QLabel(tr("scan.no_files"))
        self._lbl_files.setProperty("muted", True)
        self._lbl_files.setStyleSheet("background:transparent;")
        row1.addWidget(btn_pick)
        row1.addWidget(btn_clear)
        row1.addWidget(self._lbl_files)
        bf.addLayout(row1)

        self._txt_paths = QTextEdit()
        self._txt_paths.setReadOnly(True)
        self._txt_paths.setMaximumHeight(36)
        self._txt_paths.setPlaceholderText(tr("scan.files_ph"))
        bf.addWidget(self._txt_paths)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        btn_scan = QPushButton(tr("scan.scan"))
        self._btn_scan = btn_scan
        btn_scan.setProperty("accent", True)
        btn_scan.setMinimumHeight(38)
        bind_icon(btn_scan, "import", size=15, role="on_accent")
        btn_scan.clicked.connect(self._scan_files)

        self._lbl_status = QLabel(tr("scan.ready"))
        self._lbl_status.setProperty("muted", True)
        self._lbl_status.setStyleSheet("background:transparent;")
        row2.addWidget(btn_scan)
        self._btn_cancel_scan = QPushButton(tr("scan.cancel"))
        bind_icon(self._btn_cancel_scan, "clear", size=14)
        self._btn_cancel_scan.setVisible(False)
        self._btn_cancel_scan.clicked.connect(self._cancel_scan_files)
        row2.addWidget(self._btn_cancel_scan)
        # Batch-port (användarkrav): max 10 fakturor åt gången.
        # Knappen syns när kö finns men blir aktiv först när den
        # aktuella batchen är matchad, markerad klar och flyttad.
        self._btn_next_batch = QPushButton(tr("scan.next_batch"))
        bind_icon(self._btn_next_batch, "import", size=14)
        self._btn_next_batch.setVisible(False)
        self._btn_next_batch.clicked.connect(
            self._load_next_scan_batch_clicked
        )
        row2.addWidget(self._btn_next_batch)
        row2.addWidget(self._lbl_status, stretch=1)
        bf.addLayout(row2)
        self._scan_progress = QProgressBar()
        self._scan_progress.setTextVisible(True)
        self._scan_progress.setVisible(False)
        bf.addWidget(self._scan_progress)
        top_row.addWidget(box_files, stretch=1)
        root.addLayout(top_row)

        # ── 2. Klistra in text (kompakt manuell fallback) ─────────────
        box_txt = QGroupBox(tr("scan.step2"))
        self._box_txt = box_txt
        bt = QVBoxLayout(box_txt)
        bt.setContentsMargins(10, 4, 10, 5)
        bt.setSpacing(4)
        self._txt_paste = QTextEdit()
        self._txt_paste.setPlaceholderText(tr("scan.paste_ph"))
        self._txt_paste.setMaximumHeight(40)
        bt.addWidget(self._txt_paste)

        rowt = QHBoxLayout()
        rowt.setSpacing(8)
        btn_parse = QPushButton(tr("scan.parse"))
        self._btn_parse = btn_parse
        bind_icon(btn_parse, "list", size=14)
        btn_parse.clicked.connect(self._scan_pasted)
        self._chk_auto = QCheckBox(tr("scan.auto_open"))
        self._chk_auto.setChecked(False)
        rowt.addWidget(btn_parse)
        rowt.addWidget(self._chk_auto)
        rowt.addStretch(1)
        bt.addLayout(rowt)
        root.addWidget(box_txt)

        # ── 3. Tolkade rader ──────────────────────────────────────────
        box_res = QGroupBox(tr("scan.step3"))
        self._box_res = box_res
        br = QVBoxLayout(box_res)
        br.setSpacing(8)

        # ── Verktygsrad i ovankant: markera, godkänna, scanna, skippa ──
        # Användarkrav: knappar i ovankant för att snabbt kunna kryssa,
        # godkänna, scanna efter fakturanummer och markra rader som ska
        # skippas — utan att scrolla ned till knappraden under tabellen.
        top_tools = QHBoxLayout()
        top_tools.setSpacing(SPACING)
        btn_mark = QPushButton(tr("scan.mark_selected_btn"))
        self._btn_mark_selected = btn_mark
        bind_icon(btn_mark, "check", size=14)
        btn_mark.setToolTip(tr("scan.mark_selected_tip"))
        btn_mark.clicked.connect(self._mark_selected_rows)
        top_tools.addWidget(btn_mark)
        btn_approve = QPushButton(tr("scan.approve_selected_btn"))
        self._btn_approve = btn_approve
        btn_approve.setProperty("success", True)
        bind_icon(btn_approve, "check", size=14, role="on_accent")
        btn_approve.setMinimumHeight(38)
        btn_approve.setToolTip(tr("scan.approve_selected_tip"))
        btn_approve.clicked.connect(self._approve_selected_rows)
        top_tools.addWidget(btn_approve)
        btn_skip = QPushButton(tr("scan.skip_selected_btn"))
        self._btn_skip_selected = btn_skip
        bind_icon(btn_skip, "scissors", size=14)
        btn_skip.setToolTip(tr("scan.skip_selected_tip"))
        btn_skip.clicked.connect(self._skip_selected_rows)
        top_tools.addWidget(btn_skip)
        top_tools.addStretch(1)
        # Scanna/sök efter fakturanummer: appen scannar igenom fakturorna
        # i tabellen och markerar de som matcher numret.
        top_tools.addWidget(QLabel(tr("scan.invoice_number_label")))
        self._invoice_search = QLineEdit()
        self._invoice_search.setPlaceholderText(tr("scan.invoice_search_ph"))
        self._invoice_search.setMinimumWidth(160)
        self._invoice_search.setClearButtonEnabled(True)
        self._invoice_search.returnPressed.connect(
            self._scan_by_invoice_number
        )
        top_tools.addWidget(self._invoice_search)
        btn_scan_nr = QPushButton(tr("scan.scan_invoice_number_btn"))
        self._btn_scan_invoice_number = btn_scan_nr
        bind_icon(btn_scan_nr, "search", size=14)
        btn_scan_nr.clicked.connect(self._scan_by_invoice_number)
        top_tools.addWidget(btn_scan_nr)
        # Ladda upp utvalda faktura-PDF:er till GitHub (och rensa lokalt
        # om inställningen är på). (beskod 83)
        btn_upload = QPushButton(tr("scan.upload_github_btn"))
        self._btn_upload_github = btn_upload
        bind_icon(btn_upload, "send", size=14)
        btn_upload.setToolTip(tr("scan.upload_github_tip"))
        btn_upload.clicked.connect(self._upload_selected_to_github)
        top_tools.addWidget(btn_upload)
        br.addLayout(top_tools)

        preview_top = QHBoxLayout()
        preview_top.setSpacing(6)
        preview_top.addStretch(1)
        self._btn_toggle_preview = QPushButton(tr("scan.toggle_preview"))
        self._btn_toggle_preview.setObjectName("scanTogglePreviewButton")
        self._btn_toggle_preview.setCheckable(True)
        self._btn_toggle_preview.setChecked(self._preview_visible)
        self._btn_toggle_preview.setToolTip(tr("scan.toggle_preview_tip"))
        bind_icon(self._btn_toggle_preview, "eye", size=14)
        self._btn_toggle_preview.clicked.connect(self._toggle_preview_panel)
        preview_top.addWidget(self._btn_toggle_preview)
        br.addLayout(preview_top)

        self._tbl = QTableWidget(0, len(COLUMNS))
        _scan_headers = tr_list("scan.columns")
        self._tbl.setHorizontalHeaderLabels(
            _scan_headers
            if len(_scan_headers) == len(COLUMNS)
            else [c[0] for c in COLUMNS]
        )
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.verticalHeader().setDefaultSectionSize(36)
        self._tbl.setAlternatingRowColors(True)
        self._tbl.setShowGrid(False)
        self._tbl.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self._tbl.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self._tbl.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self._tbl.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self._tbl.setWordWrap(False)
        self._tbl.doubleClicked.connect(self._open_row_dialog)
        self._tbl.itemChanged.connect(self._on_table_item_changed)
        self._tbl.itemSelectionChanged.connect(
            self._on_table_selection_changed
        )
        self._tbl.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu
        )
        self._tbl.customContextMenuRequested.connect(
            self._table_context_menu
        )
        hh = self._tbl.horizontalHeader()
        # Datumkolumnerna får plats för ett fullt datum (ÅÅÅÅ-MM-DD),
        # även med användarens textstorlek — annars syns bara årtalet.
        try:
            from ui.invoices_helpers import date_column_width
        except ImportError:
            from invoices_helpers import date_column_width
        date_width = date_column_width()
        for i, (_lbl, key, width, _al) in enumerate(COLUMNS):
            if key in {"date", "due_date"}:
                width = max(width, date_width)
            self._tbl.setColumnWidth(i, width)
            hh.setSectionResizeMode(
                i, QHeaderView.ResizeMode.Interactive
            )
        hh.setStretchLastSection(True)
        self._tbl.setMinimumHeight(220)

        # Inbyggd sidopanel för PDF-/bildförhandsvisning bredvid tabellen
        self._preview_panel = QFrame()
        self._preview_panel.setObjectName("ScanPreviewPanel")
        self._preview_panel.setMinimumWidth(260)
        pv_lay = QVBoxLayout(self._preview_panel)
        pv_lay.setContentsMargins(8, 8, 8, 8)
        pv_lay.setSpacing(6)

        pv_hdr = QHBoxLayout()
        pv_hdr.setSpacing(6)
        self._lbl_preview_title = QLabel(tr("scan.preview_title"))
        self._lbl_preview_title.setFont(make_tabular_font(12, bold=True))
        self._lbl_preview_file = QLabel("")
        self._lbl_preview_file.setProperty("muted", True)
        self._lbl_preview_file.setStyleSheet("background:transparent;")
        self._lbl_preview_file.setWordWrap(False)
        self._btn_preview_open = QPushButton(tr("scan.open_original"))
        self._btn_preview_open.setToolTip(tr("scan.preview_open_tip"))
        bind_icon(self._btn_preview_open, "folder", size=14)
        self._btn_preview_open.clicked.connect(self._open_original_row)
        self._btn_preview_open.setEnabled(False)
        pv_hdr.addWidget(self._lbl_preview_title)
        pv_hdr.addWidget(self._lbl_preview_file, stretch=1)
        pv_hdr.addWidget(self._btn_preview_open)
        pv_lay.addLayout(pv_hdr)

        pv_ctrl = QHBoxLayout()
        pv_ctrl.setSpacing(4)
        self._btn_prev_page = QPushButton("◀")
        self._btn_prev_page.setFixedWidth(30)
        self._btn_prev_page.setToolTip(tr("scan.preview_prev_tip"))
        self._btn_prev_page.clicked.connect(self._preview_prev_page)
        self._lbl_preview_page = QLabel("")
        self._lbl_preview_page.setFont(make_tabular_font(11))
        self._lbl_preview_page.setProperty("muted", True)
        self._lbl_preview_page.setStyleSheet("background:transparent;")
        self._btn_next_page = QPushButton("▶")
        self._btn_next_page.setFixedWidth(30)
        self._btn_next_page.setToolTip(tr("scan.preview_next_tip"))
        self._btn_next_page.clicked.connect(self._preview_next_page)

        self._btn_zoom_out = QPushButton("−")
        self._btn_zoom_out.setFixedWidth(30)
        self._btn_zoom_out.setToolTip(tr("scan.preview_zoom_out_tip"))
        self._lbl_zoom_pct = QLabel("100%")
        self._lbl_zoom_pct.setFont(make_tabular_font(11))
        self._lbl_zoom_pct.setProperty("muted", True)
        self._lbl_zoom_pct.setStyleSheet("background:transparent;")
        self._btn_zoom_in = QPushButton("+")
        self._btn_zoom_in.setFixedWidth(30)
        self._btn_zoom_in.setToolTip(tr("scan.preview_zoom_in_tip"))
        self._btn_zoom_fit = QPushButton(tr("scan.preview_zoom_fit"))

        pv_ctrl.addWidget(self._btn_prev_page)
        pv_ctrl.addWidget(self._lbl_preview_page)
        pv_ctrl.addWidget(self._btn_next_page)
        pv_ctrl.addStretch(1)
        pv_ctrl.addWidget(self._btn_zoom_out)
        pv_ctrl.addWidget(self._lbl_zoom_pct)
        pv_ctrl.addWidget(self._btn_zoom_in)
        pv_ctrl.addWidget(self._btn_zoom_fit)
        pv_lay.addLayout(pv_ctrl)

        self._preview_stack = QStackedWidget()
        self._preview_empty = QLabel(tr("scan.preview_empty"))
        self._preview_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview_empty.setWordWrap(True)
        self._preview_empty.setProperty("muted", True)
        self._preview_empty.setStyleSheet("background:transparent;padding:16px;")
        self._preview_image = _RegionImageView(read_only=True)
        self._preview_image.setMinimumSize(220, 220)
        self._preview_image.zoom_changed.connect(
            self._on_preview_zoom_changed
        )
        self._btn_zoom_out.clicked.connect(self._preview_image.zoom_out)
        self._btn_zoom_in.clicked.connect(self._preview_image.zoom_in)
        self._btn_zoom_fit.clicked.connect(self._preview_image.zoom_fit)

        self._preview_text = QPlainTextEdit()
        self._preview_text.setReadOnly(True)
        self._preview_text.setFont(make_tabular_font(10))

        self._preview_stack.addWidget(self._preview_empty)  # idx 0
        self._preview_stack.addWidget(self._preview_image)  # idx 1
        self._preview_stack.addWidget(self._preview_text)   # idx 2
        pv_lay.addWidget(self._preview_stack, stretch=1)

        self._res_splitter = QSplitter(Qt.Orientation.Horizontal)
        self._res_splitter.setChildrenCollapsible(False)
        self._res_splitter.addWidget(self._tbl)
        self._res_splitter.addWidget(self._preview_panel)
        self._res_splitter.setStretchFactor(0, 3)
        self._res_splitter.setStretchFactor(1, 2)
        self._res_splitter.setSizes([620, 380])
        self._preview_panel.setVisible(self._preview_visible)
        br.addWidget(self._res_splitter, stretch=1)

        self._lbl_sum = QLabel()
        self._lbl_sum.setFont(make_tabular_font(12, bold=True))
        self._lbl_sum.setStyleSheet("background:transparent;")
        br.addWidget(self._lbl_sum)

        row3 = FlowLayout(spacing=6)
        btn_create = QPushButton(tr("scan.create"))
        self._btn_create = btn_create
        btn_create.setProperty("success", True)
        btn_create.setMinimumHeight(40)
        bind_icon(btn_create, "check", size=14, role="on_accent")
        btn_create.clicked.connect(self._create_invoices)
        self._btn_mark_ready_move = QPushButton(
            tr("scan.mark_ready_move_btn")
        )
        self._btn_mark_ready_move.setToolTip(tr("scan.mark_ready_move_tip"))
        bind_icon(self._btn_mark_ready_move, "check", size=14)
        self._btn_mark_ready_move.clicked.connect(
            lambda: self._mark_ready_and_move_selected()
        )
        btn_open_dlg = QPushButton(tr("scan.open_dialog"))
        self._btn_open_dlg = btn_open_dlg
        bind_icon(btn_open_dlg, "edit", size=14)
        btn_open_dlg.clicked.connect(self._open_row_dialog)
        btn_print = QPushButton(tr("scan.print"))
        self._btn_print = btn_print
        bind_icon(btn_print, "invoices", size=14)
        btn_print.clicked.connect(self._print_row)
        btn_open_orig = QPushButton(tr("scan.open_original"))
        self._btn_open_orig = btn_open_orig
        bind_icon(btn_open_orig, "folder", size=14)
        btn_open_orig.clicked.connect(self._open_original_row)
        btn_del = QPushButton(tr("scan.remove_row"))
        self._btn_del = btn_del
        bind_icon(btn_del, "delete", size=14)
        btn_del.clicked.connect(self._remove_row)
        self._btn_template = QPushButton(tr("scan.template_btn"))
        bind_icon(self._btn_template, "mark", size=14)
        self._btn_template.clicked.connect(self._open_template_dialog)
        self._btn_templates = QPushButton()
        bind_icon(self._btn_templates, "settings", size=14)
        self._btn_templates.clicked.connect(self._open_templates_manager)
        row3.addWidget(btn_create)
        # (beskod 82/83) «Kryssa klara»: ett klick markerar alla SÄKRA
        # rader (kompletta, matchade) — Skapa registrerar dem rakt av
        # i Fakturor. OSÄKRA rader kryssas MEDVETET inte: de ska
        # kontrolleras manuellt (matchningsdialogen) först.
        btn_safe = QPushButton(tr("scan.mark_safe_btn"))
        self._btn_mark_safe = btn_safe
        btn_safe.setToolTip(tr("scan.mark_safe_tip"))
        bind_icon(btn_safe, "check", size=14)
        btn_safe.clicked.connect(self._mark_safe_rows)
        row3.addWidget(btn_safe)
        row3.addWidget(self._btn_mark_ready_move)
        row3.addWidget(btn_open_dlg)
        row3.addWidget(btn_print)
        row3.addWidget(btn_open_orig)
        row3.addWidget(btn_del)
        row3.addWidget(self._btn_template)
        row3.addWidget(self._btn_templates)
        self._refresh_templates_btn()
        br.addLayout(row3)
        root.addWidget(box_res, stretch=1)

        # ── Logg-utdrag ───────────────────────────────────────────────
        self._lbl_log = QLabel()
        self._lbl_log.setProperty("muted", True)
        self._lbl_log.setStyleSheet("background:transparent;font-size:11px;")
        self._lbl_log.setWordWrap(True)
        root.addWidget(self._lbl_log)

        footer = QLabel(
            tr("common.footer_local", year=COPYRIGHT_YEAR)
        )
        footer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        footer.setProperty("muted", True)
        footer.setStyleSheet("background:transparent;")
        self._footer = footer
        root.addWidget(footer)
        self._update_preview_panel()

    def _load_preview_visible(self) -> bool:
        val = None
        getter = getattr(self._app, "get_setting", None)
        if callable(getter):
            try:
                val = getter("import_preview_visible", True)
            except Exception:
                val = None
        if val is None and hasattr(self._app, "settings"):
            try:
                val = self._app.settings.get("import_preview_visible", True)
            except Exception:
                val = True
        return True if val is None else bool(val)

    def _save_preview_visible(self, visible: bool) -> None:
        setter = getattr(self._app, "set_setting", None)
        if callable(setter):
            try:
                setter("import_preview_visible", bool(visible))
                return
            except Exception:
                pass
        if hasattr(self._app, "settings"):
            try:
                if hasattr(self._app.settings, "set"):
                    self._app.settings.set(
                        "import_preview_visible", bool(visible)
                    )
                elif isinstance(self._app.settings, dict):
                    self._app.settings["import_preview_visible"] = bool(
                        visible
                    )
            except Exception:
                pass

    def _toggle_preview_panel(self, checked: bool | None = None) -> None:
        if checked is None:
            checked = not self._preview_visible
        self._preview_visible = bool(checked)
        self._save_preview_visible(self._preview_visible)
        if hasattr(self, "_btn_toggle_preview"):
            self._btn_toggle_preview.setChecked(self._preview_visible)
        if hasattr(self, "_preview_panel"):
            self._preview_panel.setVisible(self._preview_visible)
        if self._preview_visible:
            self._update_preview_panel(reset_page=False)

    def _on_preview_zoom_changed(self, zoom: float) -> None:
        if hasattr(self, "_lbl_zoom_pct"):
            self._lbl_zoom_pct.setText(f"{int(round(zoom * 100))}%")

    def _on_table_selection_changed(self) -> None:
        if getattr(self, "_populating_table", False):
            return
        self._update_preview_panel(reset_page=True)

    def _mark_safe_rows(self) -> None:
        """(beskod 83) Ett klick: markera SAMTLIGA säkra rader.

        Användarens reglering av beskod 82: knappen kryssar de rader
        som är KLARA att flyttas till Fakturor-fliken — kompletta,
        matchade, utan osäkerhet. OSÄKRA rader (match_uncertain) och
        felrader kryssas MEDVETET inte: de ska kontrolleras manuellt
        (matchningsdialogen/högerklicket) innan de registreras. Kan
        inte registreras (obligatoriska uppgifter saknas) hoppar också
        över — Skapa skulle bara avslå dem.
        """
        tbl = getattr(self, "_tbl", None)
        if tbl is None:
            return
        safe = [
            i for i, row in enumerate(self._rows)
            if not row.get("match_uncertain")
            and not row.get("_scan_error")
            and not row.get("missing")
            and not row.get("_skip")
            and self._supplier_exists(row.get("supplier", ""))
        ]
        tbl.clearSelection()
        for i in safe:
            # Kryssmarkeringen är grunden för bunching: «Kryssa
            # klara» sätter _marked på de säkra raderna så de är
            # de som «Skapa fakturor» registrerar. Osäkra rader
            # kryssas MEDVETET inte.
            self._rows[i]["_marked"] = True
            tbl.selectRow(i)
        self._update_marked_status()
        self._update_preview_panel(reset_page=True)
        uncertain_left = sum(
            1 for row in self._rows if row.get("match_uncertain")
        )
        if safe:
            self._lbl_status.setText(tr(
                "scan.mark_safe_status", n=len(safe),
                m=uncertain_left,
            ))
            log.info(
                "SCAN_IMPORT: kryssa klara — %d säkra rader markerade "
                "(%d osäkra lämnas för manuell kontroll)",
                len(safe), uncertain_left,
            )
        else:
            self._lbl_status.setText(tr(
                "scan.mark_safe_none", m=uncertain_left,
            ))

    def _mark_selected_rows(self) -> None:
        """Kryssa de UTVALDA raderna i kryskolumnen (ovankant-knapp).

        Användarkrav: knapp i ovankant för att snabbt kryssa de fakturor
        användaren har valt — de kryssmarkerade blir de som «Skapa
        fakturor»/«Godkänna» registrerar. Rader markerade för att skippas
        (`_skip`) exkluderas och kryssas MEDVETET inte.
        """
        idxs = self._selected_rows()
        if not idxs:
            self._lbl_status.setText(tr("scan.mark_select_one"))
            return
        tbl = self._tbl
        tbl.blockSignals(True)
        try:
            for i in idxs:
                row = self._rows[i]
                if row.get("_skip"):
                    continue
                row["_marked"] = True
                item = tbl.item(i, MARK_COL)
                if item is not None:
                    item.setCheckState(Qt.CheckState.Checked)
        finally:
            tbl.blockSignals(False)
        self._update_marked_status()
        self._update_preview_panel(reset_page=True)
        n = sum(
            1 for i in idxs if not self._rows[i].get("_skip")
        )
        self._lbl_status.setText(tr(
            "scan.mark_selected_status", n=n,
        ))
        log.info(
            "SCAN_IMPORT: kryssa utvalda — %d rad(er) markerade",
            n,
        )

    def _approve_selected_rows(self) -> None:
        """Godkänna de UTVALDA raderna som fakturor (ovankant-knapp).

        Användarkrav: knapp i ovankant för att direkt godkänna/registrera
        de fakturor användaren har valt — samma guards som «Skapa
        fakturor», men utan att behöva kryssa först. Rader markerade för
        att skippas (`_skip`) exkluderas.
        """
        idxs = [
            i for i in self._selected_rows()
            if not self._rows[i].get("_skip")
        ]
        if not idxs:
            QMessageBox.information(
                self, tr("scan.dialog_title"),
                tr("scan.no_rows_selected"),
            )
            return
        prev_in_create = bool(getattr(self, "_in_create_invoices", False))
        self._in_create_invoices = True
        try:
            self._create_invoices_inner(idxs)
        finally:
            self._in_create_invoices = prev_in_create

    def _skip_selected_rows(self) -> None:
        """Markera de UTVALDA raderna som ska SKIPPAS (ovankant-knapp).

        Användarkrav: knapp i ovankant för att markra sådana fakturor som
        ska hoppa över — de registreras inte vid «Godkänna»/«Skapa» och
        kryssas MEDVETET inte. Markering visible i statuskolumnen.
        """
        idxs = self._selected_rows()
        if not idxs:
            self._lbl_status.setText(tr("scan.skip_select_one"))
            return
        tbl = self._tbl
        tbl.blockSignals(True)
        try:
            for i in idxs:
                row = self._rows[i]
                row["_skip"] = True
                # En skippad rad registreras aldrig — avkryssa den så
                # «Skapa/Godkänna» inte registrerar den av misstag.
                row["_marked"] = False
                item = tbl.item(i, MARK_COL)
                if item is not None:
                    item.setCheckState(Qt.CheckState.Unchecked)
        finally:
            tbl.blockSignals(False)
        # Lär appen av de skippade raderna: de identifierare som fanns
        # på fakturorna sparas som skip-regler så framtida fakturor
        # med samma kännetecken kan auto-skippas. (beskod 82)
        self._learn_from_skipped_rows(idxs)
        self._update_marked_status()
        self._refresh_table()
        n = len(idxs)
        self._lbl_status.setText(tr(
            "scan.skip_selected_status", n=n,
        ))
        log.info(
            "SCAN_IMPORT: skippa utvalda — %d rad(er) markerade för att "
            "hoppa över",
            n,
        )

    def _learn_from_skipped_rows(self, idxs: list[int]) -> None:
        """Sparar skip-regler för de markerade raderna i match_memory."""
        try:
            si = _scan_module()
            learning = self._get_match_learning()
            learned: list[str] = []
            for i in idxs:
                row = self._rows[i]
                if not isinstance(row, dict):
                    continue
                supplier = str(row.get("supplier", "") or "").strip()
                if not supplier:
                    # Använd match_learning för att hitta leverantören
                    # från filens text (om appen redan gissar).
                    _p = str(row.get("_path", "") or "")
                    _text = str(row.get("_text", "") or "")
                    _cands = si.learned_supplier_candidates(
                        _text, learning
                    )
                    if _cands:
                        supplier = _cands[0]
                if not supplier:
                    continue
                text = str(row.get("_text", "") or "")
                path = str(row.get("_path", "") or "")
                si.record_skip_learning(
                    learning, supplier, text=text, path=path,
                )
                learned.append(supplier)
            if learned:
                self._save_match_learning()
                log.info(
                    "SCAN_IMPORT: lärde sig skip-regler för %d leverantör(er): %s",
                    len(learned), ", ".join(sorted(set(learned))),
                )
        except Exception as exc:
            log.warning("lärnde av skippade rader: %s", exc)

    def _scan_by_invoice_number(self) -> None:
        """Scanna igenom fakturorna i tabellen efter fakturanummret.

        Användarkrav: appen ska scanna igenom fakturorna och markera de
        som matcher det fakturanummer användaren angav. Söker i
        fakturanumret (primärt) och i OCR-texten (sekundär) så numret
        hittas även om det stod i ett omvänt läge på originalet.
        """
        raw = (
            self._invoice_search.text().strip()
            if hasattr(self, "_invoice_search")
            else ""
        )
        if not raw:
            self._lbl_status.setText(tr("scan.invoice_search_empty"))
            return
        needle = _norm_number(raw)
        tbl = self._tbl
        matched: list[int] = []
        for i, row in enumerate(self._rows):
            if row.get("_skip"):
                continue
            hay = _norm_number(str(row.get("invoice_number", "") or ""))
            if not hay:
                hay = _norm_number(str(row.get("ocr", "") or ""))
            if needle and needle in hay:
                matched.append(i)
        if not matched:
            self._lbl_status.setText(tr(
                "scan.invoice_search_no_match", kw=raw,
            ))
            return
        tbl.blockSignals(True)
        try:
            for i in matched:
                self._rows[i]["_marked"] = True
                item = tbl.item(i, MARK_COL)
                if item is not None:
                    item.setCheckState(Qt.CheckState.Checked)
        finally:
            tbl.blockSignals(False)
        tbl.clearSelection()
        for i in matched:
            tbl.selectRow(i)
        self._update_marked_status()
        self._update_preview_panel(reset_page=True)
        self._lbl_status.setText(tr(
            "scan.invoice_search_status", n=len(matched), kw=raw,
        ))
        log.info(
            "SCAN_IMPORT: scanna efter fakturanummer %r — %d rad(er) "
            "matchade och markerade",
            raw, len(matched),
        )

    def _app_setting(self, key: str, default: Any = None) -> Any:
        """Läser en inställning från appen (settings.json)."""
        getter = getattr(self._app, "get_setting", None)
        if callable(getter):
            try:
                return getter(key, default)
            except Exception:
                pass
        if hasattr(self._app, "settings"):
            try:
                return self._app.settings.get(key, default)
            except Exception:
                return default
        return default

    def _upload_selected_to_github(self) -> None:
        """Ladda upp de utvalda radernas PDF:er till GitHub.

        Användarkrav (besked 83): bilder/PDF:er man tar laddas upp till
        GitHub så de finns sparade och kan kollas — och de lokala
        PDF:erna rensas efter att de laddats upp (om inställningen är
        på). Går i en bakgrundstråd så UI:et fryser inte.
        """
        try:
            import plugins.github_pdf as ghpdf
        except Exception as exc:
            log.warning("github_pdf-modulen kunde inte importeras: %s", exc)
            self._lbl_status.setText(tr("scan.upload_github_failed",
                                        ok=0, total=0, failed=0))
            return
        idxs = self._selected_rows()
        if not idxs:
            self._lbl_status.setText(tr("scan.upload_github_none"))
            return
        # Hämta inställningar.
        repo = self._app_setting("github_repo", "")
        token = self._app_setting("github_token", "")
        subdir = self._app_setting("github_pdf_subdir", "invoices") or "invoices"
        cleanup = bool(self._app_setting("github_pdf_cleanup_local", True))
        repo = ghpdf.resolve_repo(
            repo, cwd=str(Path(__file__).resolve().parent.parent),
        )
        if not repo:
            self._lbl_status.setText(tr("scan.upload_github_no_repo"))
            return
        # Samla upp filer från de utvalda raderna.
        paths: list[str] = []
        for i in idxs:
            row = self._rows[i]
            p = str(row.get("_path", "") or "")
            if p and Path(p).is_file():
                paths.append(p)
        if not paths:
            self._lbl_status.setText(tr("scan.upload_github_none"))
            return
        # Kör uppladdningen i en bakgrundstråd.
        def _work() -> None:
            try:
                report = ghpdf.upload_pdfs(
                    paths, repo, token=token, subdir=subdir,
                    cleanup_local=cleanup,
                )
                self._lbl_status.setText(tr(
                    "scan.upload_github_done",
                    ok=report["ok"], total=report["total"],
                    cleaned=report["cleaned"],
                ))
                log.info(
                    "SCAN_IMPORT: GitHub-uppladdning — %d/%d uppladdat, "
                    "%d rensade lokalt",
                    report["ok"], report["total"], report["cleaned"],
                )
            except Exception as exc:
                log.warning("GitHub-uppladdning misslyckades: %s", exc)
                self._lbl_status.setText(tr(
                    "scan.upload_github_failed", ok=0, total=len(paths),
                    failed=len(paths),
                ))
        import threading
        threading.Thread(
            target=_work, name="github-pdf-upload", daemon=True
        ).start()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "_top_cards_layout"):
            self._top_cards_layout.setDirection(
                QBoxLayout.Direction.TopToBottom
                if 0 < self.width() < 960
                else QBoxLayout.Direction.LeftToRight
            )

    def _load_preview_pixmap(
        self, path: str, page_index: int
    ) -> QPixmap | None:
        p = Path(path or "")
        if not path or not p.exists():
            return None
        dpr = effective_dpr(widget=self)
        render_dpi = min(300, max(160, int(round(160 * dpr))))
        try:
            st = p.stat()
            cache_key = (
                str(p), int(st.st_size), int(st.st_mtime_ns),
                int(page_index), render_dpi,
            )
        except OSError:
            return None
        if cache_key in self._preview_cache:
            pix = self._preview_cache.pop(cache_key)
            self._preview_cache[cache_key] = pix
            return pix
        pix = QPixmap()
        try:
            png_bytes = _scan_module().render_page_image(
                str(p), page_index=int(page_index), dpi=render_dpi
            )
            if png_bytes:
                pix.loadFromData(png_bytes)
        except Exception as exc:
            log.debug("render_page_image preview failed: %s", exc)
        if pix.isNull() and p.suffix.lower() in {
            ".png", ".jpg", ".jpeg", ".bmp", ".webp",
        }:
            pix = QPixmap(str(p))
        if pix.isNull():
            return None
        if dpr > 1.0:
            pix.setDevicePixelRatio(dpr)
        while len(self._preview_cache) >= 8:
            oldest = next(iter(self._preview_cache))
            self._preview_cache.pop(oldest, None)
        self._preview_cache[cache_key] = pix
        return pix

    def trim_memory(self) -> None:
        """Frigör cachade förhandsvisningsbilder för lägre minnesanvändning."""
        cache = getattr(self, "_preview_cache", None)
        if isinstance(cache, dict) and len(cache) > 1:
            last_k = next(reversed(cache))
            last_v = cache[last_k]
            cache.clear()
            cache[last_k] = last_v

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self.trim_memory()

    def _preview_prev_page(self) -> None:
        if self._preview_page_index > 0:
            self._preview_page_index -= 1
            self._update_preview_panel(
                row_index=self._preview_row_index, reset_page=False
            )

    def _preview_next_page(self) -> None:
        if self._preview_page_index + 1 < self._preview_page_count:
            self._preview_page_index += 1
            self._update_preview_panel(
                row_index=self._preview_row_index, reset_page=False
            )

    def _update_preview_panel(
        self, row_index: int | None = None, *, reset_page: bool = True
    ) -> None:
        if not hasattr(self, "_preview_stack"):
            return
        if not self._preview_visible:
            return
        if row_index is None:
            idxs = self._selected_rows()
            if idxs:
                cur = self._tbl.currentRow()
                row_index = cur if cur in idxs else idxs[0]
            else:
                row_index = -1

        if not (0 <= row_index < len(self._rows)):
            self._preview_row_index = -1
            self._preview_page_index = 0
            self._preview_page_count = 0
            self._lbl_preview_file.setText("")
            self._lbl_preview_page.setText("")
            self._lbl_zoom_pct.setText("100%")
            self._btn_preview_open.setEnabled(False)
            self._btn_prev_page.setEnabled(False)
            self._btn_next_page.setEnabled(False)
            self._btn_zoom_out.setEnabled(False)
            self._btn_zoom_in.setEnabled(False)
            self._btn_zoom_fit.setEnabled(False)
            self._preview_image.set_page(None, 0)
            self._preview_empty.setText(tr("scan.preview_empty"))
            self._preview_stack.setCurrentIndex(0)
            return

        if reset_page or row_index != self._preview_row_index:
            self._preview_page_index = 0
        self._preview_row_index = row_index
        row = self._rows[row_index]
        path = str(row.get("_path", "") or "")
        file_name = str(
            row.get("file", "") or (Path(path).name if path else "")
        )
        self._lbl_preview_file.setText(file_name)
        has_file = bool(path and Path(path).exists())
        self._btn_preview_open.setEnabled(has_file)

        page_count = 0
        if has_file:
            page_count = max(0, int(self._row_pages(row) or 0))
            if page_count == 0 and Path(path).suffix.lower() in {
                ".png", ".jpg", ".jpeg", ".bmp", ".webp",
            }:
                page_count = 1
        self._preview_page_count = page_count
        if page_count > 0:
            self._preview_page_index = min(
                max(self._preview_page_index, 0), page_count - 1
            )
            self._lbl_preview_page.setText(
                tr(
                    "scan.preview_page",
                    page=self._preview_page_index + 1,
                    total=page_count,
                )
            )
        else:
            self._preview_page_index = 0
            self._lbl_preview_page.setText("")

        self._btn_prev_page.setEnabled(
            page_count > 1 and self._preview_page_index > 0
        )
        self._btn_next_page.setEnabled(
            page_count > 1 and self._preview_page_index + 1 < page_count
        )

        pix = (
            self._load_preview_pixmap(path, self._preview_page_index)
            if has_file else None
        )
        if pix is not None and not pix.isNull():
            self._preview_image.set_page(pix, self._preview_page_index)
            self._btn_zoom_out.setEnabled(True)
            self._btn_zoom_in.setEnabled(True)
            self._btn_zoom_fit.setEnabled(True)
            self._preview_stack.setCurrentIndex(1)
            return

        self._preview_image.set_page(None, 0)
        self._btn_zoom_out.setEnabled(False)
        self._btn_zoom_in.setEnabled(False)
        self._btn_zoom_fit.setEnabled(False)
        self._lbl_zoom_pct.setText("100%")
        text_val = str(row.get("_text", "") or "").strip()
        if text_val:
            note = (
                tr("scan.preview_no_render", file=file_name) + "\n\n"
                if has_file else ""
            )
            self._preview_text.setPlainText(note + text_val)
            self._preview_stack.setCurrentIndex(2)
        else:
            msg = (
                tr("scan.preview_no_render", file=file_name)
                if has_file
                else tr("scan.preview_no_text")
            )
            self._preview_empty.setText(msg)
            self._preview_stack.setCurrentIndex(0)

    def retranslate(self) -> None:
        """Uppdaterar vyns texter efter språkbyte (utan omstart)."""
        self._hdr_label.setText(tr("scan.title"))
        self._info_label.setText(tr("scan.info"))
        self._box_files.setTitle(tr("scan.step1"))
        self._box_txt.setTitle(tr("scan.step2"))
        self._box_res.setTitle(tr("scan.step3"))
        self._btn_pick.setText(tr("scan.pick"))
        self._btn_clear.setText(tr("scan.clear"))
        self._txt_paths.setPlaceholderText(tr("scan.files_ph"))
        self._txt_paste.setPlaceholderText(tr("scan.paste_ph"))
        if not self._paths:
            self._lbl_files.setText(tr("scan.no_files"))
        else:
            self._lbl_files.setText(
                tr("scan.files_selected", n=len(self._paths))
            )
        self._btn_scan.setText(tr("scan.scan"))
        if hasattr(self, "_btn_cancel_scan"):
            self._btn_cancel_scan.setText(tr("scan.cancel"))
        self._btn_parse.setText(tr("scan.parse"))
        self._chk_auto.setText(tr("scan.auto_open"))
        self._btn_create.setText(tr("scan.create"))
        if hasattr(self, "_btn_mark_ready_move"):
            self._btn_mark_ready_move.setText(tr("scan.mark_ready_move_btn"))
            self._btn_mark_ready_move.setToolTip(
                tr("scan.mark_ready_move_tip")
            )
        self._btn_open_dlg.setText(tr("scan.open_dialog"))
        self._btn_print.setText(tr("scan.print"))
        self._btn_open_orig.setText(tr("scan.open_original"))
        self._btn_del.setText(tr("scan.remove_row"))
        self._btn_template.setText(tr("scan.template_btn"))
        self._refresh_templates_btn()
        if hasattr(self, "_btn_toggle_preview"):
            self._btn_toggle_preview.setText(tr("scan.toggle_preview"))
            self._btn_toggle_preview.setToolTip(tr("scan.toggle_preview_tip"))
        if hasattr(self, "_lbl_preview_title"):
            self._lbl_preview_title.setText(tr("scan.preview_title"))
            self._btn_preview_open.setText(tr("scan.open_original"))
            self._btn_preview_open.setToolTip(tr("scan.preview_open_tip"))
            self._btn_prev_page.setToolTip(tr("scan.preview_prev_tip"))
            self._btn_next_page.setToolTip(tr("scan.preview_next_tip"))
            self._btn_zoom_out.setToolTip(tr("scan.preview_zoom_out_tip"))
            self._btn_zoom_in.setToolTip(tr("scan.preview_zoom_in_tip"))
            self._btn_zoom_fit.setText(tr("scan.preview_zoom_fit"))
        if hasattr(self, "_footer"):
            self._footer.setText(
                tr("common.footer_local", year=COPYRIGHT_YEAR)
            )
        _scan_headers = tr_list("scan.columns")
        if len(_scan_headers) == len(COLUMNS):
            self._tbl.setHorizontalHeaderLabels(_scan_headers)
        if hasattr(self, "_box_watch"):
            self._box_watch.setTitle(tr("watch.title"))
            self._lbl_watch_info.setText(tr("watch.info"))
            self._btn_add_folder.setText(tr("watch.add_folder"))
            self._btn_remove_folder.setText(tr("watch.remove_folder"))
            self._chk_auto_watch.setText(tr("watch.auto_create"))
            self._btn_review_parked.setText(tr("watch.review"))
            self._btn_teach_folder.setText(tr("watch.learn"))
            self._btn_control_scan.setText(tr("watch.control_scan"))
            self._refresh_watch_ui()
        self._refresh_table()
        self._update_preview_panel(reset_page=False)

    @staticmethod
    def _hline() -> QFrame:
        f = QFrame()
        f.setFrameShape(QFrame.Shape.HLine)
        return f

    # ══════════════════════════════════════════════════════════════════
    #  STATUS / LOGG
    # ══════════════════════════════════════════════════════════════════

    # ── Bevakade mappar (auto-import) ───────────────────────────────
    def _init_watch(self) -> None:
        """Startar mappbevakningen; får aldrig krascha vyn."""
        try:
            from ui.watch_folders import WatchManager
            cfg = self._templates_file().parent / "watch_folders.json"
            self._watch = WatchManager(
                cfg,
                app=self._app,
                templates_provider=self._get_templates,
                learning_provider=self._get_match_learning,
                parent=self,
            )
            # (beskod 44) Betald-arkiveringen (app._sort_paid_original)
            # behöver veta var importmappen är: Arkiv/<år>/ och
            # dubbletter/ ska alltid skapas i samma mapp som
            # importmappen — går det att läsa så går det att skriva.
            if self._app is not None:
                # (beskod 65/68) importårarkivering behöver
                # leverantörens bevakade importmapp — utan egen
                # mapp stannar matchade lösa (beskod 68).
                try:
                    self._app.watched_folder_lookup = (
                        self._watch.watched_folder_for_supplier
                    )
                except Exception:
                    pass
            # Parkerade filer samlas och meddelas i EN dialog
            # per skanningsomgång — otolkbara fakturor ska
            # aldrig försvinna tyst i parkeringen.
            self._parked_notify: list[dict] = []
            self._parked_timer = QTimer(self)
            self._parked_timer.setSingleShot(True)
            self._parked_timer.timeout.connect(self._show_parked_dialog)
            self._watch.invoice_ready.connect(self._on_watch_invoice)
            self._watch.file_parked.connect(self._on_watch_parked)
            self._watch.file_error.connect(self._on_watch_file_error)
            self._watch.file_recovered.connect(
                self._on_watch_file_recovered
            )
            self._watch.changed.connect(self._refresh_watch_ui)
            self._watch.scan_started.connect(
                self._on_watch_scan_started
            )
            if hasattr(self._watch, "scan_progress"):
                self._watch.scan_progress.connect(
                    self._on_watch_scan_progress
                )
            self._watch.scan_finished.connect(
                self._on_watch_scan_finished
            )
            self._chk_auto_watch.setChecked(self._watch.auto_create)
            self._refresh_watch_ui()
            # Osäkra parkeringar hör hemma i Import-tabellen —
            # lägg in dem direkt (även från tidigare körningar).
            QTimer.singleShot(0, self._collect_uncertain_parked)
        except Exception as exc:
            log.warning("WatchManager start: %s", exc)

    def _on_watch_parked(self, info: dict) -> None:
        """Ny parkerad fil från bevakningen — samla till en
        gemensam informationsdialog (väntar tills skanningen är klar
        så en skanningsrunda ger exakt en dialog)."""
        self._refresh_watch_ui()
        # Import-raden ska finnas direkt, inte först när den samlade
        # informationsdialogen visas senare.
        self._add_parked_rows_to_table([dict(info or {})])
        if not hasattr(self, "_parked_notify"):
            return
        self._parked_notify.append(dict(info or {}))
        if self._watch is not None and getattr(
            self._watch, "is_scanning", False
        ):
            self._parked_timer.stop()
        else:
            self._parked_timer.start(2500)

    def _on_watch_file_error(self, info: dict) -> None:
        """Visar varje bevakat originalfel som ej registrerbar Import-rad."""
        payload = dict(info or {})
        raw_parsed = payload.get("parsed", {})
        parsed = dict(raw_parsed) if isinstance(raw_parsed, dict) else {}
        path = str(payload.get("path", "") or parsed.get("_path", ""))
        parsed["_path"] = path
        parsed["_scan_error"] = True
        parsed["status"] = "scan_error"
        if not parsed.get("error_detail"):
            parsed["error_detail"] = str(payload.get("error", "") or "")
        payload["parsed"] = parsed
        payload["path"] = path
        payload.setdefault("file", parsed.get("file", "") or Path(path).name)

        # Om raden redan fanns som osäker import ska den nu tydligt visa
        # läsfelet, i stället för att hash-dedupliceringen döljer felet.
        try:
            from ui.watch_folders import _norm_path_key
            normalize = _norm_path_key
        except Exception:
            normalize = lambda value: str(value or "").casefold()
        target = normalize(path)
        rows = []
        for row in self._rows:
            if target and normalize(row.get("_path", "")) == target:
                row.update(parsed)
                row["file"] = payload.get("file") or Path(path).name
                rows = [row]
                self._refresh_table()
                break
        if not rows:
            rows = self._add_parked_rows_to_table([payload])
        self._refresh_watch_ui()
        if rows:
            self._lbl_status.setText(tr(
                "scan.watch_file_error_added",
                file=rows[0].get("file", ""),
            ))

    def _on_watch_file_recovered(self, path: str) -> None:
        """Tar bort den gamla felraden först efter lyckad omläsning."""
        try:
            from ui.watch_folders import _norm_path_key
            target = _norm_path_key(str(path or ""))
            same_path = lambda row: (
                _norm_path_key(str(row.get("_path", "") or "")) == target
            )
        except Exception:
            target = str(path or "")
            same_path = lambda row: str(row.get("_path", "") or "") == target
        if not target:
            return
        before = len(self._rows)
        self._rows = [
            row for row in self._rows
            if not (row.get("_scan_error") and same_path(row))
        ]
        if len(self._rows) != before:
            self._refresh_table()
            self._lbl_status.setText(tr(
                "scan.watch_file_recovered",
                file=Path(str(path or "")).name,
            ))
            # (beskod 48) raden försvann — fyll på direkt.
            self._refill_review_list()

    def _show_parked_dialog(self) -> None:
        """Dialog: de här filerna kunde inte tolkas.

        Visar filnamn + orsak på svenska och vägen vidare
        (Granska i tabellen). Tömmer kön så samma filer
        aldrig larmar igen.
        """
        infos = getattr(self, "_parked_notify", [])
        self._parked_notify = []
        if not infos:
            return
        from ui.watch_folders import _park_reason_sv
        lines = []
        for info in infos[:8]:
            name = info.get("file") or Path(
                str(info.get("path", ""))
            ).name
            reason = str(info.get("reason", "") or "")
            reason_text = (
                tr("watch.payment_details_parked")
                if reason == "payment-details"
                else _park_reason_sv(reason)
            )
            lines.append(f"• {name} — {reason_text}")
        if len(infos) > 8:
            lines.append(
                tr("watch.parked_dialog_more", n=len(infos) - 8)
            )
        QMessageBox.warning(
            self, tr("watch.parked_dialog_title"),
            tr(
                "watch.parked_dialog",
                n=len(infos), files="\n".join(lines),
            ),
        )
        # Osäkra matchningar läggs DIREKT i Import-tabellen som
        # röda rader och frågas om där — användaren avgör dem i
        # tabellen (välj leverantör via logotyp/dropdown), och
        # avbryts frågan blir raden kvar i sikte i tabellen i
        # stället för att bara ligga gömd i parkeringen. Appen
        # gissar aldrig och parkerar aldrig tyst.
        def _start(added: list[dict]) -> None:
            self._review_parked_infos(infos, added)

        self._add_parked_rows_to_table(infos, on_done=_start)

    def _review_parked_infos(
        self, infos: list[dict], added: list[dict] | None = None,
    ) -> None:
        """Frågar om de parkerade raderna — efter att de lagts in.

        Anropas när tabellinläsningen är klar (den kan ha skett i
        omgångar i bakgrunden), så dialogen alltid handlar om rader
        som faktiskt syns i Import.
        """
        added = list(added or [])
        # Osäkra rader kan redan ha lagts in direkt i Import när
        # parkeringseventet kom. Ta med även de befintliga raderna så
        # batchdialogen fortfarande frågar användaren en gång.
        review_rows = list(added)
        try:
            from ui.watch_folders import _norm_path_key
            normalize_path = _norm_path_key
        except Exception:
            normalize_path = lambda value: str(value or "").casefold()
        for info in infos:
            if not isinstance(info, dict):
                continue
            path = str(info.get("path", "") or "")
            digest = str(info.get("hash", "") or "")
            for row in self._rows:
                if not row.get("match_uncertain"):
                    continue
                same_path = bool(
                    path and normalize_path(row.get("_path", ""))
                    == normalize_path(path)
                )
                same_hash = bool(
                    not path and digest
                    and str(row.get("_parked_hash", "")) == digest
                )
                if (same_path or same_hash) and not any(
                    current is row for current in review_rows
                ):
                    review_rows.append(row)
        self._ask_uncertain_rows(review_rows)
        # En bekräftad men ofullständig rad lämnas synlig i Import,
        # men behöver inte längre ligga kvar i parkeringen. Rader som
        # redan registrerats togs bort och avparkerades av skapaflödet.
        for row in review_rows:
            if (
                row.get("match_uncertain") or row.get("ocr_warning")
                or row.get("payment_details_warning")
                or row.get("_possible_duplicate")
                or row.get("missing")
            ):
                # Behåll osäkra/ofullständiga/OCR-degraderade/betalnings-
                # avvikande original i parkeringen tills de faktiskt
                # kompletterats eller granskats.
                continue
            if any(current is row for current in self._rows):
                self._unpark_row(row)
        remaining = [
            row for row in review_rows
            if any(current is row for current in self._rows)
        ]
        if remaining:
            self._refresh_table()
            uncertain = sum(bool(row.get("match_uncertain"))
                            for row in remaining)
            if uncertain:
                self._lbl_status.setText(
                    tr("scan.parked_added_table", n=uncertain)
                )
            else:
                self._lbl_status.setText(
                    tr("scan.parked_pending_table", n=len(remaining))
                )
        # Parkeringar som inte kunde läggas i tabellen (t.ex.
        # saknad tolkning) frågas det om på den äldre vägen.
        reviewed_paths = {
            normalize_path(r.get("_path", ""))
            for r in review_rows if r.get("_path")
        }
        leftover = [
            i for i in infos
            if normalize_path(i.get("path", "")) not in reviewed_paths
            and isinstance(i.get("parsed"), dict)
            and i["parsed"].get("match_uncertain")
        ]
        if leftover:
            self._ask_uncertain_parked(leftover)
        # Varje okänt format ska erbjudas en mall direkt i
        # appen — användaren ska inte behöva leta fram rätt
        # knapp själv. En fråga per leverantör och runda.
        self._offer_create_templates_for_parked(infos)

    def _offer_create_templates_for_parked(
        self, infos: list[dict]
    ) -> None:
        """Frågar (en gång per leverantör) om en mall ska skapas
        för parkerade filer vars format inte kändes igen.

        Vid Ja öppnas matchningsdialogen med just den parkerade
        fakturans bild; när mallen sparats skannas mappen om så
        filerna prövas — och registreras — av sig själva.
        """
        try:
            from ui.watch_folders import _norm_path_key
        except Exception:
            return
        watch = getattr(self, "_watch", None)
        if watch is None:
            return
        folders = [
            f for f in (getattr(watch, "folders", []) or [])
            if isinstance(f, dict)
        ]
        if not folders:
            return
        seen: set[str] = set()
        for info in infos:
            reason = str(info.get("reason", "") or "")
            if not (
                reason == "no-template"
                or reason.startswith("missing")
            ):
                continue
            file_path = str(info.get("path", "") or "")
            if not file_path:
                continue
            fkey = _norm_path_key(file_path)
            entry = None
            for f in folders:
                root = _norm_path_key(str(f.get("path", "")))
                if root and (
                    fkey == root or fkey.startswith(root + "/")
                ):
                    entry = f
                    break
            if entry is None:
                continue
            supplier = str(entry.get("supplier", "") or "").strip()
            if not supplier:
                parsed = info.get("parsed") or {}
                supplier = str(
                    parsed.get("supplier", "") or ""
                ).strip()
            dedupe = (supplier or file_path).lower()
            if dedupe in seen:
                continue
            seen.add(dedupe)
            name = info.get("file") or Path(file_path).name
            answer = QMessageBox.question(
                self,
                tr("watch.learn_title"),
                tr(
                    "watch.parked_learn_offer",
                    file=name,
                    supplier=supplier or "okänd leverantör",
                ),
            )
            if answer != QMessageBox.StandardButton.Yes:
                continue
            teach_entry = dict(entry)
            if supplier:
                teach_entry["supplier"] = supplier
            self._teach_from_folder(
                teach_entry, example=Path(file_path), force=True
            )

    def _refresh_watch_ui(self) -> None:
        if not hasattr(self, "_lst_watch"):
            return
        watch = self._watch
        entries: list[tuple[str, str]] = []
        if not watch or not getattr(watch, "folders", None):
            entries.append((tr("watch.no_folders"), ""))
        else:
            statuses = getattr(watch, "folder_watch_statuses", []) or []
            for index, f in enumerate(watch.folders):
                sup = f.get("supplier") or tr("watch.folder_no_supplier")
                path = str(f.get("path", ""))
                text = tr(
                    "watch.folder_entry", supplier=sup, path=path
                )
                status = statuses[index] if index < len(statuses) else {}
                if not status.get("exists", Path(path).is_dir()):
                    text += "  ·  " + tr("watch.folder_missing")
                    tooltip = tr("watch.folder_missing_tooltip", path=path)
                else:
                    subfolders = max(
                        0, int(status.get("directories", 1)) - 1
                    )
                    text += "  ·  " + tr(
                        "watch.folder_subfolders", n=subfolders
                    )
                    fallback = int(status.get("fallback", 0))
                    if fallback:
                        text += "  ·  " + tr(
                            "watch.folder_fallback", n=fallback
                        )
                    tooltip = tr(
                        "watch.folder_watch_tooltip",
                        watched=status.get("watched", 0),
                        total=status.get("directories", 0),
                    )
                entries.append((text, tooltip))
        signature = tuple(entries)
        if signature != getattr(self, "_watch_list_signature", None):
            selected_row = self._lst_watch.currentRow()
            scroll_position = self._lst_watch.verticalScrollBar().value()
            self._lst_watch.clear()
            for text, tooltip in entries:
                self._lst_watch.addItem(text)
                if tooltip:
                    item = self._lst_watch.item(self._lst_watch.count() - 1)
                    item.setToolTip(tooltip)
            self._watch_list_signature = signature
            if 0 <= selected_row < self._lst_watch.count():
                self._lst_watch.setCurrentRow(selected_row)
            self._lst_watch.verticalScrollBar().setValue(scroll_position)
        n = len(getattr(watch, "parked", []) or []) if watch else 0
        stats = getattr(watch, "last_scan_stats", {}) or {} if watch else {}
        settling = stats.get("settling", 0)
        errors = getattr(watch, "active_error_count", 0) if watch else 0
        labels = []
        if watch and getattr(watch, "is_scanning", False):
            labels.append(tr("watch.scanning_short"))
        if n:
            labels.append(tr("watch.parked", n=n))
        if settling:
            labels.append(tr("watch.settling", n=settling))
        if errors:
            labels.append(tr("watch.scan_errors_status", n=errors))
        last_scan_at = getattr(watch, "last_scan_at", "") if watch else ""
        if last_scan_at:
            labels.append(tr(
                "watch.last_scan", time=str(last_scan_at).split()[-1]
            ))
        elif watch and getattr(watch, "folders", None):
            labels.append(tr("watch.waiting_first_scan"))
        txt = "  ·  ".join(labels)
        self._lbl_watch_parked.setText(txt)
        self._lbl_watch_parked.setVisible(bool(txt))
        self._btn_review_parked.setEnabled(bool(n))

    def _add_watch_folder(self) -> None:
        if not self._watch:
            return
        from ui.watch_folders import WatchFolderDialog
        names = sorted(
            {s.get("name", "") for s in self._suppliers()
             if s.get("name")}
        )
        dlg = WatchFolderDialog(self, names)
        if dlg.exec() and dlg.result_data:
            self._watch.set_folders(
                list(self._watch.folders) + [dlg.result_data]
            )
            self._maybe_offer_teach(dlg.result_data)

    def _remove_watch_folder(self) -> None:
        if not self._watch:
            return
        row = self._lst_watch.currentRow()
        folders = list(self._watch.folders)
        if 0 <= row < len(folders):
            del folders[row]
            self._watch.set_folders(folders)

    def _scan_watch_now(self) -> None:
        """Manuell skanning av alla bevakade mappar (knapp).

        Skanningen körs i bakgrunden (tolkningen sker i en arbetstråd)
        så att fönstret aldrig låser sig medan stora mappar gås igenom.
        Om tidigare filer väntar/parkerats eller misslyckats prövas de
        samtidigt om. Resultatet visas i statusraden när den är klar.
        """
        if not self._watch:
            return
        if not self._watch.folders:
            self._lbl_status.setText(tr("watch.scan_none"))
            return
        self._manual_scan_kind = "scan"
        self._lbl_status.setText(tr("watch.scanning"))
        if (
            not getattr(self._watch, "is_scanning", False)
            and callable(getattr(self._watch, "reprocess_parked", None))
        ):
            try:
                self._watch.reprocess_parked(
                    background=True, only_stale_context=True
                )
            except TypeError:
                self._watch.start_scan()
        else:
            self._watch.start_scan()
        self._refresh_watch_ui()

    def _control_scan_now(self) -> None:
        """Kontrollskanning (knapp): läs om ÄVEN redan inlästa
        fakturor och jämför mot registret.

        Vanlig skanning hoppar över bearbetade filer; kontrollen
        tolkar dem på nytt med dagens mallar och rapporterar
        avvikelser (statusraden + loggen), utan att ändra
        något registrerat — rättning sker per faktura i
        Fakturor-fliken via högerklick → Skanna om faktura.
        Även denna skanning körs i bakgrunden."""
        if not self._watch:
            return
        if not self._watch.folders:
            self._lbl_status.setText(tr("watch.scan_none"))
            return
        self._manual_scan_kind = "control"
        self._lbl_status.setText(tr("watch.scanning"))
        self._watch.start_scan(force=True)
        self._refresh_watch_ui()

    def _on_watch_scan_started(self) -> None:
        """Bevakningen har börjat skanna — visa det, lås aldrig vyn.

        Statusraden lämnas orörd: den automatiska pollningen var 30:e
        sekund ska inte skriva över användarens senaste besked. Att en
        skanning pågår syns i stället i bevakningsraden.
        """
        if hasattr(self, "_watch_progress"):
            self._watch_progress.setRange(0, 0)
            self._watch_progress.setFormat(tr("watch.progress_discovering"))
            self._watch_progress.setVisible(True)
        self._refresh_watch_ui()

    def _on_watch_scan_progress(
        self, done: int, total: int, filename: str = ""
    ) -> None:
        """Uppdaterar progressbaren för bevakad bakgrundsskanning."""
        if not hasattr(self, "_watch_progress"):
            return
        self._watch_progress.setVisible(True)
        if total <= 0:
            self._watch_progress.setRange(0, 0)
            self._watch_progress.setFormat(tr("watch.progress_discovering"))
            return
        done_clamped = max(0, min(int(done), int(total)))
        self._watch_progress.setRange(0, int(total))
        self._watch_progress.setValue(done_clamped)
        pct = int(round((done_clamped * 100.0) / total))
        self._watch_progress.setFormat(
            tr(
                "watch.progress_scanning",
                done=done_clamped,
                total=int(total),
                pct=pct,
                file=str(filename or ""),
            )
        )

    def _on_watch_scan_finished(self, stats: dict | None = None) -> None:
        """Bakgrundsskanningen är klar.

        Resultatet skrivs i statusraden bara när användaren själv
        startade skanningen; den återkommande pollningen uppdaterar
        enbart bevakningsraden (senaste kontroll, parkerade filer).
        """
        if self._watch is None:
            return
        if hasattr(self, "_watch_progress"):
            self._watch_progress.setVisible(False)
        stats = stats or getattr(self._watch, "last_scan_stats", {}) or {}
        stats = dict(stats)
        manual_kind = getattr(self, "_manual_scan_kind", None)
        self._manual_scan_kind = None
        self._refresh_watch_ui()
        if getattr(self, "_parked_notify", None) and hasattr(
            self, "_parked_timer"
        ):
            self._parked_timer.start(200)
        if not manual_kind:
            return
        errors = max(
            stats.get("errors", 0),
            getattr(self._watch, "active_error_count", 0),
        )
        if manual_kind == "control":
            self._lbl_status.setText(
                tr(
                    "watch.control_done",
                    imported=stats.get("imported", 0),
                    duplicate=stats.get("duplicate", 0),
                    parked=stats.get("parked", 0),
                    already=stats.get("already", 0),
                    changed=stats.get("changed", 0),
                    settling=stats.get("settling", 0),
                    errors=errors,
                )
            )
            log.info(
                "SCAN_WATCH: kontrollskanning klar — %s, avvikelser=%s",
                stats, self._watch.last_control_diffs,
            )
        else:
            status_txt = tr(
                "watch.scan_done",
                imported=stats.get("imported", 0),
                duplicate=stats.get("duplicate", 0),
                parked=stats.get("parked", 0),
                waiting=stats.get("waiting", 0),
                already=stats.get("already", 0),
                settling=stats.get("settling", 0),
                errors=errors,
            )
            deferred = int(stats.get("deferred", 0) or 0)
            if deferred > 0:
                status_txt += " · " + tr(
                    "scan.batch_queued", n=deferred, next_n=SCAN_REFILL_BATCH_SIZE
                )
            self._lbl_status.setText(status_txt)
            log.info(
                "SCAN_WATCH: skanning klar — %s",
                stats,
            )

    def _toggle_watch_auto(self, state) -> None:
        if self._watch:
            self._watch.set_auto_create(bool(state))

    def _on_watch_invoice(self, row: dict, path: str) -> None:
        """Ny komplett faktura från bevakad mapp → registrera direkt.

        När registreringen lyckas årsarkiveras originalet under
        den bevakade mappen efter fakturadatum; attachment-fältet
        uppdateras till den nya sökvägen. Osäkra/avbrutna filer
        lämnas på sin ursprungliga plats för granskning.
        """
        if row.get("payment_details_warning"):
            watch = getattr(self, "_watch", None)
            if watch is not None and row.get("_hash"):
                watch.unprocess(str(row["_hash"]))
            existing_rows = getattr(self, "_rows", None)
            if isinstance(existing_rows, list) and not any(
                str(current.get("_path", "")) == str(path or "")
                for current in existing_rows
            ):
                visible = dict(row)
                visible["_path"] = str(path or "")
                visible["_parked_hash"] = str(row.get("_hash", "") or "")
                self._rows.append(visible)
                if hasattr(self, "_tbl"):
                    self._refresh_table()
            if hasattr(self, "_lbl_status"):
                self._lbl_status.setText(
                    tr("watch.payment_details_parked")
                )
            log.error(
                "SCAN_WATCH: %s hade betalningsavvikelse vid "
                "invoice_ready — automatregistrering stoppades",
                row.get("file", path),
            )
            return
        data = self._invoice_data_from_row(row, attachment=str(path))
        if self._save_invoice(
            data, source=row.get("file", ""), silent=True
        ):
            target_path = str(path or "")
            digest = str(row.get("_hash", "") or "")
            existing_rows = getattr(self, "_rows", None)
            if isinstance(existing_rows, list) and existing_rows:
                try:
                    from ui.watch_folders import _norm_path_key
                    normalize_path = _norm_path_key
                except Exception:
                    normalize_path = lambda value: str(value or "").casefold()
                target_key = normalize_path(target_path)
                kept = []
                removed = False
                for current in existing_rows:
                    same_path = bool(
                        target_key
                        and normalize_path(current.get("_path", ""))
                        == target_key
                    )
                    same_hash = bool(
                        digest
                        and str(current.get("_parked_hash", "")) == digest
                    )
                    if same_path or same_hash:
                        self._unpark_row(current)
                        removed = True
                    else:
                        kept.append(current)
                if removed:
                    self._rows = kept
                    self._refresh_table()
                    # Hård port: ingen automatisk nästa-batch här —
                    # _refresh_table uppdaterar "Hämta nästa 10".
                    self._update_next_batch_button()
                    # (beskod 48) men granska-listan fylls på från
                    # parkeringen när en rad försvinner.
                    self._refill_review_list()
            self._lbl_status.setText(
                tr("watch.imported", file=row.get("file", ""))
            )
        elif self._watch is not None and row.get("_hash"):
            # Registreringen misslyckades — filen får inte bli kvar
            # som bearbetad/importerad utan faktura i registret.
            # Markera om den så nästa skanning prövar igen, och
            # säg det högt i stället för att tappa den tyst.
            self._watch.unprocess(str(row["_hash"]))
            log.error(
                "SCAN_WATCH: registrering av %s misslyckades — "
                "filen prövas igen vid nästa skanning",
                row.get("file", ""),
            )
            self._lbl_status.setText(
                tr("watch.register_failed", file=row.get("file", ""))
            )

    def _selected_watch_entry(self) -> dict | None:
        """Markerad bevakad mapp (finns bara en används den)."""
        if not self._watch:
            return None
        folders = list(self._watch.folders)
        if not folders:
            return None
        row = self._lst_watch.currentRow()
        if 0 <= row < len(folders):
            return folders[row]
        if len(folders) == 1:
            return folders[0]
        return None

    def _teach_from_folder_clicked(self) -> None:
        entry = self._selected_watch_entry()
        if entry is None:
            self._lbl_status.setText(tr("watch.learn_need_folder"))
            return
        self._teach_from_folder(entry)

    def _maybe_offer_teach(self, entry: dict) -> None:
        """Efter mapp-tillägg: erbjud att lära appen leverantören.

        Bara om mappen har en leverantör, innehåller minst en
        fakturafil och det inte redan finns en mall för den —
        aldrig tjat, aldrig gissning.
        """
        supplier = str(entry.get("supplier", "") or "").strip()
        if not supplier:
            return
        try:
            from ui.watch_folders import supported_invoice_files
            if not supported_invoice_files(entry.get("path", "")):
                return
            si = _scan_module()
            if si.find_template(
                self._get_templates(), supplier, self._suppliers()
            ):
                return  # mallen finns redan
            if si.has_builtin_format(supplier):
                return  # inbyggt verifierat format — inget att lära
        except Exception as exc:
            log.warning("teach offer: %s", exc)
            return
        answer = QMessageBox.question(
            self,
            tr("watch.learn_title"),
            tr("watch.learn_offer", supplier=supplier),
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._teach_from_folder(entry)

    def _verification_rows(
        self, supplier: str, template: dict, files: list
    ) -> list[dict]:
        """Kör mallen på väntande filer och sammanfattar exakt
        vad den läser ur varje — underlaget för användarens
        säkerhetskontroll. Registrerar ingenting."""
        si = _scan_module()
        rows: list[dict] = []
        for fpath in list(files)[:8]:
            fp = Path(fpath)
            try:
                text, _method = si.extract_text(fp)
            except Exception as exc:
                log.warning("verify extract %s: %s", fp, exc)
                text = ""
            try:
                # Verify the template itself, not whether a separate
                # supplier-name heuristic happens to identify this file.
                values = si.template_values(str(fp), text or "", template)
                invoice_number = str(
                    values.get("invoice_number", "") or ""
                ).strip()
                try:
                    amount = float(values.get("total_amount") or 0)
                except (TypeError, ValueError):
                    amount = 0.0
                if amount and si.is_credit_note(text or ""):
                    amount = -abs(amount)
                missing = []
                if not invoice_number:
                    missing.append("fakturanummer")
                if amount == 0:
                    missing.append("belopp")
                rows.append({
                    "file": fp.name, "path": str(fp),
                    "invoice_number": invoice_number,
                    "total_amount": amount,
                    "date": str(values.get("date", "") or ""),
                    "due_date": str(values.get("due_date", "") or ""),
                    "ocr": str(values.get("ocr", "") or ""),
                    "template_fields": list(values),
                    "missing": missing,
                })
            except Exception as exc:
                log.warning("verify parse %s: %s", fp, exc)
                rows.append({
                    "file": fp.name, "path": str(fp),
                    "invoice_number": "", "total_amount": 0.0,
                    "date": "", "due_date": "", "ocr": "",
                    "template_fields": [],
                    "missing": ["fakturanummer", "belopp"],
                })
        return rows

    def _verify_template(
        self, supplier: str, template: dict, files: list
    ) -> str:
        """Automatisk säkerhetskontroll av en nyss sparad mall.

        Visar per faktura exakt vad mallen läser och låter
        användaren bekräfta ("bekrafta"), gå tillbaka och
        justera markeringarna ("justera") eller stänga
        ("senare"). Känns mallen inte igen på någon faktura
        sägs det rakt ut högst upp.
        """
        rows = self._verification_rows(supplier, template, files)
        self._last_template_verification = {
            "supplier": supplier,
            "signature": _scan_module().template_confirmation_signature(
                template
            ),
            "rows": copy.deepcopy(rows),
        }
        ok = sum(1 for r in rows if not r["missing"])
        lines = [tr("tmpl.verify_intro", supplier=supplier), ""]
        if ok == 0:
            lines.append(tr("tmpl.verify_none"))
            lines.append("")
        lines.append(
            tr("tmpl.verify_counts", ok=ok, n=len(rows))
        )
        for r in rows:
            if r["missing"]:
                lines.append(tr(
                    "tmpl.verify_missing", file=r["file"],
                    missing=", ".join(r["missing"]),
                ))
            else:
                lines.append(tr(
                    "tmpl.verify_line", file=r["file"],
                    nr=r["invoice_number"] or "—",
                    amount=_fmt_amount(float(r["total_amount"] or 0)),
                    date=r["date"] or "—",
                    due=r["due_date"] or "—",
                    ocr=r.get("ocr") or "—",
                ))
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle(tr("tmpl.verify_title"))
        box.setText("\n".join(lines))
        btn_ok = box.addButton(
            tr("tmpl.verify_ok"), QMessageBox.ButtonRole.AcceptRole
        )
        btn_ok.setEnabled(ok > 0)
        btn_adjust = box.addButton(
            tr("tmpl.verify_adjust"),
            QMessageBox.ButtonRole.ActionRole,
        )
        box.addButton(
            tr("tmpl.verify_later"),
            QMessageBox.ButtonRole.RejectRole,
        )
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_ok:
            return "bekrafta"
        if clicked is btn_adjust:
            return "justera"
        return "senare"

    def _record_template_verification(
        self, supplier: str, template_name: str, template: dict,
        rows: list[dict],
    ) -> int:
        """Lagrar endast kompletta rader från ett uttryckligt ja.

        Säkerhetskontrollen räknar som mallbekräftelse, men inte som
        leverantörsmatchning. En mall med noll kompletta exempel kan
        därför aldrig bli automatiskt betrodd genom att bara sparas.
        """
        si = _scan_module()
        learning = self._get_match_learning()
        before_learning = copy.deepcopy(learning)
        accepted = 0
        changed = False
        for row in list(rows or []):
            if not isinstance(row, dict) or row.get("missing"):
                continue
            path = str(row.get("path", "") or "")
            confirmation_id = si.match_confirmation_id(
                supplier, str(row.get("invoice_number", "") or ""),
                path=path,
                invoice_date=str(row.get("date", "") or ""),
            )
            if not confirmation_id:
                continue
            before = si.template_confirmation_entry(
                learning, supplier, template
            )
            try:
                before_count = int(before.get("confirmed", 0) or 0)
            except (TypeError, ValueError):
                before_count = 0
            si.record_template_confirmation(
                learning, supplier, template_name, template,
                confirmation_id=confirmation_id, source_path=path,
                template_fields=row.get("template_fields", []),
            )
            after = si.template_confirmation_entry(
                learning, supplier, template
            )
            try:
                after_count = int(after.get("confirmed", 0) or 0)
            except (TypeError, ValueError):
                after_count = 0
            accepted += 1
            changed = changed or after_count > before_count

        if not accepted:
            return 0
        if changed and not self._save_match_learning():
            # Do not let an unsaved confirmation authorize auto-matching
            # for the remainder of this run.
            self._learning_cache = before_learning
            log.error(
                "SCAN_TEMPLATE: kunde inte spara verifieringen för %s",
                supplier,
            )
            return 0
        return accepted

    def _teach_from_folder(
        self, entry: dict, example: Any = None, force: bool = False
    ) -> bool:
        """Lär appen läsa mappens fakturor från en exempel-PDF.

        Appen skannar en av filerna i mappen; användaren matchar
        manuellt vad som är fakturanummer/belopp/förfallo i
        TemplateDialog ("visa vad som hör till vad"). Mallen
        sparas i data/invoice_templates.json under leverantören
        och används direkt av mappbevakningen.
        """
        supplier0 = str(entry.get("supplier", "") or "").strip()
        if supplier0 and not force:
            _si0 = _scan_module()
            if _si0.has_builtin_format(supplier0):
                # Inbyggt verifierat format (matchat mot riktiga
                # exempelfakturor i förväg) — ingen inlärning,
                # ingen dialog. Meddela bara och låt bevakningen
                # sköta resten.
                self._lbl_status.setText(
                    tr("watch.learn_builtin", supplier=supplier0)
                )
                return False
        from ui.watch_folders import supported_invoice_files
        files = supported_invoice_files(entry.get("path", ""))
        if not files and not example:
            self._lbl_status.setText(tr("watch.learn_no_files"))
            return False
        chosen = Path(example) if example else files[0]
        if not example and len(files) > 1:
            names = [f.name for f in files]
            name, ok = QInputDialog.getItem(
                self,
                tr("watch.learn_title"),
                tr("watch.learn_pick"),
                names, 0, False,
            )
            if not ok:
                return False
            chosen = files[names.index(name)]
        si = _scan_module()
        if si.page_image_count(chosen) <= 0:
            self._lbl_status.setText(
                tr("watch.learn_no_image", file=chosen.name)
            )
            return False
        supplier = str(entry.get("supplier", "") or "")
        templates = self._get_templates()
        existing = (
            si.find_template(templates, supplier, self._suppliers())
            if supplier else None
        )
        dlg = TemplateDialog(
            self, "", supplier=supplier, existing=existing,
            path=chosen,
        )
        if not dlg.exec() or not dlg.result_template:
            return False
        candidate = {
            key: value for key, value in dlg.result_template.items()
            if key != "supplier"
        }
        name, _, _ = si.store_supplier_template(
            templates, dlg.result_template["supplier"], candidate,
            max_templates=si.MAX_TEMPLATES_PER_SUPPLIER,
            replace_primary=bool(
                existing is not None
                and not si._template_has_core_fields(existing)
            ),
        )
        if not self._save_templates_file():
            self._lbl_status.setText(
                tr("tmpl.save_failed", supplier=name)
            )
            return False
        log.info(
            "SCAN_TEMPLATE: mall inlärd från mapp %s → %s",
            entry.get("path", ""), name,
        )

        # Säkerhetskontroll: appen visar automatiskt hur den
        # nya mallen läser mapparnas väntande fakturor och ber
        # användaren kontrollera värdena. Justera → tillbaka
        # till markeringen med mallen ifylld, kontrollera igen.
        action = self._verify_template(
            name, templates[name],
            self._pending_verification_files(name, chosen),
        )
        justera_path = Path(chosen)
        while action == "justera":
            dlg2 = TemplateDialog(
                self, "", supplier=name,
                existing=templates.get(name), path=justera_path,
            )
            if not dlg2.exec() or not dlg2.result_template:
                break
            candidate2 = {
                key: value for key, value in dlg2.result_template.items()
                if key != "supplier"
            }
            name, _, _ = si.store_supplier_template(
                templates, dlg2.result_template["supplier"], candidate2,
                max_templates=si.MAX_TEMPLATES_PER_SUPPLIER,
                replace_primary=True,
            )
            if not self._save_templates_file():
                self._lbl_status.setText(
                    tr("tmpl.save_failed", supplier=name)
                )
                return False
            action = self._verify_template(
                name, templates[name],
                self._pending_verification_files(name, chosen),
            )

        confirmed_rows = 0
        if action == "bekrafta":
            # Säkerhetskontrollens ja är en explicit granskning av
            # varje komplett rad som visades. Spara den som mallminne
            # innan bevakningen får försöka automatregistrera filerna.
            verification = getattr(
                self, "_last_template_verification", {}
            ) or {}
            current_signature = si.template_confirmation_signature(
                templates[name]
            )
            if (
                verification.get("supplier") == name
                and verification.get("signature") == current_signature
                and isinstance(verification.get("rows"), list)
            ):
                # Record exactly the rows the user just reviewed, not a
                # second extraction that might have changed meanwhile.
                verification_rows = verification["rows"]
            else:
                verification_files = self._pending_verification_files(
                    name, chosen
                )
                verification_rows = self._verification_rows(
                    name, templates[name], verification_files
                )
            confirmed_rows = self._record_template_verification(
                name, name, templates[name], verification_rows
            )

        if confirmed_rows:
            status = tr("tmpl.remembered", supplier=name)
            # Först efter en sparad, uttrycklig bekräftelse prövas
            # ALLT på nytt: Import-raderna, de parkerade originalen
            # och mapparna (i bakgrunden, så fönstret aldrig låser
            # sig). En uppskjuten/avbruten kontroll lämnar dem orörda.
            try:
                rescan_note = self._rescan_everything_after_learning()
                if rescan_note:
                    status += "  ·  " + rescan_note
            except Exception as exc:
                log.warning("template confirmation reread: %s", exc)
            self._lbl_status.setText(status)
        else:
            self._lbl_status.setText(
                tr("tmpl.saved_unconfirmed", supplier=name)
            )
            log.info(
                "SCAN_TEMPLATE: mall %s sparad men inte bekräftad; "
                "automatisk omläsning av parkerade filer avvaktar",
                name,
            )
        return True

    def _pending_verification_files(
        self, supplier: str, first: Any = None
    ) -> list[Path]:
        """Exempelfilen + leverantörens parkerade filer (max 8)
        — det säkerhetskontrollen ska pröva mallen mot."""
        files: list[Path] = []
        seen: set[str] = set()

        def _add(fp: Any) -> None:
            key = str(fp or "")
            if key and key not in seen:
                seen.add(key)
                files.append(Path(key))

        if first:
            _add(first)
        watch = getattr(self, "_watch", None)
        if watch is not None:
            try:
                from ui.watch_folders import _norm_path_key
                folders = [
                    f for f in (watch.folders or [])
                    if isinstance(f, dict)
                    and str(f.get("supplier", "")).strip().lower()
                    == supplier.strip().lower()
                ]
                roots = [
                    _norm_path_key(str(f.get("path", "")))
                    for f in folders
                ]
                for parked in list(watch.parked or []):
                    ppath = str(parked.get("path", "") or "")
                    if not ppath:
                        continue
                    key = _norm_path_key(ppath)
                    psup = str(
                        (parked.get("parsed") or {}).get(
                            "supplier", ""
                        ) or ""
                    ).strip().lower()
                    if (
                        psup == supplier.strip().lower()
                        or any(
                            r and key.startswith(r + "/")
                            for r in roots
                        )
                    ):
                        _add(ppath)
            except Exception as exc:
                log.warning("verify files: %s", exc)
        return files[:8]

    @staticmethod
    def _match_candidate_names(row: dict) -> list[str]:
        """Kandidatnamn ur en matchbedömning (strängar eller dicts)."""
        raw = row.get("match_candidates") or []
        if not isinstance(raw, (list, tuple)):
            raw = [raw]
        names: list[str] = []
        seen: set[str] = set()
        for cand in raw:
            if isinstance(cand, dict):
                name = str(
                    cand.get("name")
                    or cand.get("supplier")
                    or cand.get("template")
                    or ""
                ).strip()
            else:
                name = str(cand or "").strip()
            if name and name.lower() not in seen:
                seen.add(name.lower())
                names.append(name)
        return names

    @staticmethod
    def _candidate_evidence(row: dict, name: str) -> list[str]:
        """Human-readable evidence signals for one supplier candidate.

        Scores are intentionally not presented as percentages: the parser's
        weighted rules are evidence, not calibrated probabilities.
        """
        target = str(name or "").strip()
        if not target:
            return []
        raw_candidates = row.get("match_candidates") or []
        if not isinstance(raw_candidates, (list, tuple)):
            raw_candidates = [raw_candidates]
        supplier_match = row.get("supplier_match") or {}
        if isinstance(supplier_match, dict):
            detailed = supplier_match.get("candidates", []) or []
            if not isinstance(detailed, (list, tuple)):
                detailed = [detailed]
            # Prefer detailed dict entries from the match assessment over
            # the parallel name-only list kept for legacy callers.
            raw_candidates = list(detailed) + list(raw_candidates)

        candidate: dict = {}
        si = _scan_module()
        for item in raw_candidates:
            if not isinstance(item, dict):
                continue
            candidate_name = str(
                item.get("name") or item.get("supplier")
                or item.get("template") or ""
            ).strip()
            if not candidate_name:
                continue
            same = candidate_name.casefold() == target.casefold()
            if not same:
                try:
                    same = bool(si._names_match(candidate_name, target))
                except Exception:
                    same = False
            if same:
                candidate = item
                break

        logo_match = None
        raw_logos = row.get("_logo_match_candidates", []) or []
        if isinstance(raw_logos, (list, tuple)):
            for item in raw_logos:
                if not isinstance(item, dict):
                    continue
                logo_name = str(item.get("name", "") or "").strip()
                same = logo_name.casefold() == target.casefold()
                if not same:
                    try:
                        same = bool(si._names_match(logo_name, target))
                    except Exception:
                        same = False
                if same:
                    logo_match = item
                    break

        signal_keys = {
            "full_name": "scan.match_evidence_full_name",
            "name_words": "scan.match_evidence_name_words",
            "first_name_only": "scan.match_evidence_first_name_only",
            "alias_full_name": "scan.match_evidence_alias",
            "alias_words": "scan.match_evidence_alias",
            "org_number": "scan.match_evidence_org",
            "bankgiro": "scan.match_evidence_bankgiro",
            "plusgiro": "scan.match_evidence_plusgiro",
            "iban": "scan.match_evidence_iban",
        }
        signals = candidate.get("signals", []) or []
        if isinstance(signals, str):
            signals = [signals]
        evidence = [
            tr(signal_keys[str(signal)])
            for signal in signals if str(signal) in signal_keys
        ]
        if any(str(signal) == "supplier_logo" for signal in signals):
            if logo_match is not None:
                try:
                    evidence.append(tr(
                        "scan.match_evidence_logo",
                        page=max(0, int(logo_match.get("page", 0) or 0)) + 1,
                        distance=int(logo_match.get("distance", 999)),
                    ))
                except (TypeError, ValueError):
                    evidence.append(tr("scan.match_evidence_logo_generic"))
            else:
                evidence.append(tr("scan.match_evidence_logo_generic"))
        folder_supplier = str(
            row.get("folder_supplier_candidate", "") or ""
        ).strip()
        if folder_supplier.casefold() == target.casefold():
            evidence.append(tr("scan.match_evidence_folder"))
        return list(dict.fromkeys(evidence))

    def _add_match_evidence(self, layout, row: dict, combo, kind: str) -> None:
        """Show per-candidate evidence without changing match/learning state."""
        evidence_label = QLabel()
        evidence_label.setObjectName("supplierMatchEvidence")
        evidence_label.setWordWrap(True)
        evidence_note = QLabel(tr("scan.match_evidence_disclaimer"))
        evidence_note.setObjectName("supplierMatchEvidenceDisclaimer")
        evidence_note.setWordWrap(True)
        layout.addWidget(evidence_label)
        layout.addWidget(evidence_note)

        def _update(index: int) -> None:
            if index < 0:
                details = tr("scan.match_evidence_none")
            else:
                details_list = self._candidate_evidence(
                    row, combo.itemText(index)
                )
                details = " · ".join(details_list) or tr(
                    "scan.match_evidence_none"
                )
            evidence_label.setText(
                f"{tr('scan.match_evidence_title')} {details}"
            )
            evidence_label.setProperty("matchKind", kind)

        combo.currentIndexChanged.connect(_update)
        _update(combo.currentIndex())

    @staticmethod
    def _recalc_missing(row: dict) -> None:
        try:
            amount_ok = float(row.get("total_amount") or 0) > 0
        except (TypeError, ValueError):
            amount_ok = False
        row["missing"] = [
            label for ok, label in (
                (amount_ok, "belopp"),
                (bool(row.get("invoice_number")), "fakturanummer"),
                (bool(row.get("supplier")), "leverantör"),
            ) if not ok
        ]

    def _add_supplier_logo_picker(
        self, layout, options, combo, row: dict | None = None,
    ) -> None:
        """Visa klickbara utsnitt av riktiga fakturalogotyper.

        Inga monogram eller genererade symboler används. En ruta visas
        bara när logotypområdet faktiskt har hittats i originalfakturan;
        saknas en bild går leverantören fortfarande att välja i dropdownen.
        Rutorna och dropdownen hålls i sync åt båda hållen.
        """
        if len(options) < 2 or not isinstance(row, dict):
            return
        raw_matches = row.get("_logo_match_candidates", [])
        if not isinstance(raw_matches, (list, tuple)):
            return
        by_name: dict[str, dict] = {}
        for item in raw_matches:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", "") or "").strip()
            if name:
                by_name.setdefault(name.casefold(), item)
        if not by_name:
            return

        si = _scan_module()
        suppliers = self._suppliers()
        path = str(row.get("_path", "") or "")
        buttons: list[tuple[int, QPushButton]] = []
        preview_cache: dict[tuple, QPixmap] = {}
        for name in options:
            option_key = str(name).strip().casefold()
            candidate = by_name.get(option_key)
            if candidate is None:
                for candidate_name, possible in by_name.items():
                    try:
                        same = si._same_registered_supplier_name(
                            candidate_name, str(name), suppliers
                        ) or si._names_match(candidate_name, str(name))
                    except Exception:
                        same = candidate_name == option_key
                    if same:
                        candidate = possible
                        break
            if candidate is None:
                continue
            try:
                page = max(0, int(candidate.get("page", 0) or 0))
                region = tuple(
                    round(float(value), 4)
                    for value in candidate.get("region", ())
                )
                distance = int(candidate.get("distance", 999))
            except (TypeError, ValueError):
                continue
            if len(region) != 4:
                continue
            match_index = next(
                (index for index in range(combo.count())
                 if combo.itemText(index).strip().casefold()
                 == str(name).strip().casefold()),
                -1,
            )
            if match_index < 0:
                continue
            cache_key = (page, region)
            pixmap = preview_cache.get(cache_key)
            if pixmap is None:
                try:
                    image_data = si.supplier_logo_preview_png(
                        path, page, region
                    )
                except Exception as exc:
                    log.debug("invoice logo preview: %s", exc)
                    image_data = None
                pixmap = QPixmap()
                if not image_data or not pixmap.loadFromData(image_data):
                    continue
                preview_cache[cache_key] = pixmap

            btn = QPushButton(str(name))
            btn.setObjectName("supplierLogoChoiceButton")
            btn.setCheckable(True)
            btn.setMinimumSize(190, 76)
            btn.setIcon(QIcon(pixmap))
            btn.setIconSize(QSize(96, 56))
            btn.setToolTip(
                f"{name}\n" + tr(
                    "scan.match_logo_distance_tip", distance=distance
                )
            )
            btn.clicked.connect(
                lambda _checked=False, idx=match_index: (
                    combo.setCurrentIndex(idx)
                )
            )
            buttons.append((match_index, btn))

        if not buttons:
            return
        layout.addWidget(QLabel(tr("scan.match_pick_logo")))
        scroll = QScrollArea()
        scroll.setObjectName("supplierLogoChoiceScrollArea")
        scroll.setWidgetResizable(True)
        scroll.setMaximumHeight(190)
        holder = QWidget()
        grid = QGridLayout(holder)
        grid.setSpacing(6)
        for index, (_combo_index, button) in enumerate(buttons):
            grid.addWidget(button, index // 2, index % 2)
        scroll.setWidget(holder)
        layout.addWidget(scroll)

        def _sync(idx: int) -> None:
            for combo_index, button in buttons:
                button.setChecked(combo_index == idx)

        combo.currentIndexChanged.connect(_sync)
        _sync(combo.currentIndex())

    def _add_multipage_amount_field(self, layout, row: dict):
        """Flersidig faktura: notis + redigerbart att betala-fält.

        Delsumman på en tidig sida är precis felet användaren
        råkat ut för (857,25 i stället för 13 480 på sida 3) —
        därför får hen se och vid behov rätta SLUTSUMMAN direkt
        i bekräftelsen, inte bara välja leverantör blint.
        Returnerar QLineEdit för flersidiga rader, annars None.
        """
        pages = self._row_pages(row)
        if pages < 2:
            return None
        note = QLabel(tr("scan.match_multipage_note", n=pages))
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addWidget(QLabel(tr("scan.match_amount_label")))
        edit = QLineEdit()
        try:
            edit.setText(_fmt_amount(float(row.get("total_amount") or 0)))
        except (TypeError, ValueError):
            edit.setText(str(row.get("total_amount", "") or ""))
        layout.addWidget(edit)
        return edit

    @staticmethod
    def _amount_override(edit) -> float | None:
        """Användarens rättade belopp ur bekräftelsefältet."""
        if edit is None:
            return None
        value = _parse_amount(edit.text())
        return value if value > 0 else None

    def _mark_supplier_logo_for_match(
        self, row: dict, combo: QComboBox, parent: QWidget,
        note_label: QLabel,
    ) -> bool:
        """Markera originalets riktiga logotyp från matchningsfrågan.

        Sparar bara leverantörens logotypregion/signatur i den valda
        mallen. Själva leverantörsbekräftelsen sker först när användaren
        går tillbaka och trycker på Använd vald.
        """
        chosen = str(combo.currentText() or "").strip()
        if combo.currentIndex() < 0 or not chosen:
            QMessageBox.information(
                parent, tr("scan.match_ask_title"),
                tr("scan.match_logo_pick_supplier"),
            )
            return False
        path = str(row.get("_path", "") or "")
        si = _scan_module()
        try:
            page_count = si.page_image_count(path) if path else 0
        except Exception:
            page_count = 0
        if page_count <= 0:
            QMessageBox.information(
                parent, tr("scan.match_ask_title"),
                tr("tmpl.need_image"),
            )
            return False

        current_templates = self._get_templates()
        existing = si.find_template(
            current_templates, chosen, self._suppliers()
        )
        try:
            logo_dlg = TemplateDialog(
                parent,
                str(row.get("_text", "") or ""),
                supplier=chosen,
                existing=existing,
                path=path,
                suppliers=self._suppliers(),
                templates=current_templates,
                logo_only=True,
                suggest_logo_match=False,
            )
            logo_dlg.setWindowTitle(
                tr("scan.match_logo_dialog_title", supplier=chosen)
            )
            logo_dlg._supplier_edit.currentTextChanged.connect(
                lambda name: logo_dlg.setWindowTitle(tr(
                    "scan.match_logo_dialog_title",
                    supplier=str(name or "").strip() or "…",
                ))
            )
            logo_dlg._btn_match_bg.setEnabled(False)
            if logo_dlg.exec() != QDialog.DialogCode.Accepted:
                return False
            selected_supplier = str(
                logo_dlg._supplier_edit.currentText() or ""
            ).strip()
            if (
                logo_dlg._supplier_edit.currentIndex() < 0
                or not selected_supplier
            ):
                note_label.setText(tr("scan.match_logo_pick_supplier"))
                return False
            chosen = selected_supplier
            result = logo_dlg.result_template
        except Exception as exc:
            log.warning("mark supplier logo in match prompt: %s", exc)
            note_label.setText(tr("scan.match_logo_save_failed"))
            return False
        if not isinstance(result, dict):
            return False
        logo_specs = si.supplier_logo_specs(result)
        if not logo_specs:
            note_label.setText(tr("tmpl.logo_unusable"))
            return False

        template_names = si.supplier_template_candidate_names(
            current_templates, chosen, self._suppliers()
        )
        template_name = (
            template_names[0] if len(template_names) == 1 else chosen
        )
        updated_templates = dict(current_templates)
        old_template = updated_templates.get(template_name, {})
        merged_template = (
            dict(old_template) if isinstance(old_template, dict) else {}
        )
        if not isinstance(merged_template.get("fields"), dict):
            merged_template["fields"] = {}
        # The dialog was opened with the matching candidate initially
        # selected, but the user may choose another supplier in its
        # dropdown. Merge against that supplier's currently stored logos,
        # so changing the association never discards its prior variants.
        preserved_specs = si.supplier_logo_specs(old_template)
        merged_specs = si.supplier_logo_specs({
            "supplier_logos": [
                *preserved_specs,
                *(dict(spec) for spec in logo_specs),
            ],
        })[-si.MAX_TEMPLATES_PER_SUPPLIER:]
        merged_template["supplier"] = chosen
        merged_template["supplier_logos"] = [
            dict(spec) for spec in merged_specs
        ]
        merged_template["supplier_logo"] = dict(merged_specs[0])
        updated_templates[template_name] = merged_template
        if not si.save_templates(
            self._templates_file(), updated_templates
        ):
            note_label.setText(tr("scan.match_logo_save_failed"))
            return False
        self._templates_cache = updated_templates
        self._refresh_templates_btn()
        combo_index = next(
            (index for index in range(combo.count())
             if combo.itemText(index).strip().casefold()
             == chosen.casefold()),
            -1,
        )
        if combo_index < 0:
            combo.addItem(chosen)
            combo_index = combo.count() - 1
        combo.setCurrentIndex(combo_index)
        note_label.setText(tr(
            "scan.match_logo_saved", supplier=chosen
        ))
        log.info(
            "SCAN_IMPORT: användaren markerade logotyp för %s i %s",
            chosen, row.get("file", ""),
        )
        return True

    def _try_match_saved_templates(self, row: dict) -> bool:
        """Testar mot ALLA sparade mallar FÖRE matchningsfrågan.

        Användarkrav (besked 23): en osäker rad (t.ex. flersidig)
        kan ofta läsas ändå av en redan sparad mall. Varje mall
        prövas; en variant som läser tillbaka EXAKT fakturanummer
        och belopp som raden visar vinner — det är användarens egna
        mallar som talar, inte en gissning. Vid träff uppdateras
        raden (leverantör, mall, fält ur etikettläsningen),
        osäkerhetsflaggorna rensas och frågan behövs inte.
        """
        text = str(row.get("_text", "") or "")
        inv_nr = str(row.get("invoice_number", "") or "").strip()
        # Användarkrav (besked 82): «lär sig av skippade» — om texten
        # innehåller ett kännetecken (org.nr/bankgiro/plusgiro/IBAN) som
        # användaren markrad för att SKIPPAS hos en leverantör, auto-märk
        # raden som skippad så den registreras aldrig och matchningsfrågan
        # behövs inte. (Applicera DÅTT på raden som redan har en leverantör
        # tagen, annars vänta till frågan.)
        try:
            _si_for_skip = _scan_module()
            _skip_learning = self._get_match_learning()
            _skip_suppliers = _si_for_skip.skip_learning_matches(
                text, _skip_learning
            )
            if _skip_suppliers:
                _name = _skip_suppliers[0]
                row["supplier"] = _name
                row["_skip"] = True
                row["_marked"] = False
                row["template_match"] = {
                    "status": "skipped", "supplier": _name,
                    "reason": "learned_skip_rule",
                }
                row.pop("match_uncertain", None)
                row.pop("match_kind", None)
                row.pop("match_reason", None)
                row["saved_template_resolved"] = True
                log.info(
                    "SCAN_IMPORT: rad auto-skippad via lärande skip-regel "
                    "(%s)", _name,
                )
                self._lbl_status.setText(tr(
                    "scan.auto_skip_learned_status", supplier=_name,
                ))
                return True
        except Exception as _skip_exc:
            log.warning("skip-regel check: %s", _skip_exc)
        try:
            want = abs(float(row.get("total_amount") or 0))
        except (TypeError, ValueError):
            want = 0.0
        if not text or not inv_nr or want <= 0:
            return False
        si = _scan_module()
        templates = self._get_templates()
        learning = self._get_match_learning()
        suppliers = self._suppliers()
        path = str(row.get("_path", "") or "").strip()
        best = None
        best_score = -1
        for tname, tentry in templates.items():
            if not isinstance(tentry, dict):
                continue
            if not (
                si.template_variants(tentry)
                or si._template_has_core_fields(tentry)
            ):
                continue
            try:
                sel = si.select_supplier_template(
                    text, tentry, path=path or None,
                    match_learning=learning, supplier=str(tname),
                )
            except Exception:
                continue
            if sel.get("ambiguous") or not isinstance(
                sel.get("variant"), dict
            ):
                continue
            found = sel.get("found") or {}
            found_nr = str(
                found.get("invoice_number", "") or ""
            ).strip()
            try:
                got = abs(float(found.get("total_amount") or 0))
            except (TypeError, ValueError):
                got = 0.0
            if found_nr != inv_nr or abs(want - got) > 0.005:
                continue
            score = len(
                [
                    key for key in
                    ("date", "due_date", "ocr", "total_amount")
                    if str(found.get(key, "") or "").strip()
                ]
            )
            if score > best_score:
                best = (str(tname), sel["variant"], dict(found))
                best_score = score
        if best is None:
            return False
        tname, variant, found = best
        supplier = str(
            variant.get("supplier") or _tentry_supplier(tname, templates)
            or tname
        ).strip()
        row["supplier"] = supplier or row.get("supplier") or tname
        row["template"] = tname
        for key in ("invoice_number", "total_amount", "date",
                    "due_date", "ocr"):
            value = found.get(key)
            if value not in (None, ""):
                row[key] = value
        row["template_match"] = {
            "status": "template", "template": tname,
            "confirmed": True,
            "reason": "saved_template_before_ask",
        }
        row.pop("match_uncertain", None)
        row.pop("match_kind", None)
        row.pop("match_reason", None)
        row["saved_template_resolved"] = True
        log.info(
            "SCAN_IMPORT: %s matchad av sparad mall '%s' före "
            "frågan", row.get("file", ""), tname,
        )
        return True

    def _ask_user_for_match(self, row: dict) -> bool:
        """Frågar användaren vilken leverantör/mall som gäller.

        Anropas vid VARJE osäker matchning — appen gissar aldrig
        och parkerar aldrig tyst. Returnerar True först när
        användaren själv valt ett alternativ; vid Avbryt förblir
        raden osäker och kan inte registreras automatiskt.
        """
        if row.get("_scan_error"):
            return False
        if not row.get("match_uncertain"):
            return True
        # Användarkrav (besked 23): testa ALLA sparade mallar FÖRE
        # frågan — en träff som läser tillbaka exakt fakturanummer +
        # belopp är användarens egna mallar, inte en gissning.
        if self._try_match_saved_templates(row):
            self._lbl_status.setText(tr(
                "scan.saved_template_matched",
                template=str(row.get("template", "") or ""),
            ))
            return True
        kind = str(row.get("match_kind") or "supplier").strip()
        candidates = self._match_candidate_names(row)
        if kind == "template":
            options = candidates or sorted(
                str(name) for name in self._get_templates().keys()
            )
        else:
            options = candidates or [
                str(s.get("name", "")).strip()
                for s in self._suppliers()
                if str(s.get("name", "")).strip()
            ]
        # Mappens kopplade leverantör är en egen kandidat när
        # bevakningen pekat ut den men tolkningen var osäker.
        folder_candidate = str(
            row.get("folder_supplier_candidate", "") or ""
        ).strip()
        if folder_candidate and folder_candidate.lower() not in {
            name.lower() for name in options
        }:
            options.append(folder_candidate)
        if not options:
            QMessageBox.information(
                self, tr("scan.match_ask_title"),
                tr("scan.match_no_options"),
            )
            return False

        dlg = QDialog(self)
        dlg.setWindowTitle(tr("scan.match_ask_title"))
        layout = QVBoxLayout(dlg)
        try:
            amount_text = _fmt_amount(float(row.get("total_amount") or 0))
        except (TypeError, ValueError):
            amount_text = str(row.get("total_amount", "") or "—")
        intro = QLabel(tr(
            "scan.match_ask_body",
            file=str(row.get("file", "") or "—"),
            nr=str(row.get("invoice_number", "") or "—"),
            amount=amount_text,
        ))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        reason = str(row.get("match_reason", "") or "").strip()
        reason_key = {
            "weak": "scan.match_reason_weak",
            "ambiguous": "scan.match_reason_ambiguous",
            "competing": "scan.match_reason_competing",
            "template_ambiguous": "scan.match_reason_template",
            "region_ambiguous": "scan.match_reason_template",
            "builtin_ambiguous": "scan.match_reason_template",
            "template_unconfirmed": "scan.match_reason_template_unconfirmed",
            "multipage": "scan.match_reason_multipage",
            "learned_ambiguous": "scan.match_reason_learned",
            "supplier_logo": "scan.match_reason_supplier_logo",
            "logo_conflict": "scan.match_reason_logo_conflict",
            "identifier_conflict": "scan.match_reason_identifier_conflict",
        }.get(reason, "scan.match_reason_generic")
        reason_lbl = QLabel(tr(reason_key))
        reason_lbl.setWordWrap(True)
        layout.addWidget(reason_lbl)
        if reason == "multipage":
            # Säg VAR användaren är i flersidig-inlärningen: efter
            # N bekräftelser slutar frågan komma automatiskt för
            # den här leverantörens flersidiga fakturor.
            try:
                si = _scan_module()
                mp_entry = (self._get_match_learning() or {}).get(
                    str((row.get("match_candidates") or [""])[0]), {}
                )
                mp_conf = int(mp_entry.get("multipage_confirmed", 0) or 0)
                mp_needed = int(si.MULTIPAGE_CONFIRMATIONS_TO_GRADUATE)
            except Exception:
                mp_conf, mp_needed = 0, 2
            mp_lbl = QLabel(tr(
                "scan.match_multipage_progress",
                n=mp_conf,
                needed=mp_needed,
            ))
            mp_lbl.setWordWrap(True)
            layout.addWidget(mp_lbl)
        template_match = row.get("template_match", {}) or {}
        template_unconfirmed = bool(
            isinstance(template_match, dict)
            and template_match.get("unconfirmed")
        )
        if template_unconfirmed and reason != "template_unconfirmed":
            template_warning = QLabel(tr(
                "scan.match_reason_template_unconfirmed"
            ))
            template_warning.setWordWrap(True)
            layout.addWidget(template_warning)
        if template_unconfirmed or reason == "template_unconfirmed":
            preview = QLabel(tr(
                "scan.match_template_preview",
                file=str(row.get("file", "") or "—"),
                nr=str(row.get("invoice_number", "") or "—"),
                date=str(row.get("date", "") or "—"),
                due=str(row.get("due_date", "") or "—"),
                ocr=str(row.get("ocr", "") or "—"),
                amount=amount_text,
            ))
            preview.setWordWrap(True)
            preview.setObjectName("unconfirmedTemplatePreview")
            layout.addWidget(preview)
        layout.addWidget(QLabel(tr(
            "scan.match_ask_template_label"
            if kind == "template" else "scan.match_ask_supplier_label"
        )))
        combo = QComboBox(dlg)
        combo.addItems(options)
        combo.setCurrentIndex(-1)
        combo.setPlaceholderText(tr("scan.match_ask_placeholder"))
        layout.addWidget(combo)
        self._add_match_evidence(layout, row, combo, kind)
        self._add_supplier_logo_picker(layout, options, combo, row)
        btn_mark_logo = QPushButton(tr("scan.match_mark_logo"))
        btn_mark_logo.setObjectName("matchMarkInvoiceLogo")
        logo_note = QLabel()
        logo_note.setObjectName("supplierLogoNote")
        logo_note.setWordWrap(True)
        btn_mark_logo.clicked.connect(
            lambda _checked=False: self._mark_supplier_logo_for_match(
                row, combo, dlg, logo_note
            )
        )
        layout.addWidget(btn_mark_logo)
        layout.addWidget(logo_note)
        amount_edit = self._add_multipage_amount_field(layout, row)
        buttons = QHBoxLayout()
        btn_cancel = QPushButton(tr("common.cancel"))
        btn_cancel.clicked.connect(dlg.reject)
        btn_use = QPushButton(tr("scan.match_use"))
        btn_use.setDefault(True)

        def _accept() -> None:
            if combo.currentIndex() >= 0:
                dlg.accept()

        btn_use.clicked.connect(_accept)
        buttons.addStretch()
        # Användarkrav (besked 22): matchningen ska kunna binda
        # till en MALL direkt — "Skapa mall…" öppnar mallredigeraren
        # för den här raden; när mallen sparats matchar framtida
        # flersidiga fakturor automatiskt utan den här frågan.
        if str(row.get("_path", "") or "").strip():
            btn_tmpl = QPushButton(tr("scan.match_create_template"))
            bind_icon(btn_tmpl, "mark", size=14)

            def _open_template_for_row() -> None:
                dlg.reject()
                self._open_template_dialog(row)

            btn_tmpl.clicked.connect(_open_template_for_row)
            buttons.addWidget(btn_tmpl)
        buttons.addWidget(btn_cancel)
        buttons.addWidget(btn_use)
        layout.addLayout(buttons)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            log.info(
                "SCAN_IMPORT: användaren avbröt matchningsfrågan "
                "för %s — inget valdes",
                row.get("file", ""),
            )
            return False
        chosen = combo.currentText().strip()
        if not chosen:
            return False
        self._apply_manual_match(
            row, chosen, kind=kind, candidates=candidates,
            amount=self._amount_override(amount_edit),
        )
        return True

    def _resolve_uncertain_before_create(
        self, idxs: list[int]
    ) -> tuple[set[int], list[str]]:
        """Osäkra markerade rader innan Skapa — EN fråga för gruppen.

        (beskod 81, användarens «kryssa i dem och behandla»):
        1) sparade mallar prövas först per rad (besked 23) — en
           träff som läser tillbaka exakt fakturanummer + belopp är
           användarens egna mallar och rensar osäkerheten utan
           fråga;
        2) minst två rader kvar får EN leverantörsfråga för
           SAMTLIGA (bulk) i stället för en dialog per rad;
        3) en ensam kvarvarande rad frågas som vanligt.
        Returnerar (unresolved-index, inlärningsnotiser). Osäkra
        rader som inte gick att tillämpa hamnar i unresolved och
        registreras inte (appen gissar aldrig).
        """
        unresolved: set[int] = set()
        notes: list[str] = []
        uncertain_idxs = [
            i for i in idxs if self._rows[i].get("match_uncertain")
        ]
        if len(uncertain_idxs) >= 2:
            auto: set[int] = set()
            for i in uncertain_idxs:
                try:
                    if self._try_match_saved_templates(self._rows[i]):
                        auto.add(i)
                except Exception:
                    pass
            remaining = [i for i in uncertain_idxs if i not in auto]
            if len(remaining) >= 2:
                result = self._bulk_resolve_uncertain_rows(
                    [self._rows[i] for i in remaining]
                )
                if result is None:
                    # Avbryt: inget registreras på gissning.
                    unresolved.update(remaining)
                else:
                    applied, note = result
                    if note:
                        notes.append(note)
                    # En rad som inte gick att tillämpa (t.ex. fel i
                    # mallen) förblir osäker och stannar i listan.
                    unresolved.update(
                        i for i in remaining
                        if self._rows[i].get("match_uncertain")
                    )
            elif len(remaining) == 1:
                if not self._ask_user_for_match(self._rows[remaining[0]]):
                    unresolved.add(remaining[0])
        else:
            for i in uncertain_idxs:
                if not self._ask_user_for_match(self._rows[i]):
                    unresolved.add(i)
        return unresolved, notes

    def _bulk_resolve_uncertain_rows(
        self, rows: list[dict]
    ) -> tuple[list[dict], str] | None:
        """(beskod 81) EN leverantörsfråga för flera markerade rader.

        Samma väg som enskilda matchningsdialogen (_apply_manual_match)
        körs för SAMTLIGA markerade rader med EN gemensam leverantör —
        mall läses in per rad, inlärningen räknas per fil (varje
        bekräftelse stärker leverantören) och omprövningen av parkerade
        original + bevakad mapp körs EN gång efter hela gruppen. Avbryt
        → None, ingenting rörs. Returnerar (tillämpade rader, notis).
        """
        if not rows:
            return ([], "")
        chosen = self._ask_supplier_choice(len(rows), rows=rows)
        if not chosen:
            return None
        applied: list[dict] = []
        for row in rows:
            try:
                self._apply_manual_match(
                    row, chosen, kind="supplier", candidates=[],
                    rescan=False,
                )
                applied.append(row)
            except Exception as exc:
                log.warning(
                    "SCAN_IMPORT: bulk-koppling av %s misslyckades: %s",
                    row.get("file", ""), exc,
                )
        note = ""
        if applied:
            note = self._rescan_everything_after_learning() or ""
        log.info(
            "SCAN_IMPORT: bulk-koppling — %d rader kopplade till %s",
            len(applied), chosen,
        )
        return applied, note

    @staticmethod
    def _order_supplier_options(rows: list[dict], options: list[str]) -> list[str]:
        """(beskod 82) Kandidater först: leverantörerna som matchnings-
        bedömningen/logotypen redan pekat ut ligger TOPPEN i listan
        (utan dubletter) — oftast är rätt svar först, två klick i
        stället för att leta i hela registret."""
        if not options:
            return []
        preferred: list[str] = []
        seen: set[str] = set()
        for row in rows or []:
            for cand in (row.get("match_candidates") or []):
                name = str(
                    cand.get("name", "") if isinstance(cand, dict) else cand
                ).strip()
                if name and name.lower() not in seen:
                    seen.add(name.lower())
                    preferred.append(name)
            folder = str(row.get("folder_supplier_candidate", "") or "").strip()
            if folder and folder.lower() not in seen:
                seen.add(folder.lower())
                preferred.append(folder)
        rest = [o for o in options if o.lower() not in seen]
        preferred = [p for p in preferred if p.lower() in {
            o.lower() for o in options
        }]
        return preferred + rest

    def _ask_supplier_choice(self, n: int, rows: list[dict] | None = None) -> str:
        """EN dialog: vilken leverantör gäller för SAMTLIGA markerade?"""
        options = sorted({
            str(s.get("name", "")).strip()
            for s in self._suppliers()
            if str(s.get("name", "")).strip()
        })
        if not options:
            QMessageBox.information(
                self, tr("scan.bulk_assign_title"),
                tr("scan.match_no_options"),
            )
            return ""
        options = self._order_supplier_options(list(rows or []), options)
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("scan.bulk_assign_title"))
        layout = QVBoxLayout(dlg)
        intro = QLabel(tr("scan.bulk_assign_body", n=n))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        layout.addWidget(QLabel(tr("scan.match_ask_supplier_label")))
        combo = QComboBox(dlg)
        combo.addItems(options)
        combo.setCurrentIndex(-1)
        combo.setPlaceholderText(tr("scan.match_ask_placeholder"))
        layout.addWidget(combo)
        buttons = QHBoxLayout()
        btn_cancel = QPushButton(tr("common.cancel"))
        btn_cancel.clicked.connect(dlg.reject)
        btn_use = QPushButton(tr("scan.bulk_assign_use"))
        btn_use.setDefault(True)

        def _accept() -> None:
            if combo.currentIndex() >= 0:
                dlg.accept()

        btn_use.clicked.connect(_accept)
        buttons.addStretch()
        buttons.addWidget(btn_cancel)
        buttons.addWidget(btn_use)
        layout.addLayout(buttons)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            log.info(
                "SCAN_IMPORT: bulk-koppling avbröts — %d osäkra rader "
                "lämnas orörda", n,
            )
            return ""
        return combo.currentText().strip()

    def _apply_manual_match(
        self, row: dict, chosen: str,
        kind: str = "", candidates: list | None = None,
        amount: float | None = None, rescan: bool = True,
    ) -> str:
        """Tillämpar användarens eget leverantörsval på en rad.

        Delas av osäkerhetsfrågan och högerklickets manuella
        matchning: leverantören sätts, dess mall (om en sådan
        finns) läses in i radens fält och osäkerhetsflaggorna
        rensas — raden är därefter användarens eget val, aldrig
        en gissning. Är den komplett registreras den direkt; annars
        ligger den kvar för komplettering.
        Ett rättat belopp ur bekräftelsen vinner alltid över det
        avlästa. Efteråt lär sig appen av valet (se
        _learn_from_match); inlärningsnotisen returneras för
        statustexten. (beskod 81) rescan=False stänger av den
        enskilda omprövningen — bulk-kopplingen kör EN gemensam
        efter hela gruppen.
        """
        candidates = list(candidates or [])
        text = str(row.get("_text", "") or "")
        # Rättar användaren en koppling som APPEN gjorde själv är det
        # ett motbevis: den leverantörens räknare nollställs, så fem
        # nya egna matchningar krävs innan appen kopplar den själv
        # igen — och kännetecknen som pekade fel stryks.
        correction_note = ""
        try:
            si = _scan_module()
            wrong = si.match_correction_needed(row, chosen)
            if wrong:
                si.record_match_correction(
                    self._get_match_learning(), wrong, text=text,
                    path=str(row.get("_path", "") or ""),
                    templates=self._get_templates(),
                    suppliers=self._suppliers(),
                )
                self._save_match_learning()
                correction_note = tr(
                    "scan.match_correction_reset",
                    supplier=wrong,
                    n=si.LEARNED_SUPPLIER_CONFIRMATIONS,
                )
                log.info(
                    "SCAN_IMPORT: %s rättad från automatkopplad %s till %s",
                    row.get("file", ""), wrong, chosen,
                )
        except Exception as exc:
            log.warning("match correction: %s", exc)
        row["supplier"] = chosen
        # Do not keep a template from the previous, rejected match.
        row.pop("template", None)
        row.pop("template_match", None)
        # Mät osäkerheten BEFÖR mallläggningen: en rad som redan
        # var osäker har match_uncertain satt av tidigare
        # matchförsök. _apply_template_to_row sätter flaggan ÅTER
        # bara när mallvalet är tvetydigt — det är den nya
        # osäkerheten som ska bevaras.
        uncertain_before_template = bool(row.get("match_uncertain"))
        self._apply_template_to_row(row, text)
        # OCR = fakturanummer när leverantören valt det. Bara tomma
        # OCR-fält fylls; en mall eller ett tryckt nummer vinner.
        try:
            apply_rule = getattr(
                _scan_module(), "apply_supplier_ocr_rule", None
            )
            if callable(apply_rule):
                apply_rule(row, self._suppliers())
        except Exception as exc:
            log.debug("OCR-regel kunde inte tillämpas: %s", exc)
        if amount is not None and amount > 0:
            # Användarens bekräftade slutsumma vinner alltid över
            # den avlästa (som kan vara en delsumma på sida 1).
            row["total_amount"] = float(amount)
        templates = self._get_templates()
        if kind == "template" and chosen in templates:
            row["template"] = chosen
        template_name = str(row.get("template", "") or "").strip()
        template = templates.get(template_name)
        if not isinstance(template, dict) and template_name:
            try:
                template = _scan_module().find_template(
                    templates, template_name, self._suppliers()
                )
            except Exception:
                template = None
        if isinstance(template, dict):
            try:
                confirmation = _scan_module().template_confirmation_entry(
                    self._get_match_learning(), chosen, template
                )
                if not confirmation:
                    confirmation = _scan_module().template_confirmation_entry(
                        self._get_match_learning(), template_name, template
                    )
                template_confirmed = int(
                    confirmation.get("confirmed", 0) or 0
                )
            except Exception:
                template_confirmed = 0
            row["template_match"] = {
                "status": "matched", "template": template_name,
                "candidates": candidates, "uncertain": False,
                "reason": "user_choice",
                "confirmed": template_confirmed,
                "unconfirmed": template_confirmed <= 0,
            }
        row["supplier_match"] = {
            "status": "matched", "supplier": chosen,
            "candidates": candidates, "uncertain": False,
            "reason": "user_choice",
        }
        # En tvetydig mall märkte raden som osäker direkt innan
        # _apply_template_to_row (match_uncertain + match_reason).
        # Bevara den flaggan: raden förblir osäker, registreras inte
        # automatiskt och informationen från mallvalet visas som
        # saknad istället för att blekas bort som fullständig.
        # Endast den NYA osäkerheten från mallläggningen bevaras —
        # en äldre osäkerhet (som tidigare osäker matchning) rensas
        # som förut när användaren matchar mot en entydig mall.
        uncertain_after_template = bool(
            row.get("match_uncertain")
        ) and not uncertain_before_template
        for key in (
            "match_uncertain", "match_candidates",
            "match_reason", "match_kind",
        ):
            if uncertain_after_template and key in (
                "match_uncertain", "match_reason", "match_kind",
            ):
                continue
            row.pop(key, None)
        self._refresh_payment_details(
            row, text=text, supplier_name=chosen
        )
        self._recalc_missing(row)
        row["status"] = self._compute_status(
            row, bool(text or row.get("_path"))
        )
        log.info(
            "SCAN_IMPORT: användaren matchade %s mot %s manuellt",
            row.get("file", ""), chosen,
        )
        note = self._learn_from_match(row, chosen, rescan=rescan)
        row["status"] = self._compute_status(
            row, bool(text or row.get("_path"))
        )
        if uncertain_after_template:
            # Mallvalet var tvetydigt: raden är matchad mot
            # leverantören men mallinformationen (datum, förfallodatum
            # etc.) fylldes inte. Statusen visar fortfarande att
            # information saknas så raden inte registreras direkt.
            tvet = tr("scan.match_template_ambiguous_note")
            note = " ".join(
                filter(None, (note, tvet))
            ) if note else tvet
        if correction_note:
            return " ".join(filter(None, (correction_note, note)))
        return note

    def _bring_window_to_front(self) -> None:
        """(beskod 47) Appen är alltid minimerad — dialoger från
        knappen kan annars dyka upp BAKOM andra fönster och knappen
        känns död. Normalisera + lyft fönstret först."""
        try:
            host = self.window()
            if host.isMinimized():
                host.showNormal()
            host.raise_()
            host.activateWindow()
        except Exception:
            pass

    def _open_import_folder(self) -> None:
        """(beskod 33/40/47) Öppnar importmappen i filhanteraren.

        Vald rads originalmapp vinner, annars första bevakad mapp
        SOM FINNS. Bevakade sökvägar som inte längre existerar
        (t.ex. bytt enhetsbokstav) listas i en SYNLIG dialog —
        aldrig en tyst statusrad. Öppningskedja: os.startfile
        (Windows, native) → QDesktopServices.openUrl → explorer/
        open/xdg-open → fortfarande fel → varning. Fönstret lyfts
        fram före varje dialog så inget hamnar bakom.
        """
        try:
            import os
            import subprocess
            import sys

            from PySide6.QtGui import QDesktopServices, QUrl

            target = ""
            missing: list[str] = []
            try:
                cur = self._tbl.currentRow()
                if 0 <= cur < len(self._rows):
                    p = str(
                        self._rows[cur].get("_path", "") or ""
                    ).strip()
                    if p and Path(p).parent.is_dir():
                        target = str(Path(p).parent)
            except Exception:
                target = ""
            if not target:
                watch = getattr(self, "_watch", None)
                for entry in (getattr(watch, "folders", None) or []):
                    if not isinstance(entry, dict):
                        continue
                    p = str(entry.get("path", "") or "").strip()
                    if not p:
                        continue
                    if Path(p).is_dir():
                        target = p
                        break
                    missing.append(p)
            if not target:
                # SYNLIG dialog — knappen får aldrig kännas död.
                self._bring_window_to_front()
                if missing:
                    QMessageBox.information(
                        self,
                        tr("scan.no_import_folder"),
                        tr(
                            "scan.import_folder_missing",
                            paths="\n".join(
                                f"• {m}" for m in missing[:5]
                            ),
                        ),
                    )
                else:
                    QMessageBox.information(
                        self,
                        tr("scan.no_import_folder"),
                        tr("scan.import_folder_none_hint"),
                    )
                return
            opened = False
            if sys.platform.startswith("win"):
                try:
                    os.startfile(str(Path(target)))
                    opened = True
                except Exception as exc:
                    log.warning("startfile %s: %s", target, exc)
            if not opened:
                opened = bool(QDesktopServices.openUrl(
                    QUrl.fromLocalFile(str(Path(target)))
                ))
            if not opened and sys.platform.startswith("win"):
                try:
                    subprocess.Popen(["explorer", str(Path(target))])
                    opened = True
                except Exception as exc:
                    log.warning("explorer-fallback %s: %s", target, exc)
            if not opened and sys.platform == "darwin":
                try:
                    subprocess.Popen(["open", str(Path(target))])
                    opened = True
                except Exception as exc:
                    log.warning("open-fallback %s: %s", target, exc)
            if not opened and sys.platform.startswith("linux"):
                try:
                    subprocess.Popen(["xdg-open", str(Path(target))])
                    opened = True
                except Exception as exc:
                    log.warning("xdg-open-fallback %s: %s", target, exc)
            if opened:
                log.info("IMPORTMAPP: öppnad %s", target)
                msg = tr("scan.import_folder_opened", path=str(target))
                try:
                    self._lbl_status.setText(msg)
                    host = self.window()
                    if host is not self and hasattr(host, "set_status"):
                        host.set_status(msg, 6000)
                except Exception:
                    pass
            else:
                self._bring_window_to_front()
                QMessageBox.warning(
                    self,
                    tr("scan.no_import_folder"),
                    tr(
                        "scan.import_folder_open_failed",
                        path=str(target),
                    ),
                )
        except Exception as exc:
            log.warning("open import folder: %s", exc)

    def _offer_drive_remap(self) -> None:
        """(beskod 43) Erbjud omkoppling när bevakad mapp flyttat.

        Externa USB-diskar byter enhetsbokstav (E: ↔ Z:). För varje
        bevakad rot som INTE finns försöker ui/drive_remap hitta
        samma mappstruktur på montade enheter; träff → synlig
        dialog med Koppla om (alla träffar tillämpas tillsammans).
        Aldrig tyst, aldrig automatisk omkoppling utan ja.
        """
        watch = getattr(self, "_watch", None)
        if watch is None or getattr(self, "_closing", False):
            return
        try:
            from ui.drive_remap import find_remapped_folder

            offers: list[tuple[str, str]] = []
            for entry in (watch.folders or []):
                if not isinstance(entry, dict):
                    continue
                old_path = str(entry.get("path", "") or "").strip()
                if not old_path or Path(old_path).is_dir():
                    continue
                recorded = watch.recorded_paths_under(old_path)
                new_path = find_remapped_folder(old_path, recorded)
                if new_path:
                    offers.append((old_path, new_path))
            if not offers:
                return
            listing = "\n".join(f"{o}  →  {n}" for o, n in offers[:4])
            answer = QMessageBox.question(
                self,
                tr("scan.remap_title"),
                tr("scan.remap_question", listing=listing),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if answer != QMessageBox.Yes:
                return
            done = 0
            for old_path, new_path in offers:
                if watch.remap_folder_root(old_path, new_path):
                    done += 1
            msg = tr("scan.remap_done", n=done)
            try:
                self._lbl_status.setText(msg)
                host = self.window()
                if host is not self and hasattr(host, "set_status"):
                    host.set_status(msg, 8000)
            except Exception:
                pass
            try:
                self._scan_watch_now()
            except Exception:
                pass
        except Exception as exc:
            log.warning("drive remap: %s", exc)

    SWEEP_RECORDS_PER_CHUNK = 25  # (beskod 57) poster per GUI-chunk

    def _rescue_and_sort_originals(self) -> None:
        """(beskod 35) Registersortering utifrån JSON-filerna.

        A) Ligger en registrerad fakturas original fel (utanför
           leverantörens importmapp) flyttas det dit — när en
           bevakad mapp finns för leverantören.
        B) Poster som ligger som Betalda/Arkiverade i JSON-filerna
           får originalen årsarkiverade PER LEVERANTÖR:
           <exportmappen>/Klara/<leverantör>/<år>/ (beskod 56) —
           samma flöde som vid Betald-markering.

        (beskod 57) Svepet körs i SMÅ CHUNKER via QTimer (samma
        mönster som parkerade-insert): första körningen efter en
        uppdatering kan flytta TUSENTALS filer och låsa fönstret
        när allt gjordes i ett enda svep på GUI-tråden. Varje
        chunk lämnar tillbaka kontrollen till händelseloopen så
        fönstret alltid ritar om och svarar. Fas 1 = migrering
        (Arkiv-lyft + dubbletter till Klara/dubbletter), fas 2 =
        arbetslista, fas 3 = registerloopen i chunker om
        SWEEP_RECORDS_PER_CHUNK, fas 4 = städning av tomma
        årsmappar, fas 5 = slutlogg. Varje post hanteras separat:
        fel stoppar aldrig (loggas), redan-rätt filer röras
        aldrig; idempotent — rätt konfiguration gör inget.
        """
        app = getattr(self, "_app", None)
        watch = getattr(self, "_watch", None)
        if app is None or watch is None:
            return
        if getattr(self, "_sweep_running", False):
            return  # (beskod 57) redan igång — aldrig dubbelt svep
        chosen_fn = getattr(app, "export_dir_chosen", None)
        if callable(chosen_fn):
            try:
                chosen = bool(chosen_fn())
            except Exception:
                chosen = True
            if not chosen:
                # (beskod 58) SPÄRR: INGET flyttas förrän en
                # exportmapp är vald i Inställningar — vare sig
                # migrering, räddning till leverantörsmapp,
                # Klara-sortering eller städning.
                log.info(
                    "REGISTER-SORT: ingen exportmapp vald — "
                    "inget flyttas (Inställningar → Exportmapp)"
                )
                try:
                    self._sweep_status(tr("sweep.unchosen"))
                except Exception:
                    pass
                return
        self._sweep_running = True
        self._sweep_app = app
        self._sweep_watch = watch
        self._sweep_stats = {
            "moved": 0, "year_sorted": 0, "errors": 0, "healed": 0,
        }
        self._sweep_work = []
        self._sweep_cursor = 0
        self._sweep_last_report = 0
        self._sweep_phase = 0
        self._sweep_name_index = {}
        try:
            log.info(
                "REGISTER-SORT: arkivsvep startar (första körningen "
                "efter uppdatering kan ta en stund — fönstret förblir "
                "aktivt)"
            )
            self._sweep_status(tr("sweep.running"))
        except Exception:
            pass
        QTimer.singleShot(0, self._sweep_step)

    def _sweep_status(self, msg: str) -> None:
        """Statusrad (om huvudfönstret finns) — aldrig kritiskt."""
        try:
            w = self.window()
            if hasattr(w, "set_status"):
                w.set_status(msg, 6000)
        except Exception:
            pass

    def _sweep_step(self) -> None:
        """Kör EN chunk av arkivsvepet och lämnar tillbaka
        kontrollen till händelseloopen (beskod 57 — GUI:t låser
        aldrig, även när tusentals filer ska flyttas)."""
        app = getattr(self, "_sweep_app", None)
        watch = getattr(self, "_sweep_watch", None)
        if app is None or watch is None:
            self._sweep_running = False
            return
        try:
            if self._sweep_phase == 0:
                self._sweep_phase_migrate(app, watch)
                self._sweep_phase = 1
            elif self._sweep_phase == 1:
                self._sweep_phase_prepare(app)
                self._sweep_phase = 2
            elif self._sweep_phase == 2:
                self._sweep_phase_records(app)
                if self._sweep_cursor < len(self._sweep_work):
                    QTimer.singleShot(0, self._sweep_step)
                    return
                self._sweep_phase = 3
            elif self._sweep_phase == 3:
                self._sweep_phase_cleanup(watch)
                self._sweep_phase = 4
            else:
                self._sweep_finish()
                return
        except Exception as exc:
            log.warning(
                "arkivsvep fas %s: %s", self._sweep_phase, exc,
            )
            self._sweep_phase += 1
        QTimer.singleShot(0, self._sweep_step)

    def _sweep_phase_migrate(self, app, watch) -> None:
        """Fas 1 (beskod 50/51/56/59): gamla Arkiv-/dubblett-kedjor
        plattas ut — betalda ur Arkiv, dubbletter routade PER
        LEVERANTÖR till <exportmapp>/<leverantör>/dublett/; dessutom
        städas exportmappen varje start: Klara-nivån lyfts bort,
        dubbletter/dubbletter-kedjor plattas, tomma mappar städas.
        Registren (processed/parkerade + fakturabilagor) synkas i
        samma vända. Bunden (max 600 kataloger per hjälp) så fasen
        aldrig tar slut på filer."""
        try:
            all_moves = []
            try:
                from ui.duplicate_archive import (
                    lift_arkiv_folder,
                    migrate_duplicate_folders,
                )
            except ImportError:
                from duplicate_archive import (
                    lift_arkiv_folder,
                    migrate_duplicate_folders,
                )
            # (beskod 59) per-leverantör-routing: filväg → leverantör
            # ur registren (betalda + arkiv) — gamla dubblett-kedjor
            # och Klara-restplatter flyttas till RÄTT leverantör.
            sup_map = {}
            for engine in (
                getattr(app, "invoices", None),
                getattr(app, "_archive", None),
            ):
                all_fn = getattr(engine, "all", None)
                if not callable(all_fn):
                    continue
                try:
                    for rec in (all_fn() or ()):
                        att = str(
                            (rec or {}).get("attachment", "") or ""
                        ).strip()
                        if att:
                            sup_map[att.casefold()] = str(
                                (rec or {}).get("supplier", "") or ""
                            ).strip()
                except Exception:
                    continue

            def _supplier_for(fp):
                return sup_map.get(str(fp).casefold(), "")

            def _dup_router(fp):
                # fil → <exportmapp>/<leverantör>/dublett/
                dir_fn = getattr(app, "supplier_paid_dir", None)
                sup = _supplier_for(fp) or "Okänd leverantör"
                base = ""
                if callable(dir_fn):
                    try:
                        base = str(dir_fn(sup) or "")
                    except Exception:
                        base = ""
                if not base:
                    return None
                d = Path(base) / "dublett"
                try:
                    d.mkdir(parents=True, exist_ok=True)
                except OSError:
                    return None
                return d

            for entry in list(getattr(watch, "folders", None) or []):
                root_path = str(
                    (entry or {}).get("path", "") or ""
                ).strip()
                if not root_path or not Path(root_path).is_dir():
                    continue
                all_moves.extend(lift_arkiv_folder(root_path))
                all_moves.extend(migrate_duplicate_folders(
                    root_path, router=_dup_router
                ))
            # (beskod 59) STÄDA ALLTID exportmappen: Klara-nivån
            # (beskod 56) lyfts bort, gamla dubbletter-kedjor — även
            # dubbletter/dubbletter — plattas per leverantör, tomma
            # mappar städas. ALLT (även det som redan flyttats till
            # gamla mappar) hamnar i <exportmapp>/<lev>/<år|dublett>.
            export_root = ""
            edir_fn = getattr(app, "export_dir", None)
            if callable(edir_fn):
                try:
                    export_root = str(edir_fn() or "")
                except Exception:
                    export_root = ""
            if export_root:
                try:
                    from ui.duplicate_archive import (
                        flatten_export_duplicates,
                        lift_klara_level,
                        prune_empty_dirs,
                    )
                except ImportError:
                    from duplicate_archive import (
                        flatten_export_duplicates,
                        lift_klara_level,
                        prune_empty_dirs,
                    )
                all_moves.extend(lift_klara_level(
                    export_root, supplier_for=_supplier_for
                ))
                all_moves.extend(flatten_export_duplicates(
                    export_root, supplier_for=_supplier_for
                ))
                prune_empty_dirs(export_root)
                # (beskod 60) namnindex för SJÄLVHELNING: gamla byggen
                # kunde flytta original till gamla-exporter-Arkiv utan
                # registersync — indexet låter fas 3 hitta filen igen
                # (filnamn → sökväg) och räta registret.
                try:
                    self._sweep_name_index = {}
                    idx_count = 0
                    for fp in Path(export_root).rglob("*.pdf"):
                        if idx_count >= 6000:
                            break
                        try:
                            self._sweep_name_index.setdefault(
                                fp.name.casefold(), []
                            ).append(str(fp))
                            idx_count += 1
                        except OSError:
                            continue
                    log.info(
                        "REGISTER-SORT: namnindex %d filer i "
                        "exportmappen (självhelning)", idx_count,
                    )
                except Exception as exc:
                    self._sweep_name_index = {}
                    log.warning("namnindex: %s", exc)
            if all_moves:
                sync = getattr(watch, "sync_moved_paths", None)
                if callable(sync):
                    sync(all_moves)
                try:
                    from ui.watch_folders import (
                        _norm_path_key as _npk,
                    )
                except ImportError:
                    _npk = lambda value: str(value or "").casefold()
                mapping = {
                    _npk(old): str(new) for old, new in all_moves
                }
                relocated = 0
                if mapping:
                    relocate = getattr(
                        app, "relocate_invoice_attachment", None
                    )
                    for engine in (
                        getattr(app, "invoices", None),
                        getattr(app, "_archive", None),
                    ):
                        all_fn = getattr(engine, "all", None)
                        if not callable(all_fn):
                            continue
                        try:
                            records = all_fn()
                        except Exception:
                            continue
                        for rec in records:
                            att = str(
                                (rec or {}).get("attachment", "") or ""
                            ).strip()
                            rid = str(
                                (rec or {}).get("id", "") or ""
                            ).strip()
                            new_path = (
                                mapping.get(_npk(att)) if att else None
                            )
                            if not new_path or not rid:
                                continue
                            if callable(relocate):
                                try:
                                    if relocate(rid, new_path):
                                        relocated += 1
                                except Exception:
                                    pass
                log.info(
                    "DUBB-FLYTT: %d filer till "
                    "<exportmapp>/<leverantör>/<år|dublett> "
                    "(gamla Arkiv-/Klara-/dubblett-kedjor), "
                    "%d registerposter följde med",
                    len(all_moves), relocated,
                )
        except Exception as exc:
            log.warning("arkiv-/dubblett-migrering: %s", exc)

    def _sweep_phase_prepare(self, app) -> None:
        """Fas 2: bygg arbetslistan (in-memory). Själva fil-
        kontakterna görs per chunk i fas 3 så GUI:t hinner rita
        mellan dem (beskod 57)."""
        self._sweep_work = []
        engines = (
            (getattr(app, "invoices", None), False),
            (getattr(app, "_archive", None), True),
        )
        for engine, archived in engines:
            if engine is None:
                continue
            try:
                records = engine.all()
            except Exception as exc:
                log.warning(
                    "REGISTER-SORT: kunde inte läsa %s: %s",
                    type(engine).__name__, exc,
                )
                continue
            for rec in records:
                rid = str(rec.get("id", "") or "").strip()
                att = str(rec.get("attachment", "") or "").strip()
                if not rid or not att:
                    continue
                self._sweep_work.append((engine, rid, rec, archived))
        log.info(
            "REGISTER-SORT: %d registerposter att gå igenom",
            len(self._sweep_work),
        )

    def _sweep_phase_records(self, app) -> None:
        """Fas 3: SWEEP_RECORDS_PER_CHUNK poster per chunk —
        is_file/move/registeruppdatering, sedan paus så
        händelseloopen hinner rita om (beskod 57)."""
        watch = self._sweep_watch
        stats = self._sweep_stats
        end = min(
            self._sweep_cursor + self.SWEEP_RECORDS_PER_CHUNK,
            len(self._sweep_work),
        )
        for engine, rid, rec, archived in (
            self._sweep_work[self._sweep_cursor:end]
        ):
            att = str(rec.get("attachment", "") or "").strip()
            try:
                src = Path(att)
                if not src.is_file():
                    # (beskod 60) SJÄLVHELNING: filen flyttad utan
                    # registersync (t.ex. gamla-exporter-Arkiv) hittas
                    # via namnindexet och registret rätas — sedan
                    # fortsätter flödet som vanligt (betalda
                    # årssorteras, obetalda räddas till importmappen).
                    healed_path = self._sweep_find_missing(src)
                    if not healed_path:
                        continue
                    relocated_ok = False
                    relocate = getattr(
                        app, "relocate_invoice_attachment", None
                    )
                    if rid and callable(relocate):
                        try:
                            relocated_ok = bool(
                                relocate(rid, healed_path)
                            )
                        except Exception:
                            relocated_ok = False
                    if not relocated_ok:
                        continue
                    rec["attachment"] = healed_path
                    stats["healed"] += 1
                    log.info(
                        "SJÄLVHELNING: %s -> %s (registret rätat)",
                        att, healed_path,
                    )
                    src = Path(healed_path)
                supplier = str(rec.get("supplier", "") or "").strip()
                # (beskod 65) ALLA matchade (betalda som obetalda)
                # räddas in till leverantörens importmapp och
                # årsarkiveras DÄR. Originalet under VALD exportmapp
                # är gammalt hem (beskod 55/56-eran) och lämnas
                # ALDRIG — motorn har skyddet.
                folder = (
                    watch.watched_folder_for_supplier(supplier)
                    if supplier
                    else None
                )
                if folder is not None:
                    try:
                        under = src.resolve().is_relative_to(
                            folder.resolve()
                        )
                    except Exception:
                        under = False
                    if not under:
                        new_path = (
                            watch.rescue_file_into_supplier_folder(
                                src, supplier
                            )
                        )
                        if new_path and Path(new_path) != src:
                            if app.relocate_invoice_attachment(
                                rid, new_path
                            ):
                                rec["attachment"] = new_path
                                stats["moved"] += 1
                # (beskod 65/68) årsarkivering i importmappen för
                # alla matchade — motorn hoppar över obestämda
                # (ingen leverantör/datum), export-arkiverade och
                # matchade utan egen importmapp (stannar löst).
                if supplier:
                    before = str(rec.get("attachment", "") or "")
                    app.sort_matched_original(
                        rid, rec, archived=archived
                    )
                    fresh = engine.get(rid) or {}
                    if str(fresh.get("attachment", "") or "") != before:
                        stats["year_sorted"] += 1
            except Exception as exc:
                stats["errors"] += 1
                log.debug(
                    "REGISTER-SORT: hoppar över %s (%s): %s",
                    rid, att, exc,
                )
        self._sweep_cursor = end
        if (
            end < len(self._sweep_work)
            and end >= self._sweep_last_report + 250
        ):
            self._sweep_last_report = end
            log.info(
                "REGISTER-SORT: %d/%d poster hanterade (%d betalda "
                "flyttade, %d fel) — fortsätter i bakgrunden",
                end, len(self._sweep_work),
                stats["year_sorted"], stats["errors"],
            )

    def _sweep_find_missing(self, src: Path) -> str:
        """(beskod 60) Söker en saknad bilaga via exportmappens
        namnindex (fas 1): första träffen på EXAKT filnamn —
        helst under en leverantörs-mapp. "" om ingen träff."""
        index = getattr(self, "_sweep_name_index", None) or {}
        hits = index.get(Path(str(src)).name.casefold(), [])
        if not hits:
            return ""
        for hit in hits:  # leverantörs-mapp vinner över Arkiv/rot
            if "arkiv" not in [
                q.casefold() for q in Path(hit).parts[:-1]
            ]:
                return hit
        return hits[0]

    def _sweep_phase_cleanup(self, watch) -> None:
        """Fas 4 (beskod 56): tomma årsmappar i importmappen städas
        bort — klara filer bor nu i Klara-arkivet i exportmappen
        (per leverantör); lösa obetalda ligger kvar i roten."""
        try:
            from ui.duplicate_archive import (
                remove_empty_year_folders,
            )
        except ImportError:
            from duplicate_archive import (
                remove_empty_year_folders,
            )
        try:
            cleaned_dirs = 0
            for entry in list(getattr(watch, "folders", None) or []):
                root_path = str(
                    (entry or {}).get("path", "") or ""
                ).strip()
                if not root_path or not Path(root_path).is_dir():
                    continue
                cleaned_dirs += remove_empty_year_folders(root_path)
            if cleaned_dirs:
                log.info(
                    "DUBB-FLYTT: %d tomma årsmappar borttagna",
                    cleaned_dirs,
                )
        except Exception as exc:
            log.warning("årsmapp-städning: %s", exc)

    def _sweep_finish(self) -> None:
        """Fas 5: slutlogg + status (beskod 57)."""
        stats = self._sweep_stats
        if stats["moved"] or stats["year_sorted"] or stats["errors"]:
            log.info(
                "REGISTER-SORT: %d original flyttade till importmapp, "
                "%d betalda årssorterade, %d fel",
                stats["moved"], stats["year_sorted"], stats["errors"],
            )
        log.info(
            "REGISTER-SORT: arkivsvep klart — %d betalda flyttade "
            "till <leverantör>/<år>%s",
            stats["year_sorted"],
            (
                f", {stats['healed']} saknade bilagor återfunna "
                "(självhelning)"
                if stats.get("healed")
                else ""
            ),
        )
        try:
            self._sweep_status(tr(
                "sweep.done", n=stats["year_sorted"]
            ))
        except Exception:
            pass
        self._sweep_running = False
        self._sweep_work = []

    def _ensure_verified_template_from_row(
        self, row: dict, supplier: str,
    ) -> tuple[str, dict | None, list[str], bool]:
        """Matchar en befintlig mallvariant eller härleder & sparar ny direkt.

        Sparar högst ``MAX_TEMPLATES_PER_SUPPLIER`` (15) varianter per
        leverantör och gissar aldrig — en ny mall sparas bara när
        etiketterna läser tillbaka fakturanummer och belopp som användaren
        just bekräftat.
        """
        si = _scan_module()
        templates = self._get_templates()
        learning = self._get_match_learning()
        suppliers = self._suppliers()
        path = str(row.get("_path", "") or "")
        text = str(row.get("_text", "") or "")
        template_name = str(row.get("template", "") or supplier).strip() or supplier
        existing = (
            si.find_template(templates, template_name, suppliers)
            or si.find_template(templates, supplier, suppliers)
        )
        inv_nr = str(row.get("invoice_number", "") or "").strip()
        try:
            want_total = float(row.get("total_amount") or 0)
        except (TypeError, ValueError):
            want_total = 0.0

        matched_template: dict | None = None
        accepted_fields: list[str] = []
        derived_template = False
        # (beskod 78) Rekoncilieringsankare: när användaren bekräftat
        # fakturanummer/belopp ska äldre varianter som PROVBARNT läser
        # fel på just den här fakturan rensas (samma mekanik som
        # redigeringsflödet använder) — annars står kvar två varianter
        # som båda läser "komplett men olika" och filen fastnar för
        # evigt som region_ambiguous trots upprepade manuella matcher.
        reconcile_key = ""
        reconcile_sig = ""

        def _template_key() -> str:
            names = si.supplier_template_candidate_names(
                templates, supplier, suppliers
            )
            if len(names) == 1:
                return names[0]
            names = si.template_candidate_names(templates, supplier)
            return names[0] if len(names) == 1 else ""

        if existing:
            if text:
                sel = si.select_supplier_template(
                    text, existing, path=path or None,
                    match_learning=learning, supplier=supplier,
                )
                if not sel.get("ambiguous") and isinstance(sel.get("variant"), dict):
                    found = sel.get("found") or {}
                    variant = sel["variant"]
                    matches_confirmed = False
                    if inv_nr and abs(want_total) > 0:
                        nr_ok = str(found.get("invoice_number", "")).strip() == inv_nr
                        try:
                            amt_ok = abs(
                                abs(float(found.get("total_amount") or 0))
                                - abs(want_total)
                            ) <= 0.005
                        except (TypeError, ValueError):
                            amt_ok = False
                        matches_confirmed = nr_ok and amt_ok
                    elif sel.get("claimed"):
                        matches_confirmed = True
                    if matches_confirmed:
                        matched_template = variant
                        accepted_fields = si.confirmed_template_fields(
                            variant, found, row
                        )
                        reconcile_sig = (
                            si.template_confirmation_signature(variant)
                        )
                        reconcile_key = _template_key()
                        variants = si.template_variants(existing)
                        if len(variants) > 1:
                            matched_sig = si.template_confirmation_signature(variant)
                            last_sig = si.template_confirmation_signature(variants[-1])
                            if matched_sig and matched_sig != last_sig:
                                _stk, _ste, _sta = si.store_supplier_template(
                                    templates, supplier, variant,
                                    max_templates=si.MAX_TEMPLATES_PER_SUPPLIER,
                                )
                                if _stk:
                                    reconcile_key = _stk
                                si.save_templates(
                                    self._templates_file(), templates
                                )
            elif si._template_has_core_fields(existing):
                variants = si.template_variants(existing)
                matched_template = variants[-1] if variants else existing

        if matched_template is None and text and inv_nr and abs(want_total) > 0:
            if not si._builtin_format_extracts_confirmed(
                text, supplier, inv_nr, want_total
            ):
                extra_lbls: dict[str, list[str]] = {}
                for ev in si.template_variants(existing):
                    vf = ev.get("fields") or {}
                    if isinstance(vf, dict):
                        for fn, sp in vf.items():
                            if isinstance(sp, dict) and sp.get("label"):
                                extra_lbls.setdefault(str(fn), [])
                                ls = str(sp["label"])
                                if ls not in extra_lbls[str(fn)]:
                                    extra_lbls[str(fn)].append(ls)
                try:
                    candidate = si.derive_template_from_confirmation(
                        text, inv_nr, want_total,
                        date=str(row.get("date", "") or "").strip(),
                        due_date=str(row.get("due_date", "") or "").strip(),
                        ocr=str(row.get("ocr", "") or "").strip(),
                        extra_labels=extra_lbls or None,
                    )
                except TypeError:
                    candidate = si.derive_template_from_confirmation(
                        text, inv_nr, want_total
                    )
                if candidate:
                    snapshot = {
                        k: (dict(v) if isinstance(v, dict) else v)
                        for k, v in templates.items()
                    }
                    replace_primary = bool(
                        existing is not None
                        and not si._template_has_core_fields(existing)
                    )
                    tkey, _saved, _added = si.store_supplier_template(
                        templates, supplier, candidate,
                        max_templates=si.MAX_TEMPLATES_PER_SUPPLIER,
                        replace_primary=replace_primary,
                    )
                    if si.save_templates(self._templates_file(), templates):
                        matched_template = candidate
                        template_name = tkey or supplier
                        accepted_fields = list(
                            (candidate.get("fields") or {}).keys()
                        )
                        derived_template = True
                        reconcile_key = tkey
                        reconcile_sig = (
                            si.template_confirmation_signature(candidate)
                        )
                        row["template"] = template_name
                        row["template_match"] = {
                            "status": "matched",
                            "template": template_name,
                            "candidates": [],
                            "uncertain": False,
                            "reason": "user_confirmation",
                            "signature": si.template_confirmation_signature(
                                candidate
                            ),
                        }
                        self._refresh_templates_btn()
                    else:
                        templates.clear()
                        templates.update(snapshot)

        if matched_template is None and existing:
            # Om varken ny variant härleddes eller en fullträff fanns,
            # använd befintlig mall som referens när fält ändå matchade.
            try:
                found = si.template_values(path or None, text, existing)
                accepted_fields = si.confirmed_template_fields(
                    existing, found, row
                )
            except Exception:
                accepted_fields = []
            variants = si.template_variants(existing)
            matched_template = variants[-1] if variants else existing
            reconcile_key = _template_key()
            reconcile_sig = si.template_confirmation_signature(
                matched_template
            )

        if reconcile_key and reconcile_sig and inv_nr:
            # (beskod 78) Användarens bekräftade värden är sanningen:
            # rensa varianter som bevisligen läser fel fakturanummer/
            # belopp på den bekräftade fakturan (de är källan till
            # återkommande region_ambiguous). Genuina varianter för
            # andra layouter läser inte komplett fel här och berörs
            # inte; avbekräftelserna synkas i inlärningsminnet.
            try:
                replaced, _unconfirmed, _n = (
                    si._reconcile_contradicting_variants(
                        templates, learning, reconcile_key,
                        text=text, path=path,
                        want_nr=inv_nr, want_total=abs(want_total),
                        keep_sig=reconcile_sig, prune=True,
                    )
                )
                if replaced:
                    si.save_templates(self._templates_file(), templates)
            except Exception as exc:
                log.debug("variantrekonciliation: %s", exc)

        return template_name, matched_template, accepted_fields, derived_template

    def _learn_from_match(self, row: dict, chosen: str, rescan: bool = True) -> str:
        """Lär leverantörskännetecken och sparar verifierad mall direkt vid matchning.

        Varje manuell matchning härleder och sparar leverantörens mall
        direkt (upp till ``MAX_TEMPLATES_PER_SUPPLIER`` = 15 varianter per
        leverantör) när etiketterna läser tillbaka de bekräftade värdena
        och ingen befintlig variant/inbyggt format redan täcker layouten.

        Inlärningen får aldrig fälla matchningen — fel loggas
        och tystas. Returnerar en kort notis för statusraden.
        """
        try:
            si = _scan_module()
            pages = self._row_pages(row)
            learning = self._get_match_learning()
            entry_before = si.learning_entry(learning, chosen)
            try:
                confirmations_before = int(
                    entry_before.get("confirmed", 0) or 0
                )
            except (TypeError, ValueError):
                confirmations_before = 0
            (
                template_name,
                matched_template,
                accepted_fields,
                derived_template,
            ) = self._ensure_verified_template_from_row(row, chosen)
            templates = self._get_templates()
            logo_signature = ""
            auto_logo_saved = False
            logo_count_before = 0
            path = str(row.get("_path", "") or "")
            confirmation_id = si.match_confirmation_id(
                chosen, str(row.get("invoice_number", "") or ""),
                path=path,
                invoice_date=str(row.get("date", "") or ""),
            )
            try:
                obs_fn = getattr(si, "observe_confirmed_supplier_logo", None)
                if callable(obs_fn):
                    logo_signature, auto_logo_saved = obs_fn(
                        learning, templates, chosen, path,
                        confirmation_id=confirmation_id,
                        suppliers=self._suppliers(),
                    )
                else:
                    logo_signature = si.confirmed_supplier_logo_signature(
                        path, chosen, templates, suppliers=self._suppliers()
                    )
                if logo_signature:
                    logo_count_before = int(
                        (entry_before.get("logos", {}) or {}).get(
                            logo_signature, 0
                        ) or 0
                    )
            except Exception as exc:
                log.debug("confirm supplier logo: %s", exc)
            if auto_logo_saved:
                self._save_templates_file()
            entry = si.record_match_confirmation(
                learning, chosen, multipage=pages >= 2,
                text=str(row.get("_text", "") or ""),
                logo_signature=logo_signature,
                confirmation_id=confirmation_id, source_path=path,
                template_name=template_name if matched_template else "",
                template=matched_template,
                template_fields=accepted_fields,
            )
            if derived_template and isinstance(entry, dict):
                entry["template_learned"] = True
            row["_supplier_learning_recorded"] = True
            if matched_template and isinstance(row.get("template_match"), dict):
                tmpl_entry = si.template_confirmation_entry(
                    learning, chosen, matched_template
                )
                try:
                    t_count = int(tmpl_entry.get("confirmed", 0) or 0)
                except (TypeError, ValueError):
                    t_count = 0
                if t_count:
                    row["template_match"]["confirmed"] = t_count
                    row["template_match"]["unconfirmed"] = False
            notes: list[str] = []
            if derived_template:
                notes.append(tr("scan.learned_template", supplier=chosen))
            if auto_logo_saved:
                notes.append(tr("scan.learned_logo_saved", supplier=chosen))
            if pages >= 2:
                notes.append(tr(
                    "scan.learning_progress",
                    supplier=chosen,
                    n=int(entry.get("multipage_confirmed", 0) or 0),
                ))
            confirmed = int(entry.get("confirmed", 0) or 0)
            notes.append(tr(
                "scan.learning_count", supplier=chosen, n=confirmed
            ))
            if (
                confirmations_before < si.LEARNED_SUPPLIER_CONFIRMATIONS
                <= confirmed
            ):
                # Tröskeln passerad med den här matchningen:
                # från och med nu kopplar appen leverantörens
                # fakturor själv på sina inlärda kännetecken.
                notes.append(tr(
                    "scan.learned_auto_supplier", supplier=chosen
                ))
            logo_count = int(
                (entry.get("logos", {}) or {}).get(logo_signature, 0) or 0
            ) if logo_signature else 0
            if (
                confirmed >= si.LEARNED_SUPPLIER_CONFIRMATIONS
                and logo_count >= si.LEARNED_IDENTIFIER_CONFIRMATIONS
                and not (
                    confirmations_before >= si.LEARNED_SUPPLIER_CONFIRMATIONS
                    and logo_count_before >= si.LEARNED_IDENTIFIER_CONFIRMATIONS
                )
            ):
                notes.append(tr(
                    "scan.learned_auto_logo", supplier=chosen
                ))
            self._save_match_learning()
            try:
                ll = si._learning_logger() if hasattr(si, "_learning_logger") else None
                if ll is not None:
                    tpl_entry = si.find_template(templates, chosen, self._suppliers())
                    tcount = len(si.template_variants(tpl_entry)) if tpl_entry else 0
                    ll.log_manual_match(
                        source="import_manual_match",
                        file=str(row.get("file", "") or ""),
                        pages=pages,
                        supplier=chosen,
                        after={
                            "invoice_number": str(row.get("invoice_number", "") or ""),
                            "total_amount": row.get("total_amount", 0.0),
                            "date": str(row.get("date", "") or ""),
                            "due_date": str(row.get("due_date", "") or ""),
                            "ocr": str(row.get("ocr", "") or ""),
                        },
                        template_saved=bool(derived_template),
                        template_variant=matched_template,
                        template_count=tcount,
                        confirmations_before=confirmations_before,
                        confirmations_after=confirmed,
                        multipage_confirmed=int(entry.get("multipage_confirmed", 0) or 0),
                        graduated=(
                            confirmations_before < si.LEARNED_SUPPLIER_CONFIRMATIONS
                            <= confirmed
                        ),
                        logo_learned=bool(logo_signature),
                        logo_auto_saved=bool(auto_logo_saved),
                    )
            except Exception:
                pass
            if confirmed < si.LEARNED_SUPPLIER_CONFIRMATIONS:
                # Synligt hur många egna matchningar som återstår
                # innan appen får koppla leverantören själv.
                notes.append(tr(
                    "scan.learning_until_auto",
                    supplier=chosen,
                    n=si.LEARNED_SUPPLIER_CONFIRMATIONS - confirmed,
                ))
            # Efter en manuell matchning prövas ALLT om mot den nya
            # kunskapen: raderna i Import, de parkerade originalen och
            # hela den bevakade mappen (i bakgrunden). (beskod 81)
            # Bulk-vägen stänger av det här och kör EN gemensam
            # omprövning efter hela gruppen — aldrig en per rad.
            if rescan:
                rescan_note = self._rescan_everything_after_learning(
                    exclude=row
                )
                if rescan_note:
                    notes.append(rescan_note)
            return " ".join(notes)
        except Exception as exc:
            log.warning("learn from match: %s", exc)
            return ""

    def _record_confirmed_template_row(self, row: dict) -> str:
        """Tränar på en mallrad först när användaren registrerar den.

        Att parsern själv träffar en mall räknas aldrig som bekräftelse;
        klicket på Skapa efter att värdena visats är den manuella signalen.
        """
        if (
            not isinstance(row, dict)
            or row.get("_match_learning_recorded")
        ):
            return ""
        try:
            si = _scan_module()
            supplier = str(row.get("supplier", "") or "").strip()
            if not supplier:
                return ""
            (
                template_name,
                template,
                accepted_fields,
                derived_template,
            ) = self._ensure_verified_template_from_row(row, supplier)
            if not template:
                return ""
            templates = self._get_templates()
            path = str(row.get("_path", "") or "")
            text = str(row.get("_text", "") or "")
            notes: list[str] = []
            if derived_template:
                notes.append(tr("scan.learned_template", supplier=supplier))
            confirmation_id = si.match_confirmation_id(
                supplier, str(row.get("invoice_number", "") or ""),
                path=path, invoice_date=str(row.get("date", "") or ""),
            )
            learning = self._get_match_learning()
            obs_fn = getattr(si, "observe_confirmed_supplier_logo", None)
            auto_logo_saved = False
            if callable(obs_fn):
                logo_signature, auto_logo_saved = obs_fn(
                    learning, templates, supplier, path,
                    confirmation_id=confirmation_id,
                    suppliers=self._suppliers(),
                )
            else:
                logo_signature = si.confirmed_supplier_logo_signature(
                    path, supplier, templates, suppliers=self._suppliers()
                )
            if auto_logo_saved:
                self._save_templates_file()
                notes.append(tr("scan.learned_logo_saved", supplier=supplier))
            before_entry = si.template_confirmation_entry(
                learning, supplier, template
            )
            try:
                before_count = int(before_entry.get("confirmed", 0) or 0)
            except (TypeError, ValueError):
                before_count = 0
            entry = si.record_match_confirmation(
                learning, supplier, multipage=self._row_pages(row) >= 2,
                text=text, logo_signature=logo_signature,
                confirmation_id=confirmation_id, source_path=path,
                template_name=template_name, template=template,
                template_fields=accepted_fields,
            )
            if derived_template and isinstance(entry, dict):
                entry["template_learned"] = True
            self._save_match_learning()
            row["_match_learning_recorded"] = True
            try:
                ll = si._learning_logger() if hasattr(si, "_learning_logger") else None
                if ll is not None:
                    tpl_entry = si.find_template(templates, supplier, self._suppliers())
                    tcount = len(si.template_variants(tpl_entry)) if tpl_entry else 0
                    ll.log_manual_match(
                        source="import_create_confirmed",
                        file=str(row.get("file", "") or ""),
                        pages=self._row_pages(row),
                        supplier=supplier,
                        after={
                            "invoice_number": str(row.get("invoice_number", "") or ""),
                            "total_amount": row.get("total_amount", 0.0),
                            "date": str(row.get("date", "") or ""),
                            "due_date": str(row.get("due_date", "") or ""),
                            "ocr": str(row.get("ocr", "") or ""),
                        },
                        template_saved=bool(derived_template),
                        template_variant=template,
                        template_count=tcount,
                        confirmations_before=before_count,
                        confirmations_after=int(entry.get("confirmed", 0) or 0),
                        multipage_confirmed=int(entry.get("multipage_confirmed", 0) or 0),
                        logo_learned=bool(logo_signature),
                        logo_auto_saved=bool(auto_logo_saved),
                    )
            except Exception:
                pass
            pages = self._row_pages(row)
            if pages >= 2 and isinstance(entry, dict):
                # Flersidig-vakten släpper först efter N bekräftelser —
                # säg VAR användaren är i inlärningen i stället för att
                # de fortsätter bekräfta i blindo.
                try:
                    mp_conf = int(
                        entry.get("multipage_confirmed", 0) or 0
                    )
                except (TypeError, ValueError):
                    mp_conf = 0
                if mp_conf:
                    if si.learning_graduated(learning, supplier):
                        notes.append(tr(
                            "scan.multipage_graduated", supplier=supplier,
                        ))
                    else:
                        notes.append(tr(
                            "scan.multipage_progress", n=mp_conf,
                            needed=si.MULTIPAGE_CONFIRMATIONS_TO_GRADUATE,
                            supplier=supplier,
                        ))
            template_entry = si.template_confirmation_entry(
                learning, supplier, template
            )
            try:
                count = int(template_entry.get("confirmed", 0) or 0)
            except (TypeError, ValueError):
                count = 0
            match = row.get("template_match")
            if count and isinstance(match, dict):
                match["confirmed"] = count
            if count <= before_count:
                return " ".join(notes)
            notes.append(tr("scan.template_confirmation_count", n=count))
            return " ".join(notes)
        except Exception as exc:
            log.warning("confirm template row: %s", exc)
            return ""

    def _rescan_everything_after_learning(
        self, exclude: dict | None = None,
    ) -> str:
        """Pröva om ALLT med den kunskap en manuell matchning gav.

        En manuell matchning räcker inte bara för raden själv: appen
        ska direkt se om de andra raderna, de parkerade originalen
        och filerna i de bevakade mapparna nu kan matchas automatiskt.
        Parkerade filer läggs tillbaka i Import och skanningen körs i
        bakgrunden, så GUI:t aldrig väntar på tolkningen.

        Säkerhetsreglerna är oförändrade: bara kompletta och säkra
        rader går vidare automatiskt, osäkra blir kvar som frågor och
        en tidigare uttrycklig användarmatchning skrivs aldrig över.
        Returnerar en kort notis för statusraden.
        """
        if getattr(self, "_rescanning_everything", False):
            # Redan igång (t.ex. via registreringen av en granskad rad)
            # — en andra genomgång mitt i skulle bara kosta tid.
            return ""
        self._rescanning_everything = True
        try:
            return self._rescan_everything_after_learning_locked(
                exclude=exclude
            )
        finally:
            self._rescanning_everything = False

    def _rescan_everything_after_learning_locked(
        self, exclude: dict | None = None,
    ) -> str:
        reread_count = 0
        ready_count = 0
        parked_added = 0
        watch = getattr(self, "_watch", None)

        # Parkerade original som ännu inte syns i Import får en rad
        # först, så att omläsningen nedan även omfattar dem.
        if watch is not None:
            try:
                parked = [
                    dict(info) for info in
                    list(getattr(watch, "parked", []) or [])
                    if isinstance(info, dict)
                ]
                if parked:
                    before = len(self._rows)
                    self._add_parked_rows_to_table(parked)
                    parked_added = (
                        max(0, len(self._rows) - before)
                        + self._pending_parked_inserts()
                    )
            except Exception as exc:
                log.debug("rescan parked rows: %s", exc)

        try:
            reread_count, ready_count = (
                self._reread_rows_after_manual_match(exclude=exclude)
            )
        except Exception as exc:
            log.warning("rescan after learning: %s", exc)

        # Läs om de parkerade originalen och mapparna i bakgrunden.
        reprocess = getattr(watch, "reprocess_parked", None)
        if callable(reprocess):
            try:
                reprocess(background=True)
            except TypeError:
                # Äldre bevakare utan bakgrundsläge: låt den köra
                # som förut i stället för att hoppa över omläsningen.
                try:
                    reprocess()
                except Exception as exc:
                    log.debug("reprocess parked fallback: %s", exc)
            except Exception as exc:
                log.warning("reprocess parked: %s", exc)

        if (
            not self._rows
            and self._pending_scan_queue
            and not getattr(self, "_in_create_invoices", False)
        ):
            # Hård port: nästa batch läses aldrig in automatiskt här —
            # användaren matchar, markerar klara och klickar sedan
            # "Hämta nästa 10".
            pass
        self._update_next_batch_button()

        if not (reread_count or parked_added):
            return ""
        return tr(
            "scan.rescan_all",
            n=reread_count, ready=ready_count, parked=parked_added,
        )

    def _reread_rows_after_manual_match(
        self, exclude: dict | None = None,
    ) -> tuple[int, int]:
        """Tolka om de andra Import-raderna efter ny, bekräftad kunskap.

        Bara kompletta och säkert matchade rader skickas vidare till
        registrering. Osäkra, ofullständiga och okända rader ligger kvar
        i Import; en tidigare uttrycklig användarmatchning skrivs inte
        över av en ny automatisk bedömning.
        """
        si = _scan_module()
        templates = self._get_templates()
        learning = self._get_match_learning()
        suppliers = self._suppliers()
        reread_count = 0
        ready: list[dict] = []
        uncertain_keys = (
            "match_uncertain", "match_candidates",
            "match_reason", "match_kind",
        )
        rows_snapshot = list(self._rows)
        total_rows = len(rows_snapshot)
        show_prog = (
            total_rows > 10
            and hasattr(self, "_scan_progress")
            and not getattr(self, "_scanning_files", False)
        )
        if show_prog:
            self._scan_progress.setRange(0, total_rows)
            self._scan_progress.setValue(0)
            self._scan_progress.setFormat(
                tr("scan.progress_reread", done=0, total=total_rows, pct=0)
            )
            self._scan_progress.setVisible(True)
        try:
            for row_idx, other in enumerate(rows_snapshot, start=1):
                if show_prog:
                    self._scan_progress.setValue(row_idx)
                    pct = int(round((row_idx * 100.0) / total_rows))
                    self._scan_progress.setFormat(
                        tr(
                            "scan.progress_reread",
                            done=row_idx,
                            total=total_rows,
                            pct=pct,
                        )
                    )
                    if row_idx % 8 == 0:
                        app = QApplication.instance()
                        if app is not None:
                            app.processEvents()
                if (
                    other is exclude or not isinstance(other, dict)
                    or other.get("_scan_error")
                ):
                    continue
                previous_match = other.get("supplier_match", {}) or {}
                if (
                    isinstance(previous_match, dict)
                    and previous_match.get("reason") == "user_choice"
                ):
                    continue
                previous_template_match = (
                    other.get("template_match", {}) or {}
                )
                previously_uncertain = bool(
                    other.get("match_uncertain")
                    or (
                        isinstance(previous_match, dict)
                        and (
                            previous_match.get("uncertain")
                            or previous_match.get("status") == "uncertain"
                        )
                    )
                    or (
                        isinstance(previous_template_match, dict)
                        and (
                            previous_template_match.get("uncertain")
                            or previous_template_match.get("status")
                            == "uncertain"
                        )
                    )
                )
                previously_ready = bool(
                    not previously_uncertain
                    and not other.get("missing")
                    and str(other.get("supplier", "") or "").strip()
                )
                text = str(other.get("_text", "") or "")
                path = str(other.get("_path", "") or "")
                if not text and not path:
                    continue
                try:
                    if path:
                        parsed = si.parse_invoice_file(
                            path, text, suppliers, templates,
                            match_learning=learning,
                        )
                    else:
                        parsed = si.parse_invoice_text(
                            text, suppliers, templates,
                            match_learning=learning,
                        )
                except Exception as exc:
                    log.warning(
                        "reread after manual match %s: %s",
                        other.get("file", ""), exc,
                    )
                    continue
                if not isinstance(parsed, dict):
                    continue
                try:
                    parsed = si.require_template_confirmation(
                        parsed, templates, learning, suppliers
                    )
                except Exception as exc:
                    log.warning(
                        "reread template confirmation %s: %s",
                        other.get("file", ""), exc,
                    )

                other.update(parsed)
                self._refresh_payment_details(
                    other, text=text, source=parsed
                )
                for key in uncertain_keys:
                    if key not in parsed:
                        other.pop(key, None)
                if "missing" not in parsed:
                    self._recalc_missing(other)
                other["status"] = self._compute_status(
                    other, bool(text or path)
                )
                reread_count += 1

                supplier_match = other.get("supplier_match", {}) or {}
                template_match = other.get("template_match", {}) or {}
                still_uncertain = bool(
                    other.get("match_uncertain")
                    or (
                        isinstance(supplier_match, dict)
                        and supplier_match.get("uncertain")
                    )
                    or (
                        isinstance(template_match, dict)
                        and template_match.get("uncertain")
                    )
                )
                if (
                    not previously_ready
                    and not still_uncertain
                    and not other.get("missing")
                    and str(other.get("supplier", "") or "").strip()
                ):
                    ready.append(other)
        finally:
            if show_prog and hasattr(self, "_scan_progress"):
                self._scan_progress.setVisible(False)

        if reread_count:
            self._refresh_table()
            log.info(
                "SCAN_IMPORT: efter manuell matchning lästes %d andra "
                "rader om; %d kompletta och säkra",
                reread_count, len(ready),
            )
        if ready:
            self._auto_register_matched_rows(ready)
        return reread_count, len(ready)

    def _rescan_all_now(self) -> None:
        """Högerklick: pröva om allt mot mallarna och inlärningen.

        Samma genomgång som körs automatiskt efter en manuell
        matchning, men på begäran: Import-raderna läses om, parkerade
        original läggs tillbaka och mapparna skannas i bakgrunden.
        """
        note = self._rescan_everything_after_learning()
        self._lbl_status.setText(
            note or tr("scan.rescan_nothing")
        )

    def _manual_match_row(self) -> None:
        """Högerklick: matcha markerad rad mot en leverantör själv.

        När den automatiska matchningen misslyckats (ingen eller
        osäker träff) ska användaren inte vara låst till att lära
        in en helt ny mall — här väljer man helt enkelt vilken
        leverantör i registret fakturan tillhör. Leverantörens
        mall, om en sådan finns, läses direkt in i radens fält;
        finns ingen mall behåller raden sina avlästa värden och
        får bara leverantören satt. Raden markeras som användarens
        eget val (grön, aldrig som en automatgissning). När raden
        är komplett registreras den direkt och visas i Fakturor.
        """
        idxs = self._selected_rows()
        if not idxs:
            self._lbl_status.setText(tr("scan.select_row"))
            return
        row = self._rows[idxs[0]]
        if row.get("_scan_error"):
            self._lbl_status.setText(tr("scan.file_read_error"))
            return
        options: list[str] = []
        seen: set[str] = set()

        def _add(name: str) -> None:
            name = str(name or "").strip()
            if name and name.lower() not in seen:
                seen.add(name.lower())
                options.append(name)

        # Osäkerhetens kandidater först (sannolikast rätt), sedan
        # mappens leverantör, hela registret och mallnamnen.
        for name in self._match_candidate_names(row):
            _add(name)
        _add(str(row.get("folder_supplier_candidate", "") or ""))
        for supplier in self._suppliers():
            _add(str(supplier.get("name", "") or ""))
        for name in self._get_templates().keys():
            _add(str(name))
        if not options:
            QMessageBox.information(
                self, tr("scan.manual_match_title"),
                tr("scan.manual_no_suppliers"),
            )
            return

        dlg = QDialog(self)
        dlg.setWindowTitle(tr("scan.manual_match_title"))
        layout = QVBoxLayout(dlg)
        try:
            amount_text = _fmt_amount(float(row.get("total_amount") or 0))
        except (TypeError, ValueError):
            amount_text = str(row.get("total_amount", "") or "—")
        intro = QLabel(tr(
            "scan.manual_match_body",
            file=str(row.get("file", "") or "—"),
            nr=str(row.get("invoice_number", "") or "—"),
            amount=amount_text,
        ))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        template_match = row.get("template_match", {}) or {}
        if (
            isinstance(template_match, dict)
            and template_match.get("unconfirmed")
        ):
            warning = QLabel(tr(
                "scan.match_reason_template_unconfirmed"
            ))
            warning.setWordWrap(True)
            layout.addWidget(warning)
            preview = QLabel(tr(
                "scan.match_template_preview",
                file=str(row.get("file", "") or "—"),
                nr=str(row.get("invoice_number", "") or "—"),
                date=str(row.get("date", "") or "—"),
                due=str(row.get("due_date", "") or "—"),
                ocr=str(row.get("ocr", "") or "—"),
                amount=amount_text,
            ))
            preview.setWordWrap(True)
            preview.setObjectName("unconfirmedTemplatePreview")
            layout.addWidget(preview)
        layout.addWidget(QLabel(tr("scan.match_ask_supplier_label")))
        combo = QComboBox(dlg)
        combo.addItems(options)
        current = str(row.get("supplier", "") or "").strip()
        idx = next(
            (i for i, name in enumerate(options)
             if name.lower() == current.lower()),
            -1,
        )
        combo.setCurrentIndex(idx)
        combo.setPlaceholderText(tr("scan.match_ask_placeholder"))
        layout.addWidget(combo)
        self._add_match_evidence(layout, row, combo, "supplier")
        self._add_supplier_logo_picker(layout, options, combo, row)
        btn_mark_logo = QPushButton(tr("scan.match_mark_logo"))
        btn_mark_logo.setObjectName("matchMarkInvoiceLogo")
        logo_note = QLabel()
        logo_note.setObjectName("supplierLogoNote")
        logo_note.setWordWrap(True)
        btn_mark_logo.clicked.connect(
            lambda _checked=False: self._mark_supplier_logo_for_match(
                row, combo, dlg, logo_note
            )
        )
        layout.addWidget(btn_mark_logo)
        layout.addWidget(logo_note)
        amount_edit = self._add_multipage_amount_field(layout, row)
        buttons = QHBoxLayout()
        btn_cancel = QPushButton(tr("common.cancel"))
        btn_cancel.clicked.connect(dlg.reject)
        btn_use = QPushButton(tr("scan.match_use"))
        btn_use.setDefault(True)

        def _accept() -> None:
            if combo.currentIndex() >= 0:
                dlg.accept()

        btn_use.clicked.connect(_accept)
        buttons.addStretch()
        buttons.addWidget(btn_cancel)
        buttons.addWidget(btn_use)
        layout.addLayout(buttons)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        chosen = combo.currentText().strip()
        if not chosen:
            return
        note = self._apply_manual_match(
            row, chosen, candidates=options,
            amount=self._amount_override(amount_edit),
        )
        self._refresh_table()
        status = tr(
            "scan.manual_matched",
            file=str(row.get("file", "") or "—"),
            supplier=chosen,
        )
        self._lbl_status.setText(status)

        if row.get("missing"):
            pending = tr(
                "scan.manual_match_pending",
                fields=tr_missing(list(row.get("missing") or [])),
            )
            self._lbl_status.setText(f"{status} · {pending}")
            if note:
                self._lbl_status.setText(
                    self._lbl_status.text() + "  ·  " + note
                )
            if row.get("ocr_warning"):
                self._lbl_status.setText(
                    self._lbl_status.text() + "  ·  "
                    + tr("scan.ocr_review_after_match")
                )
            return

        # Ett uttryckligt leverantörsval i Tolkade fakturor räcker
        # för att registrera en komplett faktura. Dubblettkontrollen,
        # leverantörskontrollen och sparvägen är samma som vid
        # knappen Skapa fakturor.
        self._auto_register_matched_rows([row], user_confirmed=True)
        still_present = any(candidate is row for candidate in self._rows)
        if not still_present:
            status = tr(
                "scan.manual_match_registered",
                file=str(row.get("file", "") or "—"),
                supplier=chosen,
            )
            if note:
                status += "  ·  " + note
            self._lbl_status.setText(status)
        elif row.get("ocr_warning"):
            self._lbl_status.setText(
                tr("scan.ocr_review_after_match")
            )
        elif note:
            self._lbl_status.setText(
                self._lbl_status.text() + "  ·  " + note
            )

    @staticmethod
    def _row_ask_key(row: dict) -> str:
        """Stabil nyckel för "frågad och avbruten"-minnet."""
        for field in ("_path", "file"):
            value = str(row.get(field, "") or "").strip()
            if value:
                return value.casefold()
        return ""

    def _ask_uncertain_rows(
        self, rows: list[dict], limit: int | None = None,
    ) -> int:
        """Frågar om osäkra rader och registrerar kompletta rader
        när användaren uttryckligen har bekräftat matchningen.

        Frågorna ställs en åt gången. Kommer det hundratals osäkra
        rader på en gång (en stor mapp) frågas bara de första
        ``PARKED_ASK_LIMIT`` — resten ligger kvar synliga i Import
        och kan matchas där, så ingen behöver klicka igenom en
        dialogstorm. Antalet som väntar skrivs i statusraden.
        """
        uncertain = [
            row for row in list(rows or [])
            if (
                isinstance(row, dict)
                and row.get("match_uncertain")
                and not row.get("_scan_error")
            )
        ]
        if limit is None:
            limit = PARKED_ASK_LIMIT
        # Användarkrav (besked 21): en rad användaren redan fått frågan
        # om och svarat Avbryt på frågas INTE igen automatiskt — den
        # ligger kvar synlig i Import och matchas manuellt (klick på
        # raden / högerklick → matcha). Annars dyker samma dialog upp
        # vid varje skanningsrunda ("hela tiden").
        cancelled = self._cancelled_ask_keys
        skipped_cancelled = [
            row for row in uncertain
            if self._row_ask_key(row) in cancelled
        ]
        uncertain = [
            row for row in uncertain
            if self._row_ask_key(row) not in cancelled
        ]
        resolved_rows: list[dict] = []
        asked = 0
        for row in uncertain:
            if asked >= max(0, int(limit)):
                break
            asked += 1
            if self._ask_user_for_match(row):
                resolved_rows.append(row)
            else:
                # Avbryt: kom ihåg filen — ingen automatisk omfrågan.
                cancelled.add(self._row_ask_key(row))
        waiting = len(uncertain) - asked
        if skipped_cancelled:
            self._lbl_status.setText(tr(
                "scan.uncertain_cancelled", n=len(skipped_cancelled),
            ))
        if resolved_rows:
            self._refresh_table()
            self._auto_register_matched_rows(
                resolved_rows, user_confirmed=True
            )
            if any(
                row.get("ocr_warning")
                and any(current is row for current in self._rows)
                for row in resolved_rows
            ):
                self._lbl_status.setText(
                    tr("scan.ocr_review_after_match")
                )
        if waiting:
            self._lbl_status.setText(
                tr("scan.parked_ask_limit", n=waiting)
            )
        return len(resolved_rows)

    def _auto_register_matched_rows(
        self, rows: list[dict], *, user_confirmed: bool = False,
    ) -> int:
        """Registrerar kompletta, säkra rader.

        Bara rader som följer direkt på en uttrycklig användaråtgärd
        får bidra till lärandet. Rader som blir kompletta vid en tyst
        omläsning registreras utan att räknas som en ny bekräftelse.
        Den centrala vakten stoppar dessutom en oprövad egen mall
        även om någon anropare råkat missa att flagga den tidigare.
        """
        indexes: list[int] = []
        for row in list(rows or []):
            if not isinstance(row, dict):
                continue
            if not user_confirmed:
                try:
                    si = _scan_module()
                    row = si.require_template_confirmation(
                        row, self._get_templates(),
                        self._get_match_learning(), self._suppliers(),
                    )
                except Exception as exc:
                    log.warning(
                        "auto-register template guard %s: %s",
                        row.get("file", ""), exc,
                    )
                    continue
            if (
                row.get("_scan_error")
                or row.get("ocr_warning")
                or row.get("match_uncertain")
                or row.get("payment_details_warning")
                or row.get("missing")
            ):
                continue
            index = next(
                (i for i, current in enumerate(self._rows)
                 if current is row),
                -1,
            )
            if index >= 0 and index not in indexes:
                indexes.append(index)
        if not indexes:
            return 0
        self._tbl.clearSelection()
        for index in indexes:
            self._tbl.selectRow(index)
        previous_mode = bool(
            getattr(self, "_automatic_registering", False)
        )
        self._automatic_registering = previous_mode or not user_confirmed
        try:
            self._create_invoices()
        finally:
            self._automatic_registering = previous_mode
        return len(indexes)

    @staticmethod
    def _parked_lookup(watch) -> tuple[dict[str, dict], dict[str, dict]]:
        """Sökindex över parkerade original (sökväg + hash).

        Byggs en gång per inläsning: med tusentals parkerade filer
        får varje rad aldrig leta igenom hela listan själv.
        """
        try:
            from ui.watch_folders import _norm_path_key
            normalize_path = _norm_path_key
        except Exception:
            normalize_path = lambda value: str(value or "").casefold()
        by_path: dict[str, dict] = {}
        by_hash: dict[str, dict] = {}
        for entry in list(getattr(watch, "parked", []) or []):
            if not isinstance(entry, dict):
                continue
            key = normalize_path(entry.get("path", ""))
            if key:
                by_path.setdefault(key, entry)
            digest = str(entry.get("hash", "") or "")
            if digest:
                by_hash.setdefault(digest, entry)
        return by_path, by_hash

    def _parked_entry_for(
        self, info: dict,
        lookup: tuple[dict, dict] | None = None,
    ) -> dict | None:
        """Parkerade posten som hör till ett parkeringsevent."""
        if (
            isinstance(info, dict)
            and isinstance(info.get("parsed"), dict)
            and info["parsed"].get("_scan_error")
        ):
            return info
        watch = getattr(self, "_watch", None)
        if watch is not None:
            try:
                from ui.watch_folders import _norm_path_key
                normalize_path = _norm_path_key
            except Exception:
                normalize_path = lambda value: str(value or "").casefold()
            if lookup is None:
                lookup = self._parked_lookup(watch)
            by_path, by_hash = lookup
            path = str(info.get("path", "") or "")
            if path:
                entry = by_path.get(normalize_path(path))
                if entry is not None:
                    return entry
            else:
                digest = str(info.get("hash", "") or "")
                entry = by_hash.get(digest) if digest else None
                if entry is not None:
                    return entry
        if isinstance(info, dict) and info.get("parsed"):
            return info
        return None

    def _add_parked_rows_to_table(
        self, infos: list[dict], on_done: "Any" = None,
        *, force_all: bool = False,
    ) -> list[dict]:
        """Lägger osäkra, OCR-degraderade och oläsliga original i Import.

        Osäker matchning, OCR-varning eller läsfel ska alltid ha en
        synlig rad — inte bara finnas i parkeringen/felloggen. Hårda
        felrader behålls som ej registrerbara, och samma fil läggs
        aldrig in två gånger.

        Stora lass (hundratals eller tusentals parkerade original vid
        start eller efter en omskanning) läggs in i omgångar via
        händelseslingan, så fönstret aldrig fryser medan tabellen
        byggs. Då returneras inga rader härifrån; ``on_done`` får i
        stället hela listan när sista omgången är inne. Små lass
        läggs in direkt och returneras som förut.
        """
        pending = [
            dict(info) for info in (infos or [])
            if isinstance(info, dict)
        ]
        if not pending:
            return []
        lookup = self._parked_lookup(getattr(self, "_watch", None))
        if len(pending) <= PARKED_INSERT_CHUNK or not self._can_batch_insert():
            added, updated = self._insert_parked_infos(
                pending, lookup, force_all=force_all
            )
            if added or updated:
                self._refresh_table()
            self._log_parked_insert(added)
            if on_done is not None:
                try:
                    on_done(added)
                except Exception as exc:
                    log.warning("parked insert done: %s", exc)
            return added

        if self._pending_parked_inserts():
            # En inläsning pågår redan (t.ex. startens insamling eller
            # en omskanning): lägg det nya lasset efter i samma kö i
            # stället för att starta en andra. Ingen rad går förlorad
            # och ingen dubblett skapas — raderna slås upp på sökväg.
            self._parked_insert_queue.extend(pending)
            self._parked_insert_total += len(pending)
            self._parked_insert_force_all = (
                bool(getattr(self, "_parked_insert_force_all", False))
                or bool(force_all)
            )
            if on_done is not None:
                self._parked_insert_callbacks.append(on_done)
            log.debug(
                "SCAN_IMPORT: %d parkerade original köades efter "
                "pågående inläsning", len(pending),
            )
            return []

        # Stort lass: bygg tabellen i omgångar i stället för att låsa
        # fönstret i minuter.
        queue = list(pending)
        self._parked_insert_queue = queue
        self._parked_insert_lookup = lookup
        self._parked_insert_added = []
        self._parked_insert_total = len(queue)
        self._parked_insert_callbacks = [on_done] if on_done else []
        self._parked_insert_updated = False
        self._parked_insert_force_all = bool(force_all)
        if hasattr(self, "_scan_progress") and not getattr(
            self, "_scanning_files", False
        ):
            self._scan_progress.setRange(0, self._parked_insert_total)
            self._scan_progress.setValue(0)
            self._scan_progress.setFormat("%v / %m (%p%)")
            self._scan_progress.setVisible(True)
        log.info(
            "SCAN_IMPORT: %d parkerade original läggs in i Import i "
            "omgångar om %d — fönstret förblir svarande",
            len(queue), PARKED_INSERT_CHUNK,
        )
        QTimer.singleShot(0, self._insert_parked_chunk)
        return []

    def _can_batch_insert(self) -> bool:
        """True när en fördröjd inläsning faktiskt kan köras."""
        try:
            return QApplication.instance() is not None
        except Exception:
            return False

    def _pending_parked_inserts(self) -> int:
        return len(getattr(self, "_parked_insert_queue", []) or [])

    def _insert_parked_chunk(self) -> None:
        """Lägger in nästa omgång parkerade rader."""
        queue = getattr(self, "_parked_insert_queue", None) or []
        if not queue:
            self._finish_parked_insert()
            return
        chunk = queue[:PARKED_INSERT_CHUNK]
        del queue[:PARKED_INSERT_CHUNK]
        try:
            added, updated = self._insert_parked_infos(
                chunk,
                getattr(self, "_parked_insert_lookup", None),
                force_all=bool(
                    getattr(self, "_parked_insert_force_all", False)
                ),
            )
            self._parked_insert_added.extend(added)
            self._parked_insert_updated = (
                bool(getattr(self, "_parked_insert_updated", False))
                or updated
            )
            self._append_table_rows(added)
            done = self._parked_insert_total - len(queue)
            if hasattr(self, "_scan_progress") and not getattr(
                self, "_scanning_files", False
            ):
                self._scan_progress.setValue(
                    min(done, max(1, self._parked_insert_total))
                )
            if queue:
                self._lbl_status.setText(tr(
                    "scan.parked_loading",
                    done=done,
                    total=self._parked_insert_total,
                ))
                QTimer.singleShot(0, self._insert_parked_chunk)
                return
        except Exception as exc:
            log.warning("parked insert chunk: %s", exc)
        self._finish_parked_insert()

    def _finish_parked_insert(self) -> None:
        added = list(getattr(self, "_parked_insert_added", []) or [])
        updated = bool(getattr(self, "_parked_insert_updated", False))
        self._parked_insert_queue = []
        self._parked_insert_added = []
        self._parked_insert_lookup = None
        self._parked_insert_total = 0
        self._parked_insert_updated = False
        self._parked_insert_force_all = False
        if hasattr(self, "_scan_progress") and not getattr(
            self, "_scanning_files", False
        ):
            self._scan_progress.setVisible(False)
        callbacks = list(
            getattr(self, "_parked_insert_callbacks", []) or []
        )
        self._parked_insert_callbacks = []
        try:
            self._tbl.resizeRowsToContents()
        except Exception:
            pass
        if updated and not added:
            self._refresh_table()
        self._log_parked_insert(added)
        for callback in callbacks:
            try:
                callback(added)
            except Exception as exc:
                log.warning("parked insert done: %s", exc)

    @staticmethod
    def _log_parked_insert(added: list[dict]) -> None:
        if added:
            log.info(
                "SCAN_IMPORT: %d osäkra/OCR-degraderade/betalningsavvikande/"
                "oläsliga bevakade original lades direkt i Import-tabellen",
                len(added),
            )

    def _insert_parked_infos(
        self, infos: list[dict], lookup: "Any" = None,
        *, force_all: bool = False,
    ) -> tuple[list[dict], bool]:
        """Bygger rader för parkerade original (utan att rita tabellen)."""
        added: list[dict] = []
        updated_existing = False
        try:
            from ui.watch_folders import _norm_path_key
            normalize_path = _norm_path_key
        except Exception:
            normalize_path = lambda value: str(value or "").casefold()
        if lookup is None:
            lookup = self._parked_lookup(getattr(self, "_watch", None))
        for info in infos or []:
            if not isinstance(info, dict):
                continue
            source = self._parked_entry_for(info, lookup)
            if not isinstance(source, dict):
                continue
            parsed = dict(source.get("parsed", {}) or {})
            method = str(source.get("method", "") or parsed.get("method", ""))
            reason = str(source.get("reason", "") or "")
            if "ocr-saknas" in method or "ocr-fel" in method:
                parsed.setdefault("ocr_warning", method)
            if reason.startswith("possible-duplicate:"):
                parsed["_possible_duplicate"] = reason
            digest = str(
                source.get("hash", "") or info.get("hash", "") or ""
            )
            path = str(
                source.get("path", "") or info.get("path", "") or ""
            )
            text = str(source.get("text", "") or "")
            existing = next((
                current for current in self._rows
                if (
                    path
                    and normalize_path(current.get("_path", ""))
                    == normalize_path(path)
                )
                or (
                    not path and digest
                    and str(current.get("_parked_hash", "")) == digest
                )
            ), None)
            if existing is not None:
                previous_match = existing.get("supplier_match", {}) or {}
                chosen = (
                    str(existing.get("supplier", "") or "")
                    if isinstance(previous_match, dict)
                    and previous_match.get("reason") == "user_choice"
                    else None
                )
                self._refresh_payment_details(
                    existing, text=text, supplier_name=chosen,
                    source=parsed,
                )
                if reason.startswith("possible-duplicate:"):
                    existing["_possible_duplicate"] = reason
                if digest:
                    existing.setdefault("_parked_hash", digest)
                if text:
                    existing["_text"] = text
                existing["status"] = self._compute_status(
                    existing, bool(text)
                )
                updated_existing = True
                continue
            # (beskod 48) Granska-listan visar MAX 10 rader: nya
            # parkerade väntar kvar i parkeringen och fylls på
            # automatiskt när en rad hanteras och försvinner
            # (_refill_review_list). Befintliga rader uppdateras
            # fortfarande (omtolkning efter inlärning).
            if len(self._rows) >= SCAN_REFILL_BATCH_SIZE:
                continue
            auto_visible = (
                parsed.get("match_uncertain")
                or parsed.get("ocr_warning")
                or parsed.get("payment_details_warning")
                or parsed.get("_scan_error")
                or reason.startswith("possible-duplicate:")
                or (reason.startswith("missing:") and reason != "no-template")
            )
            if not force_all and not auto_visible:
                continue
            parsed["file"] = source.get("file", "") or Path(path).name
            parsed["_path"] = path
            parsed["method"] = method
            parsed["_text"] = text
            if digest:
                parsed["_parked_hash"] = digest
            if parsed.get("_scan_error"):
                # Ett rent läsfel får aldrig trigga mallextraktion eller
                # ändras till en säker/registreringsbar rad i efterhand.
                parsed["status"] = "scan_error"
            else:
                parsed = self._apply_template_to_row(parsed, text)
                try:
                    si = _scan_module()
                    if "math_check" not in parsed:
                        parsed["math_check"] = si.invoice_math_check(
                            text, float(parsed.get("total_amount") or 0)
                        )
                    if "date_check" not in parsed:
                        parsed["date_check"] = si.invoice_date_check(
                            parsed.get("date", ""),
                            parsed.get("due_date", ""),
                        )
                except Exception:
                    pass
                self._refresh_payment_details(
                    parsed, text=text, source=parsed
                )
                parsed["status"] = self._compute_status(
                    parsed, bool(text)
                )
            self._rows.append(parsed)
            added.append(parsed)
        return added, updated_existing

    def _unpark_row(self, row: dict) -> None:
        """Tar bort radens parkerade post när raden avgjorts i
        tabellen (matchad, skapad eller borttagen) — parkeringen
        ska aldrig berätta en gammal historia om en fil som
        användaren redan hanterat här."""
        watch = getattr(self, "_watch", None)
        digest = str(row.get("_parked_hash", "") or "")
        if watch is None or not digest:
            return
        try:
            parked = getattr(watch, "parked", None)
            if isinstance(parked, list) and not any(
                str(entry.get("hash", "")) == digest
                for entry in parked if isinstance(entry, dict)
            ):
                return
            watch.remove_parked(digest)
            self._refresh_watch_ui()
        except Exception as exc:
            log.debug("unpark row: %s", exc)

    def _collect_uncertain_parked(self) -> None:
        """Vid start: parkerade original från tidigare körningar
        läggs i Import-tabellen direkt (utan dialogregn — de väntar
        där tills användaren matchar dem). (beskod 48) Hela
        parkeringen fyller listan — max 10 rader syns, resten fylls
        på automatiskt när en rad hanteras."""
        try:
            watch = getattr(self, "_watch", None)
            if watch is None:
                return
            self._add_parked_rows_to_table(
                list(watch.parked), force_all=True
            )
        except Exception as exc:
            log.debug("collect uncertain parked: %s", exc)

    def _ask_uncertain_parked(self, infos: list[dict]) -> None:
        """Frågar direkt om parkerade filer med osäker matchning.

        Ett bekräftat val flyttar filen till granskningstabellen
        med vald leverantör/mall; om obligatoriska fält finns
        registreras den direkt. Avbryt lämnar den parkerad —
        den registreras aldrig automatiskt på en gissning.
        """
        watch = getattr(self, "_watch", None)
        if watch is None:
            return
        moved = False
        matched_rows: list[dict] = []
        for info in infos or []:
            reason = str(info.get("reason", "") or "")
            parsed_info = info.get("parsed") or {}
            if reason != "uncertain-supplier" and not (
                isinstance(parsed_info, dict)
                and parsed_info.get("match_uncertain")
            ):
                continue
            parked = None
            for entry in list(getattr(watch, "parked", []) or []):
                if str(entry.get("hash", "")) == str(info.get("hash", "")) \
                        and info.get("hash"):
                    parked = entry
                    break
                if str(entry.get("path", "")) == str(info.get("path", "")):
                    parked = entry
                    break
            source = parked if isinstance(parked, dict) else info
            parsed = dict(source.get("parsed", {}) or {})
            parsed["file"] = source.get("file", "")
            parsed["_path"] = source.get("path", "")
            parsed["method"] = source.get("method", "")
            parsed["_text"] = source.get("text", "")
            parsed["_parked_hash"] = str(
                source.get("hash", "") or info.get("hash", "") or ""
            )
            if not self._ask_user_for_match(parsed):
                continue
            parsed["status"] = self._compute_status(
                parsed, bool(source.get("text"))
            )
            self._rows.append(parsed)
            if parked is not None and not parsed.get("payment_details_warning"):
                watch.remove_parked(parked.get("hash", ""))
            matched_rows.append(parsed)
            moved = True
        if moved:
            self._refresh_table()
            self._auto_register_matched_rows(
                matched_rows, user_confirmed=True
            )
            self._refresh_watch_ui()

    def _apply_template_to_row(self, parsed: dict, text: str) -> dict:
        """Applicerar leverantörsmallen (inkl. upp till 15 varianter) på en rad.

        Mallen kan ha lärts in EFTER att filen parkerades — då ska
        granskningen visa mallens värden (och mallmarkören), inte
        den gamla heuristik-tolkningen från parkeringstillfället.
        """
        supplier = str(parsed.get("supplier", "") or "")
        if not supplier:
            return parsed
        try:
            si = _scan_module()
            templates = self._get_templates()
            suppliers = self._suppliers()
            tmpl = si.find_template(templates, supplier, suppliers)
            tmpl_name = supplier
            if tmpl and supplier not in templates:
                candidates = si.supplier_template_candidate_names(
                    templates, supplier, suppliers
                )
                if len(candidates) == 1:
                    tmpl_name = candidates[0]
            if not tmpl and text:
                builtin = si.builtin_template_for(text)
                if builtin:
                    tmpl_name, tmpl = builtin[0], builtin[1]
            if not tmpl:
                return parsed
            path = str(parsed.get("_path", "") or "")
            credit = si.is_credit_note(text or "")
            selector = getattr(si, "select_supplier_template", None)
            if callable(selector):
                sel = selector(
                    text or "",
                    tmpl,
                    path=path or None,
                    match_learning=self._get_match_learning(),
                    supplier=supplier,
                )
                if sel.get("ambiguous"):
                    parsed["match_uncertain"] = True
                    parsed["match_kind"] = "template"
                    parsed["match_reason"] = "template_ambiguous"
                    return parsed
                found = sel.get("found") or {}
            else:
                found = si.template_values(
                    path or None, text or "", tmpl, credit=credit
                )
        except Exception as exc:
            log.warning("apply template on parked: %s", exc)
            return parsed
        for field, value in found.items():
            if value not in (None, "", 0, 0.0):
                parsed[field] = value
        if found:
            parsed["template"] = tmpl_name
            try:
                amount_ok = float(parsed.get("total_amount") or 0) != 0
            except (TypeError, ValueError):
                amount_ok = False
            parsed["missing"] = [
                label for ok, label in (
                    (amount_ok, "belopp"),
                    (bool(parsed.get("invoice_number")),
                     "fakturanummer"),
                    (bool(parsed.get("supplier")), "leverantör"),
                ) if not ok
            ]
        return parsed

    def _review_parked(self) -> None:
        """Flyttar parkerade filer till granskningstabellen.

        Filer som parkerades före inlärningen tolkas om med den
        mall som eventuellt finns nu (se _apply_template_to_row). Stora
        mängder laddas i omgångar med progress bar så GUI:t aldrig låser sig.
        """
        if not self._watch:
            return
        parked_list = list(self._watch.parked)
        if (
            len(parked_list) > PARKED_INSERT_CHUNK
            and self._can_batch_insert()
        ):
            def _after_parked_review(added_rows: list[dict]) -> None:
                self._ask_uncertain_rows(added_rows)
                for row in added_rows:
                    if (
                        any(current is row for current in self._rows)
                        and not row.get("match_uncertain")
                        and not row.get("ocr_warning")
                        and not row.get("payment_details_warning")
                        and not row.get("_possible_duplicate")
                    ):
                        self._unpark_row(row)
                pending_rows = [
                    row for row in added_rows
                    if any(current is row for current in self._rows)
                ]
                self._offer_template_repairs(pending_rows)

            self._add_parked_rows_to_table(
                parked_list, on_done=_after_parked_review, force_all=True
            )
            return

        start = len(self._rows)
        for parked in parked_list:
            digest = str(parked.get("hash", "") or "")
            existing = next((
                r for r in self._rows
                if digest and str(r.get("_parked_hash", "")) == digest
            ), None)
            if existing is not None:
                previous_match = existing.get("supplier_match", {}) or {}
                chosen = (
                    str(existing.get("supplier", "") or "")
                    if isinstance(previous_match, dict)
                    and previous_match.get("reason") == "user_choice"
                    else None
                )
                parked_text = str(parked.get("text", "") or "")
                self._refresh_payment_details(
                    existing, text=parked_text,
                    supplier_name=chosen,
                    source=dict(parked.get("parsed", {}) or {}),
                )
                existing["status"] = self._compute_status(
                    existing, bool(parked_text)
                )
                if (
                    not existing.get("payment_details_warning")
                    and not existing.get("match_uncertain")
                    and not existing.get("ocr_warning")
                    and not existing.get("_possible_duplicate")
                ):
                    self._watch.remove_parked(digest)
                # Redan i Import-tabellen: uppdatera varningen men
                # lägg aldrig in samma original två gånger.
                continue
            # (beskod 48) max 10 rader i granska-listan — resten
            # ligger kvar i parkeringen och fylls på automatiskt.
            if len(self._rows) >= SCAN_REFILL_BATCH_SIZE:
                continue
            parsed = dict(parked.get("parsed", {}))
            parsed["file"] = parked.get("file", "")
            parsed["_path"] = parked.get("path", "")
            parsed["_parked_hash"] = digest
            reason = str(parked.get("reason", "") or "")
            if reason.startswith("possible-duplicate:"):
                parsed["_possible_duplicate"] = reason
            method = str(parked.get("method", "") or parsed.get("method", ""))
            parsed["method"] = method
            if "ocr-saknas" in method or "ocr-fel" in method:
                parsed.setdefault("ocr_warning", method)
            parsed["_text"] = parked.get("text", "")
            parsed = self._apply_template_to_row(
                parsed, str(parked.get("text", "") or "")
            )
            # Äldre parkeringar saknar räkne-/datumkontrollerna
            # (de kom i en senare version) — räkna fram dem nu
            # så även de får sina kontrollflaggor i listan.
            try:
                si = _scan_module()
                if "math_check" not in parsed:
                    parsed["math_check"] = si.invoice_math_check(
                        str(parked.get("text", "") or ""),
                        float(parsed.get("total_amount") or 0),
                    )
                if "date_check" not in parsed:
                    parsed["date_check"] = si.invoice_date_check(
                        parsed.get("date", ""),
                        parsed.get("due_date", ""),
                    )
            except Exception:
                pass
            self._refresh_payment_details(
                parsed,
                text=str(parked.get("text", "") or ""),
                source=parsed,
            )
            parsed["status"] = self._compute_status(
                parsed, bool(parked.get("text"))
            )
            self._rows.append(parsed)
            if not (
                parsed.get("ocr_warning")
                or parsed.get("payment_details_warning")
                or parsed.get("match_uncertain")
                or parsed.get("_possible_duplicate")
            ):
                self._watch.remove_parked(parked.get("hash", ""))
        self._refresh_table()
        # Behåll objektreferenserna: kompletta, manuellt bekräftade
        # rader kan registreras och tas bort ur tabellen direkt.
        added_rows = list(self._rows[start:])
        # Osäkra matchningar som följt med till tabellen avgörs
        # av användaren här — aldrig av en gissning i bakgrunden.
        self._ask_uncertain_rows(added_rows)
        # En manuellt löst matchning lämnar parkeringen bara om
        # ingen separat OCR-/betalningsvarning återstår.
        for row in added_rows:
            if (
                any(current is row for current in self._rows)
                and not row.get("match_uncertain")
                and not row.get("ocr_warning")
                and not row.get("payment_details_warning")
            ):
                self._unpark_row(row)
        pending_rows = [
            row for row in added_rows
            if any(current is row for current in self._rows)
        ]
        self._offer_template_repairs(pending_rows)

    def _offer_template_repairs(self, rows: list[dict]) -> None:
        """Malldriftsassistenten för nyligen granskade parkeringar.

        Har leverantören bytt formulering på sina fakturor läser
        den sparade mallen inte längre alla fält. Då föreslår
        appen — utifrån fakturornas egen text — nya etiketter.
        Användaren bekräftar alltid; först därefter uppdateras
        mallen, sparas och prövas på raderna igen.
        """
        rows = [
            row for row in (rows or [])
            if isinstance(row, dict)
            and not row.get("_scan_error")
            and not row.get("ocr_warning")
        ]
        if not rows:
            return
        try:
            si = _scan_module()
            templates = self._get_templates()
        except Exception as exc:
            log.warning("malldrift: %s", exc)
            return
        if not templates:
            return

        import copy

        field_names = {
            "invoice_number": tr("scan.repair_field_number"),
            "total_amount": tr("scan.repair_field_total"),
            "date": tr("scan.repair_field_date"),
            "due_date": tr("scan.repair_field_due"),
            "ocr": tr("scan.repair_field_ocr"),
        }
        by_supplier: dict[str, list[dict]] = {}
        for row in rows:
            supplier = str(row.get("supplier", "") or "").strip()
            if supplier:
                by_supplier.setdefault(supplier, []).append(row)

        for supplier, supplier_rows in by_supplier.items():
            try:
                template = si.find_template(
                    templates, supplier, self._suppliers()
                )
                if not template:
                    continue
                template_name = supplier
                if template_name not in templates:
                    template_name = next(
                        (
                            name
                            for name, tmpl in templates.items()
                            if tmpl is template
                        ),
                        supplier,
                    )

                # Samla förslag per fält; vid flera parkerade
                # fakturor vinner den vanligaste nya etiketten.
                candidates: dict[str, dict[str, dict[str, Any]]] = {}
                for row in supplier_rows:
                    text = str(row.get("_text", "") or "")
                    if not text:
                        continue
                    for suggestion in si.suggest_template_repairs(
                        text, template
                    ):
                        field = str(suggestion.get("field", "") or "")
                        label = str(suggestion.get("new_label", "") or "")
                        if not field or not label:
                            continue
                        per_label = candidates.setdefault(field, {})
                        record = per_label.get(label)
                        if record is None:
                            per_label[label] = {
                                "suggestion": suggestion,
                                "count": 1,
                            }
                        else:
                            record["count"] += 1
                if not candidates:
                    continue

                chosen: list[dict[str, Any]] = []
                ordered_fields = [
                    field for field in _TEMPLATE_FIELDS
                    if field in candidates
                ] + [
                    field for field in candidates
                    if field not in _TEMPLATE_FIELDS
                ]
                for field in ordered_fields:
                    record = max(
                        candidates[field].values(),
                        key=lambda item: item["count"],
                    )
                    chosen.append(dict(record["suggestion"]))
                if not chosen:
                    continue

                lines: list[str] = []
                for suggestion in chosen:
                    value = suggestion.get("value", "")
                    if suggestion.get("field") == "total_amount":
                        value_text = _fmt_amount(value) or str(value)
                    else:
                        value_text = str(value)
                    evidence = f"= {value_text}"
                    if suggestion.get("below"):
                        evidence += tr("scan.repair_below_label")
                    lines.append(
                        "• {}: {} → {} ({})".format(
                            field_names.get(
                                suggestion["field"],
                                suggestion["field"],
                            ),
                            suggestion.get("old_label") or "—",
                            suggestion["new_label"],
                            evidence,
                        )
                    )
                answer = QMessageBox.question(
                    self,
                    tr("tmpl.repair_title"),
                    tr(
                        "tmpl.repair_body",
                        supplier=template_name,
                        changes="\n".join(lines),
                    ),
                )
                if answer != QMessageBox.StandardButton.Yes:
                    continue

                new_template = copy.deepcopy(template)
                fields = new_template.setdefault("fields", {})
                if not isinstance(fields, dict):
                    fields = {}
                    new_template["fields"] = fields
                for suggestion in chosen:
                    spec = fields.get(suggestion["field"])
                    if not isinstance(spec, dict):
                        spec = {}
                        fields[suggestion["field"]] = spec
                    if spec.get("region"):
                        continue
                    spec["label"] = suggestion["new_label"]
                    if suggestion.get("below"):
                        spec["below"] = True
                    else:
                        spec.pop("below", None)
                _, saved_entry, _ = si.store_supplier_template(
                    templates, template_name, new_template,
                    max_templates=si.MAX_TEMPLATES_PER_SUPPLIER,
                )
                self._save_templates_file()
                count = self._reread_rows_with_template(
                    template_name, saved_entry
                )
                self._lbl_status.setText(
                    tr(
                        "tmpl.repaired",
                        supplier=template_name,
                        n=count,
                    )
                )
                if not count:
                    self._refresh_table()
                log.info(
                    "SCAN_TEMPLATE: malldrift reparerad för %s: %s",
                    template_name,
                    ", ".join(
                        "{}→{}".format(
                            suggestion["field"],
                            suggestion["new_label"],
                        )
                        for suggestion in chosen
                    ),
                )
            except Exception as exc:
                log.warning(
                    "malldrift för %s: %s", supplier, exc
                )

    def _log_status(self) -> None:
        """Visar vilka textkällor som är tillgängliga på maskinen."""
        try:
            import sys

            sys.path.insert(0, str(Path(__file__).parent.parent / "plugins"))
            import scan_import as si

            stöd = []
            if si.HAS_PYPDF:
                stöd.append("pypdf")
            if si.HAS_FITZ:
                stöd.append("PyMuPDF")
            if si.tesseract_available():
                stöd.append("Tesseract OCR")
            else:
                stöd.append(tr("scan.ocr_engine_missing"))
            txt = (
                tr("scan.text_sources", sources=", ".join(stöd))
                if si.HAS_PYPDF or si.HAS_FITZ or si.HAS_TESS
                else tr("scan.no_text_modules")
            )
            self._lbl_log.setText(txt)
        except Exception as exc:
            log.warning("status: %s", exc)

    # ══════════════════════════════════════════════════════════════════
    #  FILVAL
    # ══════════════════════════════════════════════════════════════════

    def _pick_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            tr("scan.file_dialog_title"),
            "",
            tr("scan.file_dialog_filter"),
        )
        if files:
            self._set_paths([Path(f) for f in files])

    def _set_paths(self, paths: list[Path]) -> None:
        self._paths = [p for p in paths if p.exists()]
        self._txt_paths.setPlainText(
            "\n".join(str(p) for p in self._paths)
        )
        n = len(self._paths)
        self._lbl_files.setText(
            tr("scan.files_selected", n=n) if n else tr("scan.no_files")
        )

    def _clear_paths(self) -> None:
        self._paths = []
        self._pending_scan_queue = []
        self._txt_paths.clear()
        self._lbl_files.setText(tr("scan.no_files"))

    # ══════════════════════════════════════════════════════════════════
    #  TOLKNING
    # ══════════════════════════════════════════════════════════════════

    # ── Leverantörsmallar ─────────────────────────────────────────────

    def _templates_file(self) -> Path:
        if self._templates_path is not None:
            return self._templates_path
        raw = ""
        try:
            if self._app is not None and hasattr(self._app, "settings"):
                raw = str(self._app.settings.get("db_path", "data"))
            elif self._app is not None and hasattr(
                self._app, "get_setting"
            ):
                raw = str(self._app.get_setting("db_path", "data"))
        except Exception:
            raw = ""
        data_dir = Path(raw or "data")
        if not data_dir.is_absolute():
            data_dir = (
                Path(__file__).resolve().parent.parent / data_dir
            )
        return data_dir / "invoice_templates.json"

    def _learning_file(self) -> Path:
        """Inlärningsminnet bor bredvid mallfilen."""
        return self._templates_file().parent / "match_memory.json"

    def _get_match_learning(self) -> dict:
        if self._learning_cache is None:
            self._learning_cache = _scan_module().load_match_learning(
                self._learning_file()
            )
        return self._learning_cache

    def _save_match_learning(self) -> bool:
        return bool(_scan_module().save_match_learning(
            self._learning_file(), self._get_match_learning()
        ))

    def _row_pages(self, row: dict) -> int:
        """Radens sidantal (tolkningens värde, annars filen)."""
        try:
            pages = int(row.get("pages") or 0)
        except (TypeError, ValueError):
            pages = 0
        if pages:
            return pages
        try:
            return _scan_module().page_image_count(
                str(row.get("_path", "") or "")
            )
        except Exception:
            return 0

    def _get_templates(self) -> dict:
        if self._templates_cache is None:
            si = _scan_module()
            self._templates_cache = si.load_templates(
                self._templates_file()
            )
        return self._templates_cache

    def _save_templates_file(self) -> bool:
        si = _scan_module()
        saved = bool(si.save_templates(
            self._templates_file(), self._get_templates()
        ))
        self._refresh_templates_btn()
        return saved

    def _refresh_templates_btn(self) -> None:
        try:
            n = len(self._get_templates())
        except Exception:
            n = 0
        self._btn_templates.setText(tr("scan.templates_btn", n=n))

    @staticmethod
    def _compute_status(parsed: dict, has_text: bool) -> str:
        status = (
            "redo" if not parsed.get("missing")
            else "saknas: " + ", ".join(parsed["missing"])
        )
        if not has_text:
            status = "ingen text hittad"
        return status

    def _reread_rows_with_template(
        self, supplier: str, template: dict, exclude: Any = None
    ) -> int:
        """Läser om de ANDRA tolkade raderna med en nyss sparad mall.

        Efter att användaren granskat EN faktura och sparat mallen
        prövas den direkt på resten av listan: rader som mallen
        faktiskt läser (fakturanummer eller belopp hittas) får
        mallens värden + status omräknad. Rader mallen inte läser
        rörs inte. Returnerar antalet omlästa rader.
        """
        si = _scan_module()
        learning = self._get_match_learning()
        selector = getattr(si, "select_supplier_template", None)
        count = 0
        for other in self._rows:
            if exclude is not None and other is exclude:
                continue
            text = str(other.get("_text", "") or "")
            path = str(other.get("_path", "") or "")
            if not text and not path:
                continue
            try:
                if callable(selector):
                    sel = selector(
                        text or "", template,
                        path=path or None,
                        match_learning=learning,
                        supplier=supplier,
                    )
                    if sel.get("ambiguous"):
                        continue
                    found = dict(sel.get("found") or {})
                else:
                    found = si.template_values(
                        path or None, text, template
                    )
            except Exception as exc:
                log.warning("reread row: %s", exc)
                continue
            if not found:
                continue
            if not found.get("invoice_number") \
                    and not found.get("total_amount"):
                continue  # mallen gör inte anspråk på dokumentet
            for field, value in found.items():
                other[field] = value
            other["supplier"] = supplier
            other["template"] = supplier
            self._refresh_payment_details(
                other, text=text, supplier_name=supplier
            )
            miss: list[str] = []
            try:
                amount_ok = abs(float(other.get("total_amount") or 0)) > 0
            except (TypeError, ValueError):
                amount_ok = False
            if not amount_ok:
                miss.append("belopp")
            if not other.get("invoice_number"):
                miss.append("fakturanummer")
            other["missing"] = miss
            other["status"] = (
                "redo" if not miss
                else "saknas: " + ", ".join(miss)
            )
            count += 1
        if count:
            self._refresh_table()
            log.info(
                "SCAN_TEMPLATE: %d andra rader lästes om med "
                "mallen för %s", count, supplier,
            )
        return count

    def reload_learning_and_rescan(self) -> str:
        """Laddar om mall-/inlärningsminnet från disk och prövar om väntande."""
        self._templates_cache = None
        self._learning_cache = None
        self._refresh_templates_btn()
        return self._rescan_everything_after_learning()

    def _open_template_dialog(self, row: dict | None = None) -> None:
        """Skapa/redigera mall för markerad rad + tolka om raden."""
        if row is None:
            idxs = self._selected_rows()
            if not idxs:
                self._lbl_status.setText(tr("scan.select_row"))
                return
            row = self._rows[idxs[0]]
        si = _scan_module()
        text = str(row.get("_text", "") or "")
        path = str(row.get("_path", "") or "")
        if si.page_image_count(path) <= 0:
            self._lbl_status.setText(tr("tmpl.need_image"))
            return
        templates = self._get_templates()
        row_supplier = str(row.get("supplier", "") or "")
        template_names = si.supplier_template_candidate_names(
            templates, row_supplier, self._suppliers()
        ) if row_supplier else []
        if len(template_names) > 1:
            QMessageBox.warning(
                self,
                tr("tmpl.alias_template_ambiguous_title"),
                tr(
                    "tmpl.alias_template_ambiguous_body",
                    names=", ".join(template_names),
                ),
            )
            return
        existing_name = template_names[0] if template_names else ""
        existing = templates.get(existing_name) if existing_name else None
        dlg = TemplateDialog(
            self, text,
            supplier=str(row.get("supplier", "") or ""),
            existing=existing,
            path=path or None,
        )
        if not dlg.exec() or not dlg.result_template:
            return
        supplier = str(dlg.result_template.get("supplier", "") or "").strip()
        if not supplier:
            return
        candidate = {
            key: value for key, value in dlg.result_template.items()
            if key != "supplier"
        }
        replace_logos = bool(
            candidate.pop("replace_logos", False)
            or getattr(dlg, "_logo_removed", False)
        )
        if existing_name and existing_name != supplier:
            templates.pop(existing_name, None)
        replace_primary = bool(
            existing is not None
            and (not existing_name or existing_name == supplier)
            and (
                not si._template_has_core_fields(existing)
                or getattr(dlg, "_fields_removed", False)
            )
        )
        supplier, saved_entry, _ = si.store_supplier_template(
            templates, supplier, candidate,
            max_templates=si.MAX_TEMPLATES_PER_SUPPLIER,
            replace_primary=replace_primary,
            replace_logos=replace_logos,
        )
        if not self._save_templates_file():
            self._lbl_status.setText(
                tr("tmpl.save_failed", supplier=supplier)
            )
            return

        # Spara mall är också användarens uttryckliga leverantörsval.
        # Applicera mallen på originalet, lär av bekräftelsen och gå
        # genom samma säkra registrering som övriga manuella matchningar.
        note = self._apply_manual_match(
            row, supplier, kind="template", candidates=[supplier]
        )
        self._refresh_table()
        status = tr("tmpl.saved", supplier=supplier)
        # (beskod 49) synlig bekräftelse: antal mallvarianter nu
        # (olika layouter/sidor för samma leverantör) — aldrig tyst.
        try:
            variants_now = (
                si.template_variants(saved_entry)
                if isinstance(saved_entry, dict) else []
            )
        except Exception:
            variants_now = []
        if len(variants_now) >= 2:
            status += "  ·  " + tr(
                "tmpl.variants_status",
                n=len(variants_now), supplier=supplier,
            )
        if note:
            status += "  ·  " + note
        self._lbl_status.setText(status)
        log.info(
            "SCAN_TEMPLATE: mall sparad för %s, fält=%s",
            supplier, list(dlg.result_template["fields"]),
        )
        if not row.get("missing"):
            self._auto_register_matched_rows(
                [row], user_confirmed=True
            )

    def _example_row_for_template(self, name: str) -> dict | None:
        """Tolkad rad vars fil kan visa mallens fakturabild."""
        for row in self._rows:
            if str(row.get("_path", "") or "") and (
                str(row.get("template", "") or "") == name
                or str(row.get("supplier", "") or "") == name
            ):
                return row
        return None

    def _manager_edit_template(self, name: str) -> None:
        """Redigera en sparad mall mot dess exempelfaktura."""
        templates = self._get_templates()
        existing = templates.get(name)
        if existing is None:
            return
        si = _scan_module()
        example = self._example_row_for_template(name)
        path = (
            str(example.get("_path", "") or "") if example else ""
        )
        text = str(example.get("_text", "") or "") if example else ""
        if path and si.page_image_count(path) <= 0:
            path = ""
        dlg = TemplateDialog(
            self, text, supplier=name, existing=existing,
            path=path or None,
        )
        if not dlg.exec() or not dlg.result_template:
            return
        supplier = dlg.result_template["supplier"]
        candidate = {
            key: value for key, value in dlg.result_template.items()
            if key != "supplier"
        }
        replace_logos = bool(
            candidate.pop("replace_logos", False)
            or getattr(dlg, "_logo_removed", False)
        )
        if supplier != name:
            templates.pop(name, None)
        si.store_supplier_template(
            templates, supplier, candidate,
            max_templates=si.MAX_TEMPLATES_PER_SUPPLIER,
            replace_primary=True,
            replace_logos=replace_logos,
        )
        if not self._save_templates_file():
            self._lbl_status.setText(
                tr("tmpl.save_failed", supplier=supplier)
            )
            return
        try:
            ll = si._learning_logger() if hasattr(si, "_learning_logger") else None
            if ll is not None:
                learning = self._get_match_learning()
                entry = si.learning_entry(learning, supplier)
                confs = int(entry.get("confirmed", 0) or 0)
                tcount = len(si.template_variants(templates.get(supplier)))
                ll.log_manual_match(
                    source="template_manager_edit",
                    file=Path(path).name if path else "",
                    pages=si.page_image_count(path) if path else 0,
                    supplier=supplier,
                    template_saved=True,
                    template_variant=candidate,
                    template_count=tcount,
                    confirmations_before=confs,
                    confirmations_after=confs,
                    multipage_confirmed=int(entry.get("multipage_confirmed", 0) or 0),
                )
        except Exception:
            pass
        self._lbl_status.setText(tr("tmpl.saved", supplier=supplier))
        log.info("SCAN_TEMPLATE: mall redigerad för %s", supplier)

    def _manager_create_template(self) -> None:
        """Skapa en NY mall från en tolkad faktura i listan."""
        si = _scan_module()
        example = None
        idxs = self._selected_rows()
        if idxs and str(self._rows[idxs[0]].get("_path", "") or ""):
            example = self._rows[idxs[0]]
        if example is None:
            example = next(
                (
                    r for r in self._rows
                    if str(r.get("_path", "") or "")
                ),
                None,
            )
        if example is None or si.page_image_count(
            str(example.get("_path", "") or "")
        ) <= 0:
            QMessageBox.information(
                self, tr("tmpl.manager_title"),
                tr("tmpl.manager_need_example"),
            )
            return
        self._open_template_dialog(row=example)

    def _open_templates_manager(self) -> None:
        templates = self._get_templates()

        def _delete(name: str) -> None:
            templates.pop(name, None)
            self._save_templates_file()

        def _selftest(supplier: str) -> None:
            self._run_template_selftest(supplier, templates)

        dlg = TemplatesManagerDialog(
            self, templates, _delete,
            on_edit=self._manager_edit_template,
            on_create=self._manager_create_template,
            on_selftest=_selftest,
        )
        dlg.exec()
        self._refresh_templates_btn()

    def _run_template_selftest(
        self, supplier: str, templates: dict,
    ) -> None:
        """(förslag 105) Självtest för en leverantörs mallvarianter.

        Hämtar de senaste registrerade fakturorna för leverantören,
        kör alla mallvarianter mot deras text och visar vilka varianter
        som läser «kompletta men fel» — källan till fastnade osäkra
        filer (de kan städas i ett svep istället för att mötas som
        frågor)."""
        si = _scan_module()
        try:
            self._lbl_status.setText(tr("tmpl.selftest_running"))
        except Exception:
            pass
        invoices: list[dict] = []
        try:
            if hasattr(self._app, "get_active_invoices"):
                invoices = list(self._app.get_active_invoices())
            elif hasattr(self._app, "get_invoices"):
                invoices = list(self._app.get_invoices())
        except Exception:
            invoices = []
        reports = si.selftest_template_variants(
            templates, supplier, invoices,
        )
        self._show_template_selftest(supplier, reports)

    def _show_template_selftest(
        self, supplier: str, reports: list[dict],
    ) -> None:
        """Visa självtest-resultat i en dialog."""
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("tmpl.selftest_title", supplier=supplier))
        if callable(fit_dialog_to_screen):
            fit_dialog_to_screen(
                dlg, 640, 520, minimum_width=380, minimum_height=300,
            )
        else:
            dlg.setMinimumSize(380, 300)
        root = QVBoxLayout(dlg)
        if not reports:
            lbl = QLabel(tr("tmpl.selftest_none"))
            lbl.setWordWrap(True)
            root.addWidget(lbl)
        else:
            lbl = QLabel(
                tr("tmpl.selftest_clean", n=len(reports))
            )
            root.addWidget(lbl)
            for rep in reports:
                head = QLabel(tr(
                    "tmpl.selftest_mismatch",
                    n=rep["variant"] + 1,
                    reads=rep["reads"],
                    count=len(rep["mismatches"]),
                ))
                head.setStyleSheet("font-weight:bold;")
                root.addWidget(head)
                for (inv_id, exp_nr, read_nr, exp_amt, read_amt) in (
                    rep["mismatches"]
                ):
                    row = QLabel(tr(
                        "tmpl.selftest_mismatch_row",
                        id=inv_id,
                        exp_nr=exp_nr, exp_amt=exp_amt,
                        read_nr=read_nr, read_amt=read_amt,
                    ))
                    row.setWordWrap(True)
                    root.addWidget(row)
        row_btn = QHBoxLayout()
        btn_close = QPushButton(tr("common.ok"))
        btn_close.clicked.connect(dlg.accept)
        row_btn.addStretch(1)
        row_btn.addWidget(btn_close)
        root.addLayout(row_btn)
        dlg.exec()

    def _suppliers(self) -> list[dict]:
        try:
            return self._app.get_suppliers() if self._app else []
        except Exception:
            return []

    @staticmethod
    def _payment_warning_key(row: dict) -> tuple:
        warnings = []
        for item in row.get("payment_details_warning", []) or []:
            if not isinstance(item, dict):
                continue
            warnings.append((
                str(item.get("field", "")),
                str(item.get("registered", "")),
                tuple(sorted(str(v) for v in item.get("invoice_values", []) or [])),
            ))
        return (
            str(row.get("supplier", "") or "").strip().casefold(),
            tuple(sorted(warnings)),
        )

    def _refresh_payment_details(
        self,
        row: dict,
        *,
        text: str | None = None,
        supplier_name: str | None = None,
        source: dict | None = None,
    ) -> list[dict]:
        """Räkna om betalningsvarningen utan att skriva till leverantören."""
        parsed = dict(source if isinstance(source, dict) else row)
        if supplier_name is not None:
            parsed["supplier"] = supplier_name
        source_text = str(
            row.get("_text", "") if text is None else text
        )
        try:
            si = _scan_module()
            assessor = getattr(si, "assess_invoice_payment_details", None)
            if not callable(assessor):
                return list(row.get("payment_details_warning", []) or [])
            assessed = assessor(
                parsed, source_text, self._suppliers(),
                supplier_name=supplier_name,
                details=parsed.get("invoice_payment_details"),
            )
        except Exception as exc:
            log.warning("payment details assessment failed: %s", exc)
            return list(row.get("payment_details_warning", []) or [])
        row["invoice_payment_details"] = assessed.get(
            "invoice_payment_details", {}
        )
        warnings = list(assessed.get("payment_details_warning", []) or [])
        if warnings:
            row["payment_details_warning"] = warnings
        else:
            row.pop("payment_details_warning", None)
        previous_key = row.get("_payment_warning_confirmed")
        if previous_key is not None and previous_key != self._payment_warning_key(row):
            row.pop("_payment_warning_confirmed", None)
        return warnings

    def _confirm_payment_warnings(self, rows: list[dict]) -> bool:
        """Kräver ett separat Ja innan en avvikande betalning registreras."""
        pending = [
            row for row in rows or []
            if isinstance(row, dict)
            and row.get("payment_details_warning")
            and row.get("_payment_warning_confirmed")
            != self._payment_warning_key(row)
        ]
        if not pending:
            return True
        if getattr(self, "_automatic_registering", False):
            return False

        field_keys = {
            "bg": "scan.payment_field_bg",
            "pg": "scan.payment_field_pg",
            "iban": "scan.payment_field_iban",
        }

        def _display_value(field: str, value: Any) -> str:
            raw = str(value or "")
            if field == "iban":
                return " ".join(
                    raw[index:index + 4]
                    for index in range(0, len(raw), 4)
                )
            if field == "bg" and len(raw) in (7, 8):
                split = 3 if len(raw) == 7 else 4
                return raw[:split] + "-" + raw[split:]
            return raw or "—"

        lines: list[str] = []
        for row in pending:
            for item in row.get("payment_details_warning", []) or []:
                if not isinstance(item, dict):
                    continue
                field_code = str(item.get("field", ""))
                field = tr(field_keys.get(
                    field_code, "scan.payment_field_other"
                ))
                invoice_values = ", ".join(
                    _display_value(field_code, value)
                    for value in item.get("invoice_values", []) or []
                ) or "—"
                lines.append(tr(
                    "scan.payment_review_line",
                    file=str(row.get("file", "—") or "—"),
                    supplier=str(row.get("supplier", "—") or "—"),
                    field=field,
                    invoice=invoice_values,
                    registered=_display_value(
                        field_code, item.get("registered", "—")
                    ),
                ))
        answer = QMessageBox.warning(
            self,
            tr("scan.payment_review_title"),
            tr("scan.payment_review_body", lines="\n".join(lines)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        for row in pending:
            row["_payment_warning_confirmed"] = self._payment_warning_key(row)
        return True

    def _open_template_for_unmatched(self, rows: list[dict]) -> None:
        """Öppnar mallskapandet för rader utan matchande mall.

        En importerad faktura som varken träffar en inlärd mall
        eller ett inbyggt format ska inte bara bli liggande: appen
        öppnar malldialogen för den direkt, så användaren kan
        markera fälten på bilden och lära appen formatet. Sparas
        mallen läses övriga rader om automatiskt (och kan då få
        sin mall) — avbryter användaren stannar vi, i stället för
        att öppna dialog efter dialog.
        """
        si = _scan_module()
        for row in list(rows or []):
            if not isinstance(row, dict):
                continue
            if not any(current is row for current in self._rows):
                continue
            if (
                row.get("template") or row.get("match_uncertain")
                or row.get("_scan_error") or row.get("ocr_warning")
            ):
                continue
            path = str(row.get("_path", "") or "")
            if not path or si.page_image_count(path) <= 0:
                continue
            log.info(
                "SCAN_IMPORT: %s kunde inte matchas mot någon "
                "mall — öppnar mallskapandet",
                row.get("file", ""),
            )
            self._open_template_dialog(row=row)
            if not row.get("template"):
                break

    def _cancel_scan_files(self) -> None:
        self._scan_cancel_requested = True
        if hasattr(self, "_btn_cancel_scan"):
            self._btn_cancel_scan.setEnabled(False)

    def _scan_files(self) -> None:
        """Startar tyst inläsning i batchar (max 10 först, sedan 10 efter matchning)."""
        if getattr(self, "_scanning_files", False):
            return

        path_text = self._txt_paths.toPlainText().strip()
        if path_text:
            raw_paths = [
                Path(line.strip())
                for line in path_text.splitlines()
                if line.strip()
            ]
        else:
            raw_paths = list(self._paths)

        if not raw_paths:
            QMessageBox.information(
                self, tr("scan.dialog_title"), tr("scan.need_files_first")
            )
            return

        if len(raw_paths) > SCAN_INITIAL_BATCH_SIZE:
            batch = raw_paths[:SCAN_INITIAL_BATCH_SIZE]
            self._pending_scan_queue = raw_paths[SCAN_INITIAL_BATCH_SIZE:]
            try:
                si = _scan_module()
                ll = si._learning_logger() if hasattr(si, "_learning_logger") else None
                if ll is not None:
                    ll.log_batch_scan(
                        mode="manual_files",
                        batch_limit=SCAN_INITIAL_BATCH_SIZE,
                        scanned=len(batch),
                        queued_remaining=len(self._pending_scan_queue),
                        trigger="initial_scan",
                    )
            except Exception:
                pass
        else:
            batch = raw_paths
            self._pending_scan_queue = []
        self._run_scan_batch(batch, trigger="initial")

    def _maybe_load_next_scan_batch(self) -> bool:
        """Läser in 10 nya fakturor när föregående batch flyttats till Fakturor."""
        if self._rows or getattr(self, "_scanning_files", False):
            return False
        if self._pending_scan_queue:
            next_batch = self._pending_scan_queue[:SCAN_REFILL_BATCH_SIZE]
            del self._pending_scan_queue[:SCAN_REFILL_BATCH_SIZE]
            try:
                si = _scan_module()
                ll = si._learning_logger() if hasattr(si, "_learning_logger") else None
                if ll is not None:
                    ll.log_batch_scan(
                        mode="manual_files",
                        batch_limit=SCAN_REFILL_BATCH_SIZE,
                        scanned=len(next_batch),
                        queued_remaining=len(self._pending_scan_queue),
                        trigger="refill_after_move",
                    )
            except Exception:
                pass
            if QApplication.instance() is not None:
                QTimer.singleShot(
                    50,
                    lambda b=next_batch: self._run_scan_batch(
                        b, trigger="refill"
                    ),
                )
            else:
                self._run_scan_batch(next_batch, trigger="refill")
            return True
        watch = getattr(self, "_watch", None)
        req = getattr(watch, "request_next_batch", None)
        if callable(req):
            return bool(req())
        return False

    def _refill_review_list(self) -> None:
        """(beskod 48) Granska-listan hålls fylld — hela tiden.

        Max 10 rader visas (tak); för varje rad som försvinner
        (registrerad, raderad eller flyttad till Fakturor) hämtas
        nästa parkerade original automatiskt från parkeringen —
        inget klick behövs. Resten ligger kvar i parkeringen tills
        det blir plats. Pågående inläsning/skanning fyller på i
        sin tur; listan kan aldrig överstiga taket.
        """
        if getattr(self, "_scanning_files", False):
            return
        deficit = SCAN_REFILL_BATCH_SIZE - len(self._rows)
        if deficit <= 0:
            return
        watch = getattr(self, "_watch", None)
        parked = list(getattr(watch, "parked", []) or []) if watch else []
        if not parked:
            return
        # Fler kandidater än taket räcker alltid (10 < 40) och håller
        # inläsningen synkron och snabb — ingen progressbar behövs för
        # en påfyllnad.
        self._add_parked_rows_to_table(
            parked[:PARKED_INSERT_CHUNK], force_all=True
        )
        log.info(
            "SCAN_IMPORT: granska-listan fylldes på — %d/%d rader, %d "
            "parkade väntar", len(self._rows), SCAN_REFILL_BATCH_SIZE,
            len(parked),
        )

    def _top_up_scan_batch(self) -> None:
        """Påfyllnad allt eftersom: håller ≤ 10 fakturor i Import.

        Importen avstannar när 10 lästs in (tak); för varje rad som
        hanteras (matchad/skapad/raderad) hämtas nästa fil ur kön,
        tills vyn är fylld till 10 igen. Pågår redan en skanning
        görs inget — den rundan fyller på i sin tur. Tom kö med tom
        vyn delegas till bevakade mappar som har egen pause/fyll.
        """
        if getattr(self, "_scanning_files", False):
            return
        queue = getattr(self, "_pending_scan_queue", None)
        if not queue:
            # (beskod 48) granska-listan fylls på LÖPANDE från
            # parkeringen när filkön är tom — nästa parkerade
            # original automatiskt för varje rad som försvinner.
            self._refill_review_list()
            if not self._rows:
                watch = getattr(self, "_watch", None)
                req = getattr(watch, "request_next_batch", None)
                if callable(req):
                    req()
            return
        deficit = SCAN_REFILL_BATCH_SIZE - len(self._rows)
        if deficit <= 0:
            # Paus: 10 fakturor ligger redan i vyn.
            return
        batch = queue[:deficit]
        del queue[:deficit]
        try:
            si = _scan_module()
            ll = (
                si._learning_logger()
                if hasattr(si, "_learning_logger") else None
            )
            if ll is not None:
                ll.log_batch_scan(
                    mode="manual_files",
                    batch_limit=SCAN_REFILL_BATCH_SIZE,
                    scanned=len(batch),
                    queued_remaining=len(queue),
                    trigger="topup_as_you_go",
                )
        except Exception:
            pass
        if QApplication.instance() is not None:
            QTimer.singleShot(
                50,
                lambda b=batch: self._run_scan_batch(b, trigger="topup"),
            )
        else:
            self._run_scan_batch(batch, trigger="topup")

    def _update_next_batch_button(self) -> None:
        """Visar/aktiverar 'Hämta nästa 10' enligt batch-porten.

        Knappen syns när kö finns men blir aktiv först när den
        aktuella batchen är helt hanterad: alla rader matchade,
        markerade klara och flyttade (tabellen tom) — aldrig mitt
        i en pågående skanning.
        """
        queue = getattr(self, "_pending_scan_queue", None)
        btn = getattr(self, "_btn_next_batch", None)
        if btn is None:
            return
        visible = bool(queue)
        ready = (
            visible
            and len(self._rows) < SCAN_REFILL_BATCH_SIZE
            and not getattr(self, "_scanning_files", False)
        )
        btn.setVisible(visible)
        btn.setEnabled(ready)

    def _load_next_scan_batch_clicked(self) -> None:
        """Explicit port-klick: hämta nästa batch (max 10).

        Blockeras så länge vyn redan innehåller 10 fakturor (tak) —
        annars fylls vyn på till 10 igen.
        """
        if getattr(self, "_scanning_files", False) or len(
            self._rows
        ) >= SCAN_REFILL_BATCH_SIZE:
            self._lbl_status.setText(tr("scan.batch_wait"))
            return
        if not self._rows:
            if self._maybe_load_next_scan_batch():
                self._lbl_status.setText(tr("scan.batch_next_loaded"))
        else:
            self._top_up_scan_batch()
        self._update_next_batch_button()

    def _run_scan_batch(
        self, raw_paths: list[Path], *, trigger: str = "initial"
    ) -> None:
        """Läser och tolkar en batch av valda filer i bakgrundstråd."""
        import sys

        if not raw_paths or getattr(self, "_scanning_files", False):
            return

        sys.path.insert(0, str(Path(__file__).parent.parent / "plugins"))
        import scan_import as si

        suppliers = [dict(s) for s in self._suppliers()]
        try:
            templates = copy.deepcopy(self._get_templates())
        except Exception:
            log.exception("SCAN_IMPORT: kunde inte läsa leverantörsmallar")
            templates = {}
        try:
            learning = copy.deepcopy(self._get_match_learning())
        except Exception:
            log.exception("SCAN_IMPORT: kunde inte läsa inlärningsminnet")
            learning = {}

        def _parse_one_file(path: Path) -> tuple[dict, bool]:
            text = ""
            method = ""
            extraction_failed = False
            try:
                if not path.exists():
                    return (
                        self._scan_error_row(
                            path, status="scan_invalid", method="saknas"
                        ),
                        True,
                    )
                if (
                    not path.is_file()
                    or path.suffix.lower() not in si.SCAN_EXTENSIONS
                ):
                    return (
                        self._scan_error_row(
                            path, status="scan_invalid", method="filtyp"
                        ),
                        True,
                    )

                try:
                    text, method = si.extract_text(path)
                except Exception:
                    # Tolka ändå med eventuella regionsmallar; ett fel i
                    # textuttaget ska inte stoppa nästa originalfil.
                    log.exception(
                        "SCAN_IMPORT: textuttag misslyckades för %s", path
                    )
                    method = "extract-fel"
                    extraction_failed = True

                try:
                    parsed = si.parse_invoice_file(
                        path, text or "", suppliers,
                        templates=templates,
                        match_learning=learning,
                    )
                    if not isinstance(parsed, dict):
                        raise TypeError(
                            "parse_invoice_file returnerade inte dict"
                        )
                except Exception:
                    log.exception(
                        "SCAN_IMPORT: kunde inte tolka originalfilen %s", path
                    )
                    parsed = self._scan_error_row(
                        path, status="scan_error", method="tolkningsfel"
                    )
                    extraction_failed = True

                try:
                    parsed = si.require_template_confirmation(
                        parsed, templates, learning, suppliers
                    )
                except Exception as exc:
                    # En säkerhetsvakt får inte göra att filen försvinner;
                    # parsningen ligger kvar synlig om vakten själv fallerar.
                    log.warning(
                        "SCAN_IMPORT: mallbekräftelse kunde inte kontrolleras "
                        "för %s: %s", path, exc,
                    )
                if extraction_failed:
                    parsed["_scan_error"] = True
                parsed.setdefault("total_amount", 0.0)
                parsed.setdefault("invoice_number", "")
                parsed.setdefault("supplier", "")
                parsed.setdefault("date", "")
                parsed.setdefault("due_date", "")
                parsed.setdefault("ocr", "")
                missing = parsed.get("missing")
                if not isinstance(missing, list):
                    missing = []
                required = []
                try:
                    if float(parsed.get("total_amount") or 0) == 0:
                        required.append("belopp")
                except (TypeError, ValueError):
                    required.append("belopp")
                if not str(parsed.get("invoice_number") or "").strip():
                    required.append("fakturanummer")
                if not str(parsed.get("supplier") or "").strip():
                    required.append("leverantör")
                parsed["missing"] = list(dict.fromkeys(missing + required))
                parsed["file"] = path.name
                parsed["_path"] = str(path)
                parsed["method"] = method or parsed.get("method") or "—"
                if (
                    "ocr-saknas" in parsed["method"]
                    or "ocr-fel" in parsed["method"]
                ):
                    parsed["ocr_warning"] = parsed["method"]
                parsed["_text"] = (text or "")[:30_000]
                try:
                    parsed["_page_count"] = si.page_image_count(path)
                except Exception:
                    parsed["_page_count"] = 0

                if parsed.get("_scan_error"):
                    status = "scan_error"
                elif (
                    not text
                    and not parsed.get("total_amount")
                    and not parsed.get("invoice_number")
                ):
                    status = "ingen text hittad"
                else:
                    status = (
                        "redo" if not parsed["missing"]
                        else "saknas: " + ", ".join(parsed["missing"])
                    )
                parsed["status"] = status
                log.info(
                    "SCAN_IMPORT: %s → metod=%s belopp=%s "
                    "fakturanr=%s status=%s",
                    path.name, parsed.get("method"),
                    parsed.get("total_amount"),
                    parsed.get("invoice_number") or "-", status,
                )
                return parsed, extraction_failed
            except Exception:
                # En ogiltig path eller oväntat filfel blir en synlig rad;
                # resten av den valda batchen fortsätter att läsas.
                log.exception(
                    "SCAN_IMPORT: oväntat fel vid inläsning av %s", path
                )
                return (
                    self._scan_error_row(
                        path, status="scan_error", method="inläsningsfel"
                    ),
                    True,
                )

        self._scanning_files = True
        self._scan_cancel_requested = False
        total = len(raw_paths)
        if hasattr(self, "_btn_scan"):
            self._btn_scan.setEnabled(False)
        if hasattr(self, "_btn_cancel_scan"):
            self._btn_cancel_scan.setEnabled(True)
            self._btn_cancel_scan.setVisible(True)
        if hasattr(self, "_scan_progress"):
            self._scan_progress.setRange(0, total)
            self._scan_progress.setValue(0)
            self._scan_progress.setFormat(
                tr("scan.progress_files", done=0, total=total, pct=0, file="")
            )
            self._scan_progress.setVisible(True)

        new_rows: list[dict] = []
        error_files: set[str] = set()
        cancelled = False
        app = QApplication.instance()
        try:
            with ThreadPoolExecutor(max_workers=1) as executor:
                for idx, path in enumerate(raw_paths, start=1):
                    if self._scan_cancel_requested:
                        cancelled = True
                        break
                    if hasattr(self, "_scan_progress"):
                        pct = int(round(((idx - 1) * 100.0) / total))
                        self._scan_progress.setFormat(
                            tr(
                                "scan.progress_files",
                                done=idx - 1,
                                total=total,
                                pct=pct,
                                file=path.name,
                            )
                        )
                    fut = executor.submit(_parse_one_file, path)
                    if app is not None:
                        loop = QEventLoop(self)
                        fut.add_done_callback(
                            lambda _f: self._file_scan_step.emit()
                        )
                        self._file_scan_step.connect(
                            loop.quit, Qt.ConnectionType.QueuedConnection
                        )
                        timer = QTimer(self)
                        timer.setInterval(40)
                        timer.timeout.connect(
                            lambda: loop.quit() if fut.done() else None
                        )
                        timer.start()
                        try:
                            while not fut.done():
                                loop.exec()
                        finally:
                            timer.stop()
                            try:
                                self._file_scan_step.disconnect(loop.quit)
                            except Exception:
                                pass
                    parsed, had_error = fut.result()
                    if had_error:
                        error_files.add(str(path))
                    new_rows.append(parsed)
                    self._rows.append(parsed)
                    self._append_table_rows([parsed])
                    if hasattr(self, "_scan_progress"):
                        self._scan_progress.setValue(idx)
                        pct = int(round((idx * 100.0) / total))
                        self._scan_progress.setFormat(
                            tr(
                                "scan.progress_files",
                                done=idx,
                                total=total,
                                pct=pct,
                                file=path.name,
                            )
                        )
        finally:
            self._scanning_files = False
            if hasattr(self, "_btn_scan"):
                self._btn_scan.setEnabled(True)
            if hasattr(self, "_btn_cancel_scan"):
                self._btn_cancel_scan.setVisible(False)
            if hasattr(self, "_scan_progress"):
                self._scan_progress.setVisible(False)

        self._tbl.resizeRowsToContents()
        # Vid minsta osäkerhet om leverantör/mall: fråga
        # användaren direkt i stället för att gissa.
        self._ask_uncertain_rows(new_rows)
        # Kunde fakturan inte matchas mot någon mall alls öppnas
        # mallskapandet direkt för den — användaren ska inte
        # behöva leta fram rätt knapp själv.
        if not cancelled:
            self._open_template_for_unmatched(new_rows)
        ok = sum(
            1 for r in new_rows
            if not r.get("missing") and not r.get("_scan_error")
        )
        registered = sum(
            not any(current is row for current in self._rows)
            for row in new_rows
        )
        if cancelled:
            summary = tr("scan.cancelled", done=len(new_rows), total=total)
        else:
            summary = (
                f"{len(new_rows)} fil(er) tolkade — {ok} kompletta, "
                f"{len(new_rows) - ok} behöver kompletteras"
            )
        if registered:
            summary += " · " + tr("scan.auto_registered", n=registered)
        if error_files:
            summary += " · " + tr(
                "scan.file_error_count", n=len(error_files)
            )
        if self._pending_scan_queue and not cancelled:
            summary += " · " + tr(
                "scan.batch_queued",
                n=len(self._pending_scan_queue),
                next_n=SCAN_REFILL_BATCH_SIZE,
            )
        self._lbl_status.setText(summary)
        # Hård port (användarkrav): nästa batch på max 10 läses in
        # först när användaren matchat och markerat alla rader klara
        # och flyttat dem — aldrig automatiskt efter auto-registrering.
        self._update_next_batch_button()

    @staticmethod
    def _scan_error_row(
        path: Path, *, status: str, method: str,
    ) -> dict:
        """Synlig, ej registrerbar tabellrad för fil-/tolkningsfel."""
        return {
            "file": path.name or str(path),
            "supplier": "", "invoice_number": "", "date": "",
            "due_date": "", "ocr": "", "total_amount": 0.0,
            "missing": ["belopp", "fakturanummer", "leverantör"],
            "status": status, "method": method,
            "_path": str(path), "_text": "", "_scan_error": True,
        }

    def _scan_pasted(self) -> None:
        """Tolkar inklistrad fakturatext (fallback utan OCR)."""
        import sys

        sys.path.insert(0, str(Path(__file__).parent.parent / "plugins"))
        import scan_import as si

        text = self._txt_paste.toPlainText().strip()
        if not text:
            QMessageBox.information(
                self, tr("scan.dialog_title"), tr("scan.need_pasted_text")
            )
            return

        suppliers = self._suppliers()
        templates = self._get_templates()
        learning = self._get_match_learning()
        parsed = si.parse_invoice_text(
            text, suppliers, templates=templates,
            match_learning=learning,
        )
        parsed = si.require_template_confirmation(
            parsed, templates, learning, suppliers
        )
        parsed["file"] = tr("scan.pasted_file")
        parsed["_path"] = ""
        parsed["method"] = tr("scan.pasted_method")
        parsed["_text"] = text[:30_000]
        parsed["status"] = (
            "redo" if not parsed["missing"]
            else "saknas: " + ", ".join(parsed["missing"])
        )
        self._rows.append(parsed)
        self._refresh_table()
        self._ask_uncertain_rows([parsed])
        log.info(
            "SCAN_IMPORT (inklistrad): belopp=%s fakturanr=%s",
            parsed["total_amount"], parsed["invoice_number"] or "-",
        )
        if not any(current is parsed for current in self._rows):
            self._lbl_status.setText(tr(
                "scan.manual_match_registered",
                file=parsed.get("file", tr("scan.pasted_file")),
                supplier=parsed.get("supplier", ""),
            ))
        else:
            self._lbl_status.setText(tr("scan.pasted_done"))

    # ══════════════════════════════════════════════════════════════════
    #  TABELL
    # ══════════════════════════════════════════════════════════════════

    @staticmethod
    def _row_match_state(row: dict) -> str:
        """Radens matchningssäkerhet: "uncertain" / "secure" / "".

        Osäker leverantörs-/mallmatchning (appen har frågat eller
        ska fråga användaren) → "uncertain" (röd rad). En rad med
        säkert identifierad leverantör eller mall → "secure"
        (grön rad). Ingen träff alls (okänt format, tom rad)
        → "" — neutral rad, ingen färg gissas fram.
        """
        if not isinstance(row, dict):
            return ""
        if row.get("match_uncertain"):
            return "uncertain"
        if str(row.get("supplier", "") or "").strip() or str(
            row.get("template", "") or ""
        ).strip():
            return "secure"
        return ""

    @staticmethod
    def _sort_key_oldest_first(row: dict) -> tuple[str, str, str]:
        """Sorteringsnyckel för «äldsta först»: fakturadatum (äldst
        först), sedan förfallodatum, sedan filnamn. Tomt datum sorteras
        sist så att okända datum inte träder över de äldsta."""
        date = str(row.get("date", "") or "").strip()
        due = str(row.get("due_date", "") or "").strip()
        fname = str(row.get("file", "") or "").strip().lower()
        return (date or "9999-99-99", due or "9999-99-99", fname)

    def _refresh_table(self) -> None:
        self._populating_table = True
        self._tbl.blockSignals(True)
        try:
            # Användarkrav: läs in de äldsta fakturorna först —
            # tabellen sorteras äldsta först (fakturadatum) så att
            # användaren arbetar från det äldsta och framåt.
            self._rows.sort(key=self._sort_key_oldest_first)
            self._tbl.setRowCount(len(self._rows))
            for r, row in enumerate(self._rows):
                self._fill_table_row(r, row)
            self._update_sum()
            self._tbl.resizeRowsToContents()
        finally:
            self._tbl.blockSignals(False)
            self._populating_table = False
        self._update_preview_panel(reset_page=False)
        self._update_next_batch_button()

    def _append_table_rows(self, rows: list[dict]) -> None:
        """Ritar bara de NYA raderna — en stor inläsning får aldrig
        rita om hela tabellen för varje omgång."""
        if not rows:
            return
        self._populating_table = True
        self._tbl.blockSignals(True)
        try:
            start = max(0, self._tbl.rowCount())
            self._tbl.setRowCount(start + len(rows))
            for offset, row in enumerate(rows):
                self._fill_table_row(start + offset, row)
            self._update_sum()
        finally:
            self._tbl.blockSignals(False)
            self._populating_table = False

    def _fill_table_row(self, r: int, row: dict) -> None:
        was_pop = bool(getattr(self, "_populating_table", False))
        was_blocked = self._tbl.signalsBlocked()
        self._populating_table = True
        self._tbl.blockSignals(True)
        try:
            for c, (_lbl, key, _w, align) in enumerate(COLUMNS):
                if key == "_marked":
                    # Kryskolumn: en checkbox med row._marked-status.
                    item = QTableWidgetItem()
                    item.setFlags(
                        Qt.ItemFlag.ItemIsEnabled
                        | Qt.ItemFlag.ItemIsUserCheckable
                    )
                    item.setCheckState(
                        Qt.CheckState.Checked
                        if row.get("_marked")
                        else Qt.CheckState.Unchecked
                    )
                    item.setTextAlignment(
                        align | Qt.AlignmentFlag.AlignVCenter
                    )
                    item.setToolTip(
                        tr("scan.mark_tip")
                    )
                    self._tbl.setItem(r, c, item)
                    continue
                if key == "total_amount":
                    text = _fmt_amount(row.get(key, 0.0))
                elif key == "status":
                    text = self._display_status(row)
                else:
                    text = str(row.get(key, "") or "")
                item = QTableWidgetItem(text)
                item.setTextAlignment(
                    align | Qt.AlignmentFlag.AlignVCenter
                )
                if key in {"file", "method", "status"}:
                    item.setFlags(
                        item.flags() & ~Qt.ItemFlag.ItemIsEditable
                    )
                if key in {
                    "invoice_number", "date", "due_date", "ocr",
                    "total_amount",
                }:
                    set_item_font(item, make_tabular_font(12))
                if key == "status":
                    detail = str(row.get("error_detail", "") or "")
                    item.setToolTip(
                        (detail + "\n\n" if detail else "") + text
                    )
                    if self._extraction_review_state(row) == "review":
                        item.setForeground(QColor("#ef6c00"))
                    else:
                        item.setForeground(
                            QApplication.palette().link()
                        )
                self._tbl.setItem(r, c, item)
            # Hela raden färgas efter matchningssäkerhet:
            # OSÄKER matchning = röd rad, SÄKER = grön rad.
            # Rader utan någon träff alls lämnas neutrala.
            _state = self._row_match_state(row)
            if _state:
                _pair = (
                    ROW_BG_MATCH_UNCERTAIN if _state == "uncertain"
                    else ROW_BG_MATCH_SECURE
                )
                _bg = QColor(_pair[0] if self._dark else _pair[1])
                _fg_pair = (
                    ROW_FG_MATCH_UNCERTAIN if _state == "uncertain"
                    else ROW_FG_MATCH_SECURE
                )
                _fg = QColor(_fg_pair[0] if self._dark else _fg_pair[1])
                _tip = (
                    tr("scan.match_uncertain_status")
                    if _state == "uncertain"
                    else tr("scan.match_secure_tip")
                )
                _status_col = next(
                    (i for i, column in enumerate(COLUMNS)
                     if column[1] == "status"),
                    -1,
                )
                for _c in range(len(COLUMNS)):
                    _cell = self._tbl.item(r, _c)
                    if _cell is not None:
                        _cell.setBackground(_bg)
                        # Explicit textfärg parad med radbakgrunden —
                        # raden ska gå att läsa även omarkerad, i
                        # båda temana (aldrig palettens textfärg).
                        _cell.setForeground(_fg)
                        if _c == _status_col and _cell.toolTip():
                            _cell.setToolTip(
                                _tip + "\n\n" + _cell.toolTip()
                            )
                        else:
                            _cell.setToolTip(_tip)
                        if (
                            _c == _status_col
                            and self._extraction_review_state(row) == "review"
                        ):
                            _cell.setForeground(QColor(
                                "#ffd166" if self._dark else "#9a3412"
                            ))
        finally:
            self._tbl.blockSignals(was_blocked)
            self._populating_table = was_pop

    def _learn_from_row_edit(
        self, row: dict, before: dict, *, source: str = "import_edit"
    ) -> dict[str, Any]:
        """Lär från redigerad automatchning/rad i Import-vyn."""
        try:
            si = _scan_module()
            learn_fn = getattr(si, "learn_from_edited_auto_match", None)
            if not callable(learn_fn):
                return {"changed": False}
            old_sup = str(
                (before.get("supplier_match") or {}).get("supplier")
                or before.get("supplier") or ""
            ).strip()
            new_sup = str(row.get("supplier") or "").strip()
            if not new_sup and not old_sup:
                return {"changed": False}
            res = learn_fn(
                self._get_templates(),
                self._get_match_learning(),
                old_sup,
                before,
                row,
                text=str(row.get("_text", "") or ""),
                path=str(row.get("_path", "") or ""),
                suppliers=self._suppliers(),
                templates_path=self._templates_file(),
                learning_path=self._learning_file(),
                source=source,
                pages=self._row_pages(row),
            )
            if res.get("changed"):
                self._refresh_templates_btn()
                row["_match_learning_recorded"] = True
            return res
        except Exception as exc:
            log.warning("learn from edited row: %s", exc)
            return {"changed": False}

    def _on_table_item_changed(self, item: QTableWidgetItem) -> None:
        """Direkt redigering i tabellcell synkar raden och lär appen."""
        if getattr(self, "_populating_table", False) or item is None:
            return
        r = item.row()
        c = item.column()
        if not (0 <= r < len(self._rows)) or not (0 <= c < len(COLUMNS)):
            return
        key = COLUMNS[c][1]
        if key == "_marked":
            # Kryssändring: synka radens _marked-flagg direkt.
            row = self._rows[r]
            row["_marked"] = bool(
                item.checkState() == Qt.CheckState.Checked
            )
            self._update_marked_status()
            return
        if key in {"file", "method", "status"}:
            return
        row = self._rows[r]
        raw_txt = item.text().strip()
        before = copy.deepcopy(row)
        if key == "total_amount":
            cleaned = (
                raw_txt.replace("\xa0", "")
                .replace(" ", "")
                .replace("kr", "")
                .replace("SEK", "")
                .replace(",", ".")
            )
            try:
                new_val: Any = round(float(cleaned or 0.0), 2)
            except ValueError:
                self._fill_table_row(r, row)
                return
            if abs(float(row.get(key) or 0.0) - new_val) <= 0.005:
                return
        else:
            new_val = raw_txt
            if str(row.get(key, "") or "").strip() == new_val:
                return

        row[key] = new_val
        row["_user_edited"] = True
        if key == "supplier":
            row["supplier_match"] = {
                "status": "matched" if new_val else "none",
                "supplier": new_val,
                "reason": "user_choice",
                "uncertain": False,
            }
            for ukey in (
                "match_uncertain", "match_candidates",
                "match_reason", "match_kind",
            ):
                row.pop(ukey, None)
            if new_val:
                self._apply_template_to_row(
                    row, str(row.get("_text", "") or "")
                )

        self._refresh_payment_details(
            row, text=str(row.get("_text", "") or ""),
            supplier_name=str(row.get("supplier", "") or ""),
        )
        self._recalc_missing(row)
        row["status"] = self._compute_status(
            row, bool(row.get("_text") or row.get("_path"))
        )
        res = self._learn_from_row_edit(
            row, before, source="import_table_edit"
        )
        self._fill_table_row(r, row)
        self._update_sum()
        if res.get("changed"):
            msg = tr("scan.auto_edit_learned", file=row.get("file", ""))
            if res.get("counter_reset"):
                msg += " · " + tr(
                    "scan.match_correction_reset",
                    supplier=before.get("supplier", ""),
                    n=5,
                )
            if res.get("auto_logo_saved"):
                msg += " · " + tr(
                    "scan.learned_logo_saved",
                    supplier=row.get("supplier", ""),
                )
            if (
                res.get("template_action")
                or res.get("counter_reset")
                or res.get("replaced_variants")
                or res.get("unconfirmed_variants")
                or res.get("auto_logo_saved")
            ):
                rescan_note = self._rescan_everything_after_learning(
                    exclude=row
                )
                if rescan_note:
                    msg += " · " + rescan_note
            self._lbl_status.setText(msg)

    @staticmethod
    def _ocr_check_bad(row: dict) -> bool:
        """True om radens OCR-nummer har fel kontrollsiffra (Luhn)."""
        try:
            from ui.invoices_helpers import ocr_luhn_status
        except Exception:
            try:
                from invoices_helpers import ocr_luhn_status
            except Exception:
                return False
        try:
            return ocr_luhn_status(row.get("ocr", "")) == "bad_check"
        except Exception:
            return False

    @staticmethod
    def _check_warnings(row: dict) -> list[str]:
        """Kontrollvarningar (räkning/datum) för statuscellen.

        Tolkningen bifogar math_check/date_check på varje rad;
        avvikelserna visas — värdena ändras aldrig av dem.
        """
        warns: list[str] = []
        mc = row.get("math_check") or {}
        if isinstance(mc, dict) and mc.get("status") == "mismatch":
            warns.append(tr("scan.math_warn"))
        dc = row.get("date_check") or {}
        keys = {
            "due_before_date": "scan.date_due_before",
            "term_long": "scan.date_term_long",
            "date_future": "scan.date_future",
        }
        if isinstance(dc, dict):
            for prob in dc.get("problems") or []:
                key = keys.get(str(prob))
                if key:
                    warns.append(tr(key))
        payment_warnings = row.get("payment_details_warning") or []
        if payment_warnings:
            field_keys = {
                "bg": "scan.payment_field_bg",
                "pg": "scan.payment_field_pg",
                "iban": "scan.payment_field_iban",
            }
            fields = ", ".join(dict.fromkeys(
                tr(field_keys.get(str(item.get("field", "")),
                                  "scan.payment_field_other"))
                for item in payment_warnings if isinstance(item, dict)
            ))
            warns.append(tr(
                "scan.payment_details_warning_short", fields=fields
            ))
        return warns

    @staticmethod
    def _extraction_review_state(row: dict) -> str:
        """Mechanical review state, never a probability of correctness."""
        if not isinstance(row, dict):
            return ""
        raw = str(row.get("status", "") or "")
        method = str(row.get("method", "") or "")
        has_result = bool(
            raw or row.get("total_amount") or row.get("invoice_number")
            or row.get("supplier") or method
        )
        if not has_result:
            return ""
        if (
            row.get("_scan_error") or row.get("missing")
            or row.get("ocr_warning")
            or "ocr-saknas" in method or "ocr-fel" in method
            or raw in {
                "scan_error", "scan_invalid", "ingen text hittad",
            }
            or ScanImportView._ocr_check_bad(row)
            or ScanImportView._check_warnings(row)
        ):
            return "review"
        return "checked"

    @staticmethod
    def _display_status(row: dict) -> str:
        """Statuscell på aktuellt språk (internt värde är svenska)."""
        raw = str(row.get("status", "") or "")
        if row.get("_skip"):
            return tr("scan.skipped_status")
        if raw == "redo" and row.get("template"):
            text = tr("scan.template_used")
        elif raw == "redo":
            text = tr("scan.ready")
        elif raw.startswith("saknas:"):
            text = tr(
                "scan.missing",
                fields=tr_missing(list(row.get("missing") or [])),
            )
        elif raw == "ingen text hittad":
            method = str(row.get("method", "") or "")
            if "ocr-saknas" in method:
                text = tr("scan.ocr_unavailable_status")
            elif "ocr-fel" in method:
                text = tr("scan.ocr_failed_status")
            else:
                text = tr("scan.no_text")
        elif raw == "scan_error":
            text = tr("scan.file_read_error")
        elif raw == "scan_invalid":
            text = tr("scan.file_invalid")
        else:
            text = raw
        method = str(row.get("method", "") or "")
        if raw.startswith("saknas:") and "ocr-saknas" in method:
            text += "  ·  " + tr("scan.ocr_unavailable_short")
        elif raw.startswith("saknas:") and "ocr-fel" in method:
            text += "  ·  " + tr("scan.ocr_failed_short")
        elif raw != "ingen text hittad" and "ocr-saknas" in method:
            # En digital flersidig PDF kan ha komplett text på en sida
            # men sakna OCR på en skannad sida; varna även om övriga
            # fält råkar se kompletta ut.
            text += "  ·  " + tr("scan.ocr_unavailable_short")
        elif raw != "ingen text hittad" and "ocr-fel" in method:
            text += "  ·  " + tr("scan.ocr_failed_short")
        template_match = row.get("template_match", {}) or {}
        try:
            confirmed_templates = int(
                template_match.get("confirmed", 0) or 0
            ) if isinstance(template_match, dict) else 0
        except (TypeError, ValueError):
            confirmed_templates = 0
        if row.get("template") and confirmed_templates:
            text += "  ·  " + tr(
                "scan.template_confirmation_count",
                n=confirmed_templates,
            )
        if row.get("_possible_duplicate"):
            text += "  ·  " + tr("scan.possible_dup_status")
        if row.get("match_uncertain"):
            text += "  ·  " + tr("scan.match_uncertain_status")
        # Flersidiga fakturor syns direkt: totalen står ofta på
        # sista sidan, så 2+ sidor är viktig granskningsinfo.
        _cached_pages = row.get("_page_count")
        if _cached_pages is not None:
            _pages = int(_cached_pages or 0)
        else:
            _path_str = str(row.get("_path", "") or "")
            _pages = 0
            if _path_str:
                try:
                    _st = Path(_path_str).stat()
                    _ck = (_path_str, int(_st.st_size), int(_st.st_mtime_ns))
                except OSError:
                    _ck = None
                if _ck is not None and _ck in _PAGE_COUNT_CACHE:
                    _pages = _PAGE_COUNT_CACHE[_ck]
                else:
                    try:
                        _pages = _scan_module().page_image_count(_path_str)
                    except Exception:
                        _pages = 0
                    if _ck is not None:
                        if len(_PAGE_COUNT_CACHE) > 2000:
                            _PAGE_COUNT_CACHE.clear()
                        _PAGE_COUNT_CACHE[_ck] = _pages
        if _pages >= 2:
            text += "  ·  " + tr("scan.pages_status", n=_pages)
        # Dålig kontrollsiffra syns direkt i listan — fångas här
        # i stället för först vid betalning hos banken.
        if ScanImportView._ocr_check_bad(row):
            text += "  ·  " + tr("scan.ocr_warn")
        # Räkne-/datumavvikelser likaså: hellre en flagga i
        # listan än ett felbelopp i summan.
        warns = ScanImportView._check_warnings(row)
        if warns:
            text += "  ·  " + " · ".join(warns)
        review_state = ScanImportView._extraction_review_state(row)
        if review_state == "review":
            text += "  ·  " + tr("scan.extraction_review")
        elif review_state == "checked":
            text += "  ·  " + tr("scan.extraction_checks_passed")
        return text

    def _update_sum(self) -> None:
        total = sum(float(r.get("total_amount", 0.0)) for r in self._rows)
        self._lbl_sum.setText(
            tr("scan.sum", n=len(self._rows), amount=_fmt_amount(total))
        )

    def _selected_rows(self) -> list[int]:
        idxs = sorted({i.row() for i in self._tbl.selectedIndexes()})
        if not idxs and self._tbl.currentRow() >= 0:
            idxs = [self._tbl.currentRow()]
        return [i for i in idxs if 0 <= i < len(self._rows)]

    def _marked_rows(self) -> list[int]:
        """Rader kryssmarkerade i kryskolumnen (kolumn 0).

        Användarkrav: markera fakturor med kryssmarkering för att
        ställa om en bunt till faktura — de kryssmarkerade raderna är
        de som «Skapa fakturor» registrar (i ordningen äldsta först).
        Rader markerade för att SKIPPAS (`_skip`) exkluderas: de
        registreras aldrig, även om krysset blir till av misstag."""
        return [
            i for i, row in enumerate(self._rows)
            if row.get("_marked") and not row.get("_skip")
        ]

    def _update_marked_status(self) -> None:
        """Status om hur många rader som är kryssmarkerade."""
        n = sum(1 for row in self._rows if row.get("_marked"))
        if n:
            self._lbl_status.setText(tr(
                "scan.marked_status", n=n,
                total=len(self._rows),
            ))
        else:
            # Avbryt inte statusen om det redan är en scan-sammanfattning
            # — bara titla om när markering ändras.
            if getattr(self, "_marked_active", False):
                self._lbl_status.setText(tr(
                    "scan.marked_none", total=len(self._rows),
                ))
        self._marked_active = bool(n)

    def _table_context_menu(self, pos) -> None:
        """Högerklick i granskningstabellen: markera klar/flytta eller hantera raden."""
        item = self._tbl.itemAt(pos)
        clicked_row: int | None = None
        if item is not None and item.row() >= 0:
            clicked_row = item.row()
            self._tbl.selectRow(clicked_row)
        has_sel = clicked_row is not None or bool(self._selected_rows())
        menu = QMenu(self)
        act_move = menu.addAction(
            tr("scan.mark_ready_move"),
            lambda _checked=False, r=clicked_row:
                self._mark_ready_and_move_selected(row_index=r),
        )
        bind_icon(act_move, "check", size=14)
        if act_move is not None:
            act_move.setEnabled(has_sel and bool(self._rows))
            act_move.setShortcut(QKeySequence("Ctrl+Return"))
            act_move.setToolTip(tr("scan.mark_ready_move_tip"))
        act_dlg = menu.addAction(
            tr("scan.open_dialog"), self._open_row_dialog
        )
        bind_icon(act_dlg, "edit", size=14)
        if act_dlg is not None:
            act_dlg.setEnabled(has_sel and bool(self._rows))
        menu.addSeparator()
        act_orig = menu.addAction(
            tr("scan.open_original"), self._open_original_row
        )
        bind_icon(act_orig, "folder", size=14)
        act_fold = menu.addAction(
            tr("scan.open_row_folder"), self._open_folder_row
        )
        bind_icon(act_fold, "folder", size=14)
        act_reveal = menu.addAction(
            tr("scan.reveal_row_file"), self._reveal_row_file
        )
        bind_icon(act_reveal, "search", size=14)
        act_print = menu.addAction(tr("scan.print"), self._print_row)
        bind_icon(act_print, "invoices", size=14)
        act_match = menu.addAction(
            tr("scan.manual_match"), self._manual_match_row
        )
        bind_icon(act_match, "puzzle", size=14)
        act_tmpl = menu.addAction(
            tr("scan.template_btn"), self._open_template_dialog
        )
        bind_icon(act_tmpl, "mark", size=14)
        act_rescan = menu.addAction(
            tr("scan.rescan_all_action"), self._rescan_all_now
        )
        bind_icon(act_rescan, "refresh", size=14)
        menu.addSeparator()
        act_del = menu.addAction(tr("scan.remove_row"), self._remove_row)
        bind_icon(act_del, "delete", size=14)
        menu.exec(self._tbl.viewport().mapToGlobal(pos))

    def _refresh_invoices_view_only(self) -> None:
        """Uppdaterar Fakturor-vyn och statusraden utan att byta flik."""
        host = self.window()
        if host is self:
            return
        try:
            invoices_view = getattr(host, "_invoices_view", None)
            refresh = getattr(invoices_view, "refresh", None)
            if callable(refresh):
                refresh()
            update_bar = getattr(host, "_update_att_betala_bar", None)
            if callable(update_bar):
                update_bar()
        except Exception as exc:
            log.debug("refresh invoices after single move: %s", exc)

    def _mark_ready_and_move_selected(
        self, *_args: Any, row_index: int | None = None
    ) -> bool:
        """Markerar ENDAST den valda fakturaraden som klar och flyttar den
        till Fakturor-fliken (utan att röra andra rader i tabellen)."""
        if row_index is not None and 0 <= int(row_index) < len(self._rows):
            idx = int(row_index)
        else:
            idxs = self._selected_rows()
            if not idxs:
                self._lbl_status.setText(tr("scan.mark_ready_select_one"))
                return False
            cur = self._tbl.currentRow()
            idx = cur if cur in idxs else idxs[0]

        if not (0 <= idx < len(self._rows)):
            self._lbl_status.setText(tr("scan.mark_ready_select_one"))
            return False

        row = self._rows[idx]
        if row.get("_scan_error"):
            QMessageBox.warning(
                self,
                tr("scan.file_read_error_title"),
                tr(
                    "scan.error_rows_unreadable",
                    files=f"• {row.get('file', '')}",
                ),
            )
            return False

        if row.get("match_uncertain"):
            if not self._ask_user_for_match(row):
                self._refresh_table()
                return False

        self._recalc_missing(row)
        if row.get("missing") or not self._supplier_exists(
            row.get("supplier", "")
        ):
            self._tbl.selectRow(idx)
            self._open_row_dialog()
            return False

        if row.get("ocr_warning"):
            answer = QMessageBox.question(
                self,
                tr("scan.ocr_review_title"),
                tr(
                    "scan.ocr_review_body",
                    files=f"• {row.get('file', '')}",
                ),
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False

        self._refresh_payment_details(
            row, text=str(row.get("_text", "") or ""), source=row
        )
        if (
            row.get("payment_details_warning")
            and row.get("_payment_warning_confirmed")
            != self._payment_warning_key(row)
        ):
            if not self._confirm_payment_warnings([row]):
                return False

        dup_hits = self._possible_duplicates_for_rows([idx])
        if dup_hits:
            comparison = self._possible_duplicate_comparison(dup_hits)
            answer = QMessageBox.question(
                self,
                tr("scan.possible_dup_title"),
                tr("scan.possible_dup_body", lines=comparison),
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                self._lbl_status.setText(
                    tr("scan.possible_dup_skipped", n=1)
                )
                return False

        prev_in_create = bool(getattr(self, "_in_create_invoices", False))
        self._in_create_invoices = True
        try:
            row["match_uncertain"] = False
            row["status"] = "redo"
            data = self._invoice_data_from_row(row)
            if not self._save_invoice(data, source=row.get("file", "")):
                return False

            learned_note = ""
            if not getattr(self, "_automatic_registering", False):
                learned_note = self._record_confirmed_template_row(row)

            self._unpark_row(row)
            file_name = str(row.get("file", "") or "")
            supplier_name = str(row.get("supplier", "") or "")
            self._rows.pop(idx)
            self._refresh_table()

            reread_note = ""
            if learned_note:
                reread_note = self._rescan_everything_after_learning()

            msg = tr(
                "scan.mark_ready_moved",
                file=file_name,
                supplier=supplier_name,
            )
            notes = [n for n in (learned_note, reread_note) if n]
            if notes:
                msg += "  ·  " + "  ·  ".join(notes)
            self._lbl_status.setText(msg)

            host = self.window()
            if host is not self and hasattr(host, "set_status"):
                try:
                    host.set_status(msg, 6000)
                except Exception:
                    pass
            self._refresh_invoices_view_only()
            # Hård port: nästa batch hämtas via "Hämta nästa 10" —
            # aldrig automatiskt vid enkelradsimport.
            self._update_next_batch_button()
            return True
        finally:
            self._in_create_invoices = prev_in_create

    def _reveal_path(self, path: str) -> None:
        """Öppnar filens mapp med FILEN MARKERAD (beskod 36).

        Windows: explorer /select, · macOS: open -R · övriga:
        mappen öppnas (markering saknar standard väga).
        """
        import subprocess
        import sys

        p = Path(path)
        try:
            if sys.platform.startswith("win") and p.is_file():
                subprocess.Popen(["explorer", "/select,", str(p)])
                return
            if sys.platform == "darwin" and p.exists():
                subprocess.Popen(["open", "-R", str(p)])
                return
            from PySide6.QtGui import QDesktopServices, QUrl

            target = p.parent if p.is_file() else p
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
        except Exception as exc:
            log.warning("reveal path %s: %s", path, exc)

    def _row_path_or_status(self) -> tuple[str, bool]:
        """Vald rads originalfil (eller tom sträng + status satt)."""
        idxs = self._selected_rows()
        if not idxs:
            self._lbl_status.setText(tr("scan.select_row"))
            return "", False
        row = self._rows[idxs[0]]
        path = str(row.get("_path", "") or "").strip()
        name = str(row.get("file", "") or "") or Path(path).name
        if not path or not Path(path).exists():
            self._lbl_status.setText(
                tr("scan.open_missing", file=name)
            )
            return "", False
        return path, True

    def _open_folder_row(self) -> None:
        """(beskod 36/50) Öppnar vald importfakturas MAPP i filhanteraren.

        Samma robusta kedja som knappen (beskod 47): os.startfile
        (Windows, native) → openUrl → explorer/open/xdg-open →
        varning. openUrl kan stranda tyst mot mappar på Windows —
        därför aldrig enbart openUrl, och fönstret lyfts fram före
        varje dialog (appen är alltid minimerad).
        """
        path, ok = self._row_path_or_status()
        if not ok:
            return
        self._open_import_folder()

    def _reveal_row_file(self) -> None:
        """(beskod 36) Markera filen i mappen (Explorer-välj)."""
        path, ok = self._row_path_or_status()
        if not ok:
            return
        self._reveal_path(path)
        self._lbl_status.setText(
            tr("scan.reveal_done", file=Path(path).name)
        )

    def _open_original_row(self) -> None:
        """Öppnar markerad rads originalfaktura i systemets visare.

        Samma original som Skriv ut använder — för parkerade
        filer är det filen i den bevakade mappen, orörd. Finns
        filen inte kvar (eller ingen visare svarar) sägs det i
        statusraden i stället för att något gissas fram.
        """
        idxs = self._selected_rows()
        if not idxs:
            self._lbl_status.setText(tr("scan.select_row"))
            return
        row = self._rows[idxs[0]]
        path = str(row.get("_path", "") or "")
        name = str(row.get("file", "") or "") or Path(path).name
        if not path or not Path(path).exists():
            self._lbl_status.setText(
                tr("scan.open_missing", file=name)
            )
            return
        try:
            ok = QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        except Exception as exc:
            log.warning("open original: %s", exc)
            ok = False
        if ok:
            self._lbl_status.setText(tr("scan.opened", file=name))
            log.info("SCAN_OPEN: %s öppnad i systemets visare", name)
        else:
            self._lbl_status.setText(
                tr("scan.open_failed", file=name)
            )

    def _print_row(self) -> None:
        """Skriver ut markerad rads originalfaktura.

        Raderna i granskningen bär originalets sökväg — för
        parkerade filer ur bevakade mappar är det filen i den
        bevakade mappen, orörd. Alla sidor skrivs ut via
        systemets skrivardialog; finns filen inte kvar sägs
        det i statusraden i stället för att gissa.
        """
        idxs = self._selected_rows()
        if not idxs:
            self._lbl_status.setText(tr("scan.select_row"))
            return
        row = self._rows[idxs[0]]
        path = str(row.get("_path", "") or "")
        name = str(row.get("file", "") or "") or Path(path).name
        if not path or not Path(path).exists():
            self._lbl_status.setText(
                tr("scan.print_missing", file=name)
            )
            return
        if QPrinter is None or QPrintDialog is None:
            self._lbl_status.setText(
                tr(
                    "scan.print_failed",
                    error=tr("scan.print_no_qt"),
                )
            )
            return
        try:
            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
            dlg = QPrintDialog(printer, self)
            if not dlg.exec():
                return
            n = print_invoice_document(path, printer)
            if n:
                self._lbl_status.setText(
                    tr("scan.printed", file=name, n=n)
                )
                log.info(
                    "SCAN_PRINT: %s utskriven (%d sida/sidor)",
                    name, n,
                )
            else:
                self._lbl_status.setText(
                    tr(
                        "scan.print_failed",
                        error=tr("scan.print_no_pages"),
                    )
                )
        except Exception as exc:
            log.warning("print row: %s", exc)
            self._lbl_status.setText(
                tr("scan.print_failed", error=str(exc))
            )

    def _remove_row(self) -> None:
        for i in reversed(self._selected_rows()):
            # En parkerad fil användaren tar bort ur tabellen är
            # avgjord — lämna ingen zombiepost i parkeringen.
            self._unpark_row(self._rows[i])
            self._rows.pop(i)
        self._refresh_table()
        # Raderad rad är hanterad — påfyllnad allt eftersom (≤ 10).
        self._top_up_scan_batch()

    # ══════════════════════════════════════════════════════════════════
    #  RÄTTA I FAKTURADIALOGEN
    # ══════════════════════════════════════════════════════════════════

    def _open_row_dialog(self, *_args: Any) -> None:
        """
        Öppnar den vanliga fakturadialogen förifylld med tolkade
        värden — användaren rättar och godkänner; fakturan registreras
        av dialogen (samma väg som manuell registrering).
        """
        idxs = self._selected_rows()
        if not idxs:
            QMessageBox.information(
                self, tr("scan.dialog_title"), tr("scan.mark_ready_needed")
            )
            return
        row = self._rows[idxs[0]]
        if row.get("_scan_error"):
            self._lbl_status.setText(tr("scan.file_read_error"))
            return
        try:
            from ui.invoices_helpers import InvoiceDialog

            sup_names = [s.get("name", "") for s in self._suppliers()]
            dlg = InvoiceDialog(
                parent=self,
                supplier_name=row.get("supplier", "") or "",
                supplier_names=sup_names,
                app_core=self._app,
            )
            if row.get("total_amount"):
                dlg.f_total.setValue(float(row["total_amount"]))
            if row.get("invoice_number"):
                dlg.f_inv_nr.setText(str(row["invoice_number"]))
            if row.get("ocr"):
                dlg.f_ocr.setText(str(row["ocr"]))
            dialog_default_date = dlg.f_date.date().toString("yyyy-MM-dd")
            source_invoice_date = str(row.get("date") or "").strip()
            if source_invoice_date:
                from PySide6.QtCore import QDate

                qd = QDate.fromString(
                    source_invoice_date[:10], "yyyy-MM-dd"
                )
                if qd.isValid():
                    dlg.f_date.setDate(qd)
                    dialog_default_date = qd.toString("yyyy-MM-dd")
            if row.get("due_date"):
                from PySide6.QtCore import QDate

                qd = QDate.fromString(str(row["due_date"]), "yyyy-MM-dd")
                if qd.isValid():
                    dlg.f_due_date.setDate(qd)

            if dlg.exec() == QDialogAccepted:
                data = dlg.get_data()
                source_date_valid = False
                try:
                    datetime.date.fromisoformat(source_invoice_date[:10])
                    source_date_valid = True
                except (TypeError, ValueError):
                    pass
                if (
                    not source_date_valid
                    and str(data.get("date") or "").strip()
                    == dialog_default_date
                ):
                    # The dialog's date field defaults to today. If the
                    # scanned invoice had no usable date and the user left
                    # that default untouched, do not mistake it for the
                    # invoice date: _save_invoice must ask for an archive year.
                    data["date"] = ""
                payment_row = dict(row)
                payment_supplier = str(
                    data.get("supplier", "") or row.get("supplier", "")
                ).strip()
                self._refresh_payment_details(
                    payment_row,
                    text=str(row.get("_text", "") or ""),
                    supplier_name=payment_supplier,
                    source=row,
                )
                if not self._confirm_payment_warnings([payment_row]):
                    return
                if row.get("_path"):
                    # Spara källsökvägen här. _save_invoice årsarkiverar
                    # endast efter att importen är bekräftad och håller
                    # registrets attachment-sökväg synkad med filen.
                    data["attachment"] = str(row["_path"])
                if self._save_invoice(
                    data, source=row.get("file", "")
                ):
                    before_row = copy.deepcopy(row)
                    training_row = dict(row)
                    training_row.update(data)
                    edit_res = self._learn_from_row_edit(
                        training_row, before_row, source="import_row_dialog"
                    )
                    learned_note = ""
                    if not edit_res.get("changed"):
                        learned_note = self._record_confirmed_template_row(
                            training_row
                        )
                        if learned_note:
                            row["_match_learning_recorded"] = True
                    else:
                        row["_match_learning_recorded"] = True
                    self._unpark_row(row)
                    self._rows.pop(idxs[0])
                    self._refresh_table()
                    if learned_note or edit_res.get("changed"):
                        # En granskad rad sparad från dialogen är en
                        # manuell bekräftelse: pröva om resten också.
                        self._rescan_everything_after_learning()
                    # Hård port: dialogbekräftelse av EN rad öppnar
                    # inte porten — "Hämta nästa 10" styr.
                    self._update_next_batch_button()
                    # Ingen automatisk flikväxling (användarkrav):
                    # användaren arbetar vidare i Import tills batchen
                    # är hel (10) — bara Fakturors data uppdateras.
                    self._refresh_invoices_view_only()
                    # Påfyllnad allt eftersom (≤ 10 i vyn).
                    self._top_up_scan_batch()
        except Exception as exc:
            log.error("SCAN_OPEN_DIALOG: %s", exc, exc_info=True)
            QMessageBox.warning(
                self,
                tr("scan.dialog_title"),
                tr("scan.open_dialog_failed", error=exc),
            )

    # ══════════════════════════════════════════════════════════════════
    #  SKAPA FAKTUROR
    # ══════════════════════════════════════════════════════════════════

    def _registry_invoices(self) -> list[dict]:
        """Hela registret (även arkiverade/betalda) för
        dubblettkollen — en exporterad faktura är fortfarande
        en dubblett. Tyst [] om kärnan inte kan svara."""
        app = self._app
        if app is None:
            return []
        try:
            if hasattr(app, "get_invoices"):
                return list(app.get_invoices() or [])
            invoices = getattr(app, "invoices", None)
            if invoices is not None and hasattr(invoices, "all"):
                return list(invoices.all() or [])
        except Exception as exc:
            log.debug("registry invoices for dup check: %s", exc)
        return []

    def _possible_duplicates_for_rows(
        self, idxs: list[int]
    ) -> list[tuple[int, dict]]:
        """[(radindex, träff)] för möjliga dubbletter bland de
        valda raderna — mot registret OCH mot varandra (samma
        faktura två gånger i samma inläsning). Bara varning:
        här registreras eller tas ingenting bort."""
        try:
            try:
                from ui.invoices_helpers import find_possible_duplicate
            except Exception:
                from invoices_helpers import (  # type: ignore
                    find_possible_duplicate,
                )
        except Exception:
            return []
        registry = self._registry_invoices()
        hits: list[tuple[int, dict]] = []
        earlier: list[dict] = []
        for i in idxs:
            row = self._rows[i]
            hit = find_possible_duplicate(registry, row)
            if hit is None:
                hit = find_possible_duplicate(earlier, row)
            if hit is not None:
                hits.append((i, hit))
            earlier.append(row)
        return hits

    def _possible_duplicate_comparison(self, hits: list[tuple[int, dict]]) -> str:
        """Rich-text two-column comparison before importing possible duplicates."""
        fields = (
            ("supplier", "scan.possible_dup_field_supplier"),
            ("invoice_number", "scan.possible_dup_field_number"),
            ("date", "scan.possible_dup_field_date"),
            ("due_date", "scan.possible_dup_field_due"),
            ("total_amount", "scan.possible_dup_field_amount"),
            ("ocr", "scan.possible_dup_field_ocr"),
            ("status", "scan.possible_dup_field_status"),
            ("file", "scan.possible_dup_field_file"),
        )
        blocks: list[str] = []
        for pair_no, (row_index, hit) in enumerate(hits[:8], start=1):
            incoming = self._rows[row_index]
            existing = hit.get("invoice", {}) or {}
            if not isinstance(existing, dict):
                existing = {}
            existing_label = tr(
                "scan.possible_dup_existing"
                if existing.get("id") else "scan.possible_dup_earlier"
            )
            header = (
                "<tr><th></th><th>{}</th><th>{}</th></tr>".format(
                    html.escape(tr("scan.possible_dup_imported")),
                    html.escape(existing_label),
                )
            )
            rows_html = [header]
            for key, label_key in fields:
                left = self._duplicate_compare_value(incoming, key)
                right = self._duplicate_compare_value(existing, key)
                rows_html.append(
                    "<tr><th>{}</th><td>{}</td><td>{}</td></tr>".format(
                        html.escape(tr(label_key)),
                        html.escape(left), html.escape(right),
                    )
                )
            reason = html.escape(str(hit.get("reason", "") or ""))
            blocks.append(
                "<p><b>{} · {}</b></p>"
                "<table border='1' cellpadding='4' cellspacing='0' "
                "style='border-collapse:collapse;width:100%;'>"
                "{}</table>".format(pair_no, reason, "".join(rows_html))
            )
        if len(hits) > 8:
            blocks.append(
                "<p>{}</p>".format(html.escape(tr(
                    "scan.possible_dup_more", n=len(hits) - 8
                )))
            )
        return "<br/>".join(blocks)

    @staticmethod
    def _duplicate_compare_value(row: dict, key: str) -> str:
        if key == "total_amount":
            try:
                amount = float(row.get(key) or 0)
            except (TypeError, ValueError):
                amount = 0.0
            currency = str(row.get("currency", "SEK") or "SEK")
            sign = "−" if amount < 0 else ""
            return f"{sign}{_fmt_amount(abs(amount)) or '0,00'} {currency}"
        if key == "file":
            path = str(row.get("_path", "") or "")
            return str(row.get("file", "") or (Path(path).name if path else "—"))
        value = str(row.get(key, "") or "").strip()
        return value or "—"

    def _show_invoices_tab(self) -> None:
        """Uppdaterar och visar Fakturor efter lyckad import."""
        host = self.window()
        if host is self:
            return
        try:
            invoices_view = getattr(host, "_invoices_view", None)
            refresh = getattr(invoices_view, "refresh", None)
            if callable(refresh):
                refresh()
            goto_tab = getattr(host, "_goto_tab", None)
            tab_title = getattr(host, "_tab_title", None)
            if callable(goto_tab) and callable(tab_title):
                # MainWindow._goto_tab visar även en dold flik innan
                # den byter vy.
                goto_tab("invoices", tab_title("invoices"))
        except Exception as exc:
            log.debug("show invoices after import: %s", exc)

    def _create_invoices(self) -> None:
        """Registrerar kryssmarkerade rader som fakturor (belopp → summan).

        Användarkrav: markera fakturor med kryssmarkering i import-
        tabellen för att ställa om en bunt till faktura — «Skapa
        fakturor» registrar de KRYSSMARKERADE raderna (äldsta först),
        i fallback den regulara radvalet."""
        idxs = self._marked_rows() or self._selected_rows()
        if not idxs:
            QMessageBox.information(
                self, tr("scan.dialog_title"), tr("scan.no_rows_selected")
            )
            return
        prev_in_create = bool(getattr(self, "_in_create_invoices", False))
        self._in_create_invoices = True
        try:
            self._create_invoices_inner(idxs)
        finally:
            self._in_create_invoices = prev_in_create

    def _create_invoices_inner(self, idxs: list[int]) -> None:

        # Rader markerade för att SKIPPAS registreras aldrig — ta bort
        # dem direkt så ingen väg (Godkänna/Skapa) kan registrera dem.
        idxs = [i for i in idxs if not self._rows[i].get("_skip")]
        if not idxs:
            return

        error_rows = {
            i for i in idxs if self._rows[i].get("_scan_error")
        }
        if error_rows:
            QMessageBox.warning(
                self, tr("scan.file_read_error_title"),
                tr(
                    "scan.error_rows_unreadable",
                    files="\n".join(
                        f"• {self._rows[i].get('file', '')}"
                        for i in sorted(error_rows)
                    ),
                ),
            )
            idxs = [i for i in idxs if i not in error_rows]
        ocr_rows = {
            i for i in idxs if self._rows[i].get("ocr_warning")
        }
        if ocr_rows:
            answer = QMessageBox.question(
                self, tr("scan.ocr_review_title"),
                tr(
                    "scan.ocr_review_body",
                    files="\n".join(
                        f"• {self._rows[i].get('file', '')}"
                        for i in sorted(ocr_rows)
                    ),
                ),
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                idxs = [i for i in idxs if i not in ocr_rows]
        if not idxs:
            return

        # En rad med osäker leverantörs-/mallmatchning får aldrig
        # registreras på en gissning — fråga först, och avbryter
        # användaren registreras den inte alls. (beskod 81) MARKERADE
        # osäkra rader hanteras i bulk: sparade mallar först (besked
        # 23), därefter EN leverantörsfråga för SAMTLIGA i stället
        # för en dialog per rad.
        unresolved, bulk_learning_notes = (
            self._resolve_uncertain_before_create(idxs)
        )
        if unresolved:
            self._refresh_table()
            QMessageBox.warning(
                self, tr("scan.match_ask_title"),
                tr(
                    "scan.match_unresolved",
                    files="\n".join(
                        f"• {self._rows[i].get('file', '')}"
                        for i in sorted(unresolved)
                    ),
                ),
            )

        ready = [
            i for i in idxs
            if i not in unresolved and not self._rows[i]["missing"]
        ]
        not_ready = [
            i for i in idxs
            if i not in unresolved and self._rows[i]["missing"]
        ]
        if not_ready:
            QMessageBox.warning(
                self,
                tr("scan.dialog_title"),
                tr(
                    "scan.not_ready_body",
                    rows="\n".join(
                        f"• {self._rows[i]['file']}: "
                        f"{tr_missing(self._rows[i]['missing'])}"
                        for i in not_ready
                    ),
                ),
            )
        for i in ready:
            row = self._rows[i]
            self._refresh_payment_details(
                row, text=str(row.get("_text", "") or ""), source=row
            )
        pending_payment = {
            i for i in ready
            if self._rows[i].get("payment_details_warning")
            and self._rows[i].get("_payment_warning_confirmed")
            != self._payment_warning_key(self._rows[i])
        }
        if pending_payment and not self._confirm_payment_warnings(
            [self._rows[i] for i in sorted(pending_payment)]
        ):
            ready = [i for i in ready if i not in pending_payment]
        if not ready:
            return

        # Möjliga dubbletter: varna FÖRE registrering och låt
        # användaren avgöra. Nej = raderna lämnas kvar orörda;
        # inget tas någonsin bort automatiskt.
        skip_idxs: set[int] = set()
        dup_hits = self._possible_duplicates_for_rows(ready)
        if dup_hits:
            comparison = self._possible_duplicate_comparison(dup_hits)
            answer = QMessageBox.question(
                self, tr("scan.possible_dup_title"),
                tr("scan.possible_dup_body", lines=comparison),
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                skip_idxs = {i for i, _hit in dup_hits}
                self._lbl_status.setText(tr(
                    "scan.possible_dup_skipped", n=len(skip_idxs)
                ))

        created = 0
        template_learning_notes: list[str] = list(bulk_learning_notes)
        template_confirmation_recorded = False
        for i in sorted(ready, reverse=True):
            if i in skip_idxs:
                continue
            row = self._rows[i]
            if not self._supplier_exists(row.get("supplier", "")):
                QMessageBox.warning(
                    self,
                    tr("scan.unknown_supplier_title"),
                    tr(
                        "scan.unknown_supplier_body",
                        name=row.get("supplier")
                        or tr("scan.unknown_supplier"),
                    ),
                )
                continue
            # Registreringen använder filens källsökväg; _save_invoice
            # flyttar bara en bekräftat registrerad fil till <år>/.
            data = self._invoice_data_from_row(row)
            if self._save_invoice(data, source=row.get("file", "")):
                created += 1
                if not getattr(self, "_automatic_registering", False):
                    learned_note = self._record_confirmed_template_row(row)
                    if learned_note:
                        template_learning_notes.append(learned_note)
                        template_confirmation_recorded = True
                # Registrerad = avgjord: den parkerade posten
                # (om raden kom från parkeringen) tas bort.
                self._unpark_row(row)
                # (beskod 78) Markera även INNEHÅLLET som bearbetat i
                # bevakningen: originalet ligger kvar på sin plats
                # (beskod 45) och skulle annars vid varje omprov av
                # parkerade filer tolkas om — och parkeras/frågas på
                # nytt trots att fakturan nu finns i registret.
                _digest = str(
                    row.get("_parked_hash", "")
                    or row.get("_hash", "") or ""
                )
                _watch = getattr(self, "_watch", None)
                if _digest and _watch is not None:
                    try:
                        _watch.mark_registered(
                            _digest,
                            path=str(row.get("_path", "") or ""),
                            invoice_number=str(
                                row.get("invoice_number", "") or ""
                            ),
                        )
                    except Exception as exc:
                        log.debug("mark registered: %s", exc)
                self._rows.pop(i)

        self._refresh_table()
        reread_note = ""
        if template_confirmation_recorded:
            # En granskad och registrerad rad är också en manuell
            # matchning: pröva om resten direkt, mapparna i bakgrunden.
            reread_note = self._rescan_everything_after_learning()
        if created:
            status = tr("scan.created_status", n=created)
            learning_notes = template_learning_notes[:]
            if reread_note:
                learning_notes.append(reread_note)
            if learning_notes:
                status += "  ·  " + "  ·  ".join(learning_notes)
            self._lbl_status.setText(status)
            QMessageBox.information(
                self,
                tr("scan.created_title"),
                tr("scan.created_body", n=created, extra=""),
            )
            # Porten är nu uppfylld: användaren har matchat och
            # markerat raderna klara och skapat fakturor — påfyllnad
            # allt eftersom, vyn hålls ≤ 10 (tak).
            self._top_up_scan_batch()
            # Flikväxling bara när en hel batch (10 fakturor) bunts
            # ihop (användarkrav); annars stanna i Import — men
            # håll Fakturors data uppdaterad.
            if created >= SCAN_REFILL_BATCH_SIZE:
                self._show_invoices_tab()
            else:
                self._refresh_invoices_view_only()

    def _invoice_data_from_row(
        self, row: dict, attachment: str | None = None
    ) -> dict:
        """Rad → fakturadata (samma fält som manuell registrering)."""
        return {
            "supplier": str(row.get("supplier", "")),
            "invoice_number": str(row.get("invoice_number", "")),
            "ocr": str(row.get("ocr", "")),
            "date": str(row.get("date", "") or "").strip(),
            "due_date": str(row.get("due_date", "")),
            "payment_date": "",
            "total_amount": round(
                float(row.get("total_amount", 0.0)), 2
            ),
            "vat_amount": 0.0,
            "amount_ex_vat": round(
                float(row.get("total_amount", 0.0)), 2
            ),
            "vat_percent": 0,
            "currency": "SEK",
            "status": "Obetald",
            "category": "",
            "reference": "",
            "note": (
                f"{tr('scan.imported_note', file=row.get('file', ''))}"
                f" ({row.get('method', '')})"
            ),
            "attachment": (
                row.get("_path", "") if attachment is None else attachment
            ),
        }

    def _supplier_exists(self, name: str) -> bool:
        target = str(name or "").strip().lower()
        if not target:
            return False
        return any(
            str(s.get("name", "")).strip().lower() == target
            for s in self._suppliers()
        )

    def _save_invoice(
        self, data: dict, source: str = "", silent: bool = False
    ) -> bool:
        """Spara först. Originalet flyttas ALDRIG vid registrering
        (beskod 45): obetalda original ligger kvar osorterade i
        importmappen; betalda årssorteras till Arkiv/<år>/ i
        importmappens rot först vid Betald-markering eller export
        (app._sort_paid_original). silent=True (auto-import) döljer
        felmeddelanden.
        """
        try:
            if self._app is None:
                if not silent:
                    QMessageBox.warning(
                        self, tr("scan.dialog_title"), tr("scan.core_missing")
                    )
                return False

            original_attachment = str(
                data.get("attachment") or source or ""
            ).strip()
            if original_attachment and not data.get("attachment"):
                data["attachment"] = original_attachment
            # (beskod 65, användarbeslut) MATCHAD faktura (mall-
            # träff eller manuellt val, leverantör + datum kända)
            # årsarkiveras DIREKT vid registrering/matchning:
            # <leverantörens importmapp>/<år>/ (utan egen mapp
            # stannar originalet löst, beskod 68). Obestämda (ingen
            # leverantör/datum) ligger kvar lösa i importmappen
            # (beskod 45) tills matchningen ger dem ett hem.
            # Datumhygien: aldrig spara sunkig OCR-text som datum.
            archive_date = str(
                data.get("date") or data.get("invoice_date") or ""
            ).strip()
            if archive_date:
                try:
                    parsed_date = datetime.date.fromisoformat(
                        archive_date[:10]
                    )
                    if not 1900 <= parsed_date.year <= 9999:
                        raise ValueError("invoice year out of range")
                except (TypeError, ValueError):
                    if data.get("date"):
                        data["date"] = ""

            # Registration is the commit point: the original file is
            # never moved here — only the store save decides success.
            rec = self._app.add_invoice(data)
            # (beskod 65) matchad + daterad → årsarkiveras NU, inte
            # först vid klarmarkering. Misslyckad flytt stoppar
            # aldrig registreringen (originalet stannar löst).
            try:
                self._app.sort_matched_original(
                    str(
                        rec.get("id", "?")
                        if isinstance(rec, dict) else "?"
                    ),
                    rec if isinstance(rec, dict) else {},
                )
            except Exception as sort_exc:
                log.warning(
                    "SCAN_CREATE årsarkivering: %s", sort_exc
                )
            log.info(
                "SCAN_CREATE: faktura skapad från %s → id=%s nummer=%s "
                "belopp=%s",
                source or "(dialog)",
                rec.get("id", "?") if isinstance(rec, dict) else "?",
                rec.get("invoice_number", "?")
                if isinstance(rec, dict) else "?",
                rec.get("total_amount") if isinstance(rec, dict) else None,
            )
            return True
        except Exception as exc:
            log.error("SCAN_CREATE misslyckades: %s", exc, exc_info=True)
            if not silent:
                QMessageBox.warning(
                    self,
                    tr("scan.dialog_title"),
                    tr("scan.save_failed", error=exc),
                )
            return False

    # ══════════════════════════════════════════════════════════════════
    #  TEMA
    # ══════════════════════════════════════════════════════════════════

    def apply_theme(self, theme: dict) -> None:
        """Anpassar detaljer, muted-etiketter och ikoner efter aktivt tema."""
        t = dict(theme or {})
        self._current_theme = t
        try:
            try:
                from ui.invoices_helpers import is_dark_theme
            except ImportError:
                from invoices_helpers import is_dark_theme  # type: ignore
            self._dark = is_dark_theme(t)
        except Exception:
            pass
        muted = t.get(
            "text_muted",
            t.get("muted", "#9eb2c9" if self._dark else "#4f5b69"),
        )
        muted_css = f"color:{muted};background:transparent;font-weight:500;"
        for lbl_name in (
            "_info_label", "_lbl_watch_info", "_lbl_files",
            "_lbl_status", "_footer", "_lbl_preview_file",
            "_lbl_preview_page", "_lbl_zoom_pct",
        ):
            lbl = getattr(self, lbl_name, None)
            if lbl is not None:
                lbl.setStyleSheet(muted_css)
        if hasattr(self, "_preview_empty"):
            self._preview_empty.setStyleSheet(
                f"color:{muted};background:transparent;padding:16px;"
            )
        if hasattr(self, "_preview_panel"):
            panel_bg = t.get(
                "card_bg", "#131c27" if self._dark else "#ffffff"
            )
            border_c = t.get(
                "border", "#263649" if self._dark else "#d6cec0"
            )
            self._preview_panel.setStyleSheet(
                f"QFrame#ScanPreviewPanel{{background-color:{panel_bg};"
                f"border:1px solid {border_c};border-radius:10px;}}"
            )
        if hasattr(self, "_preview_image"):
            canvas_bg = t.get(
                "bg_tertiary", "#11161d" if self._dark else "#e7e1d6"
            )
            self._preview_image.set_theme_colors(canvas_bg, muted)
        if hasattr(self, "_lbl_log"):
            self._lbl_log.setStyleSheet(
                f"color:{muted};background:transparent;font-size:11px;"
            )
        refresh_bound_icons(t)
        # Radfärgerna (röd osäker / grön säker) följer temat —
        # rita om tabellen så färgerna byter mörkt/ljust direkt.
        try:
            if hasattr(self, "_tbl"):
                self._refresh_table()
        except Exception:
            pass


#: importeras sent för att undvika cirkulär import vid modulladdning
try:
    from PySide6.QtWidgets import QDialog

    QDialogAccepted = QDialog.DialogCode.Accepted
except Exception:  # pragma: no cover
    QDialogAccepted = 1
