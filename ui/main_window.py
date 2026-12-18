from __future__ import annotations

"""
Fakturabunten — Main Window
===================================
Fil    : Fakturabunten_/ui/main_window.py
Författare : Fakturabunten
År     : Dynamiskt (auto)

Huvudfönster — hanterar:
• Flikar, meny, toolbar, statusfält
• System Tray (alltid minimerad vid start, göm vid kryss)
• 4 teman: Mörkt / Ljust / Auto / System
• Tydliga dropdown-pilar som anpassas efter tema
• Autostart med OS via kryssruta i Inställningar-menyn
• Stäng OCH minimera till tray via kryssrutor i Inställningar-menyn
  (aktivitetsfältets ikon syns bara när fönstret är öppet)
• Visa/dölj flikar (meny + högerklick på flik)
• Geometrisparning i JSON (debounced — skriver inte per pixel)
• Inladdning av InvoicesView och SuppliersView (builtins)
• Plugin fas-2-registrering
• Multi-OS: Windows / Linux / macOS
• Mushjul-scroll i alla flikar (QScrollArea-wrap)
• Betalningsdatum hanteras PER export-batch och nollställs efter export
  (publikt API: confirm_and_export_invoices)

Copyright © dynamiskt år Fakturabunten
"""

import datetime
import logging
import os
import platform
import subprocess
import sys
import traceback
from pathlib import Path
from typing import Any

from PySide6.QtWidgets import (
    QMainWindow, QWidget, QTabWidget, QVBoxLayout, QBoxLayout,
    QHBoxLayout, QLabel, QMenu, QSystemTrayIcon,
    QApplication, QToolBar, QToolButton, QStatusBar,
    QMessageBox, QScrollArea, QFrame, QPushButton, QDialog, QTextEdit, QGroupBox,
    QTableWidget, QTableWidgetItem, QKeySequenceEdit, QComboBox,
    QHeaderView, QAbstractItemView, QSizePolicy, QLineEdit,
    QCheckBox, QGridLayout, QSpinBox,
)
from PySide6.QtGui import (
    QActionGroup,
    QAction, QFont, QPalette, QColor, QCursor,
    QIcon, QPixmap, QPainter, QDesktopServices,
    QKeySequence, QShortcut,
)
from PySide6.QtCore import (
    Qt, QEvent, QTimer, QPoint, QSize, Signal, QUrl, QFileSystemWatcher,
)

# ═════════════════════════════════════════════════════════════════════
#  KONSTANTER
# ═════════════════════════════════════════════════════════════════════

COPYRIGHT_YEAR: int = datetime.date.today().year

BASE_DIR: Path = Path(__file__).parent.resolve()   # .../ui/
PROJECT_DIR: Path = BASE_DIR.parent                # .../Fakturabunten_/

APP_NAME: str = "Fakturabunten"
APP_VERSION: str = "1.0.0"

def _ui_font_family() -> str:
    """Appens typsnittsfamilj för det här OS:et (se ui/design.py)."""
    try:
        try:
            from ui.design import ui_font_family
        except ImportError:
            from design import ui_font_family  # type: ignore[no-redef]
        return ui_font_family()
    except Exception:
        return "Segoe UI"


def _ui_font_css_stack() -> str:
    """Full plattformstypsnittskedja för global QSS (se ui/design.py)."""
    try:
        try:
            from ui.design import ui_font_css_stack
        except ImportError:
            from design import ui_font_css_stack  # type: ignore[no-redef]
        return ui_font_css_stack()
    except Exception:
        return '"Segoe UI","SF Pro Display","Helvetica Neue",Arial,sans-serif'


FONT_FAMILY: str = _ui_font_family()

log = logging.getLogger("MainWindow")

try:
    from ui.icons import (
        bind_icon,
        icon_pixmap,
        install_clean_style,
        qss_indicator_urls,
        refresh_bound_icons,
        strip_visual_prefix,
        vector_icon,
    )
except ImportError:
    from icons import (  # type: ignore[no-redef]
        bind_icon,
        icon_pixmap,
        install_clean_style,
        qss_indicator_urls,
        refresh_bound_icons,
        strip_visual_prefix,
        vector_icon,
    )

try:
    from ui.typography import (
        FONT_SIZE_CHOICES,
        apply_font_size,
        make_tabular_font,
        normalize_font_size,
    )
except ImportError:
    from typography import (  # type: ignore[no-redef]
        FONT_SIZE_CHOICES,
        apply_font_size,
        make_tabular_font,
        normalize_font_size,
    )

# Språk (sv/en) + donationsdialog. Mjuka importer så att filen även
# fungerar fristående (python ui/main_window.py).
try:
    from ui.i18n import (
        tr, tr_list, set_language as _i18n_set_language,
        language as _i18n_language, LANGUAGE_NAMES as _LANGUAGE_NAMES,
    )
except Exception:  # pragma: no cover
    try:
        from i18n import (  # type: ignore
            tr, tr_list, set_language as _i18n_set_language,
            language as _i18n_language, LANGUAGE_NAMES as _LANGUAGE_NAMES,
        )
    except Exception:
        _LANGUAGE_NAMES = {"sv": "Svenska", "en": "English"}
        def tr(key: str, **_f: object) -> str:  # type: ignore
            return key
        def tr_list(key: str) -> list[str]:  # type: ignore
            return [key]
        def _i18n_set_language(lang: str) -> str:  # type: ignore
            return "sv"
        def _i18n_language() -> str:  # type: ignore
            return "sv"

try:
    from ui.donate import open_donate_dialog
except Exception:  # pragma: no cover
    try:
        from donate import open_donate_dialog  # type: ignore
    except Exception:
        def open_donate_dialog(parent=None) -> bool:  # type: ignore
            return False


def get_platform() -> str:
    """Returnerar 'windows' | 'macos' | 'linux'."""
    p = platform.system().lower()
    if p == "darwin":
        return "macos"
    if p == "windows":
        return "windows"
    return "linux"


CURRENT_PLATFORM: str = get_platform()

VALID_THEMES: tuple[str, ...] = ("dark", "light", "auto", "system")

#: Låsta donationsuppgifter — speglar LOCKED_DONATION / app.py.
try:
    from app import DONATE_SWISH, DONATE_PAYPAL, DONATE_BMC
except Exception:  # pragma: no cover
    # (beskod 67) personliga mottagare borttagna — okonfigurerat
    DONATE_SWISH = ""
    DONATE_PAYPAL = ""
    DONATE_BMC = ""

# ═════════════════════════════════════════════════════════════════════
#  SYS.PATH
# ═════════════════════════════════════════════════════════════════════


def _ensure_paths() -> None:
    """Säkerställer att projekt- och ui-mappen finns i sys.path."""
    for _d in (str(PROJECT_DIR), str(BASE_DIR)):
        if _d not in sys.path:
            sys.path.insert(0, _d)


_ensure_paths()

# ═════════════════════════════════════════════════════════════════════
#  TEMAN  (exakt 4: dark / light / auto / system)
# ═════════════════════════════════════════════════════════════════════

THEMES: dict[str, dict] = {
    "dark": {
        "name": "dark", "label": "🌙  Mörkt",
        "bg": "#0c1218", "bg_secondary": "#131c27",
        "bg_tertiary": "#1a2634",
        "text": "#e2eaf4", "text_strong": "#ffffff",
        "text_muted": "#9eb2c9", "text_disabled": "#96a8bd",
        "accent": "#3d8bfd", "accent_hover": "#5ea0ff",
        "button_bg": "#1a2634", "button_text": "#f4f7fb",
        "button_hover": "#253447",
        "tab_bg": "#131c27", "tab_selected": "#1f5aa6",
        "tab_text": "#c9d8e8", "tab_text_selected": "#ffffff",
        "border": "#263649", "header_bg": "#162d49",
        "row_alt": "#162231", "row_normal": "#0f1720",
        "card_bg": "#131c27", "status_bar": "#0f1720",
        "status_text": "#d5deea",
        "input_bg": "#0f1720", "input_border": "#304358",
        "scrollbar_bg": "#0c1218", "scrollbar_handle": "#34465a",
        "menu_bg": "#131c27", "menu_text": "#e2eaf4",
        "menu_hover": "#1f5aa6",
        "tooltip_bg": "#1c2836", "tooltip_text": "#f4f7fb",
        "success": "#3ecf8e", "warning": "#e3b341",
        "error": "#f07178", "info": "#3d8bfd",
        "gold": "#e8b030", "gold_bg": "#282214",
        "toolbar_bg": "#101822", "toolbar_border": "#c9a227",
        "tray_icon_color": "#e8b030",
    },
    "light": {
        "name": "light", "label": "☀️  Ljust",
        "bg": "#f4f1ea", "bg_secondary": "#ffffff",
        "bg_tertiary": "#ebe4d8",
        "text": "#252d38", "text_strong": "#0d1218",
        "text_muted": "#4f5b69", "text_disabled": "#66707d",
        "accent": "#0b5cab", "accent_hover": "#084a8a",
        "button_bg": "#ffffff", "button_text": "#1c2128",
        "button_hover": "#eef3f9",
        "tab_bg": "#e8e2d6", "tab_selected": "#0b5cab",
        "tab_text": "#35404d", "tab_text_selected": "#ffffff",
        "border": "#d6cec0", "header_bg": "#16335b",
        "row_alt": "#eef4fb", "row_normal": "#ffffff",
        "card_bg": "#ffffff", "status_bar": "#ffffff",
        "status_text": "#1c2128",
        "input_bg": "#ffffff", "input_border": "#c9c0b0",
        "scrollbar_bg": "#f4f1ea", "scrollbar_handle": "#c7beae",
        "menu_bg": "#ffffff", "menu_text": "#1c2128",
        "menu_hover": "#0b5cab",
        "tooltip_bg": "#1c2128", "tooltip_text": "#ffffff",
        "success": "#1a7f37", "warning": "#9a6700",
        "error": "#cf222e", "info": "#0b5cab",
        "gold": "#9a6310", "gold_bg": "#fdf6e4",
        "toolbar_bg": "#ffffff", "toolbar_border": "#c4a15a",
        "tray_icon_color": "#0b5cab",
    },
}


def _resolve_auto() -> str:
    """Auto-tema: ljust 07–20, annars mörkt."""
    h = datetime.datetime.now().hour
    return "light" if 7 <= h < 20 else "dark"


def _resolve_system() -> str:
    """
    System-tema: två metoder i prioriteingordning.

    1. QStyleHints.colorScheme() (Qt ≥ 6.5) — idén från PDF reader Pro
       SPEC v2.1 §2.5: läser operativsystemets FAKTISKA mörkt/ljust-läge.
    2. Fallback: systempalettens luminans (äldre Qt / alla plattformar).
    """
    inst = None
    try:
        inst = QApplication.instance()
    except Exception:
        inst = None

    if inst is not None:
        # Metod 1: QStyleHints (Qt 6.5+)
        try:
            hints = inst.styleHints()
            if hints is not None and hasattr(hints, "colorScheme"):
                scheme = hints.colorScheme()
                scheme_name = getattr(scheme, "name", str(scheme))
                if "Dark" in scheme_name:
                    return "dark"
                if "Light" in scheme_name:
                    return "light"
                # 'Unknown' → gå vidare till palett-metoden
        except Exception as exc:
            log.debug("QStyleHints.colorScheme ej tillgänglig: %s", exc)

        # Metod 2: palettens luminans
        try:
            bg = inst.palette().color(QPalette.ColorRole.Window)
            lum = (
                0.299 * bg.red()
                + 0.587 * bg.green()
                + 0.114 * bg.blue()
            )
            return "dark" if lum < 128 else "light"
        except Exception:
            pass
    return "dark"


def resolve_theme(name: str) -> dict:
    """
    Löser ett temanamn till en konkret tema-dict.

    'auto'   → tidbaserat (ljust 07–20)
    'system' → följer operativsystemets mörkt/ljust-läge

    Varje tema WCAG-valideras innan det returneras: textfärger som
    inte håller kontrastkravet (≥ 4.5:1) rättas automatiskt och en
    CONTRAST_ADJUST-rad loggas (ui/contrast.py).
    """
    if name == "auto":
        name = _resolve_auto()
    elif name == "system":
        name = _resolve_system()
    if name not in ("dark", "light"):
        name = "dark"

    theme = dict(THEMES[name])
    try:
        from ui.contrast import enforce_theme_contrast
        theme = enforce_theme_contrast(theme)
    except ImportError:
        try:
            from contrast import enforce_theme_contrast
            theme = enforce_theme_contrast(theme)
        except ImportError:
            pass
    return theme


# ═════════════════════════════════════════════════════════════════════
#  GLOBAL STYLESHEET
# ═════════════════════════════════════════════════════════════════════


def build_stylesheet(t: dict) -> str:
    """Bygger hela appens QSS från en tema-dict."""
    # Luminans i stället för en hårdkodad lista ljusa hexvärden
    # (listan kände inte igen ljustemat #f4f1ea → fel pilfärger).
    def _lum(hexcolor: str) -> float:
        h = str(hexcolor).lstrip("#")
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        try:
            r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
        except Exception:
            return 0.0
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    is_dark = _lum(t.get("bg", "#0c1218")) < 0.5
    grid = "#243447" if is_dark else "#e2dbd0"
    font_css = _ui_font_css_stack()
    urls = qss_indicator_urls(t.get("text_strong", "#1c2128"), "#ffffff")
    up_arrow_css = (
        f'image: url("{urls["chevron_up"]}"); width: 10px; height: 10px;'
        if urls.get("chevron_up")
        else f"width: 0; height: 0; border-left: 4px solid transparent; border-right: 4px solid transparent; border-bottom: 5px solid {t['text_strong']};"
    )
    down_arrow_css = (
        f'image: url("{urls["chevron_down"]}"); width: 12px; height: 12px;'
        if urls.get("chevron_down")
        else f"width: 0; height: 0; border-left: 5px solid transparent; border-right: 5px solid transparent; border-top: 6px solid {t['text_strong']};"
    )
    spin_down_arrow_css = (
        f'image: url("{urls["chevron_down"]}"); width: 10px; height: 10px;'
        if urls.get("chevron_down")
        else f"width: 0; height: 0; border-left: 4px solid transparent; border-right: 4px solid transparent; border-top: 5px solid {t['text_strong']};"
    )
    right_arrow_css = (
        f'QMenu::right-arrow {{ image: url("{urls["chevron_right"]}"); width: 10px; height: 10px; margin-right: 6px; }}'
        if urls.get("chevron_right") else ""
    )
    check_img_css = (
        f'image: url("{urls["check"]}");'
        if urls.get("check") else ""
    )
    muted_fg = t.get("text_muted", t["text"])

    return f"""
/* Fakturabunten – Global QSS
   © {COPYRIGHT_YEAR} Fakturabunten */

* {{
    font-family : {font_css};
    font-size   : 14px;
    outline     : none;
}}

QMainWindow, QDialog {{
    background-color : {t["bg"]};
    color            : {t["text_strong"]};
}}

QWidget {{
    background-color : {t["bg"]};
    color            : {t["text"]};
}}

QLabel {{
    color       : {t["text_strong"]};
    font-weight : 600;
    background  : transparent;
}}
QLabel[muted="true"] {{
    color       : {muted_fg};
    font-weight : 500;
}}

/* ── Scrollbars ─────────────────────────────────────────────── */

QScrollBar:vertical {{
    background    : {t["scrollbar_bg"]};
    width         : 10px;
    border-radius : 5px;
    margin        : 0;
    border        : none;
}}
QScrollBar::handle:vertical {{
    background    : {t["scrollbar_handle"]};
    min-height    : 30px;
    border-radius : 5px;
}}
QScrollBar::handle:vertical:hover {{ background: {t["accent"]}; }}
QScrollBar::add-line:vertical,
QScrollBar::sub-line:vertical {{ height: 0; background: none; }}
QScrollBar::add-page:vertical,
QScrollBar::sub-page:vertical {{ background: none; }}

QScrollBar:horizontal {{
    background    : {t["scrollbar_bg"]};
    height        : 10px;
    border-radius : 5px;
    margin        : 0;
    border        : none;
}}
QScrollBar::handle:horizontal {{
    background    : {t["scrollbar_handle"]};
    min-width     : 30px;
    border-radius : 5px;
}}
QScrollBar::handle:horizontal:hover {{ background: {t["accent"]}; }}
QScrollBar::add-line:horizontal,
QScrollBar::sub-line:horizontal {{ width: 0; background: none; }}
QScrollBar::add-page:horizontal,
QScrollBar::sub-page:horizontal {{ background: none; }}

/* ── Buttons ────────────────────────────────────────────────── */

QPushButton {{
    background-color : {t["button_bg"]};
    color            : {t["button_text"]};
    font-weight      : 600;
    font-size        : 13px;
    padding          : 7px 14px;
    border-radius    : 8px;
    border           : 1px solid {t["border"]};
    min-height       : 34px;
    min-width        : 0px;
}}
QPushButton:hover {{
    background-color : {t["button_hover"]};
    border-color     : {t["accent"]};
}}
QPushButton:focus {{
    border           : 2px solid {t["accent"]};
}}
QPushButton:pressed {{
    background-color : {t["accent"]};
    color            : #ffffff;
}}
QPushButton:disabled {{
    background-color : {t["bg_tertiary"]};
    color            : {t.get("text_disabled", muted_fg)};
    border-color     : {t["border"]};
}}
QPushButton[accent="true"] {{
    background-color : {t["accent"]};
    color            : #ffffff;
    border-color     : {t["accent"]};
    font-weight      : 700;
}}
QPushButton[accent="true"]:hover {{
    background-color : {t["accent_hover"]};
}}
QPushButton[accent="true"]:focus {{
    border           : 2px solid {t["text_strong"]};
}}
QPushButton#DonateButton,
QToolButton#DonateButton {{
    background-color : {t.get("gold", "#e8b030")};
    color            : {"#1c1400" if is_dark else "#ffffff"};
    border-color     : {t.get("gold", "#e8b030")};
    font-weight      : 700;
    border-radius    : 6px;
    padding          : 4px 10px;
    min-height       : 26px;
}}
QStatusBar QPushButton#DonateButton {{
    min-height       : 20px;
    padding          : 2px 10px;
    margin           : 1px 0px;
    font-size        : 12px;
    border-radius    : 6px;
}}
QPushButton#DonateButton:hover,
QToolButton#DonateButton:hover {{
    background-color : {t.get("gold_bg", "#f5d67a")};
    color            : {t["text_strong"]};
    border-color     : {t.get("gold", "#e8b030")};
}}
QPushButton#DonateButtonAlt {{
    background-color : {t.get("gold_bg", "#2a2416")};
    color            : {t.get("gold", "#e8b030")};
    border-color     : {t.get("gold", "#e8b030")};
    font-weight      : 700;
}}
QLabel#CountChip {{
    background-color : {t["tab_selected"]};
    color            : #ffffff;
    border-radius    : 11px;
    padding          : 3px 12px;
    font-weight      : 700;
}}
QFrame#DonateCard {{
    background-color : {t.get("gold_bg", t["card_bg"])};
    border           : 1px solid {t.get("gold", t["border"])};
    border-radius    : 12px;
}}
QLabel#DonateTitle {{ color: {t.get("gold", t["text_strong"])}; }}
QFrame#Card, QFrame#SupplierBar, QFrame#SummaryStrip {{
    background-color : {t["card_bg"]};
    border           : 1px solid {t["border"]};
    border-radius    : 12px;
}}
QPushButton[danger="true"] {{
    background-color : {t["error"]};
    color            : #ffffff;
    border-color     : {t["error"]};
    font-weight      : 700;
}}
QPushButton[success="true"] {{
    background-color : {t["success"]};
    color            : #ffffff;
    border-color     : {t["success"]};
    font-weight      : 700;
}}
QPushButton[info="true"] {{
    background-color : {t["info"]};
    color            : #ffffff;
    border-color     : {t["info"]};
    font-weight      : 700;
}}
QPushButton[accent="true"]:disabled,
QPushButton[success="true"]:disabled,
QPushButton[danger="true"]:disabled,
QPushButton[info="true"]:disabled {{
    background-color : {t["bg_tertiary"]};
    color            : {t.get("text_disabled", muted_fg)};
    border-color     : {t["border"]};
}}

/* ── Tabs ───────────────────────────────────────────────────── */

QTabWidget::pane {{
    border        : 1px solid {t["border"]};
    border-top    : 2px solid {t["tab_selected"]};
    background    : {t["bg_secondary"]};
    border-radius : 0 10px 10px 10px;
    top           : -1px;
}}
QTabBar {{ background: transparent; border: none; }}
QTabBar::tab {{
    background    : {t["tab_bg"]};
    color         : {t["tab_text"]};
    font-weight   : 600;
    font-size     : 15px;
    padding       : 8px 10px;
    margin-right  : 3px;
    border-radius : 9px 9px 0 0;
    border        : 1px solid {t["border"]};
    border-bottom : none;
    min-width     : 0px;
}}
QTabBar::tab:selected {{
    background   : {t["tab_selected"]};
    color        : {t["tab_text_selected"]};
    border-color : {t["tab_selected"]};
    font-weight  : 700;
}}
QTabBar::tab:hover:!selected {{
    background   : {t["button_hover"]};
    color        : {t["text_strong"]};
    border-color : {t["accent"]};
}}
QTabBar::scroller {{ width: 26px; }}

/* ── Tables ─────────────────────────────────────────────────── */

QTableWidget, QTableView, QTreeView, QListView, QListWidget {{
    background-color           : {t["row_normal"]};
    color                      : {t["text_strong"]};
    font-weight                : 500;
    font-size                  : 13px;
    gridline-color             : {grid};
    border                     : 1px solid {t["border"]};
    border-radius              : 8px;
    selection-background-color : {t["accent"]};
    selection-color            : #ffffff;
    alternate-background-color : {t["row_alt"]};
    outline                    : none;
}}
QTableWidget:focus, QTableView:focus, QListWidget:focus {{
    border : 2px solid {t["accent"]};
}}
QHeaderView::section {{
    background-color : {t["header_bg"]};
    color            : #ffffff;
    font-weight      : 700;
    font-size        : 12px;
    padding          : 8px 10px;
    border           : none;
    border-right     : 1px solid rgba(255, 255, 255, 0.18);
    border-bottom    : 1px solid {t["border"]};
}}
QTableWidget::item, QTableView::item {{
    padding : 7px 8px;
    color   : {t["text_strong"]};
}}
QTableWidget::item:selected, QTableView::item:selected {{
    background-color : {t["accent"]};
    color            : #ffffff;
}}

/* ── Text inputs ─────────────────────────────────────────────── */

QLineEdit, QTextEdit, QPlainTextEdit,
QSpinBox, QDoubleSpinBox, QDateEdit {{
    background-color : {t["input_bg"]};
    color            : {t["text_strong"]};
    font-weight      : 500;
    font-size        : 13px;
    border           : 1.5px solid {t["input_border"]};
    border-radius    : 7px;
    padding          : 5px 10px;
    min-height       : 32px;
}}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus,
QSpinBox:focus, QDoubleSpinBox:focus,
QDateEdit:focus {{ border: 2px solid {t["accent"]}; }}
QSpinBox, QDoubleSpinBox {{
    padding-right : 26px;
}}
QSpinBox::up-button, QDoubleSpinBox::up-button,
QDateEdit::up-button {{
    subcontrol-origin   : border;
    subcontrol-position : top right;
    width               : 22px;
    border-left         : 1px solid {t["border"]};
    border-top-right-radius : 6px;
    background          : {t["button_bg"]};
}}
QSpinBox::down-button, QDoubleSpinBox::down-button,
QDateEdit::down-button {{
    subcontrol-origin   : border;
    subcontrol-position : bottom right;
    width               : 22px;
    border-left         : 1px solid {t["border"]};
    border-top          : 1px solid {t["border"]};
    border-bottom-right-radius : 6px;
    background          : {t["button_bg"]};
}}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover,
QDateEdit::up-button:hover, QDateEdit::down-button:hover {{
    background          : {t["button_hover"]};
}}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow,
QDateEdit::up-arrow {{
    {up_arrow_css}
}}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow,
QDateEdit::down-arrow {{
    {spin_down_arrow_css}
}}

/* ── COMBOBOX ────────────────────────────────────────────────── */

QComboBox {{
    background-color : {t["input_bg"]};
    color            : {t["text_strong"]};
    font-weight      : 600;
    font-size        : 13px;
    border           : 1.5px solid {t["input_border"]};
    border-radius    : 7px;
    padding          : 4px 28px 4px 10px;
    min-height       : 32px;
}}
QComboBox:focus, QComboBox:on {{
    border : 2px solid {t["accent"]};
}}
QComboBox:hover {{ border-color: {t["accent"]}; }}
QComboBox::drop-down {{
    subcontrol-origin   : padding;
    subcontrol-position : right center;
    width               : 26px;
    border              : none;
    background          : transparent;
}}
QComboBox::down-arrow {{
    {down_arrow_css}
    margin-right  : 8px;
}}
QComboBox QAbstractItemView {{
    background-color           : {t["menu_bg"]};
    color                      : {t["text_strong"]};
    font-weight                : 600;
    font-size                  : 13px;
    selection-background-color : {t["accent"]};
    selection-color            : #ffffff;
    border                     : 1px solid {t["border"]};
    outline                    : none;
    padding                    : 4px;
}}
QComboBox QAbstractItemView::item {{
    padding    : 7px 12px;
    min-height : 26px;
    color      : {t["text_strong"]};
}}
QComboBox QAbstractItemView::item:hover,
QComboBox QAbstractItemView::item:selected {{
    background-color : {t["accent"]};
    color            : #ffffff;
}}

/* ── Menus ──────────────────────────────────────────────────── */

QMenuBar {{
    background-color : {t["bg_secondary"]};
    color            : {t["text_strong"]};
    font-weight      : 600;
    padding          : 2px 6px;
    border-bottom    : 1px solid {t["border"]};
}}
QMenuBar::item {{
    background    : transparent;
    padding       : 6px 12px;
    border-radius : 5px;
    color         : {t["text_strong"]};
    font-weight   : 600;
}}
QMenuBar::item:selected {{ background: {t["accent"]}; color: #ffffff; }}

QMenu {{
    background-color : {t["menu_bg"]};
    color            : {t["menu_text"]};
    font-weight      : 500;
    font-size        : 13px;
    border           : 1px solid {t["border"]};
    border-radius    : 8px;
    padding          : 4px;
}}
QMenu::item {{
    padding       : 6px 24px 6px 12px;
    border-radius : 5px;
    margin        : 1px 2px;
    color         : {t["menu_text"]};
}}
QMenu::item:selected {{
    background-color : {t["menu_hover"]};
    color            : #ffffff;
}}
{right_arrow_css}
QMenu::separator {{
    height     : 1px;
    background : {t["border"]};
    margin     : 4px 8px;
}}
QMenu::indicator {{ width: 16px; height: 16px; margin-left: 6px; }}
QMenu::indicator:checked {{
    background    : {t["accent"]};
    border        : 1px solid {t["accent"]};
    border-radius : 4px;
    {check_img_css}
}}
QMenu::indicator:unchecked {{
    background    : {t["input_bg"]};
    border        : 1.5px solid {t["border"]};
    border-radius : 4px;
}}

/* ── Toolbar ────────────────────────────────────────────────── */

QToolBar {{
    background-color : {t["toolbar_bg"]};
    border-bottom    : 1px solid {t["border"]};
    spacing          : 1px;
    padding          : 3px 4px;
}}
QToolBar QToolButton {{
    background-color : transparent;
    color            : {t["button_text"]};
    font-weight      : 600;
    font-size        : 12px;
    border-radius    : 6px;
    padding          : 4px 5px;
    border           : 1px solid transparent;
    min-height       : 28px;
}}
QToolBar QToolButton#DonateButton {{
    background-color : {t.get("gold", "#e8b030")};
    color            : {"#1c1400" if is_dark else "#ffffff"};
    border-color     : {t.get("gold", "#e8b030")};
    font-weight      : 700;
    padding          : 4px 10px;
}}
QToolBar QToolButton#qt_toolbar_ext_button {{
    background-color : {t["button_bg"]};
    border           : 1px solid {t["border"]};
    border-radius    : 6px;
    padding          : 4px 6px;
    margin           : 2px 3px;
}}
QToolBar QToolButton#qt_toolbar_ext_button:hover {{
    background-color : {t["button_hover"]};
    border-color     : {t["accent"]};
}}
QToolBar QToolButton#DonateButton:hover {{
    background-color : {t.get("gold_bg", "#f5d67a")};
    color            : {t["text_strong"]};
    border-color     : {t.get("gold", "#e8b030")};
}}
QToolBar QToolButton:hover {{
    background-color : {t["button_hover"]};
    border-color     : {t["accent"]};
    color            : {t["text_strong"]};
}}
QToolBar QToolButton:pressed {{
    background-color : {t["accent"]};
    color            : #ffffff;
}}
QToolBar::separator {{
    background : {t["border"]};
    width      : 1px;
    margin     : 4px 1px;
}}

/* ── Status bar ─────────────────────────────────────────────── */

QStatusBar {{
    background-color : {t["status_bar"]};
    color            : {t.get("status_text", t["text_strong"])};
    font-weight      : 600;
    font-size        : 12px;
    border-top       : 1px solid {t["border"]};
    padding          : 3px 10px;
    min-height       : 30px;
}}
QStatusBar::item {{ border: none; }}

/* ── Group box ──────────────────────────────────────────────── */

QGroupBox {{
    border        : 1px solid {t["border"]};
    border-radius : 10px;
    margin-top    : 14px;
    font-weight   : 700;
    color         : {t["text_strong"]};
    padding       : 14px 12px 10px 12px;
    background    : {t["bg_secondary"]};
}}
QGroupBox::title {{
    subcontrol-origin   : margin;
    subcontrol-position : top left;
    padding             : 1px 8px;
    left                : 12px;
    color               : {t["accent"]};
    background          : {t["bg_secondary"]};
    border-radius       : 4px;
}}

/* ── Checkboxes / Radio ─────────────────────────────────────── */

QCheckBox, QRadioButton {{
    color       : {t["text_strong"]};
    font-weight : 600;
    spacing     : 8px;
    background  : transparent;
}}
QCheckBox::indicator, QRadioButton::indicator {{
    width         : 18px;
    height        : 18px;
    border        : 1.5px solid {t["input_border"]};
    border-radius : 5px;
    background    : {t["input_bg"]};
}}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background   : {t["accent"]};
    border-color : {t["accent"]};
    {check_img_css}
}}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{
    border-color : {t["accent"]};
}}
QCheckBox::indicator:focus, QRadioButton::indicator:focus {{
    border : 2px solid {t["accent"]};
}}

/* ── Tooltips ───────────────────────────────────────────────── */

QToolTip {{
    background-color : {t["tooltip_bg"]};
    color            : {t["tooltip_text"]};
    border           : 1px solid {t["border"]};
    border-radius    : 5px;
    padding          : 5px 9px;
    font-weight      : 600;
    font-size        : 12px;
}}

/* ── Progress bar ───────────────────────────────────────────── */

QProgressBar {{
    background-color : {t["bg_secondary"]};
    border           : 1px solid {t["border"]};
    border-radius    : 5px;
    text-align       : center;
    color            : {t["text_strong"]};
    font-weight      : 700;
    min-height       : 18px;
}}
QProgressBar::chunk {{
    background-color : {t["accent"]};
    border-radius    : 5px;
}}

/* ── Misc ───────────────────────────────────────────────────── */

QSplitter::handle {{
    background : {t["border"]};
    width      : 2px;
    height     : 2px;
}}
QDialog {{
    background-color : {t["bg"]};
    border           : 1px solid {t["border"]};
    border-radius    : 10px;
}}
QDialogButtonBox QPushButton {{ min-width: 110px; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QFrame[frameShape="4"], QFrame[frameShape="5"] {{
    color: {t["border"]}; max-height: 1px;
}}

/* ── Calendar ───────────────────────────────────────────────── */

QCalendarWidget {{
    background-color : {t["bg"]};
    color            : {t["text_strong"]};
    border           : 1px solid {t["border"]};
    border-radius    : 8px;
}}
QCalendarWidget QToolButton {{
    background-color : {t["button_bg"]};
    color            : {t["button_text"]};
    font-weight      : 700;
    border-radius    : 4px;
    padding          : 4px 8px;
}}
QCalendarWidget QAbstractItemView {{
    background-color           : {t["bg_secondary"]};
    color                      : {t["text_strong"]};
    selection-background-color : {t["accent"]};
    selection-color            : #ffffff;
    font-weight                : 600;
}}

/* ── Beloppskort (fakturavyn) ───────────────────────────────── */

QFrame#MoneyCard, QFrame#MoneyCardCredit, QFrame#MoneyCardTotal {{
    border-radius : 12px;
    border        : 1px solid {t["border"]};
    background    : {t["card_bg"]};
}}
QFrame#MoneyCardTotal {{
    background : {t.get("gold_bg", t["card_bg"])};
    border     : 1px solid {t.get("gold", t["accent"])};
}}
QLabel#MoneyCaption {{
    color       : {t["text"]};
    font-size   : 11px;
    font-weight : 700;
    background  : transparent;
}}
"""


def apply_app_palette(theme: dict) -> None:
    """
    Sätter QPalette så tabelltext inte faller tillbaka till svart.

    Fusion ignorerar stylesheet-färgen på celler som har egen
    bakgrund och använder palettens Text i stället. Utan den här
    blir fakturarader svart text på mörk statusfärg.
    """
    inst = QApplication.instance()
    if inst is None or not theme:
        return
    text = QColor(theme.get("text_strong", "#f4f7fb"))
    muted = QColor(theme.get("text", "#d5deea"))
    pal = inst.palette()
    pal.setColor(QPalette.ColorRole.Window, QColor(theme.get("bg", "#0c1218")))
    pal.setColor(QPalette.ColorRole.WindowText, text)
    pal.setColor(
        QPalette.ColorRole.Base,
        QColor(theme.get("row_normal", theme.get("bg", "#0c1218"))),
    )
    pal.setColor(
        QPalette.ColorRole.AlternateBase,
        QColor(theme.get("row_alt", "#1c3044")),
    )
    pal.setColor(QPalette.ColorRole.Text, text)
    pal.setColor(
        QPalette.ColorRole.Button,
        QColor(theme.get("button_bg", "#1c2836")),
    )
    pal.setColor(
        QPalette.ColorRole.ButtonText,
        QColor(theme.get("button_text", "#f4f7fb")),
    )
    pal.setColor(
        QPalette.ColorRole.Highlight,
        QColor("#1f6feb"),
    )
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    pal.setColor(
        QPalette.ColorRole.ToolTipBase,
        QColor(theme.get("tooltip_bg", "#1c2836")),
    )
    pal.setColor(
        QPalette.ColorRole.ToolTipText,
        QColor(theme.get("tooltip_text", "#f4f7fb")),
    )
    pal.setColor(QPalette.ColorRole.PlaceholderText, muted)
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, muted)
    pal.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, muted
    )
    inst.setPalette(pal)


# ═════════════════════════════════════════════════════════════════════
#  UI-HJÄLPARE
# ═════════════════════════════════════════════════════════════════════


def _font(size: int = 11, bold: bool = False) -> QFont:
    """Typsnittsfabrik — konsekvent, skarp typografi i hela fönstret."""
    f = QFont(FONT_FAMILY, size)
    if bold:
        f.setBold(True)
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    try:
        from ui.design import crisp_hinting_preference

        f.setHintingPreference(crisp_hinting_preference())
    except Exception:
        f.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
    return f


def _setting_of(obj, key: str, default=None):
    """Läser en inställning från ett objekt som kanske saknar lagring.

    Tray-menyn byggs även i tester och av skalobjekt utan `_settings`;
    då gäller standardvärdet i stället för ett AttributeError.
    """
    settings = getattr(obj, "_settings", None)
    try:
        if settings is not None:
            return settings.get(key, default)
    except Exception:
        pass
    return default


def _load_app_icon() -> QIcon | None:
    """Använder den gemensamma flerupplösta appikonen."""
    try:
        from ui.design import load_app_icon
    except ImportError:
        from design import load_app_icon  # type: ignore[no-redef]
    return load_app_icon()


def _app_tray_icon(color: str = "#e8b030") -> QIcon:
    """Systemfältets ikon för det här OS:et.

    macOS maskar menylinjens ikoner och får därför den monokroma
    varianten av appikonen; Windows och Linux får den färgade. Saknas
    ikonfilerna ritas en enkel reserv (samma motiv) i stället för att
    systemfältet blir tomt.
    """
    try:
        try:
            from ui.design import tray_icon
        except ImportError:
            from design import tray_icon  # type: ignore[no-redef]
        icon = tray_icon()
        if icon is not None and not icon.isNull():
            return icon
    except Exception as exc:
        log.debug("tray icon: %s", exc)
    return _make_tray_icon(color)


def _make_tray_icon(color: str = "#e8b030") -> QIcon:
    """Fallback om ikonfil saknas: tre kvitton som summeras till en guldrad."""
    size = 64
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#0e3444"))
    p.drawRoundedRect(1, 1, 62, 62, 14, 14)
    p.setBrush(QColor("#f7f3ec"))
    p.drawRoundedRect(14, 12, 36, 8, 3, 3)
    p.drawRoundedRect(18, 24, 28, 8, 3, 3)
    p.drawRoundedRect(22, 36, 20, 8, 3, 3)
    p.setBrush(QColor(color))
    p.drawRoundedRect(10, 48, 44, 10, 3, 3)
    p.end()
    return QIcon(pix)


def ensure_window_on_screen(window: QWidget) -> bool:
    """
    Flyttar tillbaka *window* om det ligger utanför alla skärmar.

    Bakgrund: Qt kan anse ett fönster vara synligt (``isVisible()``)
    trots att det fysiskt ligger på en skärm som kopplats bort
    (dockningsstation, DisplayPort-skärm i vila m.m.). Då blir
    ``show()``/``activateWindow()`` verkningslösa — tray-klick
    loggas och fönstret "aktiveras", men användaren ser ingenting
    eftersom fönstret visas på fantomskärmen. Här upptäcks läget
    och fönstret centreras på primärskärmen i stället.

    Returnerar True om fönstret flyttades.
    """
    try:
        screens = QApplication.screens()
        if not screens:
            return False
        frame = window.frameGeometry()
        for scr in screens:
            overlap = scr.availableGeometry().intersected(frame)
            # Minst titelraden + en bit av bredden måste synas
            if overlap.width() >= 100 and overlap.height() >= 40:
                return False
        primary = QApplication.primaryScreen()
        if primary is None:
            return False
        avail = primary.availableGeometry()
        was_maximized = bool(window.isMaximized())
        if was_maximized:
            window.showNormal()
            frame = window.frameGeometry()
        w = min(max(frame.width(), 200), avail.width())
        h = min(max(frame.height(), 150), avail.height())
        window.resize(w, h)
        window.move(
            avail.x() + max(0, (avail.width() - w) // 2),
            avail.y() + max(0, (avail.height() - h) // 2),
        )
        log.warning(
            "Fönstret låg utanför alla skärmar (%sx%s @ %s,%s) → "
            "centrerat på primärskärmen",
            frame.width(), frame.height(), frame.x(), frame.y(),
        )
        if was_maximized:
            window.showMaximized()
        return True
    except Exception as exc:  # vakten får aldrig krascha visningen
        log.debug("ensure_window_on_screen: %s", exc)
        return False


def _get_alog() -> Any:
    """(beskod 69) alog() ur advanced_logger — strukturerade rader
    med action-tag i Avancerad logg. None utan pluginet; loggning
    är aldrig kritiskt. (Samma mönster som main._get_alog.)"""
    import importlib

    for name in ("advanced_logger", "plugins.advanced_logger"):
        mod = sys.modules.get(name)
        if mod is None:
            try:
                mod = importlib.import_module(name)
            except Exception:
                continue
        fn = getattr(mod, "alog", None)
        if callable(fn):
            return fn
    return None


def _trace(action: str, msg: str, level: int = logging.INFO,
           **ctx: Any) -> None:
    """(beskod 69) Strukturerat tray-visningsspår: action-taggad rad
    i Avancerad logg (logger=MainWindow), vanlig logg-rad som
    fallback när pluginet saknas. Kraschar aldrig."""
    try:
        alog = _get_alog()
        if alog is not None:
            alog(action, msg, level=level, logger="MainWindow", **ctx)
        else:
            log.log(level, "%s: %s %s", action, msg, ctx or "")
    except Exception:
        pass


def _wrap_scroll(widget: QWidget) -> QScrollArea:
    """Wrappar en widget i QScrollArea — mushjul-scroll i alla flikar."""
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setHorizontalScrollBarPolicy(
        Qt.ScrollBarPolicy.ScrollBarAsNeeded
    )
    sa.setVerticalScrollBarPolicy(
        Qt.ScrollBarPolicy.ScrollBarAsNeeded
    )
    sa.setFrameShape(QFrame.Shape.NoFrame)
    sa.setWidget(widget)
    return sa


def _placeholder(
    icon: str, title: str, subtitle: str = "", icon_name: str = ""
) -> QWidget:
    """Placeholder-innehåll för flikar som inte byggts ännu."""
    w = QWidget()
    v = QVBoxLayout(w)
    v.setAlignment(Qt.AlignmentFlag.AlignCenter)
    v.setSpacing(14)
    v.addStretch()

    ico_lbl = QLabel()
    ico_lbl.setObjectName("PlaceholderIcon")
    ico_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    ico_lbl.setStyleSheet("background:transparent;")
    if icon_name:
        ico_lbl._icon_name = icon_name  # type: ignore[attr-defined]
        ico_lbl.setPixmap(icon_pixmap(icon_name, "#3d8bfd", 64))
    else:
        ico_lbl.setText(icon)
        ico_lbl.setFont(_font(54))
    v.addWidget(ico_lbl)

    if title:
        lbl_title = QLabel(title)
        lbl_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_title.setFont(_font(22, bold=True))
        lbl_title.setStyleSheet("background:transparent;")
        v.addWidget(lbl_title)

    if subtitle:
        lbl_sub = QLabel(subtitle)
        lbl_sub.setProperty("muted", True)
        lbl_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_sub.setFont(_font(12, bold=False))
        lbl_sub.setStyleSheet("background:transparent;")
        v.addWidget(lbl_sub)

    v.addStretch()
    return w


def _open_path(path: Path) -> None:
    """Öppnar en fil eller mapp i OS:ets standardprogram."""
    try:
        if not path.is_file():
            path.mkdir(parents=True, exist_ok=True)
        if CURRENT_PLATFORM == "windows":
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif CURRENT_PLATFORM == "macos":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception as exc:
        log.error("_open_path: %s", exc)


def _field(obj: Any, *names: str, default: Any = "") -> Any:
    """
    Hämtar första icke-tomma värdet från dict ELLER objekt.

    Används av confirm_and_export_invoices så att både faktura-dicts
    och objekt med attribut fungerar.
    """
    for n in names:
        if isinstance(obj, dict):
            v = obj.get(n)
        else:
            v = getattr(obj, n, None)
        if v not in (None, ""):
            return v
    return default


# ═════════════════════════════════════════════════════════════════════
#  AUTOSTART FALLBACK  (används bara om app.py saknar manager)
# ═════════════════════════════════════════════════════════════════════


def _set_autostart_os(enable: bool) -> bool:
    """Fallback: samma AutostartManager som app.py (startfil i appmappen)."""
    try:
        from app import AutostartManager
        return bool(AutostartManager().set_enabled(enable))
    except Exception as exc:
        log.error("_set_autostart_os: %s", exc)
        return False


# ═════════════════════════════════════════════════════════════════════
#  EXPORT-BETALNINGSDATUM — PUBLIKT API
#
#  Betalningsdatum hanteras ENBART per PDF-exportbatch.
#  Ingen session-lagring, inget globalt tillstånd.
#  Flöde: bekräftelsedialog → export → nollställning.
# ═════════════════════════════════════════════════════════════════════


def confirm_and_export_invoices(
    parent_widget: QWidget,
    invoices: list,
    due_date: "datetime.date | str",
    export_callback,
    reset_callback=None,
) -> bool:
    """
    Visar bekräftelsedialog innan PDF-export av fakturor.

    Parametrar
    ----------
    parent_widget   : föräldrafönster för dialogen
    invoices        : lista med faktura-dicts/objekt som ska exporteras
    due_date        : betalningsdatum (date-objekt eller ISO-sträng)
    export_callback : funktion(invoices, due_date) som utför exporten,
                      ska returnera (ok: bool, exported_files: list)
    reset_callback  : valfri funktion() som nollställer betalningsdatumet
                      i den anropande vyn efter lyckad export

    Returnerar
    ----------
    True  om exporten genomfördes
    False om användaren avbröt eller exporten misslyckades
    """
    # ── Normalisera datum ─────────────────────────────────────────────
    if isinstance(due_date, str):
        try:
            due_date = datetime.date.fromisoformat(due_date.strip())
        except ValueError:
            QMessageBox.warning(
                parent_widget,
                tr("pdf_confirm.invalid_date_title"),
                tr("pdf_confirm.invalid_date_body", due_date=due_date),
            )
            return False

    if not isinstance(due_date, datetime.date):
        QMessageBox.warning(
            parent_widget,
            tr("pdf_confirm.missing_date_title"),
            tr("pdf_confirm.missing_date_body"),
        )
        return False

    n = len(invoices)
    date_str = due_date.strftime("%d/%m")   # "10/11"-format i dialogen
    today = datetime.date.today()
    days = (due_date - today).days

    # ── Bygg informationstext ─────────────────────────────────────────
    if days > 0:
        days_txt = tr("pdf_confirm.days_left", days=days)
    elif days == 0:
        days_txt = tr("pdf_confirm.days_today")
    else:
        days_txt = tr("pdf_confirm.days_overdue", days=abs(days))

    invoice_list = ""
    for i, inv in enumerate(invoices[:10]):           # max 10 i listan
        supplier = _field(
            inv,
            "supplier_name",
            "supplier",
            default=tr("pdf_confirm.row_item", index=i + 1),
        )
        amount = _field(inv, "amount", "total", "total_amount")
        ref = _field(inv, "invoice_number", "reference")

        row = f"  • {supplier}"
        if ref:
            row += f"  #{ref}"
        if amount not in (None, ""):
            row += f"  {amount} kr"
        invoice_list += row + "\n"

    if n > 10:
        invoice_list += f"  {tr('pdf_confirm.and_more', n=n - 10)}\n"

    msg = tr(
        "pdf_confirm.confirm_body",
        n=n,
        due_iso=due_date.isoformat(),
        due_short=date_str,
        days_txt=days_txt,
        invoice_list=invoice_list,
    )

    reply = QMessageBox.question(
        parent_widget,
        tr("pdf_confirm.confirm_title"),
        msg,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.Yes,
    )
    if reply != QMessageBox.StandardButton.Yes:
        log.info("PDF-export avbruten av användaren")
        return False

    # ── Genomför exporten ─────────────────────────────────────────────
    try:
        ok, exported = export_callback(invoices, due_date)
    except Exception as exc:
        log.error(
            "export_callback kraschade: %s\n%s",
            exc, traceback.format_exc(),
        )
        QMessageBox.critical(
            parent_widget,
            tr("pdf_confirm.export_error_title"),
            tr("pdf_confirm.export_error_body", error=exc),
        )
        return False

    if not ok:
        QMessageBox.warning(
            parent_widget,
            tr("pdf_confirm.export_failed_title"),
            tr("pdf_confirm.export_failed_body"),
        )
        return False

    # ── Nollställ betalningsdatum i anropande vy ──────────────────────
    if reset_callback is not None:
        try:
            reset_callback()
            log.info(
                "Betalningsdatum nollställt efter export (%d filer)",
                len(exported or []),
            )
        except Exception as exc:
            log.warning("reset_callback: %s", exc)

    # ── Bekräftelse till användaren ───────────────────────────────────
    files_txt = "\n".join(
        f"  • {Path(f).name}" for f in (exported or [])[:8]
    )
    if len(exported or []) > 8:
        files_txt += f"\n  {tr('pdf_confirm.and_more', n=len(exported or []) - 8)}"

    files_block = (
        tr("pdf_confirm.files_block", files=files_txt)
        if files_txt
        else ""
    )
    QMessageBox.information(
        parent_widget,
        tr("pdf_confirm.done_title"),
        tr(
            "pdf_confirm.done_body",
            n=n,
            due_iso=due_date.isoformat(),
            files_block=files_block,
        ),
    )
    log.info(
        "PDF-export klar: %d fakturor, betaldatum=%s",
        n, due_date.isoformat(),
    )
    return True


# ═════════════════════════════════════════════════════════════════════
#  MAIN WINDOW
# ═════════════════════════════════════════════════════════════════════


class MainWindow(QMainWindow):
    """Centralt huvudfönster för Fakturabunten."""

    theme_changed = Signal(dict)

    #: (nyckel, titel med emoji, ren titel, ikon, undertext)
    _TAB_DEFS: list[tuple[str, str, str, str, str]] = [
        ("dashboard",    "Dashboard",     "🏠  Dashboard",
         "🏠", "Översikt och nyckeltal"),
        ("invoices",     "Fakturor",      "🧾  Fakturor",
         "🧾", "Hantera inkommande fakturor"),
        ("history",      "Historik",      "🗂  Historik",
         "🗂", "Exporterade/betalda per leverantör"),
        ("suppliers",    "Leverantörer",  "🏢  Leverantörer",
         "🏢", "Leverantörsregister"),
        ("import_tab",   "Import",        "📥  Import",
         "📥", "Importera fakturor via PDF / e-post"),
        ("log_tab",      "Logg",          "🪵  Logg",
         "🪵", "Systemlogg och felsökning"),
        ("settings_tab", "Inställningar", "⚙️  Inställningar",
         "⚙️", "Program- och företagsinställningar"),
    ]

    _TAB_ICON_NAMES: dict[str, str] = {
        "dashboard":    "dashboard",
        "invoices":     "invoices",
        "history":      "history",
        "suppliers":    "suppliers",
        "import_tab":   "import",
        "log_tab":      "log",
        "settings_tab": "settings",
    }

    def __init__(self, app: Any) -> None:
        super().__init__()
        self._app = app
        self._settings = app.settings
        self._tab_map: dict[str, tuple[QScrollArea, QWidget]] = {}
        self._hidden: dict[str, str] = {}
        self._plugins_ui_registered = False
        #: Loggen är en inbyggd flik (ui/log_view.py) — advanced_logger-
        #: pluginet ska INTE lägga till en andra loggflik.
        self._builtin_log_tab = True
        self._invoices_view: QWidget | None = None
        self._suppliers_view: QWidget | None = None
        #: Senast applicerat KONKRETA tema (dark/light) — används av
        #: _refresh_auto_theme för att undvika onödig ommålning/loggspam.
        self._last_resolved_theme: str = ""
        #: Sätts True av _build_settings_panel() — skyddar fliken från
        #: att skrivas över av plugins (loggvyn blir egen flik i stället).
        self._settings_tab_custom: bool = False

        # Språk först — allt UI nedan byggs på valt språk.
        try:
            _i18n_set_language(self._settings.get("language", "sv"))
        except Exception:
            pass

        app_qt = QApplication.instance()
        if app_qt is not None:
            install_clean_style(app_qt)

        self.setWindowTitle(APP_NAME)
        try:
            available = QApplication.primaryScreen().availableGeometry()
            self.setMinimumSize(
                max(320, min(780, available.width())),
                max(240, min(500, available.height())),
            )
        except Exception:
            self.setMinimumSize(780, 500)

        # Egen app-ikon (app_icon.*) med QPainter-fallback
        self._custom_icon = _load_app_icon()
        if self._custom_icon is not None:
            self.setWindowIcon(self._custom_icon)
            if app_qt is not None:
                app_qt.setWindowIcon(self._custom_icon)

        # Återställ dolda flikar från settings
        tab_titles = {d[0]: d[2] for d in self._TAB_DEFS}
        for key in self._settings.get("hidden_tabs", []):
            if key in tab_titles:
                self._hidden[key] = tab_titles[key]

        # ── Debounced geometri-sparning (skriv inte JSON per pixel) ──
        self._geometry_timer = QTimer(self)
        self._geometry_timer.setSingleShot(True)
        self._geometry_timer.setInterval(500)
        self._geometry_timer.timeout.connect(self._save_geometry)

        # ── Flikar ─────────────────────────────────────────────────────
        self.tabs = QTabWidget()
        self.tabs.setMovable(True)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setIconSize(QSize(16, 16))
        tab_bar = self.tabs.tabBar()
        tab_bar.setUsesScrollButtons(True)
        tab_bar.setExpanding(False)
        tab_bar.setElideMode(Qt.TextElideMode.ElideNone)
        self.tabs.currentChanged.connect(self._on_current_tab_changed)
        self.tabs.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu
        )
        self.tabs.customContextMenuRequested.connect(
            self._tab_context_menu
        )
        self.setCentralWidget(self.tabs)

        self._build_menu_bar()
        self._build_toolbar()
        self._build_status_bar()
        self._build_tabs()
        self._setup_tray()
        self._apply_theme(self._settings.get("theme", "dark"), save=False)
        self._restore_geometry()
        _ensure_paths()
        self._load_builtin_views()

        # ── Inställningar-fliken: riktig panel (genvägar + plugins) ──
        self._build_settings_panel()

        # ── Konfigurerbara kortkommandon (shortcuts.json) ────────────
        self._shortcut_objects: list = []
        self._build_shortcut_actions()
        app_qt = QApplication.instance()
        if app_qt is not None:
            apply_font_size(
                app_qt, self._settings.get("font_size", 13)
            )

        # ── GUI-frysningsvakt (heartbeat var 5:e sekund) ─────────────
        self._watchdog = None
        try:
            from app import FreezeWatchdog
            self._watchdog = FreezeWatchdog(interval=5.0, limit=30.0)
            self._beat_timer = QTimer(self)
            self._beat_timer.setTimerType(Qt.TimerType.VeryCoarseTimer)
            self._beat_timer.setInterval(5_000)
            self._beat_timer.timeout.connect(self._watchdog.beat)
            self._beat_timer.start()
            self._watchdog.start()
        except Exception as exc:
            log.debug("FreezeWatchdog ej startad: %s", exc)

        # ── Tema-timer (auto/system uppdateras var 60:e sekund) ──────
        self._theme_timer = QTimer(self)
        self._theme_timer.setTimerType(Qt.TimerType.VeryCoarseTimer)
        self._theme_timer.setInterval(60_000)
        self._theme_timer.timeout.connect(self._refresh_auto_theme)
        self._sync_theme_timer()

        self._watch_data_folder()
        ready = f"✅  {tr('main.ready_default')}"
        try:
            if hasattr(self._app, "data_load_summary"):
                ready = self._app.data_load_summary()
        except Exception:
            pass
        self.set_status(ready, 8000)
        log.info("MainWindow klar  platform=%s  %s", CURRENT_PLATFORM, ready)

        # ── Bakgrundskoll av ny version (tyst om inget nytt) ───────
        self._pending_update: dict | None = None
        self._update_worker = None
        QTimer.singleShot(5_000, self._update_poll_tick)
        # …och därefter en gång i timmen medan appen körs — men
        # själva kollen körs högst två gånger per dygn (minst
        # 12 h mellan genomförda kollar, se _maybe_auto_update_check).
        # Versionen står kvar på v1.0.0, så ändrade filer i releasen
        # (ny commit under samma tagg) upptäcks ändå utan omstart.
        self._update_poll_timer = QTimer(self)
        self._update_poll_timer.setTimerType(Qt.TimerType.VeryCoarseTimer)
        self._update_poll_timer.setInterval(3600 * 1000)
        self._update_poll_timer.timeout.connect(
            self._update_poll_tick)
        self._update_poll_timer.start()

        # ── Autoexport-triggers: vid start + när fakturor ändras ───
        self._auto_batch_worker = None
        self._auto_batch_debounce = QTimer(self)
        self._auto_batch_debounce.setSingleShot(True)
        self._auto_batch_debounce.setInterval(3_000)
        self._auto_batch_debounce.timeout.connect(self._maybe_auto_batch)
        try:
            _inv_store = getattr(self._app, "invoices_store", None)
            if _inv_store is not None and hasattr(_inv_store, "on_change"):
                _inv_store.on_change(
                    lambda *_a: self._auto_batch_debounce.start()
                )
        except Exception as exc:
            log.debug("auto_batch store-hook: %s", exc)
        QTimer.singleShot(7_000, self._maybe_auto_batch)

        # ── ATT BETALA i statusraden + tray (appens kärnsiffra) ────
        self._lbl_att_betala_bar: QLabel | None = None
        self._att_betala_timer = QTimer(self)
        self._att_betala_timer.setSingleShot(True)
        self._att_betala_timer.setInterval(400)
        self._att_betala_timer.timeout.connect(
            self._update_att_betala_bar
        )
        try:
            _store_ab = getattr(self._app, "invoices_store", None)
            if _store_ab is not None and hasattr(_store_ab, "on_change"):
                _store_ab.on_change(
                    lambda *_a: self._att_betala_timer.start()
                )
        except Exception as exc:
            log.debug("att_betala store-hook: %s", exc)
        self._update_att_betala_bar()

    def _watch_data_folder(self) -> None:
        """
        Om suppliers.json sparas i en editor läser appen om den själv.
        Debounce så en halvskriven fil inte tolkas som tom.
        """
        self._data_watch = QFileSystemWatcher(self)
        self._data_watch_timer = QTimer(self)
        self._data_watch_timer.setSingleShot(True)
        self._data_watch_timer.setInterval(600)
        self._data_watch_timer.timeout.connect(self._refresh_all)
        roots = [PROJECT_DIR / "data", PROJECT_DIR / "ui" / "data"]
        for folder in roots:
            if folder.is_dir():
                self._data_watch.addPath(str(folder))
            for name in ("suppliers.json", "invoices.json", "payments.json"):
                f = folder / name
                if f.is_file():
                    self._data_watch.addPath(str(f))
            betalda = folder / "betalda"
            if betalda.is_dir():
                self._data_watch.addPath(str(betalda))
        self._data_watch.fileChanged.connect(self._on_data_file_changed)
        self._data_watch.directoryChanged.connect(self._on_data_file_changed)

    def _on_data_file_changed(self, _path: str) -> None:
        # os.replace tar bort bevakningen — lägg tillbaka filen.
        for folder in (PROJECT_DIR / "data", PROJECT_DIR / "ui" / "data"):
            if folder.is_dir() and str(folder) not in self._data_watch.directories():
                self._data_watch.addPath(str(folder))
            for name in ("suppliers.json", "invoices.json", "payments.json"):
                f = folder / name
                if f.is_file() and str(f) not in self._data_watch.files():
                    self._data_watch.addPath(str(f))
            betalda = folder / "betalda"
            if betalda.is_dir() and str(betalda) not in \
                    self._data_watch.directories():
                self._data_watch.addPath(str(betalda))
        self._data_watch_timer.start()

    # ══════════════════════════════════════════════════════════════════
    #  INBYGGDA VYER
    # ══════════════════════════════════════════════════════════════════

    #: (fliknyckel) → (klassnamn, moduler att prova)
    _BUILTIN_VIEWS: dict[str, tuple[str, list[str]]] = {
        "suppliers": ("SuppliersView", ["ui.suppliers_view", "suppliers_view"]),
        "invoices": ("InvoicesView", ["ui.invoices_view", "invoices_view"]),
        "log_tab": ("LogView", ["ui.log_view", "log_view"]),
        "history": ("HistoryView", ["ui.history_view", "history_view"]),
        "dashboard": ("DashboardView", ["ui.dashboard_view", "dashboard_view"]),
    }

    def _load_builtin_views(self) -> None:
        """Laddar SuppliersView och InvoicesView."""
        _ensure_paths()
        for key, (class_name, modules) in self._BUILTIN_VIEWS.items():
            view = self._safe_load_view(class_name, key, modules)
            setattr(self, f"_{key}_view", view)
            if view:
                log.info("%s laddad ✔", class_name)
            else:
                log.error("%s KUNDE INTE LADDAS ✘", class_name)

    def _show_view_error(self, key: str, error_text: str) -> None:
        """
        Visar en FELRUTA i fliken i stället för en död platshållare.

        Bakgrund: leverantörsfliken dog tyst av ett ImportError i
        månader — användaren såg en till synes normal flik som inte
        gjorde någonting. Nu syns felet + en Försök-igen-knapp.
        """
        if key in self._BUILTIN_VIEWS:
            setattr(self, f"_{key}_view", None)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.setSpacing(12)
        v.addStretch()
        for text, size, bold in [
            ("⚠", 44, False),
            (tr("view.load_failed_title"), 18, True),
            (tr("view.load_failed_body"), 11, False),
        ]:
            lbl = QLabel(text)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setWordWrap(True)
            lbl.setFont(_font(size, bold=bold))
            lbl.setStyleSheet("background:transparent;")
            v.addWidget(lbl)
        details = QTextEdit(w)
        details.setReadOnly(True)
        details.setPlainText(error_text)
        details.setMaximumHeight(150)
        v.addWidget(details)
        btn = QPushButton(tr("view.retry"), w)
        btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn.clicked.connect(lambda: self._retry_load_view(key))
        v.addWidget(btn, alignment=Qt.AlignmentFlag.AlignCenter)
        v.addStretch()
        self.replace_tab_content(key, w)

    def _retry_load_view(self, key: str) -> None:
        """Försök igen-knappen i felrutan: ladda om vyn."""
        spec = self._BUILTIN_VIEWS.get(key)
        if spec is None:
            return
        class_name, modules = spec
        view = self._safe_load_view(class_name, key, modules)
        setattr(self, f"_{key}_view", view)
        if view:
            self.set_status(f"✅  {class_name}", 4000)

    def _safe_load_view(
        self,
        class_name: str,
        tab_key: str,
        module_names: list[str],
    ) -> QWidget | None:
        """Importerar och monterar en vy. Returnerar widget eller None."""
        import importlib
        import importlib.util

        from plugins.import_recovery import robust_import

        view_class = None
        last_error = ""
        # (beskod 61) nollställ senaste fel vid nytt laddningsförsök —
        # en gammal MEMORY-hint ska aldrig misstas för ett nytt fel.
        self._last_view_error = ""

        # Försök 1: normal modulimport (robust: MemoryError →
        # rensa halvfärdigt modulträd + full gc + retry — beskod 30)
        for mod_name in module_names:
            try:
                mod = robust_import(mod_name)
                cls = getattr(mod, class_name, None)
                if cls is not None:
                    view_class = cls
                    log.debug(
                        "%s hittad via import('%s')", class_name, mod_name
                    )
                    break
                log.debug(
                    "%s: import('%s') OK men klass saknas. Tillgängligt: %s",
                    class_name, mod_name,
                    [x for x in dir(mod) if not x.startswith("_")],
                )
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                log.debug(
                    "%s: import('%s') fel: %s", class_name, mod_name, exc
                )

        # Försök 2: direkt filimport
        if view_class is None:
            for fp in [
                BASE_DIR / f"{tab_key}_view.py",
                PROJECT_DIR / "ui" / f"{tab_key}_view.py",
            ]:
                if not fp.exists():
                    continue
                try:
                    spec = importlib.util.spec_from_file_location(
                        fp.stem, str(fp)
                    )
                    if spec and spec.loader:
                        mod = importlib.util.module_from_spec(spec)
                        spec.loader.exec_module(mod)  # type: ignore
                        cls = getattr(mod, class_name, None)
                        if cls is not None:
                            view_class = cls
                            log.debug(
                                "%s hittad via direktfil '%s'",
                                class_name, fp,
                            )
                            break
                except Exception as exc:
                    log.warning(
                        "%s direktfil '%s': %s\n%s",
                        class_name, fp, exc, traceback.format_exc(),
                    )

        if view_class is None:
            err = (
                f"KUNDE INTE HITTA KLASSEN {class_name}\n"
                f"Kontrollera att ui/{tab_key}_view.py finns "
                f"och att alla imports i den är korrekta.\n\n"
                f"Senaste importfel: {last_error or 'okänt'}"
            )
            if (last_error or "").startswith("MemoryError"):
                # (beskod 61) minnespress — ofta övergående: gc +
                # retry har redan körts (beskod 30); visa en tydlig
                # vägledning i stället för ett kryptiskt "MemoryError:".
                err = (
                    f"MEMORY: {err}\n\n"
                    "Minnet tog slut när vyn lästes in — oftast "
                    "övergående. Stäng andra program (eller starta "
                    "om datorn) och klicka «Försök igen» nedan."
                )
            self._last_view_error = err
            log.error(err)
            self._show_view_error(tab_key, err)
            return None

        try:
            view = view_class(self._app, parent=self)
        except Exception as exc:
            tb = traceback.format_exc()
            log.error(
                "%s __init__ kraschade: %s\n%s", class_name, exc, tb
            )
            self._show_view_error(tab_key, f"{exc}\n\n{tb}")
            return None

        try:
            self.replace_tab_content(tab_key, view)
        except Exception as exc:
            log.error("%s montering: %s", class_name, exc)
            self._show_view_error(tab_key, str(exc))
            return None

        if hasattr(view, "apply_theme"):
            try:
                self.theme_changed.connect(view.apply_theme)
                view.apply_theme(self.current_theme_dict())
            except Exception as exc:
                log.warning("%s apply_theme: %s", class_name, exc)

        return view

    # ══════════════════════════════════════════════════════════════════
    #  PLUGIN-REGISTRERING (fas 2)
    # ══════════════════════════════════════════════════════════════════

    def register_plugins_ui(self, plugins: list) -> None:
        """Kör register_ui(main_window) för externa plugins (en gång)."""
        if self._plugins_ui_registered:
            log.debug("register_plugins_ui: redan kört")
            return
        self._plugins_ui_registered = True

        builtin_names = {"invoices_view", "suppliers_view"}
        for module in plugins:
            name = getattr(module, "__name__", str(module))
            if name in builtin_names:
                continue
            if hasattr(module, "register_ui"):
                try:
                    module.register_ui(self)
                    log.info("plugin fas 2: %s ✔", name)
                except Exception as exc:
                    log.error(
                        "plugin register_ui (%s): %s\n%s",
                        name, exc, traceback.format_exc(),
                    )

    # ══════════════════════════════════════════════════════════════════
    #  MENYRAD
    # ══════════════════════════════════════════════════════════════════

    def _build_menu_bar(self) -> None:
        bar = self.menuBar()

        # ── Arkiv ─────────────────────────────────────────────────────
        m_file = bar.addMenu(tr("menu.file"))

        a_sup = QAction(tr("menu.new_supplier"), self)
        a_sup.setShortcut(self._shortcut_seq("ny_leverantor", "Ctrl+L"))
        a_sup.triggered.connect(self._quick_new_supplier)
        bind_icon(a_sup, "add", size=15)
        m_file.addAction(a_sup)

        a_inv = QAction(tr("menu.new_invoice"), self)
        a_inv.setShortcut(self._shortcut_seq("ny_faktura", "Ctrl+N"))
        a_inv.triggered.connect(self._quick_new_invoice)
        bind_icon(a_inv, "invoices", size=15)
        m_file.addAction(a_inv)

        m_file.addSeparator()

        a_backup = QAction(tr("menu.backup_now"), self)
        a_backup.setShortcut(self._shortcut_seq("skapa_backup", "Ctrl+B"))
        a_backup.triggered.connect(self._manual_backup)
        bind_icon(a_backup, "backup", size=15)
        m_file.addAction(a_backup)

        # (beskod 71) importera statusbackup (vid ominstallation)
        a_status_import = QAction(
            tr("menu.import_status_backup"), self
        )
        a_status_import.triggered.connect(
            self._import_status_backup_dialog
        )
        bind_icon(a_status_import, "restore", size=15)
        m_file.addAction(a_status_import)

        a_exports = QAction(tr("menu.open_exports"), self)
        a_exports.triggered.connect(self._open_export_folder)
        bind_icon(a_exports, "folder", size=15)
        m_file.addAction(a_exports)

        a_log = QAction(tr("menu.open_log"), self)
        a_log.triggered.connect(self._open_log_file)
        bind_icon(a_log, "log", size=15)
        m_file.addAction(a_log)

        m_file.addSeparator()

        a_hide = QAction(tr("menu.minimize_tray"), self)
        a_hide.triggered.connect(self.hide)
        bind_icon(a_hide, "minimize", size=15)
        m_file.addAction(a_hide)

        a_quit = QAction(tr("menu.quit"), self)
        a_quit.setShortcut(self._shortcut_seq("avsluta", "Ctrl+Q"))
        a_quit.triggered.connect(self._force_exit)
        bind_icon(a_quit, "quit", size=15)
        m_file.addAction(a_quit)

        # ── Visa ──────────────────────────────────────────────────────
        self._view_menu = bar.addMenu(tr("menu.view"))
        self._rebuild_view_menu()

        # ── Tema ──────────────────────────────────────────────────────
        m_theme = bar.addMenu(tr("menu.theme"))
        for key, label_key in [
            ("dark",   "menu.theme_dark"),
            ("light",  "menu.theme_light"),
            ("auto",   "menu.theme_auto"),
            ("system", "menu.theme_system"),
        ]:
            act = QAction(tr(label_key), self)
            bind_icon(act, key, size=15)
            act.triggered.connect(
                lambda checked=False, k=key: self._apply_theme(k)
            )
            m_theme.addAction(act)

        # ── Språk (svenska / engelska, byts direkt) ───────────────────
        m_lang = bar.addMenu(tr("menu.language"))
        self._lang_actions: dict[str, QAction] = {}
        for code in ("sv", "en"):
            act = QAction(_LANGUAGE_NAMES[code], self)
            act.setCheckable(True)
            act.setChecked(_i18n_language() == code)
            act.triggered.connect(
                lambda checked=False, c=code: self._set_language(c)
            )
            m_lang.addAction(act)
            self._lang_actions[code] = act

        # ── Inställningar ─────────────────────────────────────────────
        m_set = bar.addMenu(tr("menu.settings"))

        self._act_autostart = QAction(tr("menu.autostart"), self)
        self._act_autostart.setCheckable(True)
        self._act_autostart.setChecked(self._read_autostart_status())
        self._act_autostart.setToolTip(tr("main.tip_autostart"))
        self._act_autostart.triggered.connect(self._toggle_autostart)
        m_set.addAction(self._act_autostart)

        # Autostart-metod: radioval (utan VBS / startfil)
        self._m_autostart_method = m_set.addMenu(tr("autostart.method"))
        self._m_autostart_method.setToolTip(tr("autostart.method_tip"))
        self._autostart_method_actions: dict = {}
        _method_group = QActionGroup(self)
        _method_group.setExclusive(True)
        _current_method = str(
            self._settings.get("autostart_method", "auto")
        )
        for _method in ("auto", "direct", "launcher"):
            _act = QAction(tr(f"autostart.method_{_method}"), self)
            _act.setCheckable(True)
            _act.setChecked(_current_method == _method)
            _act.triggered.connect(
                lambda _c=False, m=_method: self._set_autostart_method(m)
            )
            _method_group.addAction(_act)
            self._m_autostart_method.addAction(_act)
            self._autostart_method_actions[_method] = _act

        self._act_close_to_tray = QAction(
            tr("menu.close_to_tray"), self
        )
        self._act_close_to_tray.setCheckable(True)
        self._act_close_to_tray.setChecked(
            bool(self._settings.get("close_to_tray", True))
        )
        self._act_close_to_tray.triggered.connect(
            self._toggle_close_to_tray
        )
        m_set.addAction(self._act_close_to_tray)

        self._act_minimize_to_tray = QAction(
            tr("menu.minimize_btn_to_tray"), self
        )
        self._act_minimize_to_tray.setCheckable(True)
        self._act_minimize_to_tray.setChecked(
            bool(self._settings.get("minimize_to_tray", True))
        )
        self._act_minimize_to_tray.triggered.connect(
            self._toggle_minimize_to_tray
        )
        m_set.addAction(self._act_minimize_to_tray)

        # Originalens PDF-läge väljs i Fakturor-flikens exportpanel;
        # menyn innehåller ingen duplicerad inställning.

        self._act_update_auto = QAction(tr("update.auto_menu"), self)
        self._act_update_auto.setCheckable(True)
        self._act_update_auto.setChecked(
            bool(self._settings.get("update_auto_check", True))
        )
        self._act_update_auto.triggered.connect(
            self._toggle_update_auto
        )
        m_set.addAction(self._act_update_auto)

        self._act_auto_batch = QAction(tr("auto_batch.menu"), self)
        self._act_auto_batch.setCheckable(True)
        self._act_auto_batch.setChecked(
            bool(self._settings.get("auto_batch", False))
        )
        self._act_auto_batch.triggered.connect(self._toggle_auto_batch)
        m_set.addAction(self._act_auto_batch)

        self._act_trace = QAction(tr("menu.trace"), self)
        self._act_trace.setCheckable(True)
        self._act_trace.setChecked(
            bool(self._settings.get("log_trace", True))
        )
        self._act_trace.setToolTip(tr("main.tip_trace"))
        self._act_trace.triggered.connect(self._toggle_trace_logging)
        m_set.addAction(self._act_trace)

        self._act_clean_cache = QAction(tr("menu.clean_cache"), self)
        self._act_clean_cache.setCheckable(True)
        self._act_clean_cache.setChecked(
            bool(self._settings.get("clean_cache_on_exit", True))
        )
        self._act_clean_cache.setToolTip(tr("main.tip_clean_cache"))
        self._act_clean_cache.triggered.connect(self._toggle_clean_cache)
        m_set.addAction(self._act_clean_cache)

        # Manuell rensning med smartfilter: två lägen.
        self._act_clean_cache_old = QAction(
            tr("menu.clean_cache_old"), self
        )
        self._act_clean_cache_old.setToolTip(tr("main.tip_clean_cache_old"))
        bind_icon(self._act_clean_cache_old, "clean", size=15)
        self._act_clean_cache_old.triggered.connect(
            lambda: self._clean_cache_now("old")
        )
        m_set.addAction(self._act_clean_cache_old)

        self._act_clean_cache_all = QAction(
            tr("menu.clean_cache_all"), self
        )
        self._act_clean_cache_all.setToolTip(tr("main.tip_clean_cache_all"))
        bind_icon(self._act_clean_cache_all, "clean", size=15)
        self._act_clean_cache_all.triggered.connect(
            lambda: self._clean_cache_now("all")
        )
        m_set.addAction(self._act_clean_cache_all)

        # ── Hjälp ─────────────────────────────────────────────────────
        m_help = bar.addMenu(tr("menu.help"))
        self._help_menu = m_help
        self._donate_menu = None
        a_about = QAction(tr("menu.about"), self)
        bind_icon(a_about, "info", size=15)
        a_about.triggered.connect(self._show_about)
        m_help.addAction(a_about)

        a_update = QAction(tr("menu.update"), self)
        bind_icon(a_update, "update", size=15)
        a_update.triggered.connect(self._check_updates)
        m_help.addAction(a_update)

        a_donate = QAction(tr("menu.donate"), self)
        a_donate.setToolTip(tr("toolbar.donate_tip"))
        bind_icon(a_donate, "donate", role="gold", size=15)
        a_donate.triggered.connect(lambda: open_donate_dialog(self))
        m_help.addAction(a_donate)
        self._help_donate_action = a_donate
        m_help.addSeparator()
        a_diag = QAction(tr("menu.diagnostics"), self)
        a_diag.setToolTip(tr("main.tip_diagnostics"))
        bind_icon(a_diag, "diagnostics", size=15)
        a_diag.triggered.connect(self._copy_diagnostics)
        m_help.addAction(a_diag)

    def _rebuild_view_menu(self) -> None:
        """Bygger om Visa-menyn med aktuella visa/dölj-statusar."""
        self._view_menu.clear()
        for key, _plain, _title, _icon, _sub in self._TAB_DEFS:
            title = self._tab_title(key)
            act = QAction(title.strip(), self)
            act.setCheckable(True)
            act.setChecked(key not in self._hidden)
            act.triggered.connect(
                lambda checked, k=key, t=title:
                    self._set_tab_visible(k, t, checked)
            )
            self._view_menu.addAction(act)

        self._view_menu.addSeparator()
        a_all = QAction(tr("menu.show_all_tabs"), self)
        bind_icon(a_all, "eye", size=15)
        a_all.triggered.connect(self._show_all_tabs)
        self._view_menu.addAction(a_all)

    # ══════════════════════════════════════════════════════════════════
    #  TOOLBAR
    # ══════════════════════════════════════════════════════════════════

    def _build_toolbar(self) -> None:
        tb = QToolBar("Verktygsfält", self)
        self._toolbar = tb
        tb.setObjectName("main_toolbar")
        tb.setMovable(False)
        tb.setIconSize(QSize(15, 15))
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.addToolBar(tb)

        self._tb_brand_actions: list[QAction] = []
        self._tb_secondary_buttons: list[QToolButton] = []

        _tb_pix = QPixmap()
        try:
            try:
                from ui.design import app_icon_pixmap as _tb_app_pix
            except ImportError:
                from design import app_icon_pixmap as _tb_app_pix  # type: ignore[no-redef]
            _tb_pix = _tb_app_pix(22)
        except Exception:
            pass
        if _tb_pix.isNull() and self._custom_icon is not None:
            _tb_pix = self._custom_icon.pixmap(22, 22)

        if not _tb_pix.isNull():
            logo = QLabel()
            logo.setPixmap(_tb_pix)
            logo.setStyleSheet("background:transparent; padding:0 3px 0 4px;")
            logo.setToolTip(APP_NAME)
            tb.addWidget(logo)
            brand = QLabel(APP_NAME)
            brand.setStyleSheet(
                "background:transparent; font-weight:800; padding-right:4px;"
            )
            act_brand = tb.addWidget(brand)
            act_sep = tb.addSeparator()
            if act_brand is not None:
                self._tb_brand_actions.append(act_brand)
            if act_sep is not None:
                self._tb_brand_actions.append(act_sep)

        def _add(
            label: str,
            tip: str,
            slot,
            icon_name: str = "",
            *,
            compact_secondary: bool = False,
        ) -> QAction:
            act = QAction(strip_visual_prefix(label), self)
            act.setToolTip(tip)
            act.triggered.connect(slot)
            if icon_name:
                bind_icon(act, icon_name, size=15)
            tb.addAction(act)
            if compact_secondary:
                w = tb.widgetForAction(act)
                if isinstance(w, QToolButton):
                    self._tb_secondary_buttons.append(w)
            return act

        _add(tr("toolbar.new_supplier"),
             tr("main.toolbar_tip_new_supplier"),
             self._quick_new_supplier, "suppliers")
        _add(tr("toolbar.new_invoice"),
             tr("main.toolbar_tip_new_invoice"),
             self._quick_new_invoice, "invoices")
        tb.addSeparator()
        _add(tr("toolbar.refresh"), tr("main.toolbar_tip_refresh"),
             self._refresh_all, "refresh")
        tb.addSeparator()
        _add(tr("toolbar.backup"), tr("main.toolbar_tip_backup"),
             self._manual_backup, "backup")
        _add(tr("toolbar.exports"), tr("main.toolbar_tip_exports"),
             self._open_export_folder, "folder")
        tb.addSeparator()
        _add(tr("toolbar.dark"), tr("main.toolbar_tip_dark"),
             lambda: self._apply_theme("dark"), "dark",
             compact_secondary=True)
        _add(tr("toolbar.light"), tr("main.toolbar_tip_light"),
             lambda: self._apply_theme("light"), "light",
             compact_secondary=True)
        tb.addSeparator()
        # 💖 Donation — alltid synlig guldknapp (frivillig, tyst).
        # Använder QAction + widgetForAction() så QToolBarLayout flyttar den
        # rent till »-menyn i smala fönster i stället för att kapa texten.
        donate_lbl = strip_visual_prefix(
            tr("menu.donate").replace("…", "").strip()
        )
        act_donate = QAction(donate_lbl, self)
        act_donate.setToolTip(tr("toolbar.donate_tip"))
        bind_icon(act_donate, "donate", role="on_gold", size=14)
        act_donate.triggered.connect(lambda: open_donate_dialog(self))
        tb.addAction(act_donate)
        btn_donate = tb.widgetForAction(act_donate)
        if btn_donate is not None:
            btn_donate.setObjectName("DonateButton")
            btn_donate.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            btn_donate.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonTextBesideIcon
            )
            btn_donate.setSizePolicy(
                QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed
            )
        tb.addSeparator()
        _add(tr("toolbar.minimize"), tr("main.toolbar_tip_minimize"),
             self.hide, "minimize", compact_secondary=True)
        _add(tr("toolbar.quit"), tr("main.toolbar_tip_quit"),
             self._force_exit, "quit", compact_secondary=True)
        self._update_responsive_toolbar()

    def _update_responsive_toolbar(self, width: int | None = None) -> None:
        """Anpassar verktygsfältets täthet så allt får plats även vid smal/skalad skärm."""
        tb = getattr(self, "_toolbar", None)
        if tb is None:
            return
        w = int(width if width is not None else self.width())
        show_brand = w >= 1200 or w <= 0
        for act in getattr(self, "_tb_brand_actions", []):
            act.setVisible(show_brand)
        secondary_style = (
            Qt.ToolButtonStyle.ToolButtonIconOnly
            if 0 < w < 1060
            else Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )
        for btn in getattr(self, "_tb_secondary_buttons", []):
            btn.setToolButtonStyle(secondary_style)
        if hasattr(self, "_status_info_lbl"):
            self._status_info_lbl.setVisible(w >= 1120 or w <= 0)

    # ══════════════════════════════════════════════════════════════════
    #  STATUSFÄLT
    # ══════════════════════════════════════════════════════════════════

    def _build_status_bar(self) -> None:
        sb = QStatusBar(self)
        self.setStatusBar(sb)
        info_wrap = QWidget(sb)
        info_wrap.setStyleSheet("background:transparent;")
        info_lay = QHBoxLayout(info_wrap)
        info_lay.setContentsMargins(6, 0, 6, 0)
        info_lay.setSpacing(6)
        _sb_pix = QPixmap()
        try:
            try:
                from ui.design import app_icon_pixmap as _sb_app_pix
            except ImportError:
                from design import app_icon_pixmap as _sb_app_pix  # type: ignore[no-redef]
            _sb_pix = _sb_app_pix(15)
        except Exception:
            pass
        if _sb_pix.isNull() and self._custom_icon is not None:
            _sb_pix = self._custom_icon.pixmap(15, 15)
        if not _sb_pix.isNull():
            mark = QLabel(info_wrap)
            mark.setPixmap(_sb_pix)
            mark.setStyleSheet("background:transparent;")
            info_lay.addWidget(mark)
        lbl = QLabel(
            tr(
                "main.statusbar_info",
                app=tr("app.name"),
                version=APP_VERSION,
                year=COPYRIGHT_YEAR,
                platform=CURRENT_PLATFORM,
            ),
            info_wrap,
        )
        self._status_info_lbl = lbl
        lbl.setFont(_font(10, bold=False))
        lbl.setProperty("muted", True)
        lbl.setStyleSheet("background:transparent;")
        info_lay.addWidget(lbl)
        sb.addPermanentWidget(info_wrap)

        self._btn_status_donate = QPushButton(tr("status.donate"), sb)
        self._btn_status_donate.setObjectName("DonateButton")
        self._btn_status_donate.setCursor(
            QCursor(Qt.CursorShape.PointingHandCursor)
        )
        self._btn_status_donate.setToolTip(tr("toolbar.donate_tip"))
        self._btn_status_donate.setMinimumHeight(24)
        bind_icon(self._btn_status_donate, "donate", role="on_gold", size=13)
        self._btn_status_donate.clicked.connect(
            lambda: open_donate_dialog(self)
        )
        sb.addPermanentWidget(self._btn_status_donate)

    # ══════════════════════════════════════════════════════════════════
    #  FLIKAR
    # ══════════════════════════════════════════════════════════════════

    def _tab_title(self, key: str) -> str:
        """Fliktitel på aktuellt språk (utan emoji-prefix; ikonen sköter grafiken)."""
        text = tr(f"tab.{key}")
        if text != f"tab.{key}":
            return strip_visual_prefix(text)
        for k, _plain, title, _icon, _sub in self._TAB_DEFS:
            if k == key:
                return strip_visual_prefix(title)
        return key

    def _tab_subtitle(self, key: str) -> str:
        text = tr(f"tab.{key}.sub")
        if text != f"tab.{key}.sub":
            return text
        for k, _plain, _title, _icon, sub in self._TAB_DEFS:
            if k == key:
                return sub
        return ""

    def _make_placeholder(self, key: str) -> QWidget:
        icon = next(
            (d[3] for d in self._TAB_DEFS if d[0] == key), "📄"
        )
        icon_name = self._TAB_ICON_NAMES.get(key, "")
        return _placeholder(
            icon, self._tab_title(key).strip(),
            self._tab_subtitle(key), icon_name=icon_name,
        )

    def _tab_key_at(self, index: int) -> str:
        w = self.tabs.widget(index)
        for key, (scroll, _inner) in self._tab_map.items():
            if scroll is w:
                return key
        return ""

    def _refresh_tab_icons(self, theme: dict | None = None) -> None:
        t = theme or self.current_theme_dict()
        sel_col = str(t.get("tab_text_selected", "#ffffff"))
        unsel_col = str(t.get("tab_text", t.get("text", "#c9d8e8")))
        cur = self.tabs.currentIndex()
        for idx in range(self.tabs.count()):
            key = self._tab_key_at(idx)
            icon_name = self._TAB_ICON_NAMES.get(key)
            if not icon_name:
                continue
            col = sel_col if idx == cur else unsel_col
            self.tabs.setTabIcon(idx, vector_icon(icon_name, color=col, size=15))

    def _on_current_tab_changed(self, _index: int) -> None:
        self._refresh_tab_icons()

    def _build_tabs(self) -> None:
        """Skapar alla flikar med placeholders (vyer monteras senare)."""
        hidden_keys = set(self._hidden.keys())
        #: Flikar som fortfarande bara har platshållare (för språkbyte).
        self._placeholder_keys: set[str] = set()
        for key, _plain, _title, _icon, _sub in self._TAB_DEFS:
            inner = self._make_placeholder(key)
            self._placeholder_keys.add(key)
            scroll = _wrap_scroll(inner)
            self._tab_map[key] = (scroll, inner)
            if key not in hidden_keys:
                title = self._tab_title(key)
                index = self.tabs.addTab(scroll, title)
                self.tabs.setTabToolTip(index, title)
        self._refresh_tab_icons()

    def _tab_index(self, key: str) -> int:
        """Aktuell tab-index för en fliknyckel (-1 om dold/saknas)."""
        scroll, _ = self._tab_map.get(key, (None, None))
        if scroll is None:
            return -1
        for i in range(self.tabs.count()):
            if self.tabs.widget(i) is scroll:
                return i
        return -1

    def _set_tab_visible(
        self, key: str, title: str, visible: bool
    ) -> None:
        """Visar/döljer en flik och sparar i settings (hidden_tabs)."""
        idx = self._tab_index(key)

        if visible and idx == -1:
            # Hitta rätt insättningsposition enligt _TAB_DEFS-ordningen
            order = [k for k, *_ in self._TAB_DEFS]
            pos = order.index(key)
            ins = self.tabs.count()
            for k in order[pos + 1:]:
                i = self._tab_index(k)
                if i != -1:
                    ins = i
                    break
            scroll, _ = self._tab_map[key]
            inserted = self.tabs.insertTab(ins, scroll, title)
            self.tabs.setTabToolTip(inserted, title)
            self._hidden.pop(key, None)
        elif not visible and idx != -1:
            self.tabs.removeTab(idx)
            self._hidden[key] = title

        self._settings.set("hidden_tabs", list(self._hidden.keys()))
        self._rebuild_view_menu()
        self._refresh_tab_icons()

    def _show_all_tabs(self) -> None:
        for key, _plain, _title, _icon, _sub in self._TAB_DEFS:
            self._set_tab_visible(key, self._tab_title(key), True)

    def _tab_context_menu(self, pos: QPoint) -> None:
        """Högerklick på flik: dölj flik / visa dolda flikar."""
        bar = self.tabs.tabBar()
        bar_pos = bar.mapFrom(self.tabs, pos)
        idx = bar.tabAt(bar_pos)
        if idx < 0:
            return

        clicked = self.tabs.widget(idx)
        current_key = next(
            (
                k for k, (s, _) in self._tab_map.items() if s is clicked
            ),
            None,
        )
        if not current_key:
            return

        menu = QMenu(self)
        a_hide = QAction(tr("menu.hide_tab"), self)
        a_hide.triggered.connect(
            lambda: self._set_tab_visible(
                current_key, self.tabs.tabText(idx), False
            )
        )
        menu.addAction(a_hide)

        menu.addSeparator()
        a_donate_tab = QAction(tr("menu.donate"), self)
        a_donate_tab.triggered.connect(lambda: open_donate_dialog(self))
        menu.addAction(a_donate_tab)

        if self._hidden:
            menu.addSeparator()
            sub = menu.addMenu(tr("menu.show_hidden"))
            for k, t in self._hidden.items():
                act = QAction(t.strip(), self)
                act.triggered.connect(
                    lambda checked=False, hk=k, ht=t:
                        self._set_tab_visible(hk, ht, True)
                )
                sub.addAction(act)

        menu.exec(bar.mapToGlobal(bar_pos))

    # ══════════════════════════════════════════════════════════════════
    #  PUBLIKT API (används av vyer och plugins)
    # ══════════════════════════════════════════════════════════════════

    def replace_tab_content(self, key: str, new_widget: QWidget) -> None:
        """Ersätter innehållet i en befintlig flik."""
        entry = self._tab_map.get(key)
        if not entry:
            log.warning("replace_tab_content: okänd nyckel '%s'", key)
            return
        scroll, old = entry
        scroll.takeWidget()
        old.deleteLater()
        scroll.setWidget(new_widget)
        self._tab_map[key] = (scroll, new_widget)
        if hasattr(self, "_placeholder_keys"):
            self._placeholder_keys.discard(key)

    def add_plugin_tab(
        self, widget: QWidget, title: str, key: str = ""
    ) -> None:
        """Lägger till en ny plugin-flik."""
        scroll = _wrap_scroll(widget)
        if key:
            self._tab_map[key] = (scroll, widget)
        self.tabs.addTab(scroll, title)
        self._refresh_tab_icons()

    def current_theme_dict(self) -> dict:
        """Aktuellt tema som dict (löser auto/system och beaktar förhandsvisning)."""
        active = getattr(self, "_active_theme", None)
        if isinstance(active, dict) and active:
            return dict(active)
        return resolve_theme(self._settings.get("theme", "dark"))

    def set_status(self, msg: str, timeout: int = 4000) -> None:
        """Visar ett meddelande i statusfältet (utan dekorativ emoji-ruta)."""
        self.statusBar().showMessage(strip_visual_prefix(msg), timeout)

    def _update_att_betala_bar(self) -> None:
        """
        Uppdaterar kärnsiffran i statusraden + tray-tooltipen.

        Appens enda jobb är att räkna ihop fakturor som ska
        betalas — därför står ATT BETALA permanent i huvudfönstrets
        statusrad (oavsett vald flik) och i tray-ikonens tooltip.
        Uppdateras vid varje fakturaändring via store-hooken.
        """
        try:
            from ui.invoices_helpers import (
                att_betala_summary,
                fmt_amount,
            )
        except Exception:
            try:
                from invoices_helpers import (  # type: ignore
                    att_betala_summary,
                    fmt_amount,
                )
            except Exception:
                return
        try:
            invoices = list(self._app.get_invoices() or [])
        except Exception:
            invoices = []
        summary = att_betala_summary(invoices)
        amount = fmt_amount(summary["total"])
        try:
            lbl = getattr(self, "_lbl_att_betala_bar", None)
            if lbl is None:
                lbl = QLabel()
                lbl.setFont(make_tabular_font(11, bold=True))
                lbl.setStyleSheet("padding:0 10px; background:transparent;")
                self.statusBar().insertPermanentWidget(0, lbl)
                self._lbl_att_betala_bar = lbl
            lbl.setText(
                tr(
                    "main.to_pay_bar",
                    amount=amount,
                    n=summary["count"],
                )
            )
        except Exception as exc:
            log.debug("_update_att_betala_bar statusrad: %s", exc)
        try:
            if hasattr(self, "tray"):
                if summary["count"]:
                    self.tray.setToolTip(
                        tr(
                            "tray.tooltip_due",
                            app=APP_NAME,
                            amount=amount,
                            n=summary["count"],
                        )
                    )
                else:
                    self.tray.setToolTip(
                        tr("tray.tooltip", app=APP_NAME)
                    )
        except Exception as exc:
            log.debug("_update_att_betala_bar tray: %s", exc)

    def get_invoices_view(self) -> QWidget | None:
        return self._invoices_view

    def get_suppliers_view(self) -> QWidget | None:
        return self._suppliers_view

    # ══════════════════════════════════════════════════════════════════
    #  SNABBAKTIONER
    # ══════════════════════════════════════════════════════════════════

    def _quick_new_supplier(self) -> None:
        """Öppnar leverantörsfliken och startar 'Ny leverantör'."""
        idx = self._tab_index("suppliers")
        if idx == -1:
            self._set_tab_visible(
                "suppliers", self._tab_title("suppliers"), True
            )
            idx = self._tab_index("suppliers")
        self.tabs.setCurrentIndex(idx)

        if self._suppliers_view and hasattr(
            self._suppliers_view, "_add_supplier"
        ):
            self._suppliers_view._add_supplier()
        else:
            QMessageBox.warning(
                self, tr("main.view_not_loaded"), tr("main.view_missing")
            )

    def _quick_new_invoice(self) -> None:
        """
        Öppnar fakturafliken och startar 'Ny faktura'.

        LEVERANTÖRSKONTROLL: minst en leverantör måste finnas innan
        en faktura kan registreras.
        """
        try:
            suppliers = self._app.get_suppliers()
        except Exception:
            suppliers = []

        if not suppliers:
            reply = QMessageBox.question(
                self,
                tr("main.no_supplier_title"),
                tr("main.no_supplier_body"),
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if reply == QMessageBox.StandardButton.Yes:
                self._quick_new_supplier()
            return

        idx = self._tab_index("invoices")
        if idx == -1:
            self._set_tab_visible(
                "invoices", self._tab_title("invoices"), True
            )
            idx = self._tab_index("invoices")
        self.tabs.setCurrentIndex(idx)

        if self._invoices_view and hasattr(
            self._invoices_view, "_add_invoice"
        ):
            self._invoices_view._add_invoice()
        else:
            QMessageBox.warning(
                self,
                tr("main.view_not_loaded"),
                tr("main.invoice_view_missing"),
            )

    # ══════════════════════════════════════════════════════════════════
    #  AUTOSTART
    # ══════════════════════════════════════════════════════════════════

    def _read_autostart_status(self) -> bool:
        """Läser faktisk OS-status via AutostartManager (app.py)."""
        try:
            if self._app and hasattr(self._app, "settings"):
                mgr = self._app.settings.get_autostart_manager()
            else:
                from app import AutostartManager
                mgr = AutostartManager()
            return mgr.is_enabled()
        except Exception:
            return bool(self._settings.get("startup", False))

    def _toggle_autostart(self, checked: bool) -> None:
        """Kryssruta i Inställningar-menyn → synka settings + OS."""
        mgr = None
        try:
            if self._app and hasattr(self._app, "settings"):
                result = self._app.settings.set("startup", checked)
                mgr = self._app.settings.get_autostart_manager()
                actual = bool(mgr.is_enabled())
            else:
                result = _set_autostart_os(checked)
                self._settings.set("startup", checked)
                actual = self._read_autostart_status()
        except Exception as exc:
            log.error("_toggle_autostart: %s", exc)
            self._sync_autostart_checkboxes(self._read_autostart_status())
            QMessageBox.warning(
                self, tr("main.autostart"),
                tr("main.autostart_error", error=exc)
            )
            return

        # En bevarad, gammal genväg gör is_enabled() sann även när
        # omskrivningen misslyckats. Kontrollera därför även resultatet
        # från själva ändringen innan en lyckad registrering meddelas.
        self._sync_autostart_checkboxes(actual)
        if result is False or actual != checked:
            if not checked:
                error_key = "main.autostart_disable_failed"
            elif actual:
                error_key = "main.autostart_update_failed"
            else:
                error_key = "main.autostart_failed"
            error = tr(error_key)
            self.set_status(error.splitlines()[0], 6000)
            QMessageBox.warning(self, tr("main.autostart"), error)
            return

        message = tr("main.autostart_on" if actual else "main.autostart_off")
        if mgr is not None:
            try:
                message = mgr.user_message(actual)
                if _i18n_language() == "en":
                    # app.py:s user_message är svenska — bygg EN-text här
                    if actual:
                        plan = mgr.plan()
                        if plan.get("resolved_method") == "direct":
                            message = tr(
                                "main.autostart_on_direct",
                                workdir=plan["working_directory"],
                                command=plan["os_command"],
                            )
                        else:
                            message = tr(
                                "main.autostart_on_full",
                                workdir=plan["working_directory"],
                                launcher=plan["launcher"],
                            )
                    else:
                        message = tr("main.autostart_off")
            except Exception as exc:
                log.debug("Autostart-beskrivning kunde inte byggas: %s", exc)
        txt = tr("main.on_check") if actual else tr("main.off")
        self.set_status(tr("main.autostart_status", state=txt), 4000)
        QMessageBox.information(self, tr("main.autostart"), message)

    def _set_autostart_method(self, method: str) -> None:
        """Byter autostart-metod; registrerar om hos OS om den är på."""
        ok = True
        error_message = None
        try:
            self._settings.set("autostart_method", method)
            if self._app and hasattr(self._app, "settings"):
                mgr = self._app.settings.get_autostart_manager()
                actual = bool(mgr.is_enabled())
                if actual or self._settings.get("startup", False):
                    ok = bool(mgr.set_enabled(True))
                    actual = bool(mgr.is_enabled())
                    ok = ok and actual
                self._sync_autostart_checkboxes(actual)
        except Exception as exc:
            log.error("_set_autostart_method: %s", exc)
            self._sync_autostart_checkboxes(self._read_autostart_status())
            ok = False
            error_message = tr("main.autostart_error", error=exc)
        for key, act in self._autostart_method_actions.items():
            act.setChecked(key == method)
        if not ok:
            message = error_message or tr("autostart.method_failed")
            self.set_status(message.splitlines()[0], 6000)
            QMessageBox.warning(self, tr("main.autostart"), message)
            return
        self.set_status(
            tr(
                "autostart.method_set",
                method=tr(f"autostart.method_{method}"),
            ),
            4000,
        )

    def _toggle_update_auto(self, checked: bool) -> None:
        """Kryss i Inställningar: automatisk versionskoll vid start."""
        try:
            self._settings.set("update_auto_check", checked)
        except Exception as exc:
            log.warning("_toggle_update_auto: %s", exc)

    def _toggle_auto_batch(self, checked: bool) -> None:
        """Kryss i Inställningar: automatisk batch-export på/av."""
        try:
            self._settings.set("auto_batch", checked)
        except Exception as exc:
            log.warning("_toggle_auto_batch: %s", exc)
        if checked:
            # Kör direkt en gång om något redan ligger och väntar
            QTimer.singleShot(800, self._maybe_auto_batch)

    def _maybe_auto_batch(self) -> None:
        """Startar autoexport i bakgrunden om funktionen är på och
        ingen körning redan pågår. Tyst när inget behöver göras."""
        try:
            if getattr(self, "_closing", False):
                return
            if not bool(self._settings.get("auto_batch", False)):
                return
            worker = self._auto_batch_worker
            if worker is not None and worker.isRunning():
                return
            from ui.auto_batch import AutoBatchWorker

            self._auto_batch_worker = AutoBatchWorker(
                self._app, parent=self
            )
            self._auto_batch_worker.done.connect(
                self._on_auto_batch_done
            )
            self._auto_batch_worker.failed.connect(
                lambda e: log.debug("AUTOBATCH tyst fel: %s", e)
            )
            self._auto_batch_worker.start()
        except Exception as exc:
            log.debug("_maybe_auto_batch: %s", exc)

    def _auto_batch_data_dir(self) -> Path:
        raw = "data"
        try:
            raw = self._app.settings.get("db_path", "data")
        except Exception:
            pass
        pth = Path(raw)
        return pth if pth.is_absolute() else PROJECT_DIR / pth

    def _on_auto_batch_done(self, results: list) -> None:
        """Applicerar Betald + historik + utskrift på huvudtråden."""
        from ui.invoices_helpers import (
            ExportHistoryManager, apply_credit_carryovers, combine_invoices,
            print_file,
        )
        messages: list[str] = []
        for item in results or []:
            batch = item["batch"]
            supplier = batch["supplier"]
            if not item["success"]:
                self.set_status(
                    tr(
                        "auto_batch.failed",
                        supplier=supplier,
                        error=str(item.get("error", ""))[:80],
                    ),
                    12000,
                )
                continue
            # Exporterade = Betald + flytt till leverantörens fil
            # i data/betalda/ (Historik, dubblettskydd vid import).
            # Originalet rörs inte vid export — det ligger kvar i
            # bevakade mappen; betalda spåras i JSON.
            paid = 0
            _engine = getattr(self._app, "invoices", None)
            _ids = list(item.get("settled_ids") or [
                str(inv.get("id"))
                for inv in batch["invoices"] if inv.get("id")
            ])
            _carryovers = list(item.get("credit_carryovers") or [])
            _hist_rows = list(item.get("exported_rows") or batch["invoices"])
            if _engine is not None and hasattr(
                _engine, "mark_exported_paid"
            ):
                try:
                    paid = int(
                        _engine.mark_exported_paid(
                            _ids, batch["payment_date"]
                        )
                    )
                except Exception as exc:
                    log.warning("AUTOBATCH betald: %s", exc)
            else:
                for rid in _ids:
                    try:
                        self._app.update_invoice(
                            rid,
                            {
                                "status": "Betald",
                                "payment_date": batch["payment_date"],
                            },
                        )
                        paid += 1
                    except Exception as exc:
                        log.warning("AUTOBATCH betald %s: %s", rid, exc)
            if _carryovers:
                apply_credit_carryovers(self._app, _carryovers)
            try:
                summary = combine_invoices(_hist_rows)
                ExportHistoryManager(
                    self._auto_batch_data_dir()
                ).record_export(
                    invoices=_hist_rows,
                    file_path=item["file_path"],
                    total_inv=summary["total_invoices"],
                    total_cred=summary["total_credits"],
                    att_betala=summary["net"],
                    suppliers=[supplier],
                    payment_date=batch["payment_date"],
                    credit_carryovers=_carryovers,
                )
            except Exception as exc:
                log.warning("AUTOBATCH historik: %s", exc)
            printed = False
            if batch["reason"] == "due":
                printed = print_file(item["file_path"])
            msg = tr("auto_batch.done", n=paid, supplier=supplier)
            if printed:
                msg += tr("auto_batch.printed")
            messages.append(msg)
        if messages:
            self.set_status("   ".join(messages), 12000)

    def _update_poll_tick(self) -> None:
        """Timtick: tyst koll (erbjud) + daglig auto-install (00:00)."""
        self._maybe_auto_update_check()
        self._maybe_daily_auto_update()

    def _maybe_daily_auto_update(self) -> None:
        """Autoupdatering 00:00 varje dag (användarkrav, besked 28).

        Vid första poll på/efter midnatt kollas GitHub — finns en
        uppdatering installeras den AUTOMATISKT (samma sha-verifierade
        flöde som dialogen: release-asset eller taggarkiv, aldrig
        main) och appen startas om. Ingen uppdatering → sloten
        förbrukas tyst. Avstängbar via update_auto_check.
        """
        try:
            if getattr(self, "_closing", False):
                return
            from ui.update_dialog import UpdateWorker
            sys.path.insert(0, str(PROJECT_DIR / "plugins"))
            import updater as _updater

            if not bool(self._settings.get("update_auto_check", True)):
                return
            worker = getattr(self, "_daily_update_worker", None)
            if worker is not None and worker.isRunning():
                return
            slot = _updater.daily_midnight_slot(
                datetime.datetime.now()
            )
            if not _updater.daily_auto_update_due(
                str(self._settings.get(
                    "update_last_auto_slot", "") or "")
            ):
                return
            self._daily_update_worker = UpdateWorker(
                "check", PROJECT_DIR, parent=self
            )
            self._daily_update_worker.check_done.connect(
                lambda result, slot=slot: self._on_daily_check_result(
                    result, slot
                )
            )
            self._daily_update_worker.failed.connect(
                lambda _e: log.debug(
                    "DAILYAUTO koll misslyckades (prövas igen vid "
                    "nästa timtick): %s", _e
                )
            )
            self._daily_update_worker.start()
        except Exception as exc:
            log.debug("_maybe_daily_auto_update: %s", exc)

    def _on_daily_check_result(self, result: dict, slot) -> None:
        try:
            import datetime as _dt

            self._settings.set(
                "update_last_auto_slot",
                slot.isoformat(timespec="seconds"),
            )
            # Förbrukar även den vanliga tysta kollens dygnskvot —
            # dagens 00:00-koll RÄKNAS som koll.
            self._settings.set(
                "update_last_check",
                _dt.datetime.now().isoformat(timespec="seconds"),
            )
        except Exception:
            pass
        if result.get("status") != "update":
            return
        release = dict(result)
        try:
            from ui.update_dialog import UpdateWorker, schedule_restart

            worker = UpdateWorker(
                "install", PROJECT_DIR, release=release, parent=self
            )
            self._daily_update_worker = worker
            worker.apply_done.connect(
                lambda report: self._on_daily_apply_done(report)
            )
            worker.failed.connect(
                lambda err: log.warning(
                    "DAILYAUTO installation misslyckades: %s", err
                )
            )
            worker.start()
            log.info(
                "DAILYAUTO: uppdatering %s hittad — installerar "
                "automatiskt (00:00-regeln)",
                release.get("tag", ""),
            )
            self._status(
                tr("update.daily_auto_started", tag=release.get("tag", ""))
            )
        except Exception as exc:
            log.warning("DAILYAUTO start misslyckades: %s", exc)
            self._pending_update = result

    def _on_daily_apply_done(self, report: dict) -> None:
        try:
            from ui.update_dialog import schedule_restart

            if report.get("failed"):
                log.warning(
                    "DAILYAUTO apply: %s filer misslyckades — "
                    "manuell uppdatering erbjuds vid nästa koll",
                    report.get("failed"),
                )
                self._status(tr("update.daily_auto_failed"))
                return
            log.info(
                "DAILYAUTO: klar (backup kvar=%s) — startar om",
                report.get("backup_kept"),
            )
            self._status(tr("update.daily_auto_done"))
            schedule_restart(PROJECT_DIR, delay_seconds=3.0)
            self.close()
        except Exception as exc:
            log.warning("DAILYAUTO omstart: %s", exc)

    def _maybe_auto_update_check(self) -> None:
        """Tyst bakgrundskoll — högst två gånger per dygn.

        Versionen står kvar på v1.0.0 medan filerna i releasen byts
        (ny commit under samma tagg), så kollen jämför alltid den
        installerade buildens commit mot releasens aktuella commit.
        Den körs vid start (om mogen) och vid timerns tick varje
        timme, men bara när minst 12 timmar gått sedan senaste
        GENOMFÖRDA koll — stämpeln sätts först när nätet svarat
        (se _on_auto_update_result), så en offline-start förbrukar
        ingen av de två gångerna. Aldrig ett felmeddelande vid
        tyst fel; hittas en ny version erbjuds den som förut."""
        try:
            if getattr(self, "_closing", False):
                return
            from ui.update_dialog import UpdateWorker
            sys.path.insert(0, str(PROJECT_DIR / "plugins"))
            import updater as _updater

            if not bool(self._settings.get("update_auto_check", True)):
                return
            worker = getattr(self, "_update_worker", None)
            if worker is not None and worker.isRunning():
                return  # en koll pågår redan
            if not _updater.auto_check_due(
                str(self._settings.get("update_last_check", "") or "")
            ):
                return  # kollat nyligen — två gånger per dygn räcker
            self._update_worker = UpdateWorker(
                "check", PROJECT_DIR, parent=self
            )
            self._update_worker.check_done.connect(
                self._on_auto_update_result
            )
            self._update_worker.failed.connect(
                lambda _e: log.debug("AUTOUPDATE tyst fel: %s", _e)
            )
            self._update_worker.start()
        except Exception as exc:
            log.debug("_maybe_auto_update_check: %s", exc)

    def _on_auto_update_result(self, result: dict) -> None:
        # Kollen är GENOMFÖRD (nätet svarade) — först nu räknas
        # den mot två gånger per dygn. En misslyckad koll
        # (offline) når aldrig hit, sätter ingen stämpel och
        # prövas igen vid nästa timtick.
        try:
            import datetime as _dt

            self._settings.set(
                "update_last_check",
                _dt.datetime.now().isoformat(timespec="seconds"),
            )
        except Exception:
            pass
        if result.get("status") != "update":
            return
        if self.isVisible():
            self._offer_update(result)
        else:
            # Startad i tray — erbjud när fönstret visas igen
            self._pending_update = result

    def _offer_update(self, result: dict) -> None:
        """Frågar vänligt; 'Installera nu' öppnar uppdateringsdialogen
        med resultatet ifyllt (ingen extra nätkoll)."""
        rel = result.get("release") or {}
        tag = str(rel.get("tag", ""))
        sha = str(rel.get("sha", ""))
        if sha:
            tag = f"{tag} ({sha[:7]})"
        box = QMessageBox(self)
        box.setWindowTitle(tr("update.found_title"))
        box.setText(tr("update.found_text", tag=tag))
        btn_install = box.addButton(
            tr("update.install_now"),
            QMessageBox.ButtonRole.AcceptRole,
        )
        box.addButton(
            tr("update.later"), QMessageBox.ButtonRole.RejectRole
        )
        box.exec()
        if box.clickedButton() is not btn_install:
            return
        try:
            from ui.update_dialog import UpdateDialog, schedule_restart
            dlg = UpdateDialog(
                self, PROJECT_DIR, APP_VERSION, initial_result=result
            )
            dlg.exec()
            if getattr(dlg, "restart_requested", False):
                if schedule_restart(PROJECT_DIR):
                    QTimer.singleShot(
                        400,
                        lambda: QApplication.instance().quit(),
                    )
                else:
                    # 100%-säkerhet: om omstartshjälparen inte kunde
                    # startas stängs appen ändå och användaren får veta
                    # att hen måste starta om manuellt — aldrig en
                    # tyst misslyckande som lämnar gammal version.
                    self._status(tr("update.restart_manual_needed"))
                    QTimer.singleShot(
                        400,
                        lambda: QApplication.instance().quit(),
                    )
        except Exception as exc:
            log.warning("_offer_update: %s", exc, exc_info=True)

    def showEvent(self, event) -> None:  # noqa: N802
        event.accept()
        super().showEvent(event)
        pending = getattr(self, "_pending_update", None)
        if pending is not None:
            self._pending_update = None
            QTimer.singleShot(
                600, lambda: self._offer_update(pending)
            )

    def _check_updates(self) -> None:
        """Öppnar dialogen 'Sök ny version' (uppdatering i appen)."""
        try:
            from ui.update_dialog import UpdateDialog, schedule_restart
            dlg = UpdateDialog(self, PROJECT_DIR, APP_VERSION)
            dlg.exec()
            if getattr(dlg, "restart_requested", False):
                if schedule_restart(PROJECT_DIR):
                    QTimer.singleShot(
                        400,
                        lambda: QApplication.instance().quit(),
                    )
                else:
                    # 100%-säkerhet: om omstartshjälparen inte kunde
                    # startas stängs appen ändå och användaren får veta
                    # att hen måste starta om manuellt.
                    self._status(tr("update.restart_manual_needed"))
                    QTimer.singleShot(
                        400,
                        lambda: QApplication.instance().quit(),
                    )
        except Exception as exc:
            log.warning("_check_updates: %s", exc, exc_info=True)
            # Aldrig tyst: saknas uppdateraren i den här kopian ska
            # användaren se det — inte tro att hen har senaste
            # versionen. (Release-paketet vaktas dessutom av
            # build_release.py + test_release_integrity.py.)
            try:
                QMessageBox.warning(
                    self, tr("update.title"),
                    tr("update.failed", error=str(exc)),
                )
            except Exception:
                pass

    def _sync_tray_behavior_actions(self) -> None:
        """Speglar kryssrutorna för systemfältsbeteendet i båda menyerna."""
        try:
            close_on = bool(self._settings.get("close_to_tray", True))
            min_on = bool(self._settings.get("minimize_to_tray", True))
        except Exception:
            return
        for name, value in (
            ("_act_close_to_tray", close_on),
            ("_tray_act_close_to_tray", close_on),
            ("_act_minimize_to_tray", min_on),
            ("_tray_act_minimize_to_tray", min_on),
        ):
            action = getattr(self, name, None)
            if action is not None:
                try:
                    action.setChecked(value)
                except Exception:
                    pass

    def _toggle_close_to_tray(self, checked: bool) -> None:
        """Kryssruta: göm till tray vid kryss."""
        self._settings.set("close_to_tray", checked)
        self._sync_tray_behavior_actions()
        self.set_status(
            tr(
                "main.close_tray_status",
                state=tr("main.on") if checked else tr("main.off_state"),
            ),
            4000,
        )
        log.info("close_to_tray → %s", checked)

    def _toggle_minimize_to_tray(self, checked: bool) -> None:
        """Kryssruta: göm till tray även vid minimering."""
        self._settings.set("minimize_to_tray", checked)
        self._sync_tray_behavior_actions()
        self.set_status(
            tr(
                "main.minimize_tray_status",
                state=tr("main.on") if checked else tr("main.off_state"),
            ),
            4000,
        )
        log.info("minimize_to_tray → %s", checked)

    def _toggle_trace_logging(self, checked: bool) -> None:
        """
        Kryssruta: logga VARJE tryck (TRACE) PÅ/AV.

        Sparas i settings.json → advanced_logger lyssnar på
        settings-ändringen och byter loggnivå DIREKT (ingen omstart).
        """
        self._settings.set("log_trace", checked)
        self.set_status(
            f"🔬  TRACE-loggning (varje tryck): "
            f"{'PÅ' if checked else 'AV'}", 5000
        )
        log.info("log_trace → %s", checked)

    def _toggle_clean_cache(self, checked: bool) -> None:
        """Kryssruta: Smart Cache-rensare PÅ/AV (tömmer cache vid avslut)."""
        self._settings.set("clean_cache_on_exit", checked)
        self.set_status(
            f"🧹  Töm cache vid avslut: {'PÅ' if checked else 'AV'}", 4000
        )
        log.info("clean_cache_on_exit → %s", checked)

    def _clean_cache_now(self, mode: str) -> None:
        """Manuell cache-rensning med smartfilter (old/all)."""
        stats: dict = {}
        try:
            if self._app is not None and hasattr(
                self._app, "clean_caches_now"
            ):
                stats = self._app.clean_caches_now(mode) or {}
        except Exception as exc:
            log.warning("_clean_cache_now(%s): %s", mode, exc)
        n = (
            int(stats.get("pycache_mappar", 0))
            + int(stats.get("pyc_filer", 0))
            + int(stats.get("tmp_filer", 0))
        )
        kb = float(stats.get("frigjorda_bytes", 0)) / 1024.0
        if mode == "old":
            msg = (
                f"🧹  Smartfilter: rensade {n} gamla cachefiler "
                f"(äldre än 1 dygn, {kb:.1f} KB) — färska rördes inte"
            )
        else:
            msg = f"🧹  Cache rensad: {n} filer ({kb:.1f} KB)"
        self.set_status(msg, 6000)
        log.info("CACHE_CLEAN_MANUAL mode=%s n=%d", mode, n)

    def set_autostart(self, enable: bool) -> None:
        """Programmatisk autostart-sättning (synkar även kryssrutorna)."""
        try:
            if self._app and hasattr(self._app, "settings"):
                result = self._app.settings.set("startup", enable)
            else:
                result = _set_autostart_os(enable)
                self._settings.set("startup", enable)
            if result is False:
                log.warning("set_autostart(%s) misslyckades", enable)
        except Exception as exc:
            log.error("set_autostart: %s", exc)
        actual = self._read_autostart_status()
        self._sync_autostart_checkboxes(actual)
        log.info("set_autostart önskat=%s OS-post=%s", enable, actual)

    def _sync_autostart_checkboxes(self, checked: bool) -> None:
        """Synkar autostart-kryssrutorna i meny och tray."""
        if hasattr(self, "_act_autostart"):
            self._act_autostart.setChecked(checked)
        if hasattr(self, "_tray_act_autostart"):
            self._tray_act_autostart.setChecked(checked)

    # ══════════════════════════════════════════════════════════════════
    #  SPRÅK  (svenska / engelska — byts direkt, ingen omstart)
    # ══════════════════════════════════════════════════════════════════

    def _set_language(self, code: str) -> None:
        """Byter gränssnittsspråk, sparar valet och ritar om texterna."""
        code = _i18n_set_language(code)
        try:
            self._settings.set("language", code)
        except Exception:
            pass
        self._retranslate_ui()
        self.set_status(tr("menu.language_changed"), 4000)
        log.info("Språk → %s", code)

    def _retranslate_ui(self) -> None:
        """
        Ritar om all text på aktuellt språk.

        Menyer/verktygsfält byggs om från grunden (samma byggmetoder
        som vid start), fliktitlar sätts om, platshållare byggs om och
        varje monterad vy får anropet retranslate() om den har ett.
        """
        # Menyer (inkl. Visa-menyn och krysslägen)
        self.menuBar().clear()
        self._build_menu_bar()
        # Verktygsfält
        if hasattr(self, "_toolbar"):
            self.removeToolBar(self._toolbar)
            self._toolbar.deleteLater()
        self._build_toolbar()
        # Fliktitlar (synliga) + dolda flikars titlar
        for key in list(self._hidden):
            self._hidden[key] = self._tab_title(key)
        for key, (scroll, _inner) in self._tab_map.items():
            idx = self.tabs.indexOf(scroll)
            if idx != -1:
                title = self._tab_title(key)
                self.tabs.setTabText(idx, title)
                self.tabs.setTabToolTip(idx, title)
        # Platshållare byggs om på nya språket
        for key in list(getattr(self, "_placeholder_keys", set())):
            self.replace_tab_content(key, self._make_placeholder(key))
            self._placeholder_keys.add(key)
        # Statusfältets text + donationsknapp
        if hasattr(self, "_status_info_lbl"):
            self._status_info_lbl.setText(
                tr(
                    "main.statusbar_info",
                    app=tr("app.name"),
                    version=APP_VERSION,
                    year=COPYRIGHT_YEAR,
                    platform=CURRENT_PLATFORM,
                )
            )
        if hasattr(self, "_btn_status_donate"):
            self._btn_status_donate.setText(tr("status.donate"))
        # Inställningsfliken (byggs om med nya texter + språkväljare)
        self._build_settings_panel()
        # Monterade vyer
        seen: set[int] = set()
        for _key, (_scroll, inner) in self._tab_map.items():
            if id(inner) in seen:
                continue
            seen.add(id(inner))
            fn = getattr(inner, "retranslate", None)
            if callable(fn):
                try:
                    fn()
                except Exception as exc:
                    log.warning("retranslate %s: %s", _key, exc)
        # Tray-menyn på nya språket
        if hasattr(self, "tray"):
            self.tray.setContextMenu(self._build_tray_menu())
        cur_theme = self.current_theme_dict()
        self._refresh_tab_icons(cur_theme)
        refresh_bound_icons(cur_theme)
        app_qt = QApplication.instance()
        if app_qt is not None:
            apply_font_size(
                app_qt, self._settings.get("font_size", 13)
            )

    # ══════════════════════════════════════════════════════════════════
    #  TEMA-MOTOR
    # ══════════════════════════════════════════════════════════════════

    def _apply_theme(self, name: str, save: bool = True) -> None:
        """Applicerar tema globalt och emitterar theme_changed."""
        if name not in VALID_THEMES:
            name = "dark"
        if save:
            self._settings.set("theme", name)

        theme = resolve_theme(name)
        self._active_theme = dict(theme)
        # Kom ihåg vilket KONKRET tema (dark/light) som nu applicerats —
        # så att 60-sekundersrefreshen kan hoppa över ommålning när
        # upplöst tema är oförändrat (annars målas hela fönstret om
        # i onödan och loggen spammas).
        self._last_resolved_theme = theme.get("name", name)
        inst = QApplication.instance()
        if inst is not None:
            install_clean_style(inst)
            apply_app_palette(theme)
            inst.setStyleSheet(build_stylesheet(theme))

        if getattr(self, "tray", None) is not None:
            # OS-anpassad ikon vid temabyte (samma motiv, rätt variant).
            try:
                self.tray.setIcon(
                    _app_tray_icon(
                        theme.get("tray_icon_color", "#58a6ff")
                    )
                )
            except Exception as exc:
                log.debug("tray icon on theme change: %s", exc)

        self._refresh_tab_icons(theme)
        refresh_bound_icons(theme)
        self._refresh_placeholder_icons(theme)
        self.theme_changed.emit(theme)
        if hasattr(self, "_theme_timer"):
            self._sync_theme_timer()
        if inst is not None:
            apply_font_size(
                inst, self._settings.get("font_size", 13)
            )
        log.info("Tema → %s", name)

    def _sync_theme_timer(self) -> None:
        """Kör bara tema-polltimern när temat står på auto/system."""
        timer = getattr(self, "_theme_timer", None)
        if timer is None:
            return
        try:
            mode = self._settings.get("theme", "dark")
            if mode in ("auto", "system") and self.isVisible():
                if not timer.isActive():
                    timer.start()
            elif timer.isActive():
                timer.stop()
        except Exception:
            pass

    def _connect_screen_signals(self) -> None:
        """Kopplar skärmbytes- och DPI-händelser när fönstret får en WindowHandle."""
        if getattr(self, "_screen_signals_connected", False):
            return
        try:
            wh = self.windowHandle()
            if wh is None:
                return
            wh.screenChanged.connect(self._on_screen_changed)
            self._connect_dpi_signals()
            self._screen_signals_connected = True
        except Exception:
            pass

    def _connect_dpi_signals(self) -> None:
        """Följer skalfaktorändringar i den aktiva skärmen.

        Windows tillåter "Ändra skalning" (100 % → 125 % …) i flygande
        utan att fönstret byter skärm — då levereras ingen
        ``screenChanged`` utan bara skärmens
        ``logicalDotsPerInchChanged``. Utan den här kopplingen blir
        ikoner, kolumner och fonthinging omskalade slarvigt tills
        nästa omstart.
        """
        try:
            app_qt = QApplication.instance()
            if app_qt is None:
                return
            scr = self.screen() or app_qt.primaryScreen()
            if scr is None:
                return
            if getattr(self, "_dpi_signal_screen", None) is scr:
                return
            old = getattr(self, "_dpi_signal_screen", None)
            if old is not None:
                try:
                    old.logicalDotsPerInchChanged.disconnect(
                        self._on_screen_changed
                    )
                except (RuntimeError, TypeError):
                    pass
            scr.logicalDotsPerInchChanged.connect(self._on_screen_changed)
            self._dpi_signal_screen = scr
        except Exception:
            pass

    def _on_screen_changed(self, _screen=None) -> None:
        """Anpassar fönsterstorlek, HiDPI-ikoner och kolumner till ny skärm."""
        try:
            # Flytt mellan skärmar → bind DPI-signalerna till den nya.
            self._connect_dpi_signals()
            if not self.isMaximized():
                scr = self.screen() or QApplication.primaryScreen()
                if scr is not None:
                    avail = scr.availableGeometry()
                    nw = min(self.width(), max(320, avail.width() - 24))
                    nh = min(self.height(), max(240, avail.height() - 24))
                    if nw != self.width() or nh != self.height():
                        self.resize(nw, nh)
            ensure_window_on_screen(self)
            theme = self.current_theme_dict()
            self._refresh_tab_icons(theme)
            refresh_bound_icons(theme)
            self._update_responsive_toolbar()
            # Skalfaktorn ändrades (bråkdel ↔ heltal) → typsnittets
            # hinting-preferens är inte längre optimal; applicera om.
            try:
                from ui.design import effective_dpr
            except ImportError:
                from design import effective_dpr  # type: ignore[no-redef]
            dpr_now = effective_dpr(widget=self)
            if getattr(self, "_last_screen_dpr", None) != dpr_now:
                self._last_screen_dpr = dpr_now
                app_qt = QApplication.instance()
                if app_qt is not None:
                    apply_font_size(
                        app_qt, self._settings.get("font_size", 13)
                    )
            cur = self.tabs.currentWidget() if hasattr(self, "tabs") else None
            if cur is not None:
                for inner in (cur, *cur.findChildren(QWidget)):
                    for fn_name in ("_fit_columns", "_apply_column_widths"):
                        fn = getattr(inner, fn_name, None)
                        if callable(fn):
                            fn()
                            break
        except Exception:
            pass

    def _trim_idle_caches(self) -> None:
        """Frigör bild- och ikoncacher när fönstret göms till systemfältet."""
        try:
            from PySide6.QtGui import QPixmapCache

            QPixmapCache.clear()
        except Exception:
            pass
        try:
            from ui.icons import clear_icon_caches

            clear_icon_caches()
        except Exception:
            pass
        try:
            for attr in ("_scan_import_view",):
                v = getattr(self, attr, None)
                if v is not None and hasattr(v, "trim_memory"):
                    v.trim_memory()
            for _k, (_s, inner) in getattr(self, "_tab_map", {}).items():
                if hasattr(inner, "trim_memory"):
                    inner.trim_memory()
        except Exception:
            pass

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._connect_screen_signals()
        try:
            bt = getattr(self, "_beat_timer", None)
            if bt is not None and not bt.isActive():
                bt.start()
            self._sync_theme_timer()
            self._update_responsive_toolbar()
        except Exception:
            pass

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        try:
            tt = getattr(self, "_theme_timer", None)
            if tt is not None and tt.isActive():
                tt.stop()
            bt = getattr(self, "_beat_timer", None)
            if bt is not None and bt.isActive():
                bt.stop()
            self._trim_idle_caches()
        except Exception:
            pass

    def _refresh_placeholder_icons(self, theme: dict) -> None:
        col = str(theme.get("accent", "#3d8bfd"))
        for key in list(getattr(self, "_placeholder_keys", set())):
            entry = self._tab_map.get(key)
            if not entry:
                continue
            _scroll, inner = entry
            lbl = inner.findChild(QLabel, "PlaceholderIcon")
            if lbl is not None:
                icon_name = getattr(lbl, "_icon_name", "")
                if icon_name:
                    lbl.setPixmap(icon_pixmap(icon_name, col, 64))

    def _refresh_auto_theme(self) -> None:
        """
        Var 60:e sekund: uppdatera auto/system-teman.

        Applicera OM och ENDAST OM det upplösta temat (dark/light)
        faktiskt har ändrats. Annars hoppar vi över — ingen onödig
        ommålning av hela fönstret och inget loggspam var 60:e sekund.
        """
        current = self._settings.get("theme", "dark")
        if current not in ("auto", "system"):
            return

        resolved_name = resolve_theme(current).get("name", current)
        if resolved_name == getattr(self, "_last_resolved_theme", None):
            # Samma konkreta tema som redan visas → gör ingenting.
            return

        self._apply_theme(current, save=False)

    # ══════════════════════════════════════════════════════════════════
    #  SYSTEM TRAY
    # ══════════════════════════════════════════════════════════════════

    def _schedule_tray_setup_retry(self, reason: str) -> None:
        """Retry tray registration while Windows/the desktop is starting."""
        attempts = int(getattr(self, "_tray_setup_retries", 0))
        if attempts >= 60:
            log.error(
                "SYSTEM_TRAY_SETUP_GAVE_UP: %s after %d retries",
                reason, attempts,
            )
            # Utan systemfält (t.ex. ett Linux-skrivbord utan
            # AppIndicator-stöd) får fönstret aldrig försvinna tyst:
            # säg det en gång i statusraden.
            if not getattr(self, "_tray_unavailable_notified", False):
                self._tray_unavailable_notified = True
                try:
                    self.set_status(tr("tray.unavailable"), 12000)
                except Exception:
                    pass
            return
        attempts += 1
        self._tray_setup_retries = attempts
        if attempts in (1, 10, 30):
            log.warning(
                "SYSTEM_TRAY_NOT_READY: %s; retry %d/60",
                reason, attempts,
            )
        timer = getattr(self, "_tray_retry_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._setup_tray)
            self._tray_retry_timer = timer
        timer.start(1000)

    def _setup_tray(self) -> None:
        """Create exactly one tray icon, retrying if the shell is not ready."""
        tray = getattr(self, "tray", None)
        if tray is not None:
            try:
                if tray.isVisible():
                    self._tray_setup_retries = 0
                    timer = getattr(self, "_tray_retry_timer", None)
                    if timer is not None:
                        timer.stop()
                    return
            except Exception:
                pass

        try:
            tray_available = QSystemTrayIcon.isSystemTrayAvailable()
        except Exception as exc:
            tray_available = False
            log.warning("Systemtraystatus kunde inte läsas: %s", exc)
        if not tray_available:
            self._schedule_tray_setup_retry("system tray is not available")
            return

        theme = resolve_theme(self._settings.get("theme", "dark"))
        # OS-anpassad ikon (monokrom mask på macOS, färgad annars).
        tray_icon = _app_tray_icon(
            theme.get("tray_icon_color", "#58a6ff")
        )
        if tray_icon is None or tray_icon.isNull():
            tray_icon = getattr(self, "_custom_icon", None)
        if tray_icon is None or tray_icon.isNull():
            tray_icon = _make_tray_icon(
                theme.get("tray_icon_color", "#58a6ff")
            )
        if tray is None:
            tray = QSystemTrayIcon(tray_icon, self)
            self.tray = tray
            tray.activated.connect(self._tray_activated)
        else:
            tray.setIcon(tray_icon)
        tray.setToolTip(tr("tray.tooltip", app=APP_NAME))
        tray.setContextMenu(self._build_tray_menu())
        tray.show()
        try:
            visible = bool(tray.isVisible())
        except Exception:
            visible = False
        if visible:
            self._tray_setup_retries = 0
            timer = getattr(self, "_tray_retry_timer", None)
            if timer is not None:
                timer.stop()
            log.info("SYSTEM_TRAY_ICON_SHOWN: app icon registered")
            if (
                getattr(self, "_startup_hide_guard_active", False)
                and getattr(self, "_startup_minimized_to_taskbar", False)
                and self._minimize_to_tray_enabled()
            ):
                self._startup_minimized_to_taskbar = False
                self.hide()
                log.info(
                    "SYSTEM_TRAY_LATE_HIDE: fönstret gömdes till systemfältet "
                    "efter fördröjd tray-start"
                )
        else:
            self._schedule_tray_setup_retry(
                "Qt did not report the tray icon visible after show()"
            )

    def _setting(self, key: str, default=None):
        """Läser en inställning utan att kräva en lagring i testmiljö."""
        return _setting_of(self, key, default)

    def _build_tray_menu(self) -> QMenu:
        """Systemfältsmenyn — byggs om vid språkbyte.

        (beskod 54) Menyn skapas MED parent (QMenu(self)) och
        sparas i self._tray_menu: utan parent kan PySide6:s GC
        förstöra menyn efter att _build_tray_menu returnerat —
        högerklick på tray-ikonen svarar då aldrig."""
        m = QMenu(self)

        a_show = QAction(tr("tray.show"), self)
        a_show.triggered.connect(self._bring_to_front)
        m.addAction(a_show)
        m.addSeparator()

        a_sup = QAction(tr("menu.new_supplier"), self)
        a_sup.triggered.connect(self._tray_new_supplier)
        m.addAction(a_sup)

        a_inv = QAction(tr("menu.new_invoice"), self)
        a_inv.triggered.connect(self._tray_new_invoice)
        m.addAction(a_inv)
        m.addSeparator()

        tm = m.addMenu(tr("tray.theme"))
        for key, label_key in [
            ("dark",   "menu.theme_dark"),
            ("light",  "menu.theme_light"),
            ("auto",   "menu.theme_auto"),
            ("system", "menu.theme_system"),
        ]:
            act = QAction(tr(label_key), self)
            act.triggered.connect(
                lambda checked=False, k=key: self._apply_theme(k)
            )
            tm.addAction(act)
        m.addSeparator()

        self._tray_act_autostart = QAction(tr("menu.autostart"), self)
        self._tray_act_autostart.setCheckable(True)
        self._tray_act_autostart.setChecked(self._read_autostart_status())
        self._tray_act_autostart.triggered.connect(
            self._tray_autostart_toggled
        )
        m.addAction(self._tray_act_autostart)
        m.addSeparator()

        a_backup = QAction(tr("tray.backup"), self)
        a_backup.triggered.connect(self._manual_backup)
        m.addAction(a_backup)

        a_exports = QAction(tr("tray.exports"), self)
        a_exports.triggered.connect(self._open_export_folder)
        m.addAction(a_exports)

        a_app_folder = QAction(tr("tray.app_folder"), self)
        a_app_folder.triggered.connect(self._open_app_folder)
        m.addAction(a_app_folder)

        a_update_tray = QAction(tr("menu.update"), self)
        a_update_tray.triggered.connect(self._tray_check_updates)
        m.addAction(a_update_tray)
        m.addSeparator()

        a_hide = QAction(tr("tray.minimize"), self)
        a_hide.triggered.connect(self.hide)
        m.addAction(a_hide)

        # Samma två beteenden som i Inställningar-menyn — nåbara direkt
        # från systemfältet, utan att öppna fönstret först.
        self._tray_act_close_to_tray = QAction(
            tr("tray.close_to_tray"), self
        )
        self._tray_act_close_to_tray.setCheckable(True)
        self._tray_act_close_to_tray.setChecked(
            bool(_setting_of(self, "close_to_tray", True))
        )
        self._tray_act_close_to_tray.triggered.connect(
            self._toggle_close_to_tray
        )
        m.addAction(self._tray_act_close_to_tray)

        self._tray_act_minimize_to_tray = QAction(
            tr("tray.minimize_to_tray"), self
        )
        self._tray_act_minimize_to_tray.setCheckable(True)
        self._tray_act_minimize_to_tray.setChecked(
            bool(_setting_of(self, "minimize_to_tray", True))
        )
        self._tray_act_minimize_to_tray.triggered.connect(
            self._toggle_minimize_to_tray
        )
        m.addAction(self._tray_act_minimize_to_tray)
        m.addSeparator()

        a_donate_tray = QAction(tr("menu.donate"), self)
        a_donate_tray.triggered.connect(lambda: open_donate_dialog(self))
        m.addAction(a_donate_tray)
        m.addSeparator()

        a_quit = QAction(tr("tray.quit"), self)
        a_quit.triggered.connect(self._force_exit)
        m.addAction(a_quit)
        self._tray_menu = m  # (beskod 54) GC-vakt: referensen dör annars
        return m

    def _tray_check_updates(self) -> None:
        # Uppdateringsdialogen behöver ett synligt fönster —
        # ta fram appen först, kör sedan samma flöde som
        # Hjälp → Sök ny version.
        self._bring_to_front()
        self._check_updates()

    def _tray_new_supplier(self) -> None:
        self._bring_to_front()
        self._quick_new_supplier()

    def _tray_new_invoice(self) -> None:
        self._bring_to_front()
        self._quick_new_invoice()

    def _tray_autostart_toggled(self, checked: bool) -> None:
        # _toggle_autostart synkar båda kryssrutorna med OS-resultatet.
        # Återställ inte till önskat läge om ändringen misslyckades.
        self._toggle_autostart(checked)

    def _tray_activated(
        self, reason: QSystemTrayIcon.ActivationReason
    ) -> None:
        """Enkelklick/dubbelklick på tray-ikonen → öppna fönstret.

        (beskod 54) Alltid en synlig verkan: fel i _bring_to_front
        får aldrig göra klicket dödsilent — fallback visar
        fönstret rakt av."""
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            try:
                self._bring_to_front()
            except Exception as exc:
                log.warning(
                    "TRAY_CLICK: _bring_to_front misslyckades (%s) — "
                    "visar fönstret direkt", exc,
                )
                try:
                    self.show()
                    self.raise_()
                    self.activateWindow()
                except Exception:
                    pass

    def _window_diag(self) -> dict:
        """(beskod 69) Tillståndsdiagnos för tray-visningsspåret —
        exakt de flaggor som avgör om visningen kan lyckas."""
        d: dict = {}
        try:
            d["minimized"] = bool(self.isMinimized())
            d["maximized"] = bool(self.isMaximized())
            d["visible"] = bool(self.isVisible())
            d["active"] = bool(self.isActiveWindow())
            try:
                st = int(self.windowState())
                names = []
                for flag, bit in (
                    ("minimized", 0x00000001),
                    ("maximized", 0x00000002),
                    ("fullscreen", 0x00000004),
                    ("active", 0x00000008),
                ):
                    if st & bit:
                        names.append(flag)
                d["state"] = "|".join(names) or "normal"
            except Exception:
                d["state"] = "?"
            g = self.geometry()
            d["geom"] = f"{g.x()},{g.y()} {g.width()}x{g.height()}"
            try:
                scr = self.screen()
                d["screen"] = str(scr.name()) if scr is not None else "?"
            except Exception:
                d["screen"] = "?"
            tray = getattr(self, "tray", None)
            d["tray"] = bool(
                tray is not None and tray.isVisible()
            )
        except Exception:
            d["diag_err"] = True
        return d

    def _bring_to_front(self) -> None:
        """Visar och fokuserar fönstret.

        (beskod 69) AVANCERAT SPÅR: varje väg loggas och uppskjutna
        kontroller rapporterar OM fönstret verkligen blev synligt
        och aktivt. Bakgrund: Windows nekar SetForegroundWindow
        TYST när anroparen saknar förgrunden (tray-klick ger den
        skallet) — fönstret blinkar till eller syns inte alls,
        även när Qt anmäller "aktiverat". Nu ser loggen exakt
        VAD som hände: väg (återställ/visa/redan synlig),
        andraförsök 120 ms senare och eftersyn 400 ms senare."""
        self._startup_hide_guard_active = False
        self._startup_minimized_to_taskbar = False
        self._tray_front_recovered = False  # (beskod 77) ny chans/-
        _trace("TRAY_SHOW", "Tar fram fönstret", logging.DEBUG,
               **self._window_diag())
        if self.isMinimized():
            if self.isMaximized():
                self.showMaximized()
            else:
                self.showNormal()
            _trace("TRAY_SHOW", "Återställde minimerat fönster",
                   logging.DEBUG, maximized=bool(self.isMaximized()))
        elif not self.isVisible():
            # show() respekterar sparat tillstånd (maximerat/normalt) —
            # showNormal() skulle tvinga ner ett maximerat fönster.
            self.show()
            _trace("TRAY_SHOW", "Visade gömt fönster", logging.DEBUG)
        # Även ett "synligt" fönster kan ligga på en bortkopplad
        # skärm — då är raise/activate verkningslösa. Skärmvakten
        # flyttar tillbaka det så tray-klick ALLTID visar fönstret.
        try:
            moved = ensure_window_on_screen(self)
            if moved:
                _trace("TRAY_SHOW",
                       "Fönstret låg på bortkopplad skärm — "
                       "flyttat till primärskärmen")
        except Exception:
            pass
        self.raise_()
        self.activateWindow()
        # (beskod 69) skallet kan återta förgrunden en stund efter
        # klicket — försök igen och verifiera sedan slutläget.
        try:
            QTimer.singleShot(120, self._tray_front_retry)
            QTimer.singleShot(400, self._tray_front_verify)
        except Exception:
            pass

    def _force_windows_foreground(self) -> bool:
        """(beskod 69) Windows-specifikt förgrundstvång.

        activateWindow() nekas ofta av Windows förgrundslås när
        appen inte har förgrunden (exakt vad ett tray-klick ger).
        Etablerad lösning: en engångs-Alt-händelse släpper låset
        och SetForegroundWindow tillåts sedan. False på andra OS
        eller vid fel — aldrig krasch."""
        if sys.platform != "win32":
            return False
        try:
            if getattr(self, "_tray_disable_windows_force", False):
                return False  # (beskod 69) avstängt under test
            import ctypes

            user32 = ctypes.windll.user32
            hwnd = int(self.winId())
            if not hwnd:
                return False
            # Alt ner + upp (VK_MENU=0x12, KEYEVENTF_KEYUP=0x02):
            # gör denna tråd "interaktiv" så låset släpper.
            user32.keybd_event(0x12, 0, 0, 0)
            user32.keybd_event(0x12, 0, 0x02, 0)
            ok = bool(user32.SetForegroundWindow(hwnd))
            err = int(user32.GetLastError()) if not ok else 0
            _trace(
                "TRAY_FOREGROUND",
                "Windows förgrundstvång utfört" if ok else
                "Windows nekade SetForegroundWindow",
                logging.INFO if ok else logging.WARNING,
                ok=ok, err=err,
            )
            return ok
        except Exception as exc:
            _trace("TRAY_FOREGROUND",
                   "förgrundstvång kastade fel", logging.DEBUG,
                   err=str(exc))
            return False

    def _tray_front_retry(self) -> None:
        """(beskod 69) Andraförsök 120 ms efter tray-klick."""
        try:
            if self.isActiveWindow():
                return
            before = self._window_diag()
            self.raise_()
            self.activateWindow()
            ok = self._force_windows_foreground()
            _trace("TRAY_SHOW_RETRY",
                   "Andraförsök utfört" if ok else
                   "Andraförsök skickat (Windows-tvång ej tillgängligt)",
                   logging.DEBUG, **before)
        except Exception as exc:
            _trace("TRAY_SHOW_RETRY",
                   "andraförsök kastade fel", logging.DEBUG,
                   err=str(exc))

    def _tray_front_verify(self) -> None:
        """(beskod 69) Eftersyn 400 ms efter tray-klick: slutläget
        rapporteras. Inte aktivt → VARNING i felloggen med hela
        diagnosen — SVARET på 'varför syns inte fönstret'."""
        try:
            d = self._window_diag()
            if d.get("active") and d.get("visible"):
                _trace("TRAY_SHOW_VERIFY",
                       "Fönstret synligt och aktivt", logging.DEBUG, **d)
                return
            _trace(
                "TRAY_SHOW_FAILED",
                "Fönstret blev inte aktivt efter tray-klick"
                + (" — syns men fokus nekades (Windows förgrundslås)"
                   if d.get("visible") else
                   " — INTE synligt (gömning/återställning snappade?)"),
                logging.WARNING, **d,
            )
            # (beskod 77) misslyckad visning ska ALDRIG vara
            # slutläget: ett utskeppat återhämtningsförsök visar
            # fönstret rakt av + släpper Windows förgrundslås, sedan
            # en sista eftersyn. EN gång per klick — ingen kedja.
            if not bool(getattr(self, "_tray_front_recovered", False)):
                self._tray_front_recovered = True
                QTimer.singleShot(600, self._tray_front_recover)
        except Exception as exc:
            _trace("TRAY_SHOW_VERIFY",
                   "eftersyn kastade fel", logging.DEBUG, err=str(exc))

    def _tray_front_recover(self) -> None:
        """(beskod 77) Sista utvägen när tray-klick inte fick fram
        fönstret: visa rakt av (showNormal/showMaximized), lyft fram
        och släpp Windows förgrundslås — därefter en sista eftersyn
        som rapporterar slutläget i loggen."""
        try:
            if self.isMinimized():
                if self.isMaximized():
                    self.showMaximized()
                else:
                    self.showNormal()
            else:
                self.show()
            self.raise_()
            self.activateWindow()
            self._force_windows_foreground()
            _trace(
                "TRAY_SHOW_RECOVER",
                "Återhämtning: fönstret visat rakt av",
                logging.DEBUG, **self._window_diag(),
            )
            QTimer.singleShot(500, self._tray_front_verify)
        except Exception as exc:
            _trace(
                "TRAY_SHOW_RECOVER",
                "återhämtning kastade fel", logging.DEBUG, err=str(exc),
            )

    def _minimize_to_tray_enabled(self) -> bool:
        """Ska minimering gömma fönstret till systemfältet?

        Standard PÅ (inställningen ``minimize_to_tray``). Kräver
        att tray-ikonen faktiskt finns och syns — utan systemfält
        minimeras fönstret som vanligt i stället för att försvinna.
        """
        settings = getattr(self, "_settings", None)
        try:
            if settings is not None and not bool(
                settings.get("minimize_to_tray", True)
            ):
                return False
        except Exception:
            pass
        # Samma skydd som closeEvent: en borttagen/osynlig tray-ikon
        # får aldrig göra att fönstret göms utan väg tillbaka.
        return self._visible_tray() is not None

    def changeEvent(self, event) -> None:  # noqa: N802
        """Minimera-knappen → göm till systemfältet (tray).

        Aktivitetsfältets ikon ska bara synas när appen är öppen:
        ett minimerat fönster göms därför helt till tray-ikonen,
        precis som krysset gör när 'Stäng till systemfältet' är
        på. Beteendet kan slås av i Inställningar — då minimeras
        fönstret som vanligt. Fönstret tas fram igen med ett
        klick på tray-ikonen.
        """
        super().changeEvent(event)
        try:
            if event.type() == QEvent.Type.WindowStateChange:
                if self.isMinimized():
                    if self._minimize_to_tray_enabled():
                        # Skjut upp gömmandet tills tillståndsbytet är
                        # klart — att gömma mitt i det kan lämna en
                        # spökikon kvar i aktivitetsfältet på Windows.
                        QTimer.singleShot(0, self._hide_minimized_to_tray)
                else:
                    self._startup_hide_guard_active = False
                    self._startup_minimized_to_taskbar = False
        except Exception:
            pass

    def _hide_minimized_to_tray(self) -> None:
        """Gömmer ett minimerat fönster till tray-ikonen.

        Körs uppskjutet efter minimeringshändelsen. Hann
        användaren återställa fönstret under tiden görs inget.
        """
        try:
            if not self.isMinimized():
                return
            self.hide()
            log.info("Minimerad till systemfältet (tray)")
        except Exception:
            pass

    def _visible_tray(self):
        """Systemfältsikonen om den finns OCH syns, annars None.

        ``hasattr(self, "tray")`` räcker inte: på skrivbord utan
        systemfält (t.ex. Linux utan AppIndicator) är ``tray`` satt
        men None eller osynlig. Då får krysset aldrig gömma fönstret
        i ett systemfält som inte finns — och aldrig krascha.
        """
        tray = getattr(self, "tray", None)
        if tray is None:
            return None
        try:
            return tray if tray.isVisible() else None
        except Exception:
            return None

    def closeEvent(self, event) -> None:
        """Kryss → göm till tray (om close_to_tray), annars avsluta."""
        close_to_tray = bool(self._settings.get("close_to_tray", True))
        tray = self._visible_tray()
        if close_to_tray and tray is not None:
            event.ignore()
            self.hide()
            try:
                tray.showMessage(
                    APP_NAME,
                    tr("tray.still_running"),
                    QSystemTrayIcon.MessageIcon.Information,
                    3000,
                )
            except Exception as exc:
                # Vissa Linux-skrivbord saknar meddelandestöd — appen
                # ska ändå ligga kvar i systemfältet.
                log.debug("tray.showMessage: %s", exc)
        else:
            self._closing = True
            self._save_geometry()
            wd = getattr(self, "_watchdog", None)
            if wd is not None:
                try:
                    wd.stop()
                except Exception:
                    pass
            for tname in (
                "_beat_timer", "_theme_timer", "_update_poll_timer",
                "_auto_batch_debounce", "_att_betala_timer",
                "_data_watch_timer", "_geometry_timer",
            ):
                t = getattr(self, tname, None)
                if t is not None:
                    try:
                        t.stop()
                    except Exception:
                        pass
            for wname in ("_update_worker", "_auto_batch_worker"):
                w = getattr(self, wname, None)
                if w is not None:
                    try:
                        if w.isRunning():
                            w.quit()
                            w.wait(1500)
                    except Exception:
                        pass
            has_tray = getattr(self, "tray", None)
            if has_tray is not None:
                try:
                    has_tray.hide()
                except Exception:
                    pass
            event.accept()

    def _force_exit(self) -> None:
        """Avsluta helt — med bekräftelse."""
        reply = QMessageBox.question(
            self,
            tr("main.quit_title"),
            tr("main.quit_body", app=APP_NAME),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._save_geometry()
            if self._watchdog is not None:
                self._watchdog.stop()
            tray = getattr(self, "tray", None)
            if tray is not None:
                try:
                    tray.hide()
                except Exception:
                    pass
            log.info("Programmet avslutas av användaren")
            QApplication.quit()

    # ══════════════════════════════════════════════════════════════════
    #  ACTIONER
    # ══════════════════════════════════════════════════════════════════

    def _refresh_all(self) -> None:
        """Läser om data/ från disk och uppdaterar alla vyer."""
        self.set_status(tr("main.reading"))
        summary = ""
        try:
            if hasattr(self._app, "rescan_data"):
                summary = self._app.rescan_data()
        except Exception as exc:
            log.error("rescan_data: %s", exc)
        # Emittera bara theme_changed när faktiskt upplöst tema ändrats
        # (annars triggas WindowWatcher + onödig ommålning vid varje rescan).
        cur_theme = self.current_theme_dict()
        if cur_theme.get("name") != getattr(self, "_last_resolved_theme", None):
            self._active_theme = dict(cur_theme)
            self._last_resolved_theme = cur_theme.get("name")
            self.theme_changed.emit(cur_theme)
        for key, (_, inner) in self._tab_map.items():
            for method in ("refresh", "_do_refresh"):
                if hasattr(inner, method):
                    try:
                        getattr(inner, method)()
                    except Exception as exc:
                        log.warning(
                            "refresh %s.%s: %s", key, method, exc
                        )
                    break
        self.set_status(
            f"✅  {summary}" if summary else f"✅  {tr('main.updated_status')}",
            6000,
        )
        self._update_att_betala_bar()

    def _import_status_backup_dialog(self) -> None:
        """(beskod 71) Välj mapp med statusbackup-filer och applicera.

        Statusbackuper är EN .jsonl per leverantör (bet/obetald,
        fylls på dagligen vid förändring). Vid ominstallation väljer
        användaren mappen (default: den gamla datamappens
        status_backup/) och appen applicerar statusarna på posterna
        som finns — skapar ALDRIG nya. Resultatet rapporteras i en
        dialog: antal filer, applicerade, betalningsdatum satta och
        saknade (med exempellista)."""
        from PySide6.QtWidgets import QFileDialog

        start = ""
        try:
            start = str(self._app.status_backup_dir())
        except Exception:
            start = str(Path.home())
        folder = QFileDialog.getExistingDirectory(
            self,
            tr("menu.import_status_backup"),
            start,
        )
        if not folder:
            return
        try:
            stats = self._app.import_status_backup(Path(folder))
        except Exception as exc:
            QMessageBox.critical(
                self, tr("main.backup_error_title"), str(exc)
            )
            return
        if stats.get("error"):
            QMessageBox.warning(
                self,
                tr("main.backup_title"),
                tr(
                    "status_backup.import_error",
                    err=str(stats["error"]),
                ),
            )
            return
        rows = ""
        if stats.get("missing"):
            rows = tr(
                "status_backup.import_missing_rows",
                rows="\n".join(
                    f"• {m}"
                    for m in (stats.get("missing_rows") or [])[:8]
                ),
            )
        QMessageBox.information(
            self,
            tr("main.backup_title"),
            tr(
                "status_backup.import_done",
                files=stats.get("files", 0),
                applied=stats.get("applied", 0),
                pd=stats.get("payment_dates", 0),
                missing=stats.get("missing", 0),
                rows=rows,
            ),
        )
        log.info(
            "STATUSBACKUP IMPORT klar: %s (mapp=%s)", stats, folder
        )

    def _manual_backup(self) -> None:
        """Skapar en backup via app.backup."""
        try:
            result = self._app.backup.create()
            if result:
                self.set_status(
                    tr("main.backup_status", name=result.name), 5000
                )
                QMessageBox.information(
                    self, tr("main.backup_title"),
                    tr("main.backup_created", path=str(result))
                )
            else:
                QMessageBox.warning(
                    self, tr("main.backup_title"), tr("main.backup_failed")
                )
        except AttributeError:
            QMessageBox.information(
                self, tr("main.backup_title"), tr("main.backup_missing_mod")
            )
        except Exception as exc:
            QMessageBox.critical(
                self, tr("main.backup_error_title"), str(exc)
            )

    def _open_export_folder(self) -> None:
        """Öppnar exports/ i appmappen. Aldrig en mapp utanför."""
        export_path = PROJECT_DIR / "exports"
        try:
            from ui.invoices_helpers import get_export_base
            export_path = get_export_base()
        except Exception:
            export_path.mkdir(parents=True, exist_ok=True)
        _open_path(export_path)
        self.set_status(tr("main.opening", path=export_path), 3000)

    def _open_app_folder(self) -> None:
        """Öppnar programmets rotmapp i filhanteraren."""
        _open_path(PROJECT_DIR)
        self.set_status(
            tr("main.opening", path=str(PROJECT_DIR)), 3000
        )

    def _open_log_file(self) -> None:
        """Öppnar app.log i OS:ets standardprogram."""
        for name in ("logs/app.log", "app.log"):
            p = PROJECT_DIR / name
            if p.exists():
                _open_path(p)
                return
        QMessageBox.information(
            self,
            tr("main.log_title"),
            tr("main.log_missing", path=PROJECT_DIR / "logs/app.log"),
        )

    # ══════════════════════════════════════════════════════════════════
    #  DIAGNOSTIK  ("Kopiera diagnostik" — Hjälp-menyn)
    # ══════════════════════════════════════════════════════════════════

    def _copy_diagnostics(self) -> None:
        """
        Kopierar komplett diagnostik till urklipp (idén från PDF reader
        Pro SPEC v2.1 §2.3). Texten kan klistras in i en felrapport
        eller en AI-chatt. Knappen får ALDRIG vara död — fallback bygger
        en minimidiagnostik lokalt.
        """
        text: str | None = None
        try:
            text = self._app.diagnostics()
        except Exception as exc:
            log.warning("app.diagnostics() föll tillbaka: %s", exc)
        if not text:
            text = (
                f"{APP_NAME} — DIAGNOSTIK (minimal)\n"
                f"Version   : {APP_VERSION}\n"
                f"Plattform : {CURRENT_PLATFORM}\n"
                f"Python    : {sys.version.split()[0]}\n"
                f"Tema      : {self._settings.get('theme', 'dark')}\n"
                f"Appmapp   : {PROJECT_DIR}\n"
            )
        try:
            QApplication.clipboard().setText(text)
            self.set_status(tr("main.diagnostics_status"), 6000)
            QMessageBox.information(
                self,
                tr("main.diagnostics_title"),
                tr("main.diagnostics_copied"),
            )
            log.info("DIAGNOSTICS_COPIED: %d tecken", len(text))
        except Exception as exc:
            log.error("_copy_diagnostics: %s", exc)
            QMessageBox.warning(
                self,
                tr("main.diagnostics_title"),
                tr("main.diagnostics_failed", error=exc),
            )

    # ══════════════════════════════════════════════════════════════════
    #  KORTKOMMANDON  (konfigurerbara via shortcuts.json)
    # ══════════════════════════════════════════════════════════════════

    def _shortcut_seq(self, action: str, fallback: str) -> QKeySequence:
        """Hämtar en kortkommando-sekvens från ShortcutManager (app.py)."""
        mgr = getattr(self._app, "shortcuts", None)
        if mgr is not None:
            try:
                seq = mgr.get(action)
                if seq:
                    return QKeySequence(seq)
            except Exception:
                pass
        return QKeySequence(fallback)

    def _build_shortcut_actions(self) -> None:
        """
        (Om)bygger alla QShortcut utifrån shortcuts.json:

        • Ctrl+1–7 : hoppa till flik (visar fliken om den är dold)
        • F5       : uppdatera alla vyer

        Anropas vid start och efter varje sparad genvägsändring.
        """
        # Ta bort gamla genvägar
        for sc in getattr(self, "_shortcut_objects", []):
            try:
                sc.deleteLater()
            except Exception:
                pass
        self._shortcut_objects = []

        tab_shortcuts = [
            ("tab_dashboard",     "dashboard"),
            ("tab_fakturor",      "invoices"),
            ("tab_historik",      "history"),
            ("tab_leverantorer",  "suppliers"),
            ("tab_import",        "import_tab"),
            ("tab_logg",          "log_tab"),
            ("tab_installningar", "settings_tab"),
        ]
        fallback = [
            "Ctrl+1", "Ctrl+2", "Ctrl+3", "Ctrl+4",
            "Ctrl+5", "Ctrl+6", "Ctrl+7",
        ]
        for i, (action, key) in enumerate(tab_shortcuts):
            seq = self._shortcut_seq(action, fallback[i])
            if seq.isEmpty():
                continue
            sc = QShortcut(seq, self)
            sc.activated.connect(
                lambda k=key: self._goto_tab(k, self._tab_title(k))
            )
            self._shortcut_objects.append(sc)

        seq = self._shortcut_seq("uppdatera", "F5")
        if not seq.isEmpty():
            sc = QShortcut(seq, self)
            sc.activated.connect(self._refresh_all)
            self._shortcut_objects.append(sc)

        log.debug(
            "Kortkommandon aktiva: %d st", len(self._shortcut_objects)
        )

    def _goto_tab(self, key: str, title: str) -> None:
        """Hoppa till flik — visar den först om den är dold."""
        idx = self._tab_index(key)
        if idx == -1:
            self._set_tab_visible(key, title, True)
            idx = self._tab_index(key)
        if idx != -1:
            self.tabs.setCurrentIndex(idx)

    # ══════════════════════════════════════════════════════════════════
    #  INSTÄLLNINGSFLIKEN  (kortkommandon + plugin-återställning)
    # ══════════════════════════════════════════════════════════════════

    # ── Exportmapp (beskod 56) ──────────────────────────────────────

    def _effective_export_dir(self) -> str:
        """Den aktuella exportmappen (app.export_dir eller
        invoices_helpers-standard)."""
        try:
            fn = getattr(self._app, "export_dir", None)
            if callable(fn):
                return str(fn())
        except Exception:
            pass
        try:
            from ui.invoices_helpers import get_export_base

            return str(get_export_base())
        except Exception:
            return ""

    def _refresh_export_dir_label(self) -> None:
        try:
            chosen_fn = getattr(self._app, "export_dir_chosen", None)
            chosen = True
            if callable(chosen_fn):
                try:
                    chosen = bool(chosen_fn())
                except Exception:
                    chosen = True
            if not chosen:
                # (beskod 58) tydlig hint: inget flyttas ännu
                self._lbl_export_dir.setText(
                    tr("settings.export_hint")
                )
            else:
                self._lbl_export_dir.setText(tr(
                    "settings.export_current",
                    path=self._effective_export_dir(),
                ))
        except Exception:
            pass

    def _pick_export_folder(self) -> None:
        """(beskod 56) Välj exportmapp i Inställningar.

        Spara i settings["export_path"] — används av PDF-export,
        data-export och Klara-arkivet (betalda per leverantör +
        dubbletter). Aldrig tyst: statusraden bekräftar valet."""
        try:
            from PySide6.QtWidgets import QFileDialog

            picked = QFileDialog.getExistingDirectory(
                self,
                tr("settings.export_pick"),
                self._effective_export_dir() or "",
            )
            if not picked:
                return
            setter = getattr(self._app, "set_setting", None)
            if callable(setter):
                setter("export_path", picked)
            self._refresh_export_dir_label()
            try:
                self.set_status(
                    tr("settings.export_saved", path=picked), 6000
                )
            except Exception:
                pass
            log.info(
                "EXPORTMAPP: vald %s (settings.export_path)", picked,
            )
        except Exception as exc:
            log.warning("export folder pick: %s", exc)

    def _open_export_folder(self) -> None:
        try:
            from ui.invoices_helpers import open_folder

            open_folder(self._effective_export_dir())
        except Exception as exc:
            log.warning("export folder open: %s", exc)

    def _build_settings_panel(self) -> None:
        """
        Bygger Inställningar-flikens innehåll:

        • Textstorlek    — direkt skalning med rad-/kontrollhöjder
        • Kortkommandon  — redigerbar tabell, sparas i shortcuts.json
        • Plugins        — status + återställning av 3-strikes-spärrade

        Flaggan _settings_tab_custom talar om för plugins (t.ex.
        advanced_logger) att fliken har EGET innehåll och inte får
        skrivas över — loggvyn blir då en separat flik i stället.
        """
        self._settings_tab_custom = True
        cur_theme = self.current_theme_dict()
        panel = QWidget()
        root = QVBoxLayout(panel)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(8)
        _hdr_font = _font(17, bold=True)
        try:
            try:
                from ui.design import (
                    FlowLayout as _Flow,
                    ICON_HEADER_PX as _HDR_PX,
                    app_icon_pixmap as _app_pix,
                    header_font as _hdr_fn,
                )
            except ImportError:
                from design import (  # type: ignore[no-redef]
                    FlowLayout as _Flow,
                    ICON_HEADER_PX as _HDR_PX,
                    app_icon_pixmap as _app_pix,
                    header_font as _hdr_fn,
                )
            _pix = _app_pix(_HDR_PX)
            _hdr_font = _hdr_fn()
            if not _pix.isNull():
                _mark = QLabel()
                _mark.setPixmap(_pix)
                _mark.setStyleSheet("background:transparent;")
                head.addWidget(_mark)
        except Exception:
            _Flow = QHBoxLayout  # type: ignore[assignment]
        hdr = QLabel(tr("settings.title"))
        hdr.setFont(_hdr_font)
        head.addWidget(hdr)
        head.addStretch(1)
        root.addLayout(head)

        # ── Språk + Textstorlek sida vid sida på bred/normalskärm ────
        top_grid = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        top_grid.setSpacing(10)
        self._settings_top_row = top_grid

        box_lang = QGroupBox(tr("settings.language"))
        v_lang = QHBoxLayout(box_lang)
        self._lang_combo = QComboBox()
        for code in ("sv", "en"):
            self._lang_combo.addItem(_LANGUAGE_NAMES[code], code)
        self._lang_combo.setCurrentIndex(
            0 if _i18n_language() == "sv" else 1
        )
        self._lang_combo.currentIndexChanged.connect(
            lambda i: self._set_language(
                self._lang_combo.itemData(i) or "sv"
            )
        )
        lbl_lang_hint = QLabel(tr("settings.language_hint"))
        lbl_lang_hint.setProperty("muted", True)
        lbl_lang_hint.setWordWrap(True)
        lbl_lang_hint.setStyleSheet("background:transparent;")
        v_lang.addWidget(self._lang_combo)
        v_lang.addWidget(lbl_lang_hint, stretch=1)
        top_grid.addWidget(box_lang, 1)

        box_text = QGroupBox(tr("settings.text_size"))
        v_text = QHBoxLayout(box_text)
        self._font_size_combo = QComboBox()
        size_labels = {
            11: "settings.text_size_small",
            13: "settings.text_size_standard",
            15: "settings.text_size_large",
            17: "settings.text_size_extra_large",
        }
        for size in FONT_SIZE_CHOICES:
            self._font_size_combo.addItem(tr(size_labels[size]), size)
        current_size = normalize_font_size(
            self._settings.get("font_size", 13)
        )
        current_index = self._font_size_combo.findData(current_size)
        self._font_size_combo.setCurrentIndex(max(0, current_index))
        self._font_size_combo.currentIndexChanged.connect(
            self._font_size_changed
        )
        v_text.addWidget(self._font_size_combo)
        lbl_text_hint = QLabel(tr("settings.text_size_hint"))
        lbl_text_hint.setWordWrap(True)
        lbl_text_hint.setProperty("muted", True)
        lbl_text_hint.setStyleSheet("background:transparent;")
        v_text.addWidget(lbl_text_hint, stretch=1)
        top_grid.addWidget(box_text, 1)
        root.addLayout(top_grid)

        # ── Donation (frivilligt stöd) ────────────────────────────────
        box_donate = QGroupBox(tr("settings.donate_group"))
        v_donate = QHBoxLayout(box_donate)
        v_donate.setSpacing(12)
        lbl_donate = QLabel(tr("settings.donate_text"))
        lbl_donate.setWordWrap(True)
        lbl_donate.setStyleSheet("background:transparent;")
        btn_donate_settings = QPushButton(tr("settings.donate_open"))
        btn_donate_settings.setObjectName("DonateButton")
        btn_donate_settings.setCursor(
            QCursor(Qt.CursorShape.PointingHandCursor)
        )
        bind_icon(
            btn_donate_settings, "donate", role="on_gold",
            size=15, theme=cur_theme,
        )
        btn_donate_settings.clicked.connect(
            lambda: open_donate_dialog(self)
        )
        v_donate.addWidget(lbl_donate, stretch=1)
        v_donate.addWidget(btn_donate_settings)
        root.addWidget(box_donate)

        # (beskod 56) Exportmapp — valbar: PDF-exporter, data-export
        # och Klara-arkivet (betalda per leverantör + dubbletter).
        box_export = QGroupBox(tr("settings.export_group"))
        v_export = QHBoxLayout(box_export)
        v_export.setSpacing(12)
        self._lbl_export_dir = QLabel()
        self._lbl_export_dir.setWordWrap(True)
        self._lbl_export_dir.setProperty("muted", True)
        self._lbl_export_dir.setStyleSheet("background:transparent;")
        btn_export_pick = QPushButton(tr("settings.export_pick"))
        btn_export_pick.setMinimumHeight(36)
        bind_icon(btn_export_pick, "folder", size=15, theme=cur_theme)
        btn_export_pick.clicked.connect(self._pick_export_folder)
        btn_export_open = QPushButton(tr("settings.export_open"))
        btn_export_open.setMinimumHeight(36)
        bind_icon(btn_export_open, "folder", size=15, theme=cur_theme)
        btn_export_open.clicked.connect(self._open_export_folder)
        v_export.addWidget(self._lbl_export_dir, stretch=1)
        v_export.addWidget(btn_export_pick)
        v_export.addWidget(btn_export_open)
        root.addWidget(box_export)
        self._refresh_export_dir_label()

        # (beskod 85) Standardkurser — USD 11,5 SEK (användarens
        # standard) + valfri EUR-kurs, justerbara i Inställningar.
        # Sparas i settings["exchange_rates"] som vinner över den
        # inbyggda standarden i registreringsdialogens förifyllnad.
        from ui.invoices_helpers import DEFAULT_EXCHANGE_RATES
        box_rates = QGroupBox(tr("settings.rates_group"))
        v_rates = QVBoxLayout(box_rates)
        v_rates.setSpacing(8)
        rates_grid = QHBoxLayout()
        rates_grid.setSpacing(12)
        self._edit_rate_usd = QLineEdit()
        self._edit_rate_usd.setFont(make_tabular_font(12, True))
        self._edit_rate_usd.setMinimumHeight(36)
        self._edit_rate_usd.setMaximumWidth(120)
        self._edit_rate_eur = QLineEdit()
        self._edit_rate_eur.setFont(make_tabular_font(12, True))
        self._edit_rate_eur.setMinimumHeight(36)
        self._edit_rate_eur.setMaximumWidth(120)
        try:
            saved_rates = dict(
                self._settings.get("exchange_rates", {}) or {}
            )
        except Exception:
            saved_rates = {}
        usd_now = saved_rates.get("USD", DEFAULT_EXCHANGE_RATES["USD"])
        self._edit_rate_usd.setText(
            str(usd_now).replace(".", ",")
        )
        self._edit_rate_eur.setText(
            str(saved_rates.get("EUR", "")).replace(".", ",")
        )
        lbl_usd = QLabel(tr("settings.rates_usd"))
        lbl_eur = QLabel(tr("settings.rates_eur"))
        rates_grid.addWidget(lbl_usd)
        rates_grid.addWidget(self._edit_rate_usd)
        rates_grid.addSpacing(16)
        rates_grid.addWidget(lbl_eur)
        rates_grid.addWidget(self._edit_rate_eur)
        rates_grid.addStretch(1)
        btn_rates_save = QPushButton(tr("settings.rates_save"))
        btn_rates_save.setMinimumHeight(36)
        bind_icon(btn_rates_save, "check", size=14, theme=cur_theme)
        btn_rates_save.clicked.connect(self._save_default_rates)
        rates_grid.addWidget(btn_rates_save)
        v_rates.addLayout(rates_grid)
        lbl_rates_hint = QLabel(tr("settings.rates_hint"))
        lbl_rates_hint.setWordWrap(True)
        lbl_rates_hint.setProperty("muted", True)
        lbl_rates_hint.setStyleSheet("background:transparent;")
        v_rates.addWidget(lbl_rates_hint)
        root.addWidget(box_rates)

        # ── GitHub PDF-uppladdning (beskod 83) ──────────────────────
        box_gh = QGroupBox(tr("settings.github_pdf"))
        v_gh = QVBoxLayout(box_gh)
        v_gh.setSpacing(8)
        gh_grid = QGridLayout()
        gh_grid.setSpacing(8)
        self._edit_gh_repo = QLineEdit()
        self._edit_gh_repo.setFont(make_tabular_font(12, True))
        self._edit_gh_repo.setMinimumHeight(36)
        self._edit_gh_repo.setPlaceholderText(tr("settings.github_repo"))
        self._edit_gh_token = QLineEdit()
        self._edit_gh_token.setFont(make_tabular_font(12))
        self._edit_gh_token.setMinimumHeight(36)
        self._edit_gh_token.setEchoMode(
            QLineEdit.EchoMode.Password
        )
        self._edit_gh_token.setPlaceholderText(tr("settings.github_token"))
        self._edit_gh_subdir = QLineEdit()
        self._edit_gh_subdir.setFont(make_tabular_font(12))
        self._edit_gh_subdir.setMinimumHeight(36)
        self._edit_gh_subdir.setMaximumWidth(160)
        lbl_repo = QLabel(tr("settings.github_repo"))
        lbl_token = QLabel(tr("settings.github_token"))
        lbl_subdir = QLabel(tr("settings.github_subdir"))
        gh_grid.addWidget(lbl_repo, 0, 0)
        gh_grid.addWidget(self._edit_gh_repo, 0, 1)
        gh_grid.addWidget(lbl_token, 1, 0)
        gh_grid.addWidget(self._edit_gh_token, 1, 1)
        gh_grid.addWidget(lbl_subdir, 2, 0)
        gh_grid.addWidget(self._edit_gh_subdir, 2, 1)
        v_gh.addLayout(gh_grid)
        try:
            self._edit_gh_repo.setText(
                str(self._settings.get("github_repo", "") or "")
            )
            self._edit_gh_token.setText(
                str(self._settings.get("github_token", "") or "")
            )
            self._edit_gh_subdir.setText(
                str(self._settings.get("github_pdf_subdir", "invoices")
                    or "invoices")
            )
        except Exception:
            pass
        self._chk_gh_cleanup = QCheckBox(
            tr("settings.github_cleanup_local")
        )
        self._chk_gh_cleanup.setChecked(
            bool(self._settings.get("github_pdf_cleanup_local", True))
        )
        v_gh.addWidget(self._chk_gh_cleanup)
        lbl_gh_hint = QLabel(tr("settings.github_token_hint"))
        lbl_gh_hint.setWordWrap(True)
        lbl_gh_hint.setProperty("muted", True)
        lbl_gh_hint.setStyleSheet("background:transparent;")
        v_gh.addWidget(lbl_gh_hint)
        btn_gh_save = QPushButton(tr("settings.rates_save"))
        btn_gh_save.setMinimumHeight(36)
        bind_icon(btn_gh_save, "check", size=14, theme=cur_theme)
        btn_gh_save.clicked.connect(self._save_github_pdf_settings)
        v_gh.addWidget(btn_gh_save)
        root.addWidget(box_gh)

        # ── Allmänna inställningar (beskod 84) ───────────────────────
        # Många inställningar som tidigare enbart fanns i meny/tray
        # syns nu här i Inställningar-fliken så användaren kan se och
        # ändra alla val på ett ställe.
        box_gen = QGroupBox(tr("settings.general"))
        v_gen = QVBoxLayout(box_gen)
        v_gen.setSpacing(8)
        gen_grid = QGridLayout()
        gen_grid.setSpacing(8)

        # Tema
        self._theme_combo = QComboBox()
        for _th in VALID_THEMES:
            self._theme_combo.addItem(_th.capitalize(), _th)
        self._theme_combo.setCurrentIndex(
            max(0, self._theme_combo.findData(
                str(self._settings.get("theme", "dark"))))
        )
        self._theme_combo.currentIndexChanged.connect(
            lambda i: self._apply_theme(
                self._theme_combo.itemData(i) or "dark"
            )
        )
        gen_grid.addWidget(QLabel(tr("settings.theme")), 0, 0)
        gen_grid.addWidget(self._theme_combo, 0, 1)

        # Autostart + metod
        self._chk_autostart = QCheckBox(tr("settings.autostart"))
        self._chk_autostart.setChecked(self._read_autostart_status())
        self._chk_autostart.toggled.connect(self._toggle_autostart)
        gen_grid.addWidget(self._chk_autostart, 1, 0, 1, 2)
        self._autostart_method_combo = QComboBox()
        for _m in ("auto", "direct", "launcher"):
            self._autostart_method_combo.addItem(
                tr(f"autostart.method_{_m}"), _m
            )
        self._autostart_method_combo.setCurrentIndex(
            max(0, self._autostart_method_combo.findData(
                str(self._settings.get("autostart_method", "auto"))))
        )
        self._autostart_method_combo.currentIndexChanged.connect(
            lambda i: self._set_autostart_method(
                self._autostart_method_combo.itemData(i) or "auto"
            )
        )
        gen_grid.addWidget(
            QLabel(tr("settings.autostart_method")), 2, 0
        )
        gen_grid.addWidget(self._autostart_method_combo, 2, 1)

        # Uppdatering / batch / logg / cache
        self._chk_update_auto = QCheckBox(tr("settings.update_auto"))
        self._chk_update_auto.setChecked(
            bool(self._settings.get("update_auto_check", True))
        )
        self._chk_update_auto.toggled.connect(self._toggle_update_auto)
        gen_grid.addWidget(self._chk_update_auto, 3, 0, 1, 2)

        self._chk_auto_batch = QCheckBox(tr("settings.auto_batch"))
        self._chk_auto_batch.setChecked(
            bool(self._settings.get("auto_batch", False))
        )
        self._chk_auto_batch.toggled.connect(self._toggle_auto_batch)
        gen_grid.addWidget(self._chk_auto_batch, 4, 0, 1, 2)

        self._chk_trace = QCheckBox(tr("settings.trace_log"))
        self._chk_trace.setChecked(
            bool(self._settings.get("log_trace", True))
        )
        self._chk_trace.toggled.connect(self._toggle_trace_logging)
        gen_grid.addWidget(self._chk_trace, 5, 0, 1, 2)

        self._chk_clean_cache = QCheckBox(tr("settings.clean_cache_exit"))
        self._chk_clean_cache.setChecked(
            bool(self._settings.get("clean_cache_on_exit", True))
        )
        self._chk_clean_cache.toggled.connect(self._toggle_clean_cache)
        gen_grid.addWidget(self._chk_clean_cache, 6, 0, 1, 2)

        v_gen.addLayout(gen_grid)

        # Avancerade numeric-inställningar + företag i en rad
        adv_grid = QHBoxLayout()
        adv_grid.setSpacing(12)
        self._spin_notify = QSpinBox()
        self._spin_notify.setRange(0, 90)
        self._spin_notify.setValue(
            int(self._settings.get("notify_due_days", 3))
        )
        self._spin_notify.valueChanged.connect(
            lambda v: self._save_numeric_setting(
                "notify_due_days", v
            )
        )
        adv_grid.addWidget(QLabel(tr("settings.notify_due_days")))
        adv_grid.addWidget(self._spin_notify)
        self._combo_rounding = QComboBox()
        for _r in ("exact", "hel", "50", "100"):
            self._combo_rounding.addItem(_r, _r)
        self._combo_rounding.setCurrentIndex(
            max(0, self._combo_rounding.findData(
                str(self._settings.get("pdf_rounding", "exact"))))
        )
        self._combo_rounding.currentIndexChanged.connect(
            lambda i: self._save_numeric_setting(
                "pdf_rounding", self._combo_rounding.itemData(i) or "exact"
            )
        )
        adv_grid.addWidget(QLabel(tr("settings.pdf_rounding")))
        adv_grid.addWidget(self._combo_rounding)
        self._spin_backup_keep = QSpinBox()
        self._spin_backup_keep.setRange(0, 200)
        self._spin_backup_keep.setValue(
            int(self._settings.get("backup_keep", 10))
        )
        adv_grid.addWidget(QLabel(tr("settings.backup_keep")))
        adv_grid.addWidget(self._spin_backup_keep)
        self._spin_archive_exp = QSpinBox()
        self._spin_archive_exp.setRange(0, 365)
        self._spin_archive_exp.setValue(
            int(self._settings.get("archive_exports_days", 10))
        )
        adv_grid.addWidget(
            QLabel(tr("settings.archive_exports_days"))
        )
        adv_grid.addWidget(self._spin_archive_exp)
        self._spin_archive_bak = QSpinBox()
        self._spin_archive_bak.setRange(0, 365)
        self._spin_archive_bak.setValue(
            int(self._settings.get("archive_backups_days", 3))
        )
        adv_grid.addWidget(
            QLabel(tr("settings.archive_backups_days"))
        )
        adv_grid.addWidget(self._spin_archive_bak)
        self._spin_cache_keep = QSpinBox()
        self._spin_cache_keep.setRange(0, 90)
        self._spin_cache_keep.setValue(
            int(self._settings.get("pycache_keep_days", 3))
        )
        adv_grid.addWidget(QLabel(tr("settings.cache_keep_days")))
        adv_grid.addWidget(self._spin_cache_keep)
        v_gen.addLayout(adv_grid)

        # Samla numeric-inställningarna och spara vid ändring av
        # backup-relaterade spinboxes.
        for _w in (
            self._spin_notify, self._combo_rounding,
            self._spin_backup_keep, self._spin_archive_exp,
            self._spin_archive_bak, self._spin_cache_keep,
        ):
            _w.valueChanged.connect(self._save_numeric_settings)
            _w.currentIndexChanged.connect(
                self._save_numeric_settings
            )

        # Företag
        comp_grid = QGridLayout()
        comp_grid.setSpacing(8)
        self._edit_company = QLineEdit()
        self._edit_company.setFont(make_tabular_font(12))
        self._edit_company.setMinimumHeight(36)
        self._edit_org = QLineEdit()
        self._edit_org.setFont(make_tabular_font(12))
        self._edit_org.setMinimumHeight(36)
        self._combo_currency = QComboBox()
        for _c in ("SEK", "USD", "EUR", "NOK", "DKK"):
            self._combo_currency.addItem(_c, _c)
        try:
            self._edit_company.setText(
                str(self._settings.get("company_name", "") or "")
            )
            self._edit_org.setText(
                str(self._settings.get("org_number", "") or "")
            )
            cur = str(self._settings.get("currency", "SEK") or "SEK")
            self._combo_currency.setCurrentIndex(
                max(0, self._combo_currency.findData(cur))
            )
        except Exception:
            pass
        comp_grid.addWidget(QLabel(tr("settings.company_name")), 0, 0)
        comp_grid.addWidget(self._edit_company, 0, 1)
        comp_grid.addWidget(QLabel(tr("settings.org_number")), 1, 0)
        comp_grid.addWidget(self._edit_org, 1, 1)
        comp_grid.addWidget(QLabel(tr("settings.currency")), 2, 0)
        comp_grid.addWidget(self._combo_currency, 2, 1)
        v_gen.addLayout(comp_grid)
        btn_gen_save = QPushButton(tr("settings.rates_save"))
        btn_gen_save.setMinimumHeight(36)
        bind_icon(btn_gen_save, "check", size=14, theme=cur_theme)
        btn_gen_save.clicked.connect(self._save_company_settings)
        v_gen.addWidget(btn_gen_save)

        root.addWidget(box_gen)

        # ── Kortkommandon ─────────────────────────────────────────────
        box_keys = QGroupBox(tr("settings.shortcuts"))
        v_keys = QVBoxLayout(box_keys)
        v_keys.setSpacing(8)

        self._shortcut_editors: list[tuple[str, QKeySequenceEdit]] = []

        tbl = QTableWidget(0, 2)
        tbl.setColumnCount(2)
        _sc_headers = tr_list("main.shortcuts_table_headers")
        if len(_sc_headers) == 2:
            tbl.setHorizontalHeaderLabels(_sc_headers)
        for _col_idx, _tip_key in enumerate((
            "main.shortcuts_col_action_tip",
            "main.shortcuts_col_key_tip",
        )):
            _hdr_item = tbl.horizontalHeaderItem(_col_idx)
            if _hdr_item is not None:
                _hdr_item.setToolTip(tr(_tip_key))
        tbl.verticalHeader().setVisible(False)
        tbl.verticalHeader().setDefaultSectionSize(46)
        tbl.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        tbl.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        tbl.setAlternatingRowColors(True)
        tbl.setShowGrid(False)

        labels: dict[str, str] = {}
        defaults: dict[str, str] = {}
        try:
            from app import SHORTCUT_LABELS, DEFAULT_SHORTCUTS
            labels = dict(SHORTCUT_LABELS)
            defaults = dict(DEFAULT_SHORTCUTS)
        except ImportError:
            pass

        mgr = getattr(self._app, "shortcuts", None)
        rows = list(labels.items()) if labels else [
            ("ny_leverantor", "Ny leverantör"),
            ("ny_faktura", "Ny faktura"),
            ("skapa_backup", "Skapa backup"),
            ("uppdatera", "Uppdatera alla vyer"),
            ("avsluta", "Avsluta programmet"),
        ]
        tbl.setRowCount(len(rows))
        for r, (action, label) in enumerate(rows):
            # Visningsetikett på aktuellt språk (shortcut.<id> i i18n);
            # svensk standardetikett som fallback för okända nycklar.
            _alt = tr(f"shortcut.{action}")
            if _alt != f"shortcut.{action}":
                label = _alt
            if mgr is not None:
                try:
                    seq = mgr.get(action)
                except Exception:
                    seq = defaults.get(action, "")
            else:
                seq = defaults.get(action, "")
            cell = QTableWidgetItem(label)
            cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
            tbl.setItem(r, 0, cell)
            editor = QKeySequenceEdit(QKeySequence(seq or ""))
            editor.setClearButtonEnabled(True)
            editor.setFixedHeight(32)
            editor.setStyleSheet("padding: 2px 8px; min-height: 26px;")
            tbl.setCellWidget(r, 1, editor)
            self._shortcut_editors.append((action, editor))

        tbl.resizeColumnsToContents()
        tbl.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        tbl.setColumnWidth(1, max(195, tbl.columnWidth(1)))
        tbl.setMinimumHeight(min(54 + 46 * min(len(rows), 6), 280))
        tbl.setMaximumHeight(min(54 + 46 * len(rows), 330))
        v_keys.addWidget(tbl)

        btn_row = _Flow(spacing=8)
        btn_save = QPushButton(tr("settings.save_shortcuts"))
        btn_save.setProperty("accent", True)
        bind_icon(btn_save, "check", role="on_accent", size=15, theme=cur_theme)
        btn_save.clicked.connect(self._save_shortcuts_panel)
        btn_reset = QPushButton(tr("settings.reset_shortcuts"))
        bind_icon(btn_reset, "undo", size=15, theme=cur_theme)
        btn_reset.clicked.connect(self._reset_shortcuts_panel)
        hint = QLabel(tr("settings.shortcuts_hint"))
        hint.setProperty("muted", True)
        hint.setStyleSheet("background:transparent;")
        hint.setFont(_font(10))
        btn_row.addWidget(btn_save)
        btn_row.addWidget(btn_reset)
        btn_row.addWidget(hint)
        v_keys.addLayout(btn_row)
        root.addWidget(box_keys)

        # ── Plugins ───────────────────────────────────────────────────
        box_plug = QGroupBox(tr("settings.plugins"))
        v_plug = QVBoxLayout(box_plug)
        v_plug.setSpacing(8)

        self._plugin_status_label = QLabel()
        self._plugin_status_label.setFont(_font(11))
        self._plugin_status_label.setWordWrap(True)
        self._refresh_plugin_status_label()
        v_plug.addWidget(self._plugin_status_label)

        plug_btn_row = QHBoxLayout()
        btn_reenable = QPushButton(tr("settings.reenable_plugins"))
        btn_reenable.setToolTip(tr("main.plugin_reenable_tip"))
        bind_icon(btn_reenable, "puzzle", size=15, theme=cur_theme)
        btn_reenable.clicked.connect(self._reenable_plugins)
        plug_btn_row.addWidget(btn_reenable)
        plug_btn_row.addStretch(1)
        v_plug.addLayout(plug_btn_row)
        root.addWidget(box_plug)

        note = QLabel(tr("settings.note"))
        note.setProperty("muted", True)
        note.setWordWrap(True)
        note.setStyleSheet("background:transparent;")
        note.setFont(_font(10))
        root.addWidget(note)
        root.addStretch(1)

        self.replace_tab_content("settings_tab", panel)


    def _save_default_rates(self) -> None:
        """(beskod 85) Spara standardkurserna (USD krävs, EUR valfri)
        från Inställningar → settings["exchange_rates"]. Fel visar
        en varning; lyckat sparande bekräftas på statusraden och
        gäller nästa registrering direkt (kursminnet läser settings
        vid varje dialogöppning)."""
        from ui.invoices_helpers import apply_default_rates
        ok, err = apply_default_rates(
            self._settings,
            self._edit_rate_usd.text(),
            self._edit_rate_eur.text(),
        )
        if not ok:
            QMessageBox.warning(
                self,
                tr("settings.rates_group"),
                tr(
                    "settings.rates_invalid"
                    if err in ("usd", "eur")
                    else "settings.rates_save_failed",
                ),
            )
            return
        msg = tr("settings.rates_saved")
        self.set_status(msg, 6000) if hasattr(self, "set_status") else None
        log.info(
            "SETTINGS: standardkurser sparade (USD=%s EUR=%s)",
            self._edit_rate_usd.text(),
            self._edit_rate_eur.text() or "—",
        )

    def _save_github_pdf_settings(self) -> None:
        """(beskod 83) Sparar GitHub PDF-uppladdnings-inställningarna."""
        try:
            repo = str(self._edit_gh_repo.text() or "").strip()
            token = str(self._edit_gh_token.text() or "").strip()
            subdir = str(self._edit_gh_subdir.text() or "").strip()
            cleanup = bool(self._chk_gh_cleanup.isChecked())
        except Exception as exc:
            QMessageBox.warning(
                self, tr("settings.github_pdf"),
                tr("settings.rates_save_failed"),
            )
            log.warning("github pdf settings: %s", exc)
            return
        self._settings.set("github_repo", repo)
        self._settings.set("github_token", token)
        self._settings.set("github_pdf_subdir", subdir or "invoices")
        self._settings.set("github_pdf_cleanup_local", cleanup)
        msg = tr("settings.rates_saved")
        self.set_status(msg, 6000) if hasattr(self, "set_status") else None
        log.info(
            "SETTINGS: GitHub PDF-uppladdning sparade (repo=%s, "
            "subdir=%s, cleanup=%s)",
            repo or "(auto)", subdir or "invoices", cleanup,
        )

    def _save_numeric_setting(self, key: str, value: Any) -> None:
        """Sparar en enkelt numeric-inställning direkt (omedelbart)."""
        try:
            self._settings.set(key, value)
            log.debug("SETTINGS: %s = %r", key, value)
        except Exception as exc:
            log.warning("settings %s: %s", key, exc)

    def _save_numeric_settings(self) -> None:
        """Sparar alla numeric-inställningarna i Allmänna inställningar."""
        try:
            self._settings.set(
                "notify_due_days", int(self._spin_notify.value())
            )
            self._settings.set(
                "pdf_rounding",
                str(self._combo_rounding.itemData(
                    self._combo_rounding.currentIndex()
                ) or "exact"),
            )
            self._settings.set(
                "backup_keep", int(self._spin_backup_keep.value())
            )
            self._settings.set(
                "archive_exports_days",
                int(self._spin_archive_exp.value()),
            )
            self._settings.set(
                "archive_backups_days",
                int(self._spin_archive_bak.value()),
            )
            self._settings.set(
                "pycache_keep_days", int(self._spin_cache_keep.value())
            )
            self.set_status(
                tr("settings.backup_saved"), 4000
            ) if hasattr(self, "set_status") else None
            log.info("SETTINGS: numeric-inställningar sparade")
        except Exception as exc:
            log.warning("numeric settings save: %s", exc)

    def _save_company_settings(self) -> None:
        """Sparar företagsuppgifter (namn, org.nr, valuta)."""
        try:
            name = str(self._edit_company.text() or "").strip()
            org = str(self._edit_org.text() or "").strip()
            currency = str(
                self._combo_currency.itemData(
                    self._combo_currency.currentIndex()
                ) or "SEK"
            )
            self._settings.set("company_name", name)
            self._settings.set("org_number", org)
            self._settings.set("currency", currency)
            self.set_status(
                tr("settings.company_saved"), 4000
            ) if hasattr(self, "set_status") else None
            log.info(
                "SETTINGS: företag sparat (namn=%s, org=%s, valuta=%s)",
                name or "—", org or "—", currency,
            )
        except Exception as exc:
            log.warning("company settings save: %s", exc)

    def _font_size_changed(self, index: int) -> None:
        """Sparar och applicerar textstorleken direkt i alla öppna vyer."""
        combo = getattr(self, "_font_size_combo", None)
        if combo is None or index < 0:
            return
        size = normalize_font_size(combo.itemData(index))
        try:
            self._settings.set("font_size", size)
        except Exception as exc:
            log.warning("Spara textstorlek misslyckades: %s", exc)
        app_qt = QApplication.instance()
        if app_qt is not None:
            apply_font_size(app_qt, size)
        self.set_status(tr("settings.text_size_applied"), 5000)
        log.info("Textstorlek → %d%%", round(size * 100 / 13))

    def _refresh_plugin_status_label(self) -> None:
        """Uppdaterar plugin-status-texten i Inställningar-fliken."""
        if not hasattr(self, "_plugin_status_label"):
            return
        try:
            status = self._app.plugin_loader.status()
            loaded = ", ".join(status["loaded"]) or tr("main.plugins_none")
            lines = [tr("main.plugins_loaded_line", loaded=loaded)]
            if status["disabled"]:
                lines.append(
                    tr(
                        "main.plugins_disabled_line",
                        disabled=", ".join(status["disabled"]),
                    )
                )
            if status["strikes"]:
                lines.append(
                    tr("main.plugins_strikes_line", strikes=status["strikes"])
                )
            self._plugin_status_label.setText("\n".join(lines))
        except Exception as exc:
            self._plugin_status_label.setText(
                tr("main.plugin_status_na", error=exc)
            )

    def _save_shortcuts_panel(self) -> None:
        """Sparar redigerade kortkommandon till shortcuts.json."""
        mgr = getattr(self._app, "shortcuts", None)
        if mgr is None:
            QMessageBox.warning(
                self,
                tr("main.shortcuts_saved_title"),
                tr("main.shortcuts_missing_mgr"),
            )
            return
        changed = 0
        for action, editor in self._shortcut_editors:
            seq = editor.keySequence().toString()
            if seq != mgr.get(action):
                mgr.set(action, seq)
                changed += 1
        self._build_shortcut_actions()
        self.set_status(
            tr("main.shortcuts_saved_status", n=changed), 5000
        )
        log.info("SHORTCUT_SAVE: %d ändring(ar) sparade", changed)

    def _reset_shortcuts_panel(self) -> None:
        """Återställer alla kortkommandon till standard."""
        mgr = getattr(self._app, "shortcuts", None)
        if mgr is None:
            return
        mgr.reset_all()
        for action, editor in self._shortcut_editors:
            editor.setKeySequence(QKeySequence(mgr.get(action)))
        self._build_shortcut_actions()
        self.set_status(tr("main.shortcuts_restored"), 5000)

    def _reenable_plugins(self) -> None:
        """Återställer 3-strikes-avaktiverade plugins."""
        try:
            self._app.reenable_plugins()
        except Exception as exc:
            QMessageBox.warning(
                self,
                tr("main.plugins_reset_title"),
                tr("main.plugins_reset_failed", error=exc),
            )
            return
        self._refresh_plugin_status_label()
        QMessageBox.information(
            self,
            tr("main.plugins_reset_title"),
            tr("main.plugins_reset_body"),
        )

    # ══════════════════════════════════════════════════════════════════
    #  GEOMETRI  (sparas i settings.json, debounced)
    # ══════════════════════════════════════════════════════════════════

    def _restore_geometry(self) -> None:
        """
        Återställ storlek/position från settings.

        VIKTIGT FIX: den sparade positionen VALIDERAS mot alla
        anslutna skärmar. Om den pekar utanför (t.ex. en skärm som
        inte längre är ansluten) centreras fönstret i stället —
        annars öppnas fönstret OSYNLIGT utanför skärmen
        ("blinkar till och är borta").
        """
        try:
            screen = QApplication.primaryScreen().availableGeometry()
        except Exception:
            self.resize(1280, 820)
            return

        w = min(
            int(self._settings.get("window_width", 1280)), screen.width()
        )
        h = min(
            int(self._settings.get("window_height", 820)), screen.height()
        )
        self.resize(w, h)

        x = int(self._settings.get("window_x", -1))
        y = int(self._settings.get("window_y", -1))

        placed = False
        if x >= 0 and y >= 0:
            # Fönstrets övre vänstra hörn måste ligga INOM minst en
            # ansluten skärm (med minst 80 px synlig marginal).
            try:
                screens = QApplication.screens()
            except Exception:
                screens = []
            for s in screens:
                try:
                    g = s.availableGeometry()
                except Exception:
                    continue
                if (
                    g.x() - 80 <= x < g.x() + g.width()
                    and g.y() - 80 <= y < g.y() + g.height()
                ):
                    self.move(x, y)
                    placed = True
                    break
            if not placed:
                # Sparad position ligger utanför alla skärmar →
                # centrera på primärskärmen och logga händelsen.
                self.move(
                    screen.x() + (screen.width() - w) // 2,
                    screen.y() + (screen.height() - h) // 2,
                )
                log.warning(
                    "GEOMETRI_RESET: sparad position (%s, %s) ligger "
                    "utanför alla skärmar → fönstret centrerat "
                    "(%s skärmar anslutna)",
                    x, y, len(screens),
                )
        else:
            self.move(
                screen.x() + (screen.width() - w) // 2,
                screen.y() + (screen.height() - h) // 2,
            )

        log.debug(
            "Fönstergeometri återställd: %sx%s @ (%s, %s), maximerat=%s",
            w, h, self.x(), self.y(),
            bool(self._settings.get("window_maximized", False)),
        )

        if self._settings.get("window_maximized", False):
            # VIKTIGT: setWindowState, ALDRIG showMaximized här —
            # showMaximized() gör fönstret SYNLIGT redan i __init__
            # och får annars autostartade (gömda) starter att
            # "blinka till". Tillståndet appliceras först när
            # fönstret faktiskt visas.
            self.setWindowState(
                self.windowState() | Qt.WindowState.WindowMaximized
            )

    def _save_geometry(self) -> None:
        """Sparar storlek/position till settings (maximerat bevaras)."""
        try:
            mx = self.isMaximized()
            self._settings.update({
                "window_maximized": mx,
                "window_width": (
                    self.width() if not mx
                    else self._settings.get("window_width", 1280)
                ),
                "window_height": (
                    self.height() if not mx
                    else self._settings.get("window_height", 820)
                ),
                "window_x": (
                    self.x() if not mx
                    else self._settings.get("window_x", -1)
                ),
                "window_y": (
                    self.y() if not mx
                    else self._settings.get("window_y", -1)
                ),
            })
        except Exception as exc:
            log.warning("_save_geometry: %s", exc)

    def _schedule_geometry_save(self) -> None:
        """
        Debounced geometri-sparning.

        resize/move-event startar om timern; JSON skrivs först efter
        500 ms stillastående — inte per pixel.
        """
        if hasattr(self, "_geometry_timer"):
            self._geometry_timer.start()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_responsive_toolbar()
        if hasattr(self, "_settings_top_row"):
            try:
                self._settings_top_row.setDirection(
                    QBoxLayout.Direction.TopToBottom
                    if self.width() < 880
                    else QBoxLayout.Direction.LeftToRight
                )
            except Exception:
                pass
        self._schedule_geometry_save()

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        self._schedule_geometry_save()

    # ══════════════════════════════════════════════════════════════════
    #  OM-DIALOG
    # ══════════════════════════════════════════════════════════════════

    def _show_about(self) -> None:
        """
        Om/Hjälp-sida med donationsinfo (Swish/PayPal/BMC).

        Fungerar ALLTID: om den rika dialogen mot förmodan skulle
        falla finns en enkel fallback-ruta (MUST: knappen får aldrig
        vara död).
        """
        try:
            self._show_about_dialog()
        except Exception as exc:
            log.warning("Om-dialog föll tillbaka till enkel ruta: %s", exc)
            QMessageBox.about(
                self,
                tr("about.title", app=APP_NAME),
                tr(
                    "main.about_fallback_plain",
                    app=APP_NAME,
                    version=APP_VERSION,
                    paypal=DONATE_PAYPAL,
                    kofi=DONATE_BMC,
                    year=COPYRIGHT_YEAR,
                ),
            )

    def _copy_swish(self) -> None:
        """Öppnar donationsrutan med Swish-QR (numret visas inte i klartext)."""
        open_donate_dialog(self)

    def _open_about_file(self) -> None:
        """Öppnar about.md — komplett info om programmet + donationer."""
        _open_path(PROJECT_DIR / "about.md")

    def _open_brand_folder(self) -> None:
        """Öppnar brand/ — tryckfilerna som följer med programpaketet.

        Filerna är en del av release-zipen (ingen separat nedladdning).
        Saknas mappen är installationen äldre än filerna: säg då att en
        uppdatering lägger dem på plats i stället för att öppna en tom
        mapp.
        """
        folder = PROJECT_DIR / "brand"
        try:
            has_files = folder.is_dir() and any(folder.glob("*.svg"))
        except OSError:
            has_files = False
        if not has_files:
            self.set_status(tr("about.brand_missing"), 12000)
            return
        _open_path(folder)

    def _show_about_dialog(self) -> None:
        """Rik Om-dialog: info, snabbknappar, funktioner, donationer."""
        autostart_status = (
            f"✅ {tr('common.active')}"
            if self._read_autostart_status()
            else f"❌ {tr('common.inactive')}"
        )
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("about.title", app=APP_NAME))
        if self._custom_icon is not None:
            dlg.setWindowIcon(self._custom_icon)
        dlg.setSizeGripEnabled(True)
        try:
            try:
                from ui.design import (
                    FlowLayout as _AboutFlow,
                    app_icon_pixmap as _about_app_pix,
                    fit_dialog_to_screen as _fit_about,
                )
            except ImportError:
                from design import (  # type: ignore[no-redef]
                    FlowLayout as _AboutFlow,
                    app_icon_pixmap as _about_app_pix,
                    fit_dialog_to_screen as _fit_about,
                )
            _fit_about(
                dlg, 720, 620, minimum_width=400, minimum_height=360,
            )
        except Exception:
            _AboutFlow = QHBoxLayout  # type: ignore[assignment]
            _about_app_pix = None
            dlg.setMinimumSize(460, 400)

        root = QVBoxLayout(dlg)
        root.setSpacing(12)
        root.setContentsMargins(18, 16, 18, 14)

        # Logotypen (vektor) i stället för bara ikonen — samma fil som
        # används för tryck. Saknas SVG-motorn faller vi tillbaka på
        # appikonen, så rutan aldrig blir tom.
        logotype = QPixmap()
        try:
            try:
                from ui.design import logotype_pixmap
            except ImportError:
                from design import logotype_pixmap  # type: ignore[no-redef]
            logo_w = min(440, max(280, dlg.width() - 80))
            _cur_bg = self.current_theme_dict().get("bg", "#0c1218")
            logotype = logotype_pixmap(
                logo_w, dark_background=(QColor(_cur_bg).lightness() < 128),
            )
        except Exception as exc:
            log.warning("Om-dialogens logotyp: %s", exc)
        if not logotype.isNull():
            brand_lbl = QLabel()
            brand_lbl.setPixmap(logotype)
            brand_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            brand_lbl.setStyleSheet("background:transparent;")
            brand_lbl.setToolTip(tr("about.brand_note"))
            root.addWidget(brand_lbl)
        else:
            fallback_pix = (
                _about_app_pix(96) if callable(_about_app_pix) else QPixmap()
            )
            if fallback_pix.isNull():
                icon = self.windowIcon()
                if not icon.isNull():
                    fallback_pix = icon.pixmap(96, 96)
            if not fallback_pix.isNull():
                icon_lbl = QLabel()
                icon_lbl.setPixmap(fallback_pix)
                icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                icon_lbl.setStyleSheet("background:transparent;")
                root.addWidget(icon_lbl)

        text = QTextEdit(dlg)
        text.setReadOnly(True)
        text.setHtml(tr(
            "about.body_html",
            app=APP_NAME, version=APP_VERSION, year=COPYRIGHT_YEAR,
            swish=DONATE_SWISH, paypal=DONATE_PAYPAL, kofi=DONATE_BMC,
            platform=CURRENT_PLATFORM, python=sys.version.split()[0],
            autostart=autostart_status,
        ))
        root.addWidget(text, stretch=1)

        # ── Donations- och infoknappar (radbrytande för smala skärmar) ─
        btn_row = _AboutFlow(spacing=8)

        btn_swish = QPushButton(tr("main.about_swish_btn"))
        btn_swish.setToolTip(tr("donate.swish_qr_tip"))
        btn_swish.clicked.connect(lambda: open_donate_dialog(dlg))

        def _open_channel(url: str) -> None:
            # (beskod 67) tom kanal → donationsdialogens info-text
            if str(url or "").strip():
                QDesktopServices.openUrl(QUrl(url))
            else:
                try:
                    open_donate_dialog(self)
                except Exception:
                    pass

        btn_paypal = QPushButton(tr("main.about_paypal_btn"))
        btn_paypal.setToolTip(tr("donate.paypal_tip"))
        btn_paypal.clicked.connect(
            lambda: _open_channel(DONATE_PAYPAL)
        )

        btn_bmc = QPushButton(tr("main.about_kofi_btn"))
        btn_bmc.setToolTip(tr("donate.kofi_tip"))
        btn_bmc.clicked.connect(
            lambda: _open_channel(DONATE_BMC)
        )

        btn_about = QPushButton(tr("main.about_manual_btn"))
        btn_about.setToolTip(tr("donate.about_tip"))
        btn_about.clicked.connect(self._open_about_file)

        btn_brand = QPushButton(tr("about.open_brand_folder"))
        btn_brand.setToolTip(tr("about.brand_note"))
        btn_brand.clicked.connect(self._open_brand_folder)

        btn_donate = QPushButton(tr("about.donate_btn"))
        btn_donate.setObjectName("DonateButton")
        btn_donate.setToolTip(tr("toolbar.donate_tip"))
        bind_icon(btn_donate, "donate", role="on_gold", size=14, theme=self.current_theme_dict())
        btn_donate.clicked.connect(lambda: open_donate_dialog(dlg))

        btn_close = QPushButton(tr("common.close"))
        bind_icon(btn_close, "clear", size=14, theme=self.current_theme_dict())
        btn_close.clicked.connect(dlg.accept)

        bind_icon(btn_swish, "donate", size=14, theme=self.current_theme_dict())
        bind_icon(btn_paypal, "external", size=14, theme=self.current_theme_dict())
        bind_icon(btn_bmc, "external", size=14, theme=self.current_theme_dict())
        bind_icon(btn_about, "info", size=14, theme=self.current_theme_dict())
        bind_icon(btn_brand, "folder", size=14, theme=self.current_theme_dict())

        for b in (
            btn_donate, btn_swish, btn_paypal, btn_bmc,
            btn_about, btn_brand, btn_close,
        ):
            b.setMinimumHeight(38)
            b.setFont(_font(11, bold=True))
            b.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            btn_row.addWidget(b)
        root.addLayout(btn_row)

        dlg.exec()


# ═════════════════════════════════════════════════════════════════════
#  STANDALONE (utvecklingsläge: python ui/main_window.py)
# ═════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    _ensure_paths()
    try:
        from app import FakturaApp  # type: ignore
        from main import (
            _acquire_single_instance_lock,
            _release_single_instance_lock,
            _request_focus_existing,
            _start_focus_server,
        )

        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
        try:
            from ui.letter_jump import LetterJumpApplication
            _App = LetterJumpApplication
        except ImportError:
            _App = QApplication
        qt = QApplication.instance() or _App(sys.argv)
        qt.setApplicationName(APP_NAME)
        qt.setApplicationVersion(APP_VERSION)
        qt.setOrganizationName("Fakturabunten")
        qt.setStyle("Fusion")
        qt.setQuitOnLastWindowClosed(False)

        if not _acquire_single_instance_lock():
            if _request_focus_existing():
                sys.exit(0)
            QMessageBox.critical(
                None,
                tr("main.standalone_locked_title"),
                tr("main.standalone_locked_body"),
            )
            sys.exit(1)

        holder = {
            "window": None,
            "focus_pending": False,
            "ready": False,
        }

        def _focus_existing() -> None:
            existing = holder.get("window")
            if holder.get("ready") and existing is not None:
                existing._bring_to_front()
            else:
                holder["focus_pending"] = True

        try:
            server_state = _start_focus_server(_focus_existing)
            if server_state == "existing":
                _release_single_instance_lock()
                sys.exit(0)
            if server_state != "started":
                raise RuntimeError("Fokuskanalen kunde inte startas")

            fa = FakturaApp()
            theme = resolve_theme(fa.settings.get("theme", "dark"))
            apply_app_palette(theme)
            qt.setStyleSheet(build_stylesheet(theme))

            w = MainWindow(app=fa)
            holder["window"] = w
            if fa.settings.get("startup", False):
                w.set_autostart(True)

            from main import _start_minimized_or_show
            _start_minimized_or_show(
                w, fa, autostart_launch=("--minimized" in sys.argv)
            )
            holder["ready"] = True
            if holder.pop("focus_pending", False):
                from PySide6.QtCore import QTimer
                QTimer.singleShot(0, w._bring_to_front)
            log.info("Standalone-läge: MainWindow startad minimerad")
            sys.exit(qt.exec())
        finally:
            _release_single_instance_lock()
    except ImportError as exc:
        print(f"Kan inte ladda FakturaApp: {exc}")
        print("Kör programmet via main.py istället.")
        sys.exit(1)
