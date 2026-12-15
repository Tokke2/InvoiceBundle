from __future__ import annotations

"""
FakturaRäknaren — PDF Export Helpers
==========================================
Fil    : FakturaRäknaren_/plugins/pdf_export_helpers.py
Författare : Fakturabunten
År     : Dynamiskt (auto)

Hjälpmodul för pdf_export.py.

Innehåller
----------
• ASCII-konvertering för PDF-kompatibilitet (åäö → aao)
• Beloppsformatering (ATT BETALA)
• Plattformsidentifiering (Windows / Linux / macOS)
• InvoiceNumberGuard (dubblettskydd, JSON-persisterat)
• Leverantörsuppgifts-lookup
• PDFExporter (reportlab + text-fallback) – stilren, tydlig layout
• Avrundning av ATT BETALA via settings-nyckeln pdf_rounding
  (exact / hel / 50 / 100) – samma regel som GUI:t
• Alla konstanter och färgpaletter
• ExportPaymentDateDialog – frågar betalningsdatum PER export-batch
  - Visas alltid innan export
  - Datumet visas i PDF-rubriken (grön box)
  - Nollställs automatiskt efter exporten
  - Frågar igen vid nästa export

Copyright © dynamiskt år Fakturabunten
"""

import datetime
import json
import logging
import math
import platform
import unicodedata
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger("FakturaPDF")

COPYRIGHT_YEAR: int = datetime.date.today().year

# ═════════════════════════════════════════════════════════════════════
#  KONSTANTER
# ═════════════════════════════════════════════════════════════════════

DATE_FMT: str = "%Y-%m-%d"
DATETIME_FMT: str = "%Y-%m-%d %H:%M:%S"
DEFAULT_EXPORT_DIR: Path = Path("exports")
APP_ROOT: Path = Path(__file__).resolve().parent.parent
USED_NUMBERS_FILE: str = "used_invoice_numbers.json"

# PDF-geometri
PDF_MARGIN_LEFT: int = 36
PDF_MARGIN_RIGHT: int = 36
PDF_MARGIN_TOP: int = 50
PDF_MARGIN_BOTTOM: int = 45
PDF_LINE_HEIGHT: int = 17
PDF_HEADER_HEIGHT: int = 20

#: PDF-tabellkolumner: (etikett, datanyckel, kolumnbredd)
#: Breddarna summerar till 523 pt = A4 (595) minus marginaler (2×36),
#: så hela tabellen inklusive Status-kolumnen får plats på sidan.
#: Kolumnerna är valda för BETALNING: leverantör, fakturanummer,
#: OCR/referens (det man knappar in i banken), förfallodatum och belopp.
PDF_COLUMNS: list[tuple[str, str, int]] = [
    ("Fakturanr",     "invoice_number",  80),
    ("Leverantor",    "supplier",       146),
    ("OCR",           "ocr",            118),
    ("Forfallodatum", "due_date",        80),
    ("Belopp",        "total_amount",    99),
]

#: Leverantörsfält som visas i PDF:en
SUPPLIER_DETAIL_FIELDS: list[tuple[str, str]] = [
    ("Org.nr",        "org_number"),
    ("Bankgiro",      "bg"),
    ("Plusgiro",      "pg"),
    ("IBAN",          "iban"),
    ("BIC/SWIFT",     "bic"),
    ("Betalvillkor",  "payment_terms"),
    ("Kontaktperson", "contact_person"),
    ("E-post",        "email"),
    ("Telefon",       "phone"),
    ("Adress",        "address"),
]

# ── Färgpalett ─────────────────────────────────────────────────────────

DARK_PAGE_BG      = "#10151f"   # hel mörk sidyta (mörkt tema)
LIGHT_PAGE_BG     = "#ffffff"   # hel ljus sidyta (ljust tema)
DARK_HEADER_BG    = "#1a365d"
DARK_HEADER_FG    = "#ffffff"
DARK_ROW_ALT      = "#1e2a3a"
DARK_ROW_NORMAL   = "#171f2b"
DARK_TEXT         = "#e2e8f0"
DARK_SUPPLIER_BG  = "#1c2636"

LIGHT_HEADER_BG   = "#12284b"
LIGHT_HEADER_FG   = "#ffffff"
LIGHT_ROW_ALT     = "#eef2f7"
LIGHT_ROW_NORMAL  = "#ffffff"
LIGHT_TEXT        = "#1a202c"
LIGHT_SUPPLIER_BG = "#f2f6fb"

_ACCENT            = "#12284b"
ACCENT_DARK        = "#63b3ed"
FOOTER_GREY        = "#4a5568"
CREDIT_COLOR       = "#b91c1c"
INVOICE_COLOR      = "#166534"
SUPPLIER_LABEL     = "#44546a"
DIVIDER_COLOR      = "#a0aec0"
SUMMARY_BG_DARK    = "#1a365d"
SUMMARY_BG_LIGHT   = "#f4f7fb"
ATT_BETALA_BG_D    = "#2d3748"
ATT_BETALA_BG_L    = "#ffffff"
DUE_DATE_BG_DARK   = "#1a3a2a"   # grön box – mörkt tema
DUE_DATE_BG_LIGHT  = "#c6f6d5"   # grön box – ljust tema
GOLD_BRAND         = "#d4a017"   # guldaccent (streck/detaljer)
INK_PDF            = "#0d1522"   # nästan svart – nyckelsiffror

#: PDF-etiketter per språk. Dokumentet följer appens språk
#: (settings "language"); standard är svenska.
PDF_LABELS: dict[str, dict[str, str]] = {
    "sv": {
        "col_invoice_number": "Fakturanr", "col_type": "Typ",
        "col_supplier": "Leverantor", "col_ocr": "OCR / referens",
        "col_date": "Datum",
        "col_due_date": "Forfallodatum", "col_amount": "Belopp",
        "col_status": "Status",
        "invoices_plus": "Fakturor  (+):", "credits_minus": "Krediter  (-):",
        "to_pay": "ATT BETALA:", "page": "Sida", "of": "av",
        "subtotal": "Summa", "continued": "(fortsatt)",
        "invoices": "FAKTUROR", "supplier_details": "LEVERANTORSUPPGIFTER",
        "exported": "Exporterad", "payment_date": "BETALNINGSDATUM:",
        "rounding": "avrundning",
        "terms": "Betalvillkor", "contact": "Kontaktperson",
        "email": "E-post", "phone": "Telefon", "address": "Adress",
        "days": "dagar", "rows": "Rader", "suppliers": "Leverantorer",
        "outline_overview": "Översikt",
        "outline_suppliers": "Leverantörsuppgifter",
        "outline_invoices": "Fakturor",
        "outline_originals": "Bifogade original",
        "jump_to_invoices": "-> Fakturor",
    },
    "en": {
        "col_invoice_number": "Invoice no.", "col_type": "Type",
        "col_supplier": "Supplier", "col_ocr": "OCR / reference",
        "col_date": "Date",
        "col_due_date": "Due date", "col_amount": "Amount",
        "col_status": "Status",
        "invoices_plus": "Invoices  (+):", "credits_minus": "Credits  (-):",
        "to_pay": "TO PAY:", "page": "Page", "of": "of",
        "subtotal": "Subtotal", "continued": "(continued)",
        "invoices": "INVOICES", "supplier_details": "SUPPLIER DETAILS",
        "exported": "Exported", "payment_date": "PAYMENT DATE:",
        "rounding": "rounding",
        "terms": "Payment terms", "contact": "Contact person",
        "email": "E-mail", "phone": "Phone", "address": "Address",
        "days": "days", "rows": "Rows", "suppliers": "Suppliers",
        "outline_overview": "Overview",
        "outline_suppliers": "Supplier details",
        "outline_invoices": "Invoices",
        "outline_originals": "Attached originals",
        "jump_to_invoices": "-> Invoices",
    },
}

_PDF_COL_KEYS: dict[str, str] = {
    "invoice_number": "col_invoice_number", "invoice_type": "col_type",
    "supplier": "col_supplier", "ocr": "col_ocr", "date": "col_date",
    "due_date": "col_due_date", "total_amount": "col_amount",
    "status": "col_status",
}


#: Giltiga avrundningslägen för ATT BETALA (samma som GUI).
PDF_ROUNDING_MODES: tuple[str, ...] = ("exact", "hel", "50", "100")


# ═════════════════════════════════════════════════════════════════════
#  HJÄLPARE
# ═════════════════════════════════════════════════════════════════════


def now_iso() -> str:
    return datetime.datetime.now().strftime(DATETIME_FMT)


def today_iso() -> str:
    return datetime.date.today().isoformat()


def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False


def export_root() -> Path:
    """<appmappen>/exports. Följer inte en symlänk som pekar ut."""
    preferred = APP_ROOT / "exports"
    try:
        if preferred.is_symlink() and not _inside(preferred.resolve(), APP_ROOT):
            log.error(
                "EXPORT_SYMLÄNK_UTANFÖR: %s — använder exports_inne",
                preferred,
            )
            alt = APP_ROOT / "exports_inne"
            alt.mkdir(parents=True, exist_ok=True)
            return alt.resolve()
        preferred.mkdir(parents=True, exist_ok=True)
        resolved = preferred.resolve()
        if _inside(resolved, APP_ROOT):
            return resolved
    except OSError as exc:
        log.warning("export_root: %s", exc)
    preferred.mkdir(parents=True, exist_ok=True)
    return preferred


def confine_export_dir(path: Path) -> Path:
    """Mapp under exports/. Annars exports/ själv."""
    root = export_root()
    raw = Path(path)
    if not raw.is_absolute():
        raw = APP_ROOT / raw
    try:
        resolved = raw.resolve()
    except OSError:
        return root
    if _inside(resolved, root):
        return resolved
    log.warning("EXPORT_UTANFÖR: %s → %s", path, root)
    return root


def confine_export_file(path: Path) -> Path:
    """
    Fil under exports/. Utanför → flyttas in.
    Lös fil direkt i exports/ läggs i dagens undermapp.
    """
    root = export_root()
    raw = Path(path)
    if not raw.is_absolute():
        parts = [p for p in raw.parts if p not in ("", ".", "..")]
        candidate = root.joinpath(*parts) if parts else root / "fakturalista.pdf"
    else:
        candidate = raw
    try:
        resolved = candidate.resolve()
    except OSError:
        resolved = root / (raw.name or "fakturalista.pdf")
    if not _inside(resolved, root):
        safe = Path(raw.name or "fakturalista.pdf").name
        safe = "".join(c if c not in '<>:"|?*\\/' else "_" for c in safe)
        if not safe or safe in (".", ".."):
            safe = "fakturalista.pdf"
        if not safe.lower().endswith((".pdf", ".txt", ".json")):
            safe += ".pdf"
        dest = root / datetime.date.today().isoformat() / safe
        dest.parent.mkdir(parents=True, exist_ok=True)
        log.warning("EXPORT_FLYTTAD: %s → %s", path, dest)
        return dest
    if resolved.parent == root:
        day = root / datetime.date.today().isoformat()
        day.mkdir(parents=True, exist_ok=True)
        return day / resolved.name
    return resolved


def get_platform() -> str:
    p = platform.system().lower()
    if p == "darwin":
        return "macos"
    return "windows" if p == "windows" else "linux"


def _display_order(invoices: list[dict]) -> list[dict]:
    """Visningsordning i betal-PDF:en: leverantör A–Ö, sedan
    förfallodatum, sedan fakturanummer. Grupperingen gör listan
    lätt att stämma av leverantör för leverantör mot banken."""
    def key(inv: dict) -> tuple[str, str, str]:
        return (
            str(inv.get("supplier", "")).strip().casefold(),
            str(inv.get("due_date") or "9999-99-99"),
            str(inv.get("invoice_number", "")).strip().casefold(),
        )
    return sorted(invoices, key=key)


def _payment_ref_date(payment_date: str) -> str:
    """Referensdatum (ISO) för förfallo-markering: betalningsdatumet,
    annars idag. Förfallodatum före referensen markeras röda."""
    if payment_date:
        try:
            return datetime.date.fromisoformat(
                str(payment_date)[:10]).isoformat()
        except ValueError:
            pass
    return datetime.date.today().isoformat()


def _to_float(value: Any, default: float = 0.0) -> float:
    """Säker float-konvertering – trasiga belopp kraschar aldrig."""
    try:
        if value is None or value == "" or value is False:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def to_ascii(text: str) -> str:
    """Sanerar text för PDF-teckensnittet (Helvetica, WinAnsi).

    ÅÄÖ och övriga latin-1-tecken behålls — de finns i WinAnsi och
    skrivs ut korrekt; tidigare strippades de till a/a/o vilket gav
    felstavade namn (t.ex. "Langkvist"). Tecken utanför latin-1
    bryts ned via NFKD eller ersätts med "?".
    """
    replacements: dict[str, str] = {
        "\u2009": " ", "\u2212": "-", "–": "-", "—": "-",
        "“": '"', "”": '"', "‘": "'", "’": "'",
        "…": "...",
    }
    result: list[str] = []
    for ch in text:
        if ch in replacements:
            result.append(replacements[ch])
        elif ord(ch) < 256:
            result.append(ch)
        else:
            decomposed = unicodedata.normalize("NFKD", ch)
            ascii_ch = "".join(c for c in decomposed if ord(c) < 128)
            result.append(ascii_ch if ascii_ch else "?")
    return "".join(result)


def fmt_amount(value: float, currency: str = "SEK") -> str:
    """Formaterar belopp: 12 345,67 SEK. Negativt: -12 345,67 SEK."""
    try:
        s = f"{abs(value):,.2f}".replace(",", " ").replace(".", ",")
        prefix = "-" if value < 0 else ""
        return f"{prefix}{s} {currency}".strip()
    except Exception:
        return str(value)


def truncate(text: str, max_chars: int) -> str:
    text = str(text)
    return text if len(text) <= max_chars else text[: max_chars - 1] + "..."


def round_by_mode(value: float, mode: str = "exact") -> float:
    """
    Avrundar ett belopp enligt läge (samma regel som GUI:t):

    • ``exact`` : 2 decimaler (oförändrat)
    • ``hel``   : hel krona (50 öre+ upp)
    • ``50``    : jämnt 50 kr
    • ``100``   : jämnt 100 kr

    Tecken behålls (krediter förblir negativa).
    """
    if mode not in PDF_ROUNDING_MODES or mode == "exact":
        return round(value, 2)
    sign = -1.0 if value < 0 else 1.0
    v = abs(value)
    if mode == "hel":
        v = math.floor(v + 0.5)
    elif mode == "50":
        v = math.floor(v / 50.0 + 0.5) * 50.0
    else:  # "100"
        v = math.floor(v / 100.0 + 0.5) * 100.0
    return round(sign * v, 2)


# ═════════════════════════════════════════════════════════════════════
#  BETALNINGSDATUM PER EXPORT-BATCH (dialog)
# ═════════════════════════════════════════════════════════════════════


def ask_export_payment_date(
    invoice_count: int,
    supplier_names: list[str],
    total_amount: float,
    currency: str = "SEK",
    session_due_date: str = "",
    parent: Any = None,
) -> tuple[str, bool]:
    """
    Visar en dialog som frågar efter betalningsdatum för DENNA export.

    Regler
    ------
    • Visas ALLTID innan export (inte bara en gång per session).
    • Default = session_due_date om satt, annars idag.
    • Klick på OK     → returnerar (datum_str, True).
    • Klick på Avbryt → returnerar ("", False) → export avbryts.
    • Datumet gäller BARA denna export-batch.
    • Nollställs automatiskt när exporten är klar.
    • Nästa export → frågar igen.
    """
    try:
        from PySide6.QtWidgets import (
            QDialog, QVBoxLayout, QHBoxLayout, QLabel,
            QPushButton, QFrame, QDateEdit,
        )
        from PySide6.QtCore import Qt, QDate
        from PySide6.QtGui import QFont

        # Bättre kalender-drop + språk (mjuka importer med fallback —
        # pluginet ska fungera även helt fristående).
        NiceDateEdit = QDateEdit  # type: ignore[assignment,misc]
        quick_pick_row = None
        date_preview_label = None
        try:
            from ui.date_picker import (
                NiceDateEdit, date_preview_label, quick_pick_row,
            )
        except Exception:
            try:
                from date_picker import (  # type: ignore[no-redef]
                    NiceDateEdit, date_preview_label, quick_pick_row,
                )
            except Exception:
                pass
        try:
            from ui.i18n import tr
        except Exception:
            def tr(key: str, **_f: object) -> str:  # type: ignore[no-redef]
                _sv = {
                    "export.date_title": "📄  Ange betalningsdatum för export",
                    "export.payment_date": "Betalningsdatum:",
                    "export.export_with_date": "✔  Exportera med detta datum",
                    "export.cancel_export": "✖  Avbryt export",
                    "export.date_window_title": "Betalningsdatum för export",
                }
                return _sv.get(key, key)

        class _ExportDateDialog(QDialog):
            """Dialog för betalningsdatum per export-batch."""

            def __init__(self) -> None:
                super().__init__(parent)
                self.setWindowTitle(tr("export.date_window_title"))
                self.setWindowFlags(
                    Qt.WindowType.Dialog
                    | Qt.WindowType.WindowStaysOnTopHint
                )
                self.setMinimumWidth(440)
                self.setModal(True)
                self._chosen: str = ""
                self._build_ui()

            def _build_ui(self) -> None:
                root = QVBoxLayout(self)
                root.setSpacing(12)
                root.setContentsMargins(22, 18, 22, 18)

                title = QLabel(tr("export.date_title"))
                title_font = QFont()
                title_font.setPointSize(12)
                title_font.setBold(True)
                title.setFont(title_font)
                title.setAlignment(Qt.AlignmentFlag.AlignCenter)
                root.addWidget(title)

                sep = QFrame()
                sep.setFrameShape(QFrame.Shape.HLine)
                sep.setFrameShadow(QFrame.Shadow.Sunken)
                root.addWidget(sep)

                # Export-sammanfattning
                summary_parts: list[str] = [
                    tr("export.date_count", n=invoice_count),
                ]
                if supplier_names:
                    shown = supplier_names[:5]
                    rest = len(supplier_names) - 5
                    sup_str = ",  ".join(shown)
                    if rest > 0:
                        sup_str += tr("export.date_and_more", n=rest)
                    summary_parts.append(
                        tr("export.date_suppliers", names=sup_str)
                    )
                summary_parts.append(
                    f"ATT BETALA:      {fmt_amount(total_amount, currency)}"
                )
                for part in summary_parts:
                    lbl = QLabel(part)
                    lbl.setFont(QFont("Segoe UI", 10))
                    lbl.setWordWrap(True)
                    lbl.setStyleSheet("background:transparent;")
                    root.addWidget(lbl)

                sep2 = QFrame()
                sep2.setFrameShape(QFrame.Shape.HLine)
                sep2.setFrameShadow(QFrame.Shadow.Sunken)
                root.addWidget(sep2)

                info = QLabel(tr("export.date_info"))
                info.setFont(QFont("Segoe UI", 9))
                info.setAlignment(Qt.AlignmentFlag.AlignCenter)
                info.setWordWrap(True)
                info.setStyleSheet("background:transparent;color:#718096;")
                root.addWidget(info)

                # Datumrad
                date_row = QHBoxLayout()
                date_row.setSpacing(10)
                lbl_d = QLabel(tr("export.payment_date"))
                lbl_d.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
                lbl_d.setStyleSheet("background:transparent;")
                date_row.addWidget(lbl_d)

                self._date_edit = NiceDateEdit()
                self._date_edit.setMinimumWidth(170)

                # Default: session_due_date → idag
                default_date = datetime.date.today()
                if session_due_date:
                    try:
                        default_date = datetime.date.fromisoformat(
                            session_due_date.strip()
                        )
                    except Exception:
                        pass
                self._date_edit.setDate(
                    QDate(
                        default_date.year,
                        default_date.month,
                        default_date.day,
                    )
                )
                date_row.addWidget(self._date_edit)
                date_row.addStretch()
                root.addLayout(date_row)

                # Snabbval + läsbar förhandsvisning under datumraden
                if quick_pick_row is not None:
                    root.addWidget(quick_pick_row(self._date_edit, self))
                if date_preview_label is not None:
                    root.addWidget(
                        date_preview_label(self._date_edit, self)
                    )

                sep3 = QFrame()
                sep3.setFrameShape(QFrame.Shape.HLine)
                sep3.setFrameShadow(QFrame.Shadow.Sunken)
                root.addWidget(sep3)

                # Knappar
                btn_row = QHBoxLayout()
                btn_row.setSpacing(10)

                btn_ok = QPushButton(tr("export.export_with_date"))
                btn_ok.setDefault(True)
                btn_ok.setMinimumHeight(38)
                btn_ok.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
                btn_ok.clicked.connect(self._on_ok)

                btn_cancel = QPushButton(tr("export.cancel_export"))
                btn_cancel.setMinimumHeight(38)
                btn_cancel.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
                btn_cancel.clicked.connect(self.reject)

                btn_row.addWidget(btn_ok)
                btn_row.addWidget(btn_cancel)
                root.addLayout(btn_row)

                self._date_edit.setFocus()

            def _on_ok(self) -> None:
                q = self._date_edit.date()
                self._chosen = (
                    f"{q.year():04d}-{q.month():02d}-{q.day():02d}"
                )
                self.accept()

            def chosen_date(self) -> str:
                return self._chosen

        dlg = _ExportDateDialog()
        result = dlg.exec()

        if result == QDialog.DialogCode.Accepted and dlg.chosen_date():
            chosen = dlg.chosen_date()
            log.info(
                "Export-betalningsdatum valt: %s  (%d fakturor, %s)",
                chosen,
                invoice_count,
                fmt_amount(total_amount, currency),
            )
            return chosen, True

        log.info(
            "Export avbruten av användaren (betalningsdatum-dialog)"
        )
        return "", False

    except Exception as exc:
        log.error("ask_export_payment_date: %s", exc)
        # Fallback: returnera tomt datum utan att krascha
        return "", False


# ═════════════════════════════════════════════════════════════════════
#  LEVERANTÖRS-LOOKUP
# ═════════════════════════════════════════════════════════════════════


def build_supplier_map(
    invoices: list[dict],
    get_suppliers_fn: Callable[[], list[dict]] | None = None,
    suppliers_list: list[dict] | None = None,
) -> dict[str, dict]:
    """Bygger namn(lower) → leverantör-dict, med fallback från fakturor."""
    sup_map: dict[str, dict] = {}
    raw: list[dict] = []
    if get_suppliers_fn is not None:
        try:
            raw = get_suppliers_fn()
        except Exception as exc:
            log.warning("build_supplier_map: %s", exc)
    if not raw and suppliers_list:
        raw = suppliers_list
    for sup in raw:
        name = str(sup.get("name", "")).strip()
        if name:
            sup_map[name.lower()] = sup
    for inv in invoices:
        name = str(inv.get("supplier", "")).strip()
        if name and name.lower() not in sup_map:
            sup_map[name.lower()] = {"name": name}
    return sup_map


_DETAIL_LABEL_KEYS: dict[str, str] = {
    "payment_terms": "terms", "contact_person": "contact",
    "email": "email", "phone": "phone", "address": "address",
}


def supplier_detail_lines(
    sup: dict, language: str = "sv"
) -> list[tuple[str, str]]:
    """Formaterade (etikett, värde)-rader för PDF:ens leverantörsblock."""
    labels = PDF_LABELS["en" if str(language).startswith("en") else "sv"]
    lines: list[tuple[str, str]] = []
    for label, key in SUPPLIER_DETAIL_FIELDS:
        val = str(sup.get(key, "")).strip()
        if val and val != "0":
            if key == "payment_terms":
                val = f"{val} {labels['days']}"
            if key in _DETAIL_LABEL_KEYS:
                label = labels[_DETAIL_LABEL_KEYS[key]]
            lines.append((label, val))
    return lines


# ═════════════════════════════════════════════════════════════════════
#  INVOICE NUMBER GUARD (dubblettskydd)
# ═════════════════════════════════════════════════════════════════════


class InvoiceNumberGuard:
    """Spårar exporterade fakturanummer. Persisteras i JSON."""

    def __init__(self, data_dir: Path) -> None:
        self._path: Path = Path(data_dir) / USED_NUMBERS_FILE
        self._data: dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        try:
            if self._path.exists():
                with open(self._path, "r", encoding="utf-8") as fh:
                    raw = json.load(fh)
                    self._data = raw.get("exported_numbers", {})
        except Exception as exc:
            log.error("InvoiceNumberGuard load: %s", exc)
            self._data = {}

    def _save(self) -> None:
        """Atomisk skrivning: .tmp → rename."""
        try:
            ensure_dir(self._path.parent)
            payload = {
                "exported_numbers": self._data,
                "last_updated": now_iso(),
            }
            tmp = self._path.with_suffix(".tmp")
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=4, ensure_ascii=False)
            tmp.replace(self._path)
        except Exception as exc:
            log.error("InvoiceNumberGuard save: %s", exc)

    @staticmethod
    def _key(inv_nr: str, supplier: str) -> str:
        return f"{inv_nr.strip().lower()}|{supplier.strip().lower()}"

    def is_already_exported(self, inv_nr: str, supplier: str) -> bool:
        return self._key(inv_nr, supplier) in self._data

    def get_export_info(self, inv_nr: str, supplier: str) -> dict | None:
        return self._data.get(self._key(inv_nr, supplier))

    def all_exported(self) -> list[dict]:
        return list(self._data.values())

    def count(self) -> int:
        return len(self._data)

    def mark_exported(
        self,
        invoice: dict,
        export_file: str = "",
        batch_id: str = "",
        payment_date: str = "",
    ) -> None:
        nr = str(invoice.get("invoice_number", "")).strip()
        sup = str(invoice.get("supplier", "")).strip()
        if not nr or not sup:
            return
        self._data[self._key(nr, sup)] = {
            "invoice_number": nr,
            "supplier":       sup,
            "total_amount":   _to_float(invoice.get("total_amount")),
            "invoice_type":   invoice.get("invoice_type", "Faktura"),
            "exported_at":    now_iso(),
            "export_file":    export_file,
            "batch_id":       batch_id,
            "invoice_id":     invoice.get("id", ""),
            "payment_date":   payment_date,   # ← betalningsdatum sparas
        }
        self._save()

    def mark_batch_exported(
        self,
        invoices: list[dict],
        export_file: str = "",
        batch_id: str = "",
        payment_date: str = "",
    ) -> tuple[int, list[dict]]:
        """Markerar alla i batchen. Returnerar (antal nya, redan-lista)."""
        already: list[dict] = []
        count = 0
        for inv in invoices:
            if inv.get("_partial_credit_carryover"):
                # Delavräknad kreditfaktura behåller kvarvarande kredit
                # för nästa koppling och låses först när hela krediten förbrukats.
                continue
            nr = str(inv.get("invoice_number", "")).strip()
            sup = str(inv.get("supplier", "")).strip()
            if self.is_already_exported(nr, sup):
                already.append(inv)
            else:
                self.mark_exported(inv, export_file, batch_id, payment_date)
                count += 1
        return count, already

    def check_batch(
        self, invoices: list[dict]
    ) -> tuple[list[dict], list[dict]]:
        """Delar batchen i (nya, redan-exporterade).

        (användarrapport) Fakturor WITHOUT fakturanummer har ingen
        export-nyckel — de klassas alltid som NYA så att de
        kunna exporteras istället för att utslussas.
        """
        new_l: list[dict] = []
        done: list[dict] = []
        for inv in invoices:
            nr = str(inv.get("invoice_number", "")).strip()
            sup = str(inv.get("supplier", "")).strip()
            if nr and self.is_already_exported(nr, sup):
                done.append(inv)
            else:
                new_l.append(inv)
        return new_l, done

    def check_duplicates_in_batch(
        self, invoices: list[dict]
    ) -> list[dict]:
        """Hittar dubbletter INOM samma batch (samma nr+leverantör).

        (användarrapport) Fakturor utan fakturanummer kan inte
        vara dubbletter — de jämförs inte alls (NaN != NaN-princip:
        varje tom-nummer-faktura är unik).
        """
        seen: dict[str, dict] = {}
        dupes: list[dict] = []
        for inv in invoices:
            nr = str(inv.get("invoice_number", "")).strip()
            sup = str(inv.get("supplier", "")).strip()
            if not nr:
                # Tomt nummer = aldrig dubblett.
                continue
            k = self._key(nr, sup)
            if k in seen:
                dupes.append(inv)
            else:
                seen[k] = inv
        return dupes

    def clear(self) -> None:
        self._data = {}
        self._save()

    def remove(self, inv_nr: str, supplier: str) -> bool:
        k = self._key(inv_nr, supplier)
        if k in self._data:
            del self._data[k]
            self._save()
            return True
        return False


# ═════════════════════════════════════════════════════════════════════
#  PDF EXPORTER
# ═════════════════════════════════════════════════════════════════════


_ATTACH_SUFFIXES: frozenset[str] = frozenset({
    ".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp",
})


def _clean_outline_title(text: str, fallback: str = "") -> str:
    """Rensar radbrytningar och tomrum för PDF-bokmärken."""
    cleaned = " ".join(str(text or "").split())
    return cleaned or fallback


def _is_readable_attachment(path: Path) -> bool:
    """True om bilagan finns och kan bäddas in av merge_originals."""
    try:
        if not path.is_file() or path.stat().st_size <= 0:
            return False
        suffix = path.suffix.lower()
        if suffix not in _ATTACH_SUFFIXES:
            return False
        from pypdf import PdfReader

        if suffix == ".pdf":
            return len(PdfReader(str(path)).pages) > 0
        from PIL import Image  # noqa: F401
        return True
    except Exception:
        return False


def merge_originals(
    base_pdf: Path,
    attachments: list,
    divider_label: str | None = None,
    *,
    first_page_only: bool = False,
    originals_outline_title: str = "Bifogade original",
    row_link_targets: list[
        tuple[int, tuple[float, float, float, float], int]
    ] | None = None,
    stats_out: dict[str, int] | None = None,
) -> dict:
    """
    Lägger originalfakturorna EFTER huvud-PDF:en i samma fil —
    UTAN avdelarsidor (användarregel: avdelarsidan "Originalfaktura"
    är mestadels tom och ska inte följa med). Originalets egna
    sidor läggs direkt efter huvud-PDF:en (PDF-sidor direkt;
    bilder som helsidor). *divider_label* accepteras fortfarande
    för bakåtkompatibilitet men används inte längre.
    Om first_page_only=True bifogas bara sida 1 av varje PDF-original.
    Skapar hierarkiska bokmärken under *originals_outline_title* samt
    klickbara sidlänkar från fakturarader via *row_link_targets*.
    Returnerar {"included": n, "missing": m, "pages_added": p}.
    """
    result = {"included": 0, "missing": 0, "pages_added": 0}
    if stats_out is not None:
        stats_out["bookmarks_added"] = 0
        stats_out["links_added"] = 0
    if not attachments:
        return result
    try:
        from pypdf import PdfReader, PdfWriter
        from pypdf.annotations import Link
        from pypdf.generic import Fit
    except Exception as exc:
        log.warning("merge_originals: pypdf saknas: %s", exc)
        return result

    writer = PdfWriter()
    try:
        writer.append(str(base_pdf))
    except Exception as exc:
        log.warning("merge_originals: kan inte läsa bas-PDF: %s", exc)
        return result

    import io

    att_start_pages: dict[int, int] = {}
    parent_outline: Any = None
    parent_title = _clean_outline_title(originals_outline_title)
    bookmarks_added = 0
    links_added = 0

    for att_idx, (_label, raw_path) in enumerate(attachments):
        path = Path(str(raw_path))
        if not str(raw_path).strip() or not path.is_file():
            result["missing"] += 1
            continue
        pages_before = len(writer.pages)
        try:
            suffix = path.suffix.lower()
            if suffix == ".pdf":
                if first_page_only:
                    reader = PdfReader(str(path))
                    if not reader.pages:
                        raise ValueError("PDF-originalet saknar sidor")
                    writer.append(
                        reader, pages=(0, 1), import_outline=False
                    )
                else:
                    writer.append(str(path), import_outline=False)
            elif suffix in (".png", ".jpg", ".jpeg", ".tif", ".tiff",
                            ".bmp"):
                from PIL import Image

                img = Image.open(path).convert("RGB")
                buf = io.BytesIO()
                img.save(buf, format="PDF")
                buf.seek(0)
                writer.append(buf, import_outline=False)
            else:
                result["missing"] += 1
                continue
            added_now = len(writer.pages) - pages_before
            if added_now <= 0:
                result["missing"] += 1
                continue
            att_start_pages[att_idx] = pages_before
            result["included"] += 1
            result["pages_added"] += added_now

            if parent_title:
                if parent_outline is None:
                    parent_outline = writer.add_outline_item(
                        title=parent_title, page_number=pages_before
                    )
                    bookmarks_added += 1
                item_title = _clean_outline_title(
                    _label, fallback=path.name
                )
                writer.add_outline_item(
                    title=item_title,
                    page_number=pages_before,
                    parent=parent_outline,
                )
                bookmarks_added += 1
        except Exception as exc:
            log.warning("merge_originals %s: %s", path, exc)
            result["missing"] += 1

    if result["included"] and row_link_targets:
        total_pages = len(writer.pages)
        for src_page, rect, att_idx in row_link_targets:
            target_page = att_start_pages.get(att_idx)
            if (target_page is not None
                    and 0 <= src_page < total_pages
                    and 0 <= target_page < total_pages):
                try:
                    writer.add_annotation(
                        page_number=src_page,
                        annotation=Link(
                            rect=rect,
                            target_page_index=target_page,
                            fit=Fit.fit(),
                            border=[0, 0, 0],
                        ),
                    )
                    links_added += 1
                except Exception as exc:
                    log.debug("merge_originals link: %s", exc)

    if result["included"]:
        tmp = base_pdf.with_suffix(".merged.pdf")
        try:
            with open(tmp, "wb") as fh:
                writer.write(fh)
            tmp.replace(base_pdf)
            if stats_out is not None:
                stats_out["bookmarks_added"] = bookmarks_added
                stats_out["links_added"] = links_added
        except Exception as exc:
            log.warning("merge_originals skriv: %s", exc)
            result["included"] = 0
    return result


class PDFExporter:
    """
    Exporterar fakturalistor till stilren PDF.
    Reportlab när tillgängligt, annars plain-text fallback.

    Betalningsdatum per export
    --------------------------
    • export_invoice_list() tar emot payment_date (str YYYY-MM-DD).
    • Om payment_date är "" och ask_payment_date=True → dialog visas.
    • Om användaren avbryter → exporten avbryts (cancelled=True).
    • Datumet visas i PDF i en grön "Betalningsdatum"-box.
    • Datumet sparas i InvoiceNumberGuard per fakturanummer.
    • Datumet nollställs INTE i exportern – finns bara i result-dict.
    • Nästa export → frågar igen (inget minne av förra datumet).

    Avrundning (pdf_rounding)
    -------------------------
    • rounding_mode: exact / hel / 50 / 100 (samma regel som GUI:t).
    • Påverkar VISAT ATT BETALA i PDF och dialog; exact-värdet sparas
      alltid i result["net_total"].
    """

    def __init__(
        self,
        export_dir: Path,
        data_dir: Path,
        company: str = "",
        org_number: str = "",
        currency: str = "SEK",
        theme: str = "dark",
        get_suppliers_fn: Callable[[], list[dict]] | None = None,
        rounding_mode: str = "exact",
        language: str = "sv",
        include_originals: bool = True,
        original_first_page_only: bool = False,
    ) -> None:
        _lang_in = str(language).lower()
        self._lang = "en" if _lang_in.startswith("en") else "sv"
        self._export_dir = confine_export_dir(Path(export_dir))
        self._data_dir = Path(data_dir)
        self._guard = InvoiceNumberGuard(self._data_dir)
        self._company = company
        self._org_number = org_number
        self._currency = currency
        self._theme = theme
        self._get_suppliers_fn = get_suppliers_fn
        self._rounding = (
            rounding_mode if rounding_mode in PDF_ROUNDING_MODES
            else "exact"
        )
        self._include_originals = bool(include_originals)
        self._original_first_page_only = bool(original_first_page_only)
        self._has_rl = False

        ensure_dir(self._export_dir)
        ensure_dir(self._data_dir)

        import importlib.util as _ilu

        self._has_rl = _ilu.find_spec("reportlab") is not None
        if self._has_rl:
            log.info("reportlab available – full PDF support")
        else:
            log.warning("reportlab not installed – text fallback active")

    def _refresh_lang(self) -> None:
        """Hämtar språket live om en språk-källa kopplats (språkbyte)."""
        fn = getattr(self, "_language_fn", None)
        if fn is not None:
            try:
                self._lang = "en" if str(fn()).lower().startswith("en") else "sv"
            except Exception:
                pass

    def _t(self, key: str) -> str:
        """PDF-etikett på dokumentets språk."""
        return PDF_LABELS[self._lang].get(key, key)

    def _columns(self):
        """PDF_COLUMNS med rubriker på dokumentets språk."""
        return [
            (self._t(_PDF_COL_KEYS.get(k, "")), k, w)
            for _lbl, k, w in PDF_COLUMNS
        ]

    @property
    def guard(self) -> InvoiceNumberGuard:
        return self._guard

    def set_theme(self, theme: str) -> None:
        """
        Sätter PDF-tema: dark / light / system / auto.
        auto löses per klockslag (07–20 = ljust), system via darkdetect.
        """
        if theme == "auto":
            theme = (
                "light" if 7 <= datetime.datetime.now().hour < 20
                else "dark"
            )
        self._theme = (
            theme if theme in ("dark", "light", "system") else "dark"
        )

    def set_rounding_mode(self, mode: str) -> None:
        """Sätter avrundningsläge för ATT BETALA (exact/hel/50/100)."""
        self._rounding = (
            mode if mode in PDF_ROUNDING_MODES else "exact"
        )

    def set_suppliers_fn(
        self, fn: Callable[[], list[dict]] | None
    ) -> None:
        self._get_suppliers_fn = fn

    def set_original_options(
        self, include_originals: bool, first_page_only: bool = False,
    ) -> None:
        """Updates the default attachment policy for future exports."""
        self._include_originals = bool(include_originals)
        self._original_first_page_only = bool(first_page_only)

    def _is_dark(self) -> bool:
        if self._theme == "dark":
            return True
        if self._theme == "light":
            return False
        try:
            import darkdetect
            return bool(darkdetect.isDark())
        except Exception:
            return True

    def _colours(self, dark: bool | None = None) -> dict[str, str]:
        if dark is None:
            dark = self._is_dark()
        return {
            "header_bg":     DARK_HEADER_BG    if dark else LIGHT_HEADER_BG,
            "header_fg":     DARK_HEADER_FG    if dark else LIGHT_HEADER_FG,
            "row_alt":       DARK_ROW_ALT      if dark else LIGHT_ROW_ALT,
            "row_normal":    DARK_ROW_NORMAL   if dark else LIGHT_ROW_NORMAL,
            "text":          DARK_TEXT         if dark else LIGHT_TEXT,
            "footer":        FOOTER_GREY,
            "accent":        ACCENT_DARK       if dark else _ACCENT,
            "gold":          GOLD_BRAND,
            "credit":        CREDIT_COLOR,
            "invoice":       INVOICE_COLOR,
            "supplier_bg":   DARK_SUPPLIER_BG  if dark else LIGHT_SUPPLIER_BG,
            "supplier_lbl":  SUPPLIER_LABEL,
            "divider":       DIVIDER_COLOR,
            "summary_bg":    SUMMARY_BG_DARK   if dark else SUMMARY_BG_LIGHT,
            "att_betala_bg": ATT_BETALA_BG_D   if dark else ATT_BETALA_BG_L,
            "due_date_bg":   DUE_DATE_BG_DARK  if dark else DUE_DATE_BG_LIGHT,
            "page_bg":       DARK_PAGE_BG      if dark else LIGHT_PAGE_BG,
        }

    @staticmethod
    def _split_invoices(
        invoices: list[dict],
    ) -> tuple[list[dict], list[dict]]:
        """Delar i (vanliga fakturor, kreditfakturor)."""
        regular: list[dict] = []
        credits: list[dict] = []
        for inv in invoices:
            itype = str(inv.get("invoice_type", "Faktura")).strip().lower()
            total = _to_float(inv.get("total_amount"))
            if itype in ("kredit", "kreditfaktura") or total < 0:
                credits.append(inv)
            else:
                regular.append(inv)
        return regular, credits

    @staticmethod
    def _sum_field(items: list[dict], field: str) -> float:
        return round(
            sum(_to_float(i.get(field)) for i in items), 2
        )

    def _auto_filename(self, prefix: str) -> str:
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        return f"{prefix}_{ts}.pdf"

    def _get_supplier_map(
        self,
        invoices: list[dict],
        suppliers_list: list[dict] | None = None,
    ) -> dict[str, dict]:
        return build_supplier_map(
            invoices,
            get_suppliers_fn=self._get_suppliers_fn,
            suppliers_list=suppliers_list,
        )

    def _unique_suppliers(
        self, invoices: list[dict], sup_map: dict[str, dict]
    ) -> list[dict]:
        seen: set[str] = set()
        result: list[dict] = []
        for inv in invoices:
            name = str(inv.get("supplier", "")).strip()
            key = name.lower()
            if key and key not in seen:
                seen.add(key)
                result.append(sup_map.get(key, {"name": name}))
        return result

    @staticmethod
    def _unique_supplier_names(invoices: list[dict]) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for inv in invoices:
            name = str(inv.get("supplier", "")).strip()
            if name and name not in seen:
                seen.add(name)
                result.append(name)
        return result

    # ══════════════════════════════════════════════════════════════════
    #  HUVUDEXPORT
    # ══════════════════════════════════════════════════════════════════

    def export_invoice_list(
        self,
        invoices: list[dict],
        filename: str = "",
        title: str = "Fakturalista",
        check_duplicates: bool = True,
        mark_exported: bool = True,
        force_export: bool = False,
        suppliers_list: list[dict] | None = None,
        payment_date: str = "",
        session_due_date: str = "",
        ask_payment_date: bool = True,
        parent_widget: Any = None,
        include_originals: bool | None = None,
        original_first_page_only: bool | None = None,
    ) -> dict[str, Any]:
        """Export invoices and optionally append source-document pages.

        Payment-date flow:
        1. A non-empty ``payment_date`` is used directly.
        2. Otherwise, ``ask_payment_date=True`` opens the date dialog.
        3. With ``ask_payment_date=False`` no dialog is shown.
        """
        self._refresh_lang()
        include_originals = (
            self._include_originals
            if include_originals is None else bool(include_originals)
        )
        original_first_page_only = (
            self._original_first_page_only
            if original_first_page_only is None
            else bool(original_first_page_only)
        )
        result: dict[str, Any] = {
            "success":            False,
            "cancelled":          False,
            "file_path":          "",
            "exported_count":     0,
            "skipped_count":      0,
            "skipped_invoices":   [],
            "duplicate_in_batch": [],
            "total_invoices":     0.0,
            "total_credits":      0.0,
            "net_total":          0.0,
            "net_total_display":  0.0,
            "rounding_mode":      self._rounding,
            "payment_date":       "",
            "session_due_date":   session_due_date,
            "errors":             [],
            "originals_requested": include_originals,
            "original_first_page_only": original_first_page_only,
            "bookmarks_count":    0,
            "links_count":        0,
        }

        if not invoices:
            result["errors"].append("Inga fakturor att exportera.")
            return result

        # ── Summor INNAN datumdialogen ──────────────────────────────────
        regular_pre, credits_pre = self._split_invoices(invoices)
        sum_inv_pre = self._sum_field(regular_pre, "total_amount")
        sum_crd_pre = self._sum_field(credits_pre, "total_amount")
        net_pre = round(sum_inv_pre + sum_crd_pre, 2)
        net_display_pre = round_by_mode(net_pre, self._rounding)

        # ── Fråga om betalningsdatum ────────────────────────────────────
        effective_payment_date = payment_date.strip()

        if not effective_payment_date and ask_payment_date:
            sup_names = self._unique_supplier_names(invoices)
            chosen_date, confirmed = ask_export_payment_date(
                invoice_count=len(invoices),
                supplier_names=sup_names,
                total_amount=net_display_pre,
                currency=self._currency,
                session_due_date=session_due_date,
                parent=parent_widget,
            )
            if not confirmed:
                result["cancelled"] = True
                result["errors"].append("Export avbruten av användaren.")
                log.info(
                    "Export avbruten – användaren stängde "
                    "betalningsdatum-dialogen"
                )
                return result

            effective_payment_date = chosen_date
            log.info(
                "Betalningsdatum för export: %s  (%d fakturor, %s)",
                effective_payment_date,
                len(invoices),
                fmt_amount(net_display_pre, self._currency),
            )

        result["payment_date"] = effective_payment_date

        # ── Dubblettskydd ───────────────────────────────────────────────
        batch_dupes = self._guard.check_duplicates_in_batch(invoices)
        if batch_dupes:
            result["duplicate_in_batch"] = batch_dupes
            nums = [
                f"{d.get('invoice_number', '?')} "
                f"({d.get('supplier', '?')})"
                for d in batch_dupes
            ]
            result["errors"].append(
                f"Dubletter i batch: {', '.join(nums)}"
            )
            if not force_export:
                return result

        if check_duplicates:
            new_invs, already = self._guard.check_batch(invoices)
            if already and not force_export:
                result["skipped_count"] = len(already)
                result["skipped_invoices"] = already
                invoices = new_invs
                if not invoices:
                    result["errors"].append("Alla redan exporterade.")
                    return result

        if not filename:
            filename = self._auto_filename("fakturalista")
        if not filename.endswith(".pdf"):
            filename += ".pdf"

        file_path = Path(filename)
        if not file_path.is_absolute():
            parts = [p for p in Path(filename).parts if p not in ("", ".", "..")]
            file_path = (
                self._export_dir.joinpath(*parts)
                if parts else self._export_dir / "fakturalista.pdf"
            )
        file_path = confine_export_file(file_path)
        ensure_dir(file_path.parent)

        ordered = _display_order(invoices)
        regular, credits = self._split_invoices(ordered)
        sum_inv = self._sum_field(regular, "total_amount")
        sum_crd = self._sum_field(credits, "total_amount")
        net = round(sum_inv + sum_crd, 2)
        net_display = round_by_mode(net, self._rounding)

        sup_map = self._get_supplier_map(invoices, suppliers_list)
        sup_list = self._unique_suppliers(ordered, sup_map)

        # Förbered bilagekarta i tabellens sorteringsordning så att
        # original-sidor, bokmärken och klickbara fakturarader stämmer 1:1.
        attachments: list[tuple[str, Path]] = []
        missing_labels: list[str] = []
        attach_indices: dict[int, int] = {}
        if include_originals:
            for row_idx, inv in enumerate(ordered):
                raw = str(inv.get("attachment", "") or "").strip()
                who = " · ".join(x for x in (
                    str(inv.get("supplier", "")),
                    str(inv.get("invoice_number", "")),
                ) if x)
                if not raw:
                    if who:
                        missing_labels.append(who)
                    continue
                candidate = Path(raw)
                if not candidate.is_absolute():
                    candidate = APP_ROOT / candidate
                label = " · ".join(
                    x for x in (who, candidate.name) if x
                )
                att_idx = len(attachments)
                attachments.append((label, candidate))
                if _is_readable_attachment(candidate):
                    attach_indices[row_idx] = att_idx

        rl_meta: dict[str, Any] = {
            "bookmarks_count": 0,
            "links_count": 0,
            "row_link_targets": [],
        }

        # ── Bygg PDF ────────────────────────────────────────────────────
        try:
            if self._has_rl:
                self._build_reportlab(
                    file_path, ordered, regular, credits,
                    title, sum_inv, sum_crd, net, net_display,
                    sup_list, effective_payment_date,
                    attach_indices=attach_indices,
                    meta_out=rl_meta,
                )
            else:
                self._build_text(
                    file_path, ordered, regular, credits,
                    title, sum_inv, sum_crd, net, net_display,
                    sup_list, effective_payment_date,
                )
        except Exception as exc:
            result["errors"].append(f"PDF-generering misslyckades: {exc}")
            log.error("PDF build: %s", exc, exc_info=True)
            return result

        # ── Markera exporterade ─────────────────────────────────────────
        if mark_exported:
            batch_id = Path(filename).stem
            self._guard.mark_batch_exported(
                invoices,
                str(file_path),
                batch_id,
                effective_payment_date,   # ← betalningsdatum lagras
            )

        # ── Valfria originalbilagor ────────────────────────────────────
        result["attachments_included"] = 0
        result["attachments_missing"] = 0
        merge_stats: dict[str, int] = {
            "bookmarks_added": 0,
            "links_added": 0,
        }
        if include_originals:
            merged = merge_originals(
                file_path,
                attachments,
                first_page_only=original_first_page_only,
                originals_outline_title=self._t("outline_originals"),
                row_link_targets=rl_meta.get("row_link_targets"),
                stats_out=merge_stats,
            )
            result["attachments_included"] = merged["included"]
            result["attachments_missing"] = (
                merged["missing"] + len(missing_labels)
            )
            if missing_labels:
                result["attachments_missing_labels"] = missing_labels
            if merged["included"]:
                log.info(
                    "PDF: %d original bifogade (+%d sidor; första sida=%s)",
                    merged["included"], merged["pages_added"],
                    original_first_page_only,
                )
            elif attachments:
                log.warning(
                    "PDF: %d original kunde INTE bifogas (saknas på disk "
                    "eller pypdf saknas) — exporten gick ändå igenom",
                    len(attachments),
                )
        else:
            log.info("PDF: originalbilagor avstängda för denna export")

        result.update({
            "success":           True,
            "file_path":         str(file_path),
            "exported_count":    len(invoices),
            "total_invoices":    sum_inv,
            "total_credits":     sum_crd,
            "net_total":         net,
            "net_total_display": net_display,
            "bookmarks_count": (
                int(rl_meta.get("bookmarks_count", 0))
                + int(merge_stats.get("bookmarks_added", 0))
            ),
            "links_count": (
                int(rl_meta.get("links_count", 0))
                + int(merge_stats.get("links_added", 0))
            ),
        })

        log.info(
            "PDF: %s (%d rader, att betala %s, betaldatum %s)",
            file_path,
            len(invoices),
            fmt_amount(net_display, self._currency),
            effective_payment_date or "ej angivet",
        )
        return result

    # ══════════════════════════════════════════════════════════════════
    #  REPORTLAB-PDF – stilren layout
    # ══════════════════════════════════════════════════════════════════

    # ══════════════════════════════════════════════════════════════════
    #  REPORTLAB-PDF – PROFFSIG DESIGN (två pass för "Sida x av y")
    # ══════════════════════════════════════════════════════════════════

    def _build_reportlab(
        self,
        file_path: Path,
        invoices: list[dict],
        regular: list[dict],
        credits: list[dict],
        title: str,
        sum_inv: float,
        sum_crd: float,
        net: float,
        net_display: float,
        sup_list: list[dict],
        payment_date: str = "",
        *,
        attach_indices: dict[int, int] | None = None,
        meta_out: dict[str, Any] | None = None,
    ) -> None:
        """
        Genererar fakturalistan som PDF med reportlab.

        Två pass: pass 1 renderar till minne för att räkna sidor så att
        sidfoten kan visa "Sida X av Y"; pass 2 skriver den riktiga
        filen med korrekt sidantal, bokmärken och klickbara länkar.
        """
        import io

        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas as rl_canvas

        page_w, page_h = A4
        # Betalningsunderlaget är ett pappersdokument: alltid ljus
        # palett, även om appen körs i mörkt tema — annars blir
        # utskriften mörk, bläcktörstig och svårläst.
        col = self._colours(dark=False)

        def render(c, total_pages, collect_meta):
            self._draw_report(
                c, page_w, page_h, col,
                invoices, regular, credits, title,
                sum_inv, sum_crd, net, net_display,
                sup_list, payment_date, total_pages,
                attach_indices=attach_indices,
                meta_out=collect_meta,
            )

        buf = io.BytesIO()
        probe = rl_canvas.Canvas(buf, pagesize=A4)
        render(probe, None, None)
        total = probe.getPageNumber()
        probe.save()

        c = rl_canvas.Canvas(str(file_path), pagesize=A4)
        render(c, total, meta_out)
        c.save()
        log.debug("PDF klar: %s (%d sidor)", file_path, total)

    def _draw_pdf_icon(self, c, x: float, y: float, size: float) -> float:
        """Ritar appikonen. Returnerar hur långt texten ska skjutas åt höger."""
        icon = APP_ROOT / "app_icon.png"
        if not icon.is_file():
            return 0.0
        try:
            c.drawImage(
                str(icon), x, y, size, size,
                mask="auto", preserveAspectRatio=True, anchor="sw",
            )
            return size + 8
        except Exception as exc:
            log.debug("PDF-ikon: %s", exc)
            return 0.0

    def _draw_report(
        self, c, page_w, page_h, col,
        invoices, regular, credits, title,
        sum_inv, sum_crd, net, net_display,
        sup_list, payment_date, total_pages,
        *,
        attach_indices: dict[int, int] | None = None,
        meta_out: dict[str, Any] | None = None,
    ) -> None:
        """Ritar hela rapporten på canvas c (proffsig layout + bokmärken)."""
        from reportlab.lib import colors as rl_colors

        hc = rl_colors.HexColor
        content_w = page_w - PDF_MARGIN_LEFT - PDF_MARGIN_RIGHT
        page_num = [1]
        emit_meta = total_pages is not None

        def add_bookmark(
            bm_title: str, dest_key: str, level: int, top_y: float
        ) -> None:
            if not emit_meta:
                return
            clean = _clean_outline_title(bm_title, fallback=dest_key)
            c.bookmarkPage(
                dest_key,
                fit="XYZ",
                left=0,
                top=max(0.0, min(float(page_h), float(top_y))),
                zoom=0,
            )
            c.addOutlineEntry(clean, dest_key, level=level)
            if meta_out is not None:
                meta_out["bookmarks_count"] = (
                    int(meta_out.get("bookmarks_count", 0)) + 1
                )

        # Förbered tabell-destinationer per leverantör så att
        # leverantörskorten högre upp kan länka framåt till tabellen.
        sup_table_dest: dict[str, str] = {}
        for _inv in invoices:
            _sk = str(_inv.get("supplier", "")).strip().lower()
            if _sk and _sk not in sup_table_dest:
                sup_table_dest[_sk] = f"sup_table_{len(sup_table_dest)}"

        def footer() -> None:
            c.setStrokeColor(hc(col["divider"]))
            c.setLineWidth(0.5)
            c.line(
                PDF_MARGIN_LEFT, PDF_MARGIN_BOTTOM - 6,
                page_w - PDF_MARGIN_RIGHT, PDF_MARGIN_BOTTOM - 6,
            )
            c.setFont("Helvetica", 7)
            c.setFillColor(hc(col["footer"]))
            c.drawString(
                PDF_MARGIN_LEFT, PDF_MARGIN_BOTTOM - 16,
                to_ascii(
                    f"(c) {COPYRIGHT_YEAR} Fakturabunten"
                    f"  |  FakturaRäknaren"
                    f"  |  Exporterad {now_iso()}"
                ),
            )
            pages = f"{self._t('page')} {page_num[0]}"
            if total_pages:
                pages += f" {self._t('of')} {total_pages}"
            c.drawRightString(
                page_w - PDF_MARGIN_RIGHT, PDF_MARGIN_BOTTOM - 16, pages,
            )

        def paint_bg() -> None:
            # Hel sidyta i temats färg — annars blir mörkt tema
            # ljus text på vit pappersyta (oläsbart).
            c.setFillColor(hc(col["page_bg"]))
            c.rect(0, 0, page_w, page_h, fill=True, stroke=False)

        def top_band() -> None:
            c.setFillColor(hc(col["header_bg"]))
            c.rect(0, page_h - 12, page_w, 12, fill=True, stroke=False)
            c.setFillColor(hc(col["gold"]))
            c.rect(0, page_h - 14.5, page_w, 2.5, fill=True, stroke=False)

        def new_page() -> float:
            footer()
            c.showPage()
            page_num[0] += 1
            paint_bg()
            top_band()
            y = page_h - PDF_MARGIN_TOP
            c.setFont("Helvetica-Bold", 11)
            c.setFillColor(hc(col["accent"]))
            shift = self._draw_pdf_icon(c, PDF_MARGIN_LEFT, y - 2, 14)
            c.drawString(PDF_MARGIN_LEFT + shift, y, to_ascii(title))
            c.setFont("Helvetica", 8)
            c.setFillColor(hc(col["footer"]))
            c.drawRightString(
                page_w - PDF_MARGIN_RIGHT, y, self._t("continued"),
            )
            y -= 10
            _line(y, 0.5)
            y -= 16
            return y

        def check(y, needed):
            return new_page() if y < PDF_MARGIN_BOTTOM + needed else y

        def _line(y, t=0.5):
            c.setStrokeColor(hc(col["divider"]))
            c.setLineWidth(t)
            c.line(PDF_MARGIN_LEFT, y, page_w - PDF_MARGIN_RIGHT, y)

        def box(y, h, bg, radius=3):
            c.setFillColor(hc(bg))
            c.roundRect(
                PDF_MARGIN_LEFT - 3, y - h + 8,
                content_w + 6, h, radius, fill=True, stroke=False,
            )

        def stripe(y, h, color):
            c.setFillColor(hc(color))
            c.rect(PDF_MARGIN_LEFT - 3, y - h + 8, 3.5, h,
                   fill=True, stroke=False)

        def table_header(y):
            box(y + 8, PDF_HEADER_HEIGHT + 2, col["header_bg"], 4)
            c.setFont("Helvetica-Bold", 9)
            c.setFillColor(hc(col["header_fg"]))
            x = PDF_MARGIN_LEFT
            for label, _k, width in self._columns():
                if _k == "total_amount":
                    c.drawRightString(x + width - 3, y + 4, label)
                else:
                    c.drawString(x + 4, y + 4, label)
                x += width
            return y - PDF_HEADER_HEIGHT - 3

        # ── Sida 1: sidyta + toppband + rubrik + företagsinfo ─────────
        paint_bg()
        top_band()
        add_bookmark(self._t("outline_overview"), "sec_overview", 0, page_h)
        y = page_h - PDF_MARGIN_TOP

        c.setFont("Helvetica-Bold", 20)
        c.setFillColor(hc(col["text"]))
        shift = self._draw_pdf_icon(c, PDF_MARGIN_LEFT, y - 20, 28)
        c.drawString(PDF_MARGIN_LEFT + shift, y - 8, to_ascii(title))

        if self._company:
            c.setFont("Helvetica-Bold", 10.5)
            c.setFillColor(hc(col["text"]))
            c.drawRightString(
                page_w - PDF_MARGIN_RIGHT, y - 2, to_ascii(self._company),
            )
        if self._org_number:
            c.setFont("Helvetica", 8.5)
            c.setFillColor(hc(col["footer"]))
            c.drawRightString(
                page_w - PDF_MARGIN_RIGHT, y - 14,
                to_ascii(f"Org.nr {self._org_number}"),
            )
        y -= 30

        c.setFont("Helvetica", 8.5)
        c.setFillColor(hc(col["footer"]))
        c.drawString(
            PDF_MARGIN_LEFT, y,
            to_ascii(
                f"{self._t('exported')}: {now_iso()}   |   {self._t('rows')}: {len(invoices)}"
                f"   |   {self._t('invoices')}: {len(regular)}"
                f"   |   {self._t('credits_minus').split('(')[0].strip()}: {len(credits)}"
                f"   |   {self._t('suppliers')}: {len(sup_list)}"
            ),
        )
        y -= 8
        _line(y, 1.0)
        y -= 20

        # ── Betalningsdatum (marinblå box – syns direkt) ────────────
        if payment_date:
            y = check(y, 36)
            box(y + 4, 28, col["header_bg"], 5)
            stripe(y + 4, 28, col["gold"])
            c.setFont("Helvetica-Bold", 10)
            c.setFillColor(hc("#ffffff"))
            c.drawString(
                PDF_MARGIN_LEFT + 10, y - 4,
                to_ascii(self._t("payment_date")),
            )
            c.setFont("Helvetica-Bold", 14)
            c.setFillColor(hc("#f5c542"))
            c.drawRightString(
                page_w - PDF_MARGIN_RIGHT - 8, y - 4,
                to_ascii(payment_date),
            )
            y -= 34

        # ── Summering – ATT BETALA ────────────────────────────────────
        y = check(y, 84)
        box_h = 70
        box(y + 4, box_h, col["summary_bg"], 5)
        c.setStrokeColor(hc(col["accent"]))
        c.setLineWidth(1.2)
        c.roundRect(
            PDF_MARGIN_LEFT - 3, y + 4 - box_h + 8,
            content_w + 6, box_h, 5, fill=False, stroke=True,
        )

        c.setFont("Helvetica", 10)
        c.setFillColor(hc(col["invoice"]))
        c.drawString(PDF_MARGIN_LEFT + 8, y - 2, self._t("invoices_plus"))
        c.setFont("Helvetica-Bold", 11)
        c.drawRightString(
            page_w - PDF_MARGIN_RIGHT - 8, y - 2,
            fmt_amount(sum_inv, self._currency),
        )
        y -= 17

        c.setFont("Helvetica", 10)
        c.setFillColor(hc(col["credit"]))
        c.drawString(PDF_MARGIN_LEFT + 8, y - 2, self._t("credits_minus"))
        c.setFont("Helvetica-Bold", 11)
        c.drawRightString(
            page_w - PDF_MARGIN_RIGHT - 8, y - 2,
            fmt_amount(abs(sum_crd), self._currency),
        )
        y -= 6

        c.setStrokeColor(hc(col["gold"]))
        c.setLineWidth(1.5)
        c.line(
            PDF_MARGIN_LEFT + 6, y, page_w - PDF_MARGIN_RIGHT - 6, y,
        )
        y -= 17

        rounding_note = (
            f"  ({self._t('rounding')}: {self._rounding})"
            if self._rounding != "exact" else ""
        )
        c.setFont("Helvetica-Bold", 14)
        c.setFillColor(hc(col["accent"]))
        c.drawString(PDF_MARGIN_LEFT + 8, y - 4, self._t("to_pay"))
        c.setFont("Helvetica-Bold", 20)
        c.setFillColor(hc(INK_PDF))
        c.drawRightString(
            page_w - PDF_MARGIN_RIGHT - 8, y - 5,
            fmt_amount(net_display, self._currency)
            + to_ascii(rounding_note),
        )
        y -= 30

        # ── Leverantörsuppgifter ──────────────────────────────────────
        if sup_list:
            y = check(y, 40)
            add_bookmark(
                self._t("outline_suppliers"), "sec_suppliers", 0, y + 18
            )
            c.setFont("Helvetica-Bold", 10)
            c.setFillColor(hc(col["accent"]))
            c.drawString(
                PDF_MARGIN_LEFT, y,
                to_ascii(self._t("supplier_details").upper()),
            )
            y -= 4
            _line(y, 0.5)
            y -= 12

            email_label = self._t("email")
            jump_txt = to_ascii(self._t("jump_to_invoices"))

            for sup_idx, sup in enumerate(sup_list):
                name = str(sup.get("name", "-")).strip()
                details = supplier_detail_lines(sup, self._lang)
                block_h = 16 + len(details) * 12 + 6
                y = check(y, block_h)

                add_bookmark(
                    name or "-", f"sup_card_{sup_idx}", 1, y + 10
                )
                box(y + 2, block_h, col["supplier_bg"], 3)
                stripe(y + 2, block_h, col["accent"])

                c.setFont("Helvetica-Bold", 10.5)
                c.setFillColor(hc(col["accent"]))
                c.drawString(
                    PDF_MARGIN_LEFT + 8, y - 2,
                    truncate(to_ascii(name), 55),
                )
                sup_key = name.lower()
                if sup_key in sup_table_dest:
                    x_right = page_w - PDF_MARGIN_RIGHT - 8
                    c.setFont("Helvetica-Bold", 8)
                    c.setFillColor(hc(col["accent"]))
                    c.drawRightString(x_right, y - 2, jump_txt)
                    if emit_meta:
                        jw = c.stringWidth(jump_txt, "Helvetica-Bold", 8)
                        c.linkRect(
                            "",
                            sup_table_dest[sup_key],
                            (x_right - jw - 4, y - 6, x_right + 2, y + 8),
                            relative=0,
                            Border="[0 0 0]",
                        )
                        if meta_out is not None:
                            meta_out["links_count"] = (
                                int(meta_out.get("links_count", 0)) + 1
                            )
                y -= 15

                for label, value in details:
                    c.setFont("Helvetica", 8)
                    c.setFillColor(hc(col["supplier_lbl"]))
                    c.drawString(
                        PDF_MARGIN_LEFT + 12, y, to_ascii(f"{label}:"),
                    )
                    ascii_val = to_ascii(value)
                    c.setFont("Helvetica-Bold", 8.5)
                    if label == email_label and "@" in value:
                        c.setFillColor(hc(col["accent"]))
                        c.drawString(PDF_MARGIN_LEFT + 92, y, ascii_val)
                        vw = c.stringWidth(ascii_val, "Helvetica-Bold", 8.5)
                        c.setStrokeColor(hc(col["accent"]))
                        c.setLineWidth(0.4)
                        c.line(
                            PDF_MARGIN_LEFT + 92,
                            y - 1.5,
                            PDF_MARGIN_LEFT + 92 + vw,
                            y - 1.5,
                        )
                        if emit_meta:
                            c.linkURL(
                                f"mailto:{value.strip()}",
                                (
                                    PDF_MARGIN_LEFT + 90,
                                    y - 3,
                                    PDF_MARGIN_LEFT + 94 + vw,
                                    y + 9,
                                ),
                                relative=0,
                                Border="[0 0 0]",
                            )
                            if meta_out is not None:
                                meta_out["links_count"] = (
                                    int(meta_out.get("links_count", 0)) + 1
                                )
                    else:
                        c.setFillColor(hc(col["text"]))
                        c.drawString(
                            PDF_MARGIN_LEFT + 92, y, ascii_val,
                        )
                    y -= 12
                y -= 4
            y -= 6

        # ── Tabell ────────────────────────────────────────────────────
        y = check(y, 40)
        add_bookmark(self._t("outline_invoices"), "sec_invoices", 0, y + 18)
        c.setFont("Helvetica-Bold", 10)
        c.setFillColor(hc(col["accent"]))
        c.drawString(PDF_MARGIN_LEFT, y, self._t("invoices"))
        y -= 4
        _line(y, 0.5)
        y -= 14
        y = table_header(y)

        # Delsummor per leverantör (visas bara vid flera leverantörer)
        # och förfallo-markering mot betalningsdatumet (annars idag).
        ref_str = _payment_ref_date(payment_date)
        group_sums: dict[str, float] = {}
        for _inv in invoices:
            _k = str(_inv.get("supplier", "")).strip().lower()
            group_sums[_k] = (
                group_sums.get(_k, 0.0)
                + _to_float(_inv.get("total_amount"))
            )
        multi_group = len(group_sums) > 1
        sup_names = {
            str(s.get("name", "")).strip().lower():
                str(s.get("name", "")).strip()
            for s in sup_list
        }

        def subtotal_line(sup_key: str) -> None:
            nonlocal y
            c.setStrokeColor(hc(col["divider"]))
            c.setLineWidth(0.75)
            c.line(
                PDF_MARGIN_LEFT, y + 12,
                page_w - PDF_MARGIN_RIGHT, y + 12,
            )
            c.setFont("Helvetica-Bold", 9)
            c.setFillColor(hc(col["accent"]))
            c.drawRightString(
                page_w - PDF_MARGIN_RIGHT - 3, y,
                to_ascii(
                    f"{self._t('subtotal')} "
                    f"{sup_names.get(sup_key, sup_key)}: "
                    f"{fmt_amount(group_sums[sup_key], '')}"
                ),
            )
            y -= 18

        row_idx = 0
        current_sup: str | None = None
        seen_sup_tables: set[str] = set()
        for inv in invoices:
            if y < PDF_MARGIN_BOTTOM + 30:
                y = new_page()
                y = table_header(y)

            sup_key = str(inv.get("supplier", "")).strip().lower()
            if (multi_group and current_sup is not None
                    and sup_key != current_sup):
                if y < PDF_MARGIN_BOTTOM + 46:
                    y = new_page()
                    y = table_header(y)
                subtotal_line(current_sup)
            current_sup = sup_key

            if emit_meta and sup_key in sup_table_dest and sup_key not in seen_sup_tables:
                c.bookmarkPage(
                    sup_table_dest[sup_key],
                    fit="XYZ",
                    left=0,
                    top=max(0.0, min(float(page_h), float(y + 16))),
                    zoom=0,
                )
                seen_sup_tables.add(sup_key)

            inv_bm_label = " - ".join(
                p for p in (
                    str(inv.get("supplier", "") or "").strip(),
                    str(inv.get("invoice_number", "") or "").strip(),
                ) if p
            ) or f"Row {row_idx + 1}"
            add_bookmark(inv_bm_label, f"inv_row_{row_idx}", 1, y + 14)

            itype = str(inv.get("invoice_type", "Faktura")).strip()
            total = _to_float(inv.get("total_amount"))
            is_cred = (
                itype.lower() in ("kredit", "kreditfaktura") or total < 0
            )

            row_bg = (
                col["row_alt"] if row_idx % 2 == 0 else col["row_normal"]
            )
            c.setFillColor(hc(row_bg))
            c.rect(
                PDF_MARGIN_LEFT - 3, y - 4,
                content_w + 6, PDF_LINE_HEIGHT, fill=True, stroke=False,
            )

            text_col = col["credit"] if is_cred else col["text"]
            due_raw = str(inv.get("due_date") or "")
            overdue = (
                bool(due_raw) and due_raw < ref_str and not is_cred
            )
            if overdue:
                c.setFillColor(hc(col["credit"]))
                c.rect(
                    PDF_MARGIN_LEFT - 3, y - 4, 3.5, PDF_LINE_HEIGHT,
                    fill=True, stroke=False,
                )

            x = PDF_MARGIN_LEFT
            for _label, key, width in self._columns():
                if key == "total_amount":
                    c.setFont("Helvetica-Bold", 9)
                    c.setFillColor(hc(text_col))
                    c.drawRightString(
                        x + width - 3, y,
                        fmt_amount(_to_float(inv.get(key)), ""),
                    )
                elif key == "due_date":
                    c.setFont(
                        "Helvetica-Bold" if overdue else "Helvetica", 9)
                    c.setFillColor(
                        hc(col["credit"] if overdue else text_col))
                    c.drawString(x + 4, y, to_ascii(due_raw or "-"))
                elif key == "ocr":
                    ocr = str(inv.get("ocr") or inv.get("ref") or "")
                    c.setFont("Helvetica", 9)
                    c.setFillColor(hc(text_col))
                    c.drawString(
                        x + 4, y, to_ascii(truncate(ocr, 20)) or "-")
                elif key == "invoice_number":
                    cell = truncate(
                        to_ascii(str(inv.get(key) or "")), 30)
                    has_att_link = (
                        attach_indices is not None
                        and row_idx in attach_indices
                    )
                    shown_nr = cell or ("-" if has_att_link else "")
                    c.setFont(
                        "Helvetica-Bold" if has_att_link else "Helvetica", 9
                    )
                    c.setFillColor(
                        hc(col["accent"] if has_att_link else text_col)
                    )
                    c.drawString(x + 4, y, shown_nr)
                    if has_att_link:
                        cw = c.stringWidth(
                            shown_nr or "0", "Helvetica-Bold", 9
                        )
                        c.setStrokeColor(hc(col["accent"]))
                        c.setLineWidth(0.45)
                        c.line(
                            x + 4, y - 1.5,
                            x + 4 + min(width - 8, cw), y - 1.5,
                        )
                        if emit_meta and meta_out is not None:
                            meta_out["row_link_targets"].append((
                                page_num[0] - 1,
                                (
                                    x + 2,
                                    y - 3,
                                    x + min(width - 2, max(cw + 10, 24)),
                                    y + 10,
                                ),
                                attach_indices[row_idx],
                            ))
                else:
                    c.setFont("Helvetica", 9)
                    c.setFillColor(hc(text_col))
                    cell = truncate(
                        to_ascii(str(inv.get(key) or "")), 30)
                    c.drawString(x + 4, y, cell)
                x += width

            y -= PDF_LINE_HEIGHT
            row_idx += 1

        if multi_group and current_sup is not None:
            if y < PDF_MARGIN_BOTTOM + 46:
                y = new_page()
                y = table_header(y)
            subtotal_line(current_sup)

        footer()

    # ══════════════════════════════════════════════════════════════════
    #  TEXT-FALLBACK (utan reportlab)
    # ══════════════════════════════════════════════════════════════════

    def _build_text(
        self,
        file_path: Path,
        invoices: list[dict],
        regular: list[dict],
        credits: list[dict],
        title: str,
        sum_inv: float,
        sum_crd: float,
        net: float,
        net_display: float,
        sup_list: list[dict],
        payment_date: str = "",
    ) -> None:
        w = 90
        sep = "-" * w
        dbl = "=" * w
        a = to_ascii

        lines: list[str] = [dbl, f"  {a(title)}"]
        if self._company:
            lines.append(
                f"  {a(self._company)}"
                + (
                    f"  |  Org.nr: {self._org_number}"
                    if self._org_number else ""
                )
            )
        lines.append(f"  {self._t('exported')}: {now_iso()}")
        lines.append(dbl)
        lines.append("")

        # Betalningsdatum (om angivet)
        if payment_date:
            lines.append(f"  BETALNINGSDATUM:  {payment_date}")
            lines.append(sep)
            lines.append("")

        rounding_note = (
            f"  (avrundning: {self._rounding})"
            if self._rounding != "exact" else ""
        )
        lines += [
            f"  {self._t('invoices_plus')}  {fmt_amount(sum_inv, self._currency)}",
            f"  {self._t('credits_minus')}  {fmt_amount(abs(sum_crd), self._currency)}",
            sep,
            f"  {self._t('to_pay')}     "
            f"{fmt_amount(net_display, self._currency)}{rounding_note}",
            "",
            sep,
            "",
        ]

        # Leverantörsuppgifter
        if sup_list:
            lines.append(f"  {self._t('supplier_details')}")
            lines.append(sep)
            for sup in sup_list:
                name = a(str(sup.get("name", "-")).strip())
                lines.append(f"  {name}")
                for label, value in supplier_detail_lines(sup, self._lang):
                    lines.append(f"    {a(label):<16} {a(value)}")
                lines.append("")
            lines.append(sep)
            lines.append("")

        # Tabell
        lines.append("  FAKTUROR")
        header = (
            f"  {'Fakturanr':<14}{'Typ':<10}{'Leverantor':<20}"
            f"{'Datum':<12}{'Forfall':<12}{'Belopp':>14}  {'Status':<12}"
        )
        lines += [sep, header, sep]
        for inv in invoices:
            total = _to_float(inv.get("total_amount"))
            itype = a(str(inv.get("invoice_type", "Faktura")))[:9]
            row = (
                f"  {truncate(a(str(inv.get('invoice_number', ''))), 13):<14}"
                f"{itype:<10}"
                f"{truncate(a(str(inv.get('supplier', ''))), 19):<20}"
                f"{str(inv.get('date', '')):<12}"
                f"{str(inv.get('due_date', '')):<12}"
                f"{fmt_amount(total, ''):>14}"
                f"  {a(str(inv.get('status', ''))):<12}"
            )
            lines.append(row)

        lines += [
            sep,
            "",
            f"  (c) {COPYRIGHT_YEAR} Fakturabunten"
            f"  |  FakturaRäknaren",
        ]
        file_path.write_text("\n".join(lines), encoding="utf-8")

    # ══════════════════════════════════════════════════════════════════
    #  SAMMANSTÄLLNINGSEXPORT
    # ══════════════════════════════════════════════════════════════════

    def export_summary(
        self,
        invoices: list[dict],
        title: str = "Sammanstallning",
        filename: str = "",
        suppliers_list: list[dict] | None = None,
        payment_date: str = "",
        session_due_date: str = "",
    ) -> dict[str, Any]:
        """Per leverantör + per månad, med Fakturor/Krediter/ATT BETALA."""
        try:
            from ui.core.calculator import (
                summary_by_supplier, summary_by_month,
            )
        except ImportError:
            try:
                from calculator import (  # type: ignore
                    summary_by_supplier, summary_by_month,
                )
            except ImportError:
                summary_by_supplier = self._fb_supplier  # type: ignore
                summary_by_month = self._fb_month  # type: ignore

        if not filename:
            filename = self._auto_filename("sammanstallning")
        fp = confine_export_file(self._export_dir / Path(filename).name)

        by_sup = summary_by_supplier(invoices)
        by_mon = summary_by_month(invoices)
        sup_map = self._get_supplier_map(invoices, suppliers_list)

        regular, creds = self._split_invoices(invoices)
        si = self._sum_field(regular, "total_amount")
        sc = self._sum_field(creds, "total_amount")
        n = round(si + sc, 2)
        n_display = round_by_mode(n, self._rounding)

        w = 92
        sep = "-" * w
        dbl = "=" * w
        a = to_ascii

        lines: list[str] = [dbl, f"  {a(title)}"]
        if self._company:
            lines.append(f"  {a(self._company)}  {self._org_number}")
        lines.append(f"  Exporterad: {now_iso()}")
        lines.append(dbl)
        lines.append("")

        # Betalningsdatum
        if payment_date:
            lines.append(f"  BETALNINGSDATUM:  {payment_date}")
            lines.append(sep)
            lines.append("")

        lines += [
            f"  Fakturor  (+):  {fmt_amount(si, self._currency)}",
            f"  Krediter  (-):  {fmt_amount(abs(sc), self._currency)}",
            sep,
            f"  ATT BETALA:     {fmt_amount(n_display, self._currency)}",
            "",
            sep,
            "",
            "  PER LEVERANTOR:",
            sep,
        ]

        for name, data in by_sup.items():
            sup = sup_map.get(name.lower(), {"name": name})
            lines.append(f"  {a(name)}")
            for lb, val in supplier_detail_lines(sup):
                lines.append(f"    {a(lb):<16} {a(val)}")
            lines.append(
                f"    {'Antal:':<16} {data.get('count', 0)}"
            )
            lines.append(
                f"    {'Total:':<16} "
                f"{fmt_amount(_to_float(data.get('total_amount')), self._currency)}"
            )
            lines.append("")

        lines += [
            "  PER MANAD:",
            sep,
            f"  {'Manad':<12}{'Antal':>6}{'Total':>18}",
            f"  {'-' * 38}",
        ]
        for month, data in by_mon.items():
            lines.append(
                f"  {month:<12}"
                f"{data.get('count', 0):>6}"
                f"{fmt_amount(_to_float(data.get('total_amount')), self._currency):>18}"
            )

        lines += [
            "",
            sep,
            f"  (c) {COPYRIGHT_YEAR} Fakturabunten"
            f"  |  FakturaRäknaren",
        ]
        fp.write_text("\n".join(lines), encoding="utf-8")
        return {
            "success":        True,
            "file_path":      str(fp),
            "payment_date":   payment_date,
            "net_total":      n,
            "net_total_display": n_display,
        }

    # ══════════════════════════════════════════════════════════════════
    #  ENSKILD / BATCH / STATISTIK
    # ══════════════════════════════════════════════════════════════════

    def export_single(
        self,
        invoice: dict,
        filename: str = "",
        suppliers_list: list[dict] | None = None,
        payment_date: str = "",
        ask_payment_date: bool = True,
        parent_widget: Any = None,
    ) -> dict[str, Any]:
        return self.export_invoice_list(
            [invoice],
            filename=filename or self._auto_filename(
                f"faktura_{invoice.get('invoice_number', 'unk')}"
            ),
            title=to_ascii(
                f"Faktura {invoice.get('invoice_number', '')} "
                f"- {invoice.get('supplier', '')}"
            ),
            check_duplicates=False,
            mark_exported=True,
            force_export=True,
            suppliers_list=suppliers_list,
            payment_date=payment_date,
            ask_payment_date=ask_payment_date,
            parent_widget=parent_widget,
        )

    def export_payment_batch(
        self,
        invoices: list[dict],
        batch_date: str = "",
        batch_note: str = "",
        filename: str = "",
        suppliers_list: list[dict] | None = None,
        payment_date: str = "",
        ask_payment_date: bool = True,
        parent_widget: Any = None,
    ) -> dict[str, Any]:
        if not batch_date:
            batch_date = today_iso()
        t = f"Betalbatch - {batch_date}"
        if batch_note:
            t += f"  |  {to_ascii(batch_note)}"
        return self.export_invoice_list(
            invoices,
            filename=filename or self._auto_filename("betalbatch"),
            title=t,
            check_duplicates=False,
            mark_exported=False,
            force_export=True,
            suppliers_list=suppliers_list,
            payment_date=payment_date,
            ask_payment_date=ask_payment_date,
            parent_widget=parent_widget,
        )

    def get_export_stats(self) -> dict[str, Any]:
        pdfs: list[str] = []
        try:
            pdfs = [f.name for f in self._export_dir.rglob("*.pdf")]
        except Exception:
            pass
        return {
            "total_exported": self._guard.count(),
            "export_dir":     str(self._export_dir),
            "pdf_files":      pdfs,
            "has_reportlab":  self._has_rl,
            "platform":       get_platform(),
            "theme":          self._theme,
            "rounding_mode":  self._rounding,
        }

    @staticmethod
    def _fb_supplier(invoices: list[dict]) -> dict[str, dict]:
        """Fallback per leverantör (när calculator saknas)."""
        r: dict[str, dict] = {}
        for inv in invoices:
            n = str(inv.get("supplier", "-")).strip() or "-"
            if n not in r:
                r[n] = {"count": 0, "total_amount": 0.0}
            r[n]["count"] += 1
            r[n]["total_amount"] = round(
                r[n]["total_amount"] + _to_float(inv.get("total_amount")), 2,
            )
        return r

    @staticmethod
    def _fb_month(invoices: list[dict]) -> dict[str, dict]:
        """Fallback per månad (när calculator saknas)."""
        r: dict[str, dict] = {}
        for inv in invoices:
            ds = str(inv.get("date", ""))
            m = ds[:7] if len(ds) >= 7 else "Okand"
            if m not in r:
                r[m] = {"count": 0, "total_amount": 0.0}
            r[m]["count"] += 1
            r[m]["total_amount"] = round(
                r[m]["total_amount"] + _to_float(inv.get("total_amount")), 2,
            )
        return r
