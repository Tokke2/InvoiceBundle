from __future__ import annotations

"""
Fakturabunten — Application Core
========================================
Fil    : Fakturabunten_/app.py
Författare : Fakturabunten
År     : Dynamiskt (auto)

Central applikationskärna: data-motorer, settings, plugin-laddare,
backup och JSON-lagring. Alla vyer och plugins pratar med denna fil.

PRINCIPER
---------
• Ingen momsberäkning — belopp sparas exakt som användaren anger.
• Användaren väljer + (faktura) eller − (kredit) i UI.
• total_amount: positivt = faktura, negativt = kreditfaktura.
• invoice_type sätts automatiskt: "Faktura" / "Kreditfaktura".
• Alla data sparas i JSON-filer (aldrig SQLite).
• Atomisk skrivning: skriv till .tmp → rename.
• UUID-baserad identitet — aldrig index-baserat CRUD.
• Senast ändrad post sorteras alltid SIST i alla listor (MUST-023).
• Settings sparas i settings.json.
• Backup skapas automatiskt vid start (om aktiverat) till mappen 'bak'.
• Restore är Zip Slip-säker.
• 4 teman: dark / light / auto / system.
• Multi-OS: Windows / Linux / macOS.
• Autostart med OS stöds och synkas korrekt (AutostartManager är MASTER).
• Systray-stöd: göm vid kryss, avsluta helt via meny.
• Plugin-arkitektur: register(app) → register_ui(main_window).
• session_due_date: sätts av main.py EN gång per session, sparas ALDRIG
  i JSON och nollställs automatiskt vid nästa programstart.

Copyright © dynamiskt år Fakturabunten
"""

import datetime
import hashlib
import importlib.util
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

try:  # Arkiv-hjälp (Qt-fri): dubbletter/ + årsmappar för betalda original
    from ui.duplicate_archive import (
        sort_paid_original_into_year_folder as _sort_paid_fn,
    )
except ImportError:  # fristående körning utan ui-paketet
    try:
        from duplicate_archive import (
            sort_paid_original_into_year_folder as _sort_paid_fn,
        )
    except ImportError:  # pragma: no cover
        _sort_paid_fn = None

try:  # (beskod 56) valbar exportmapp + leverantörs-mappnamn
    from ui.invoices_helpers import set_export_base as _set_export_base
    from ui.duplicate_archive import (
        supplier_archive_folder_name as _supplier_folder,
    )
except ImportError:  # fristående körning utan ui-paketet
    try:
        from invoices_helpers import (
            set_export_base as _set_export_base,
        )
        from duplicate_archive import (
            supplier_archive_folder_name as _supplier_folder,
        )
    except ImportError:  # pragma: no cover
        _set_export_base = None
        _supplier_folder = None
from typing import Any, Callable


# ═════════════════════════════════════════════════════════════════════
#  LOGGING — rör aldrig en redan konfigurerad root-logger (main.py äger den)
# ═════════════════════════════════════════════════════════════════════

if not logging.getLogger().handlers:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(name)s  →  %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

log = logging.getLogger("FakturaApp")

# ═════════════════════════════════════════════════════════════════════
#  SÖKVÄGAR & KONSTANTER
# ═════════════════════════════════════════════════════════════════════

APP_NAME: str = "Fakturabunten"
APP_SHORT_NAME: str = "Fakturabunten"
APP_VERSION: str = "1.0.0"

COPYRIGHT_YEAR: int = datetime.date.today().year
COPYRIGHT: str = f"© {COPYRIGHT_YEAR} Fakturabunten"

#: Låsta donationsuppgifter — speglar LOCKED_DONATION i ui/donate.py och
#: går inte att ändra via settings.json eller UI.
# (beskod 67) Personliga donationsmottagare är BORTTAGNA ur koden
# och git — kanalerna är okonfigurerade; dialogen visar info-text.
DONATE_SWISH: str = ""
DONATE_PAYPAL: str = ""
DONATE_KOFI: str = ""
DONATE_BMC: str = ""

#: Bakåtkompatibilitet (äldre kod/plugins som använder DONATE_URL).
DONATE_URL: str = DONATE_PAYPAL

BASE_DIR: Path = Path(__file__).parent.resolve()
#: Kanonisk datamapp: <appmappen>/data (strukturen på produktions-
#: maskiner). Äldre installationer kan ha data i ui/data — det
#: hanteras av FakturaApp via bakåtkompatibilitets-kontrollen.
DATA_DIR: Path = BASE_DIR / "data"
LEGACY_DATA_DIR: Path = BASE_DIR / "ui" / "data"
PLUGIN_DIR: Path = BASE_DIR / "plugins"
BACKUP_DIR: Path = BASE_DIR / "bak"
EXPORT_DIR: Path = BASE_DIR / "exports"
SETTINGS_FILE: Path = BASE_DIR / "settings.json"

VALID_THEMES: tuple[str, ...] = ("dark", "light", "auto", "system")

VALID_INVOICE_STATUSES: list[str] = [
    "Obetald",
    "Planerad",
    "Betalfil skapad",
    "Betald",
    "Förfallen",
    "Makulerad",
    "Arkiverad",
]

#: Statusar som INTE räknas som obetalda.
NON_UNPAID_STATUSES: tuple[str, ...] = ("Betald", "Makulerad", "Arkiverad")

#: Exporterade (Arkiverad) OCH manuellt betald-markerade (Betald)
#: fakturor lever per leverantör i data/betalda/. De räknas aldrig
#: in i ATT BETALA; Fakturor-fliken läser bara huvudfilen, den egna
#: Historik-fliken arkivet. Vid import/skanning söks BÅDA registren
#: igenom (dubblettskyddet gäller alltså även betalda).
ARCHIVE_STATUSES: tuple[str, ...] = ("Arkiverad", "Betald")
ARCHIVE_DIR_NAME = "betalda"

#: Statusar som INTE räknas som aktiva.
NON_ACTIVE_STATUSES: tuple[str, ...] = ("Arkiverad", "Makulerad")


def get_platform() -> str:
    """Returnerar 'windows' | 'macos' | 'linux'."""
    p = platform.system().lower()
    if p == "darwin":
        return "macos"
    if p == "windows":
        return "windows"
    return "linux"


CURRENT_PLATFORM: str = get_platform()

# ═════════════════════════════════════════════════════════════════════
#  DEFAULT SETTINGS
# ═════════════════════════════════════════════════════════════════════

DEFAULT_SETTINGS: dict[str, Any] = {
    "theme":            "dark",
    # Gränssnittsspråk: "sv" (standard) eller "en". Byts i menyn
    # 🌐 Språk och gäller direkt, utan omstart (ui/i18n.py).
    "language":         "sv",
    "hidden_tabs":      [],
    "window_width":     1280,
    "window_height":    800,
    "window_x":         -1,
    "window_y":         -1,
    "window_maximized": False,
    "font_size":        13,
    "startup":          False,
    "autostart_method": "auto",
    "start_minimized":  True,
    "close_to_tray":    True,
    "export_include_originals": True,
    "export_original_first_page_only": False,
    "update_auto_check": True,
    "auto_batch":      False,
    "update_last_check": "",
    "last_opened":      None,
    "company_name":     "",
    "org_number":       "",
    "currency":         "SEK",
    # Relativa sökvägar. Löses mot appmappen vid start, aldrig mot
    # den mapp man råkar stå i. Då fungerar kopian på USB och efter
    # flytt, oavsett enhetsbeteckning.
    "backup_path":      "bak",
    "db_path":          "data",
    "export_path":      "exports",
    "notify_due_days":  3,
    "auto_backup":      True,
    "backup_keep":      10,
    # Dagar innan exporterade PDF:er auto-arkiveras till exports/Arkiv/
    # (0 = avstängt).
    "archive_exports_days": 10,
    # Dagar innan gamla backuper auto-arkiveras till bak/Arkiv/
    # (0 = avstängt).
    "archive_backups_days": 3,
    # Dagar innan __pycache__/*.pyc städas bort automatiskt (0 = av).
    "pycache_keep_days": 3,
    # Avrundning av ATT BETALA i PDF: exact / hel / 50 / 100.
    "pdf_rounding": "exact",
    # Schema-version för settings.json (auto-reparation vid uppgradering).
    "schema_version": 1,
    # Automatisk rensning av åtgärdade fel ur logs/felsamling.log efter
    # 72h-markering + eftertid (manuellt går det alltid direkt).
    "auto_clean_resolved_errors": True,
    # TRACE-loggning: logga VARJE musklick/tangenttryck/fokus/scroll.
    # PÅ = standard ("logga precis allt"). Kan slås av i
    # Inställningar-menyn utan omstart.
    "log_trace": True,
    # SMART CACHE-RENSARE: töm appens cache (__pycache__, *.pyc,
    # *.tmp-lämmar) automatiskt när programmet avslutas.
    # Data, settings, loggar och backuper röras ALDRIG.
    "clean_cache_on_exit": True,
    # SMARTFILTER-rensning: automatiskt EN gång per dygn (första
    # starten på dagen) rensas cachefiler ÄLDRE än 1 dygn — färska
    # filer (dagens, ev. låsta i körande processer) rörs aldrig.
    # Stämpel för senaste genomförda dygnsrensningen (ISO-tid).
    "cache_last_daily_clean": "",
    # Plugin-hälsa: antal raka krascher per plugin (3-strikes-regeln).
    "plugin_strikes": {},
    # Plugins som avaktiverats efter 3 krascher (återställs via
    # Inställningar-fliken eller manuellt i filen).
    "disabled_plugins": [],
    # ── GitHub PDF-uppladdning ─────────────────────────────────────
    # Ladda upp faktura-PDF:er till GitHub. Target-repo anges som
    # "owner/repo" (blank → auto-detekter via `gh repo view`).
    "github_repo": "",
    # Personlig access-token för GitHub REST API (fallback när gh
    # CLI inte är tillgängligt). Lagras i settings.json — maskeras
    # i Inställningar-UI. Tom = beroende av gh CLI.
    "github_token": "",
    # Undermapp i repot som PDF:er laddas upp till.
    "github_pdf_subdir": "invoices",
    # Rensa de lokala PDF:erna efter att de laddats upp till GitHub.
    "github_pdf_cleanup_local": True,
}

#: Aktuell schema-version för settings.json.
SETTINGS_SCHEMA_VERSION: int = int(DEFAULT_SETTINGS["schema_version"])

#: Värden som måste tillhöra en fast mängd.
SETTINGS_ALLOWED_VALUES: dict[str, tuple] = {
    "theme": ("dark", "light", "auto", "system"),
    "language": ("sv", "en"),
    "pdf_rounding": ("exact", "hel", "50", "100"),
}


def validate_settings(raw: Any) -> tuple[dict[str, Any], list[str]]:
    """
    Validerar och REPARERAR settings-dict mot schemat (idén från
    PDF reader Pro SPEC v2.1, punkt 2.2).

    Regler:
    • Saknad nyckel        → standardvärdet återställs.
    • Fel typ              → standardvärdet återställs (rep. loggas).
    • Ogiltigt valevärde   → standardvärdet återställs (rep. loggas).
    • Okända nycklar       → behålls orörda (bakåtkompatibilitet).
    • Hela filen korrupt   → hanteras av SettingsManager.load()
                              (namnbyts till *.corrupt-<timestamp>).

    Returnerar (ren_dict, lista_med_reparationer).
    """
    repairs: list[str] = []
    clean: dict[str, Any] = {}

    if not isinstance(raw, dict):
        repairs.append("settings var ingen dict → alla standardvärden")
        raw = {}

    for key, default in DEFAULT_SETTINGS.items():
        if key not in raw:
            clean[key] = default
            continue
        value = raw[key]
        ok = True
        if isinstance(default, bool):
            ok = isinstance(value, bool)
        elif isinstance(default, int):
            if isinstance(value, bool) or not isinstance(value, int):
                ok = False
        elif isinstance(default, float):
            ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        elif isinstance(default, str):
            ok = isinstance(value, str)
        elif isinstance(default, list):
            ok = isinstance(value, list)
        elif isinstance(default, dict):
            ok = isinstance(value, dict)
        # default None → valfri typ tillåten
        if not ok:
            repairs.append(f"{key}: {value!r} → standard {default!r}")
            clean[key] = default
        else:
            clean[key] = value

    # Värden som måste ligga i en fast mängd
    for key, allowed in SETTINGS_ALLOWED_VALUES.items():
        if clean.get(key) not in allowed:
            repairs.append(
                f"{key}: {clean.get(key)!r} → standard {DEFAULT_SETTINGS[key]!r}"
            )
            clean[key] = DEFAULT_SETTINGS[key]

    # schema_version hålls alltid aktuellt
    clean["schema_version"] = SETTINGS_SCHEMA_VERSION

    # Okända nycklar bevaras (plugins/äldre versioner)
    for key, value in raw.items():
        if key not in clean:
            clean[key] = value

    return clean, repairs

# ═════════════════════════════════════════════════════════════════════
#  DATA-SCHEMAN  (standardvärden för varje entitet)
# ═════════════════════════════════════════════════════════════════════

INVOICE_SCHEMA: dict[str, Any] = {
    "id":             "",
    "invoice_type":   "Faktura",
    "supplier":       "",
    "invoice_number": "",
    "ocr":            "",
    "date":           "",
    "due_date":       "",
    "payment_date":   "",
    "total_amount":   0.0,
    "vat_amount":     0.0,
    "amount_ex_vat":  0.0,
    "vat_percent":    0,
    "currency":       "SEK",
    "status":         "Obetald",
    "category":       "",
    "reference":      "",
    "note":           "",
    "attachment":     "",
    "created_at":     "",
    "updated_at":     "",
}

SUPPLIER_SCHEMA: dict[str, Any] = {
    "id":             "",
    "name":           "",
    "org_number":     "",
    "bg":             "",
    "pg":             "",
    "iban":           "",
    "bic":            "",
        "payment_terms":  30,
        "favorite":       False,
        "contact_person": "",
    "email":          "",
    "phone":          "",
    "address":        "",
    "note":           "",
    "created_at":     "",
    "updated_at":     "",
}

PAYMENT_SCHEMA: dict[str, Any] = {
    "id":           "",
    "invoice_ids":  [],
    "payment_date": "",
    "total_amount": 0.0,
    "currency":     "SEK",
    "status":       "Planerad",
    "note":         "",
    "created_at":   "",
    "updated_at":   "",
}

# ═════════════════════════════════════════════════════════════════════
#  HJÄLPFUNKTIONER
# ═════════════════════════════════════════════════════════════════════


def _now_iso() -> str:
    """
    Aktuell tid som ISO-sträng (mikrosekundprecision).

    Mikrosekunder krävs för att MUST-023 ("senast ändrad sist") ska
    fungera även när två ändringar sker inom samma sekund —
    strängsortering ger då ändå korrekt ordning.
    """
    return datetime.datetime.now().isoformat(timespec="microseconds")


def _new_id() -> str:
    """Nytt UUID4 som sträng."""
    return str(uuid.uuid4())


def _ensure_dir(path: Path) -> None:
    """Skapar mapp (och föräldrar) om den saknas."""
    path.mkdir(parents=True, exist_ok=True)


def _abs_path(value: Any, fallback: Path) -> Path:
    """
    Gör en settings-sökväg absolut — relativa sökvägar löses alltid
    mot projektroten (BASE_DIR), ALDRIG mot aktuell arbetsmapp.

    Kritiskt på Windows: autostart via registret ger arbetsmappen
    C:\\Windows\\System32 — relativa mappar där = WinError 5.
    """
    try:
        p = Path(str(value)) if value not in (None, "") else fallback
    except Exception:
        p = fallback
    if not p.is_absolute():
        p = BASE_DIR / p
    return p


def _is_inside(path: Path, root: Path) -> bool:
    """True om path (efter resolve) ligger i root. Symlänk ut räknas inte."""
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False


def confine_to_app(value: Any, fallback: Path) -> Path:
    """
    Absolut sökväg som MÅSTE ligga i appmappen.

    Relativa sökvägar löses mot BASE_DIR. Ligger värdet utanför
    (eller går inte att lösa) används fallback, och en varning loggas.
    """
    fallback = fallback if fallback.is_absolute() else (BASE_DIR / fallback)
    try:
        fallback = fallback.resolve()
    except OSError:
        fallback = BASE_DIR / Path(str(fallback).replace("\\", "/")).name
    if not _is_inside(fallback, BASE_DIR):
        fallback = BASE_DIR.resolve()
    try:
        raw = Path(str(value)) if value not in (None, "") else fallback
    except Exception:
        log.warning("SÖKVÄG_UTANFÖR: ogiltig %r → %s", value, fallback)
        return fallback
    if not raw.is_absolute():
        raw = BASE_DIR / raw
    try:
        resolved = raw.resolve()
    except OSError:
        log.warning("SÖKVÄG_UTANFÖR: kan inte lösa %s → %s", raw, fallback)
        return fallback
    if not _is_inside(resolved, BASE_DIR):
        log.warning(
            "SÖKVÄG_UTANFÖR: %s ligger utanför appmappen → %s",
            resolved, fallback,
        )
        return fallback
    return resolved


def safe_app_root(name: str) -> Path:
    """
    Undermapp i appmappen. Följer inte en symlänk som pekar ut.
    """
    preferred = BASE_DIR / name
    try:
        if preferred.is_symlink() and not _is_inside(
            preferred.resolve(), BASE_DIR
        ):
            log.error(
                "SYMLÄNK_UTANFÖR: %s pekar utanför appmappen",
                preferred,
            )
            alt = BASE_DIR / f"{name}_inne"
            alt.mkdir(parents=True, exist_ok=True)
            return alt.resolve()
        preferred.mkdir(parents=True, exist_ok=True)
        resolved = preferred.resolve()
        if _is_inside(resolved, BASE_DIR):
            return resolved
    except OSError as exc:
        log.warning("safe_app_root(%s): %s", name, exc)
    preferred.mkdir(parents=True, exist_ok=True)
    return preferred


def confine_under(root_name: str, value: Any) -> Path:
    """Tvingar value att ligga i <appmappen>/<root_name>."""
    root = safe_app_root(root_name)
    candidate = confine_to_app(value, root)
    if not _is_inside(candidate, root):
        log.warning(
            "SÖKVÄG_FEL_UNDERMAPP: %s hör inte till %s → %s",
            candidate, root, root,
        )
        return root
    return candidate


def export_path_chosen(value: Any) -> bool:
    """(beskod 58) True först när användaren VALT exportmapp i
    Inställningar. Tom/standard ("exports") räknas som EJ vald —
    och då flyttas ingenting (betalda + dubbletter stannar)."""
    raw = str(value or "").strip()
    return bool(raw) and raw != DEFAULT_SETTINGS.get(
        "export_path", "exports"
    )


def confine_export_file(path: str | Path) -> Path:
    """
    En exportfil får bara skapas under exports/.

    Ligger sökvägen utanför flyttas filen in. En lös fil direkt i
    exports/ läggs i dagens undermapp så roten förblir mappar.
    """
    root = safe_app_root("exports")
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
    if not _is_inside(resolved, root):
        safe = Path(raw.name or "fakturalista.pdf").name
        safe = "".join(
            c if c not in '<>:"|?*\\/' else "_" for c in safe
        )
        if not safe or safe in (".", ".."):
            safe = "fakturalista.pdf"
        lower = safe.lower()
        if not lower.endswith((".pdf", ".txt", ".json")):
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


#: Mappar som CACHE-RENSNINGEN (cleanup_pycache/clean_caches_smart)
#: aldrig traverserar in i. Dessa innehåller användardata med många
#: filer (fakturor, exporter, backuper, loggar) men inga
#: __pycache__/pyc-filer som behöver rensas — att hoppa över dem
#: snabbar upp starten avsevärt. Användardata rörs ALDRIG.
CACHE_CLEAN_SKIP_DIRS: frozenset[str] = frozenset({
    "data", "exports", "bak", "logs", "js",
})


def cleanup_pycache(root: Path | None = None, days: int = 3) -> int:
    """
    Rensar __pycache__-mappar och *.pyc-filer äldre än *days* dagar
    under *root* (standard: projektroten).

    Fail-safe: kastar aldrig undantag, hoppar över låsta filer.
    Färskt __pycache__ (t.ex. skrivet vid denna start) rörs inte.
    Träder INTE in i användarmapparna (data/, exports/, bak/, logs/,
    js/) — de innehåller inga cachefiler och att hoppa över dem
    snabbar upp starten. Returnerar antal borttagna objekt.
    """
    root = root or BASE_DIR
    if days <= 0:
        return 0
    cutoff = datetime.datetime.now().timestamp() - days * 86400
    removed = 0
    try:
        for dirpath, dirnames, filenames in os.walk(root):
            # Rensar __pycache__-mappar på den lästa nivån, och klipp
            # både __pycache__ och användarmapparna från att
            # traverseras djupare.
            keep: list[str] = []
            for d in dirnames:
                if d == "__pycache__":
                    p = Path(dirpath) / d
                    try:
                        if p.stat().st_mtime < cutoff:
                            shutil.rmtree(p, ignore_errors=True)
                            removed += 1
                    except OSError:
                        pass
                    continue
                if d not in CACHE_CLEAN_SKIP_DIRS:
                    keep.append(d)
            dirnames[:] = keep
            for f in filenames:
                if f.endswith(".pyc"):
                    p = Path(dirpath) / f
                    try:
                        if p.stat().st_mtime < cutoff:
                            p.unlink(missing_ok=True)
                            removed += 1
                    except OSError:
                        pass
    except Exception as exc:
        log.warning("cleanup_pycache: %s", exc)
    if removed:
        log.info("Städade bort %d gamla __pycache__/pyc", removed)
    return removed


def clean_caches_smart(
    root: Path | None = None, days: float = 1
) -> dict[str, Any]:
    """
    SMARTFILTER-rensning: tar bara cachefiler ÄLDRE än *days* dygn.

    Samma aldrig-rör-regler som clean_caches (bara __pycache__,
    *.pyc/*.pyo och *.tmp-lämmar under appmappen), men filerna
    måste vara äldre än gränsen — färska cachefiler från idag
    (som kan vara låsta i körande processer) rörs aldrig.

    Returnerar samma statistik-dict som clean_caches.
    Fail-safe: kastar aldrig, hoppar över låsta filer.
    """
    root = root or BASE_DIR
    stats = {
        "pycache_mappar": 0,
        "pyc_filer": 0,
        "tmp_filer": 0,
        "frigjorda_bytes": 0,
    }
    cutoff = datetime.datetime.now().timestamp() - float(days) * 86400
    try:
        for dirpath, dirnames, filenames in os.walk(root):
            keep: list[str] = []
            for d in dirnames:
                if d == "__pycache__":
                    p = Path(dirpath) / d
                    try:
                        if p.stat().st_mtime >= cutoff:
                            continue      # färsk cache — rör ej
                    except OSError:
                        continue
                    try:
                        size = sum(
                            f.stat().st_size for f in p.rglob("*")
                            if f.is_file()
                        )
                    except OSError:
                        size = 0
                    shutil.rmtree(p, ignore_errors=True)
                    if not p.exists():
                        stats["pycache_mappar"] += 1
                        stats["frigjorda_bytes"] += size
                elif d not in CACHE_CLEAN_SKIP_DIRS:
                    keep.append(d)
            dirnames[:] = keep

            for f in filenames:
                lower = f.lower()
                p = Path(dirpath) / f
                is_pyc = lower.endswith((".pyc", ".pyo"))
                is_tmp = lower.endswith(".tmp") or ".tmp." in lower
                if not (is_pyc or is_tmp):
                    continue
                try:
                    st = p.stat()
                except OSError:
                    continue
                if st.st_mtime >= cutoff:
                    continue          # färsk — rör ej
                try:
                    p.unlink()
                except OSError:
                    continue          # låst fil (Windows) — hoppa över
                if is_pyc:
                    stats["pyc_filer"] += 1
                else:
                    stats["tmp_filer"] += 1
                stats["frigjorda_bytes"] += st.st_size
    except Exception as exc:
        log.warning("clean_caches_smart: %s", exc)

    if (
        stats["pycache_mappar"]
        or stats["pyc_filer"]
        or stats["tmp_filer"]
    ):
        log.info(
            "CACHE_CLEAN_SMART: %d __pycache__, %d pyc, %d tmp äldre "
            "än %s d borttagna (%.1f KB frigjort)",
            stats["pycache_mappar"],
            stats["pyc_filer"],
            stats["tmp_filer"],
            days,
            stats["frigjorda_bytes"] / 1024.0,
        )
    else:
        log.debug("CACHE_CLEAN_SMART: inget gammalt att rensa")
    return stats


def clean_caches(root: Path | None = None) -> dict[str, Any]:
    """
    SMART CACHE-RENSARE — töm appens cache (körs normalt vid avslut).

    Rensar ENDAST regenererbara cache-filer inom appmappen:
        • Alla __pycache__-mappar
        • Alla *.pyc / *.pyo-filer
        • Kvarlämnade *.tmp-filer från (atomära) skrivningar

    Rör ALDRIG: JSON-data, settings.json, shortcuts.json, logs/,
    bak/, exports/, ikoner eller någon annan riktig fil.

    Returnerar en statistika-dict (antal + frigjorda bytes) som loggas.
    Fail-safe: kastar aldrig, hoppar över låsta filer (Windows).
    """
    root = root or BASE_DIR
    stats = {
        "pycache_mappar": 0,
        "pyc_filer": 0,
        "tmp_filer": 0,
        "frigjorda_bytes": 0,
    }
    try:
        for dirpath, dirnames, filenames in os.walk(root):
            # __pycache__-mappar: ta bort och traversera inte ner i dem
            for d in list(dirnames):
                if d != "__pycache__":
                    continue
                dirnames.remove(d)
                p = Path(dirpath) / d
                try:
                    size = sum(
                        f.stat().st_size for f in p.rglob("*")
                        if f.is_file()
                    )
                except OSError:
                    size = 0
                shutil.rmtree(p, ignore_errors=True)
                if not p.exists():
                    stats["pycache_mappar"] += 1
                    stats["frigjorda_bytes"] += size

            for f in filenames:
                lower = f.lower()
                p = Path(dirpath) / f
                is_pyc = lower.endswith((".pyc", ".pyo"))
                is_tmp = lower.endswith(".tmp") or ".tmp." in lower
                if not (is_pyc or is_tmp):
                    continue
                try:
                    size = p.stat().st_size
                except OSError:
                    size = 0
                try:
                    p.unlink()
                except OSError:
                    continue  # låst fil (Windows) — hoppa över tyst
                if is_pyc:
                    stats["pyc_filer"] += 1
                else:
                    stats["tmp_filer"] += 1
                stats["frigjorda_bytes"] += size
    except Exception as exc:
        log.warning("clean_caches: %s", exc)

    if (
        stats["pycache_mappar"]
        or stats["pyc_filer"]
        or stats["tmp_filer"]
    ):
        log.info(
            "CACHE_CLEAN: %d __pycache__, %d pyc, %d tmp borttagna "
            "(%.1f KB frigjort)",
            stats["pycache_mappar"],
            stats["pyc_filer"],
            stats["tmp_filer"],
            stats["frigjorda_bytes"] / 1024.0,
        )
    else:
        log.debug("CACHE_CLEAN: cachen var redan tom")
    return stats


#: Kända legacy-loggfiler från ÄLDRE loggversioner (multi-file).
#: Nuvarande version skriver ENDAST logs/app.log — dessa städas bort
#: vid start så att appmappen hålls ren och en-fil-principen gäller.
LEGACY_LOG_FILES: tuple[str, ...] = (
    "app.log",                    # lös kopia i roten
    "logs/audit.log",
    "logs/errors.log",
    "logs/performance.log",
    "logs/structured.jsonl",
    "structured.jsonl",
)


def _move_legacy_startup_log(root: Path) -> bool:
    """Flyttar en gammal rotbaserad startup_crash.log till logs/."""
    source = root / "startup_crash.log"
    target = root / "logs" / "startup_crash.log"
    if not source.is_file():
        return False
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            text = source.read_text(encoding="utf-8", errors="replace")
            if text:
                with target.open("a", encoding="utf-8") as fh:
                    if target.stat().st_size:
                        fh.write("\n")
                    fh.write(text)
            source.unlink()
        else:
            source.replace(target)
        log.info(
            "LEGACY_LOG flyttad: startup_crash.log → logs/startup_crash.log"
        )
        return True
    except OSError as exc:
        log.warning("LEGACY_LOG kunde inte flyttas (%s): %s", source, exc)
        return False


def clean_legacy_logs(root: Path | None = None) -> int:
    """
    Håller runtime-loggar i logs/ och städar gamla loggfiler.

    Äldre startup_crash.log i approten flyttas in i logs/ innan
    legacy-rensning. logs/app.log, logs/felsamling.log och logs/archive/
    bevaras. Returnerar antal borttagna filer. Fail-safe: kastar aldrig.
    """
    root = Path(root or BASE_DIR)
    _move_legacy_startup_log(root)
    removed = 0
    for rel in LEGACY_LOG_FILES:
        p = root / rel
        # Skydda den riktiga loggen om någon råkat hamna i listan
        if p.resolve() == LOG_FILE_ABS:
            continue
        try:
            if p.exists() and p.is_file():
                p.unlink()
                removed += 1
                log.info("LEGACY_LOG borttagen: %s", rel)
        except OSError:
            pass  # låst fil — hoppa över tyst
    if removed:
        log.info("LEGACY_CLEAN: %d gamla loggfiler borttagna", removed)
    return removed


#: Absolut sökväg till den ENDA loggfilen (skyddas av clean_legacy_logs).
LOG_FILE_ABS: Path = (BASE_DIR / "logs" / "app.log").resolve()


def _load_json(path: Path, default: Any = None) -> Any:
    """Läser JSON-fil. Returnerar default vid fel eller saknad fil."""
    try:
        if path.exists():
            # utf-8-sig: Notepad++ sparar ofta BOM. Utan det blir filen
            # "trasig" och appen läser 0 poster trots att filen är full.
            with open(path, "r", encoding="utf-8-sig") as fh:
                return json.load(fh)
    except Exception as exc:
        log.error("JSON load error (%s): %s", path, exc)
    return default if default is not None else []


def read_json_any(path: Path) -> tuple[Any, str]:
    """
    Läser en JSON-fil utan att svälja felet tyst.

    Returnerar (data, status):
        missing | empty | ok | parse_error
    """
    try:
        if not path.exists() or not path.is_file():
            return None, "missing"
        raw = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        log.error("DATA_LÄSFEL: kan inte öppna %s (%s)", path, exc)
        return None, "parse_error"
    if not raw.strip():
        return None, "empty"
    try:
        return json.loads(raw), "ok"
    except json.JSONDecodeError as exc:
        log.error(
            "DATA_LÄSFEL: %s är inte giltig JSON (%s) — filen skrivs inte över",
            path, exc,
        )
        return None, "parse_error"


def unwrap_records(data: Any, filename: str = "") -> list[dict]:
    """
    Gör om olika JSON-former till en lista poster.

    Accepterar:
        [ {...}, {...} ]
        {"suppliers": [ ... ]}  (även invoices/payments/data/records)
        ett ensamt objekt med name / id / invoice_number
    """
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)]
    if isinstance(data, dict):
        stem = Path(filename).stem.lower() if filename else ""
        keys = (
            stem,
            "suppliers", "invoices", "payments",
            "data", "records", "items", "rows",
        )
        for key in keys:
            if key and isinstance(data.get(key), list):
                return [r for r in data[key] if isinstance(r, dict)]
        if any(data.get(k) for k in ("name", "id", "invoice_number")):
            return [data]
    return []


def _record_identity(record: dict, kind: str) -> str:
    """Nyckel för sammanslagning. Samma leverantör ska inte bli två rader."""
    rid = str(record.get("id") or "").strip()
    if kind == "suppliers":
        name = str(record.get("name") or "").strip().casefold()
        return f"name:{name}" if name else f"id:{rid}"
    if kind == "invoices":
        num = str(record.get("invoice_number") or "").strip().casefold()
        sup = str(record.get("supplier") or "").strip().casefold()
        if num or sup:
            return f"inv:{sup}|{num}"
    return f"id:{rid}" if rid else ""


def _filled_score(record: dict) -> int:
    return sum(1 for v in record.values() if v not in ("", None, [], {}))


def merge_record_lists(
    groups: list[list[dict]], kind: str
) -> list[dict]:
    """Slår ihop listor. Samma identitet behåller den fylligaste posten."""
    merged: dict[str, dict] = {}
    order: list[str] = []
    for group in groups:
        for rec in group:
            if not isinstance(rec, dict):
                continue
            key = _record_identity(rec, kind)
            if not key or key in ("name:", "id:", "inv:|"):
                key = f"anon:{len(order)}:{id(rec)}"
            if key not in merged:
                merged[key] = dict(rec)
                order.append(key)
                continue
            old = merged[key]
            newer = str(rec.get("updated_at") or "") >= str(
                old.get("updated_at") or ""
            )
            if _filled_score(rec) > _filled_score(old) or newer:
                kept_id = old.get("id") or rec.get("id")
                merged[key] = dict(rec)
                if kept_id and not merged[key].get("id"):
                    merged[key]["id"] = kept_id
    return [merged[k] for k in order]


_DATA_SKIP_DIRS = {
    "bak", "exports", "logs", "plugins", "autostart", "tests",
    "__pycache__", ".git", "node_modules",
}


def discover_json_copies(app_root: Path, filename: str) -> list[Path]:
    """
    Hittar alla kopior av t.ex. suppliers.json inuti appmappen.
    data/ kommer först. Hoppar över backup, export och logg.
    """
    found: list[Path] = []
    root = app_root.resolve()
    try:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [
                d for d in dirnames
                if d not in _DATA_SKIP_DIRS and not d.startswith(".")
            ]
            if filename in filenames:
                found.append(Path(dirpath) / filename)
    except OSError as exc:
        log.warning("discover_json_copies: %s", exc)
    canon = (root / "data" / filename).resolve()
    found.sort(key=lambda p: (p.resolve() != canon, str(p).lower()))
    return found


def adopt_store_file(
    app_root: Path, filename: str, kind: str
) -> dict[str, Any]:
    """
    Samlar alla kopior av en datafil in i <appmappen>/data/.

    En tom data/suppliers.json ([]) räknas inte som "vi har data".
    ui/data och andra kopior slås ihop in i data/. En oläsbar fil
    skrivs aldrig över.
    """
    canon = app_root / "data" / filename
    _ensure_dir(canon.parent)
    sources: list[tuple[str, int]] = []
    groups: list[list[dict]] = []
    unreadable: list[str] = []
    for path in discover_json_copies(app_root, filename):
        data, status = read_json_any(path)
        if status == "parse_error":
            unreadable.append(str(path))
            continue
        if status != "ok":
            continue
        recs = unwrap_records(data, filename)
        if recs:
            try:
                shown = str(path.resolve().relative_to(app_root.resolve()))
            except ValueError:
                shown = str(path)
            sources.append((shown, len(recs)))
            groups.append(recs)
    merged = merge_record_lists(groups, kind)
    wrote = False
    current_data, current_status = read_json_any(canon)
    current = (
        unwrap_records(current_data, filename)
        if current_status == "ok" else []
    )
    if merged and not _same_record_set(current, merged, kind):
        if current_status == "parse_error":
            log.error(
                "DATA_SKYDD: %s är oläsbar — skriver inte över den", canon
            )
        else:
            if _save_json(canon, merged):
                wrote = True
                log.info(
                    "DATA_MERGE: %s %d poster skrevs till %s från %s",
                    filename, len(merged), canon,
                    ", ".join(f"{p} ({n})" for p, n in sources),
                )
    log.info(
        "DATA_LOAD: %s %d poster, kanon=%s, källor=%s%s",
        filename,
        len(merged) if merged else len(current),
        canon,
        ", ".join(f"{p} ({n})" for p, n in sources) or "inga",
        f", oläsbar={unreadable}" if unreadable else "",
    )
    return {
        "file": str(canon),
        "count": len(merged) if merged else len(current),
        "sources": sources,
        "wrote": wrote,
        "unreadable": unreadable,
    }


def _same_record_set(
    left: list[dict], right: list[dict], kind: str
) -> bool:
    if len(left) != len(right):
        return False
    lk = {_record_identity(r, kind) for r in left}
    rk = {_record_identity(r, kind) for r in right}
    return lk == rk and len(lk) == len(left)


def _replace_with_retry(tmp: Path, path: Path) -> None:
    """os.replace med tålamod för WinError 5 (Åtkomst nekad):
    på Windows håller antivirus/indexering ibland
    destinationsfilen en kort stund. Några korta omförsök
    förvandlar ett tappat skrivfel till en lyckad skrivning."""
    import time as _time

    last: OSError | None = None
    for attempt in range(6):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as exc:
            last = exc
            _time.sleep(0.05 * (attempt + 1))
    assert last is not None
    raise last


def _atomic_write_bytes(path: Path, payload: bytes) -> None:
    """
    Skriver en fil HELT atomärt med fsync:

        mkstemp → write → flush → fsync(fil) → os.replace → fsync(mapp)

    • En läsare ser ALDRIG en halvskriven fil.
    • Innehållet ligger på disk (fsync) INNAN rename — klarar strömavbrott.
    • Katalog-fsync görs best-effort (stöd saknas på Windows).

    Kastar undantag vid fel (anroparen hanterar).
    """
    _ensure_dir(path.parent)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        _replace_with_retry(tmp, path)
        try:
            dir_fd = os.open(str(path.parent), os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass  # ej kritiskt (bl.a. Windows)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
        raise


def _save_json(path: Path, data: Any) -> bool:
    """
    Atomisk JSON-skrivning med fsync (mkstemp → fsync → os.replace).

    En läsare ser aldrig en halvskriven fil och innehållet är
    uthålligt på disk innan bytet sker.
    """
    try:
        payload = json.dumps(
            data, indent=4, ensure_ascii=False, default=str
        ).encode("utf-8")
        _atomic_write_bytes(path, payload)
        return True
    except Exception as exc:
        log.error("JSON save error (%s): %s", path, exc)
        return False


def _timestamp_sort_key(record: dict[str, Any]) -> str:
    """
    Sorteringsnyckel: updated_at → created_at → "".

    Synkad med ui/core/calculator.py, ui/core/search.py och
    ui/core/storage.py (MUST-023: senast ändrad sist).
    """
    return str(record.get("updated_at") or record.get("created_at") or "")


def _sort_newest_last(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sorterar äldst → nyast. Senast ändrad post hamnar ALLTID sist."""
    return sorted(records, key=_timestamp_sort_key)


def _slugify_supplier(name: str) -> str:
    """Leverantörsnamn → säkert filnamn: "Martin G Anderson" →
    "martin-g-anderson". Å/Ä/Ö mappas till a/a/o (aldrig tomt)."""
    text = str(name or "").strip().lower()
    for src, dst in (("å", "a"), ("ä", "a"), ("ö", "o"),
                     ("é", "e"), ("ü", "u")):
        text = text.replace(src, dst)
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text or "okand-leverantor"


def _to_float(value: Any, default: float = 0.0) -> float:
    """Säker float-konvertering."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


# ═════════════════════════════════════════════════════════════════════
#  AUTOSTART MANAGER  (multi-OS — MASTER för all autostart)
# ═════════════════════════════════════════════════════════════════════


class AutostartManager:
    """
    Hanterar OS-nivå autostart på Windows, macOS och Linux.

    METODER (settings "autostart_method", väljs i Inställningar-menyn)
    ─────────────────────────────────────────────────────────────────
    auto      → direct (standard). OS-posten startar Python direkt.
                INGEN VBS, ingen startfil. main.py gör själv
                os.chdir(BASE_DIR) vid start, så arbetsmappen är
                alltid appmappen även från registret/System32 —
                VBS-tricket behövs inte längre.
    direct    → samma som auto.
    launcher  → klassiska startfilen i appmappen
                (autostart/start_hidden.vbs på Windows, .sh annars)
                som dessutom väntar upp till 90 s på att disken
                (t.ex. E:) ska bli redo. För portabla USB-installationer.

    Båda metoderna startar gömt (--minimized → pythonw på Windows).

    Windows : Endast Autostart-mappens genväg Fakturabunten.lnk med
              app_icon.ico godtas. Ingen pythonw-post i Run-nyckeln
              skrivs; om genvägen misslyckas nekas autostart.
    Linux   : ~/.config/autostart/Fakturabunten.desktop (Path=)
    macOS   : ~/Library/LaunchAgents/com.fakturabunten.plist
              (WorkingDirectory)
    """

    #: Giltiga autostart-metoder.
    METHODS: tuple[str, ...] = ("auto", "direct", "launcher")

    _app_name: str = APP_NAME
    _WIN_RUN_KEY: str = r"Software\Microsoft\Windows\CurrentVersion\Run"
    _WAIT_SECONDS: int = 90

    def __init__(self, method: str = "auto") -> None:
        self.method: str = self.normalize_method(method)
        self._python_exe, self._main_py = self._detect_paths()
        self._shortcut_last_failure: str = ""
        log.debug(
            "AutostartManager: python=%s  main=%s  cwd=%s",
            self._python_exe,
            self._main_py,
            BASE_DIR,
        )

    # ── Sökvägar ─────────────────────────────────────────────────────────

    @staticmethod
    def _detect_paths() -> tuple[str, str]:
        """(python_executable, main_py). Windows föredrar pythonw + main.pyw."""
        main_pyw = BASE_DIR / "main.pyw"
        main_py = str(BASE_DIR / "main.py")
        if getattr(sys, "frozen", False):
            return str(sys.executable), ""
        script = str(main_pyw) if main_pyw.exists() else main_py
        # Autostart använder alltid systemtolken som kör appen — en
        # eventuell Python-kopia inne i appmappen ska aldrig väljas.
        if CURRENT_PLATFORM == "windows":
            pythonw = Path(sys.executable).parent / "pythonw.exe"
            if pythonw.is_file():
                return str(pythonw), script
            return str(sys.executable), script
        return str(sys.executable), main_py

    def working_directory(self) -> Path:
        """Autostart får aldrig lämna appen i en annan mapp."""
        return BASE_DIR.resolve()

    def _launcher_path(self) -> Path:
        folder = BASE_DIR / "autostart"
        if CURRENT_PLATFORM == "windows":
            return folder / "start_hidden.vbs"
        return folder / "start_hidden.sh"

    @staticmethod
    def _wscript_exe() -> str:
        windir = os.environ.get("SystemRoot", r"C:\Windows")
        return str(Path(windir) / "System32" / "wscript.exe")

    def _app_command(self) -> str:
        """Kommandot som faktiskt startar appen, alltid med --minimized."""
        if self._main_py:
            return f'"{self._python_exe}" "{self._main_py}" --minimized'
        return f'"{self._python_exe}" --minimized'

    def starts_minimized(self) -> bool:
        return "--minimized" in self._app_command()

    def pins_working_directory(self) -> bool:
        return True

    @staticmethod
    def normalize_method(method: str) -> str:
        """Okänd metod → 'auto'."""
        m = str(method or "auto").strip().lower()
        return m if m in AutostartManager.METHODS else "auto"

    def resolved_method(self) -> str:
        """Effektiv metod: 'auto' betyder 'direct' på alla plattformar."""
        return "launcher" if self.method == "launcher" else "direct"

    def build_command(self) -> str:
        """
        Kommandot som skrivs till OS.

        direct   → Python direkt (ingen VBS/startfil).
        launcher → startfilen i appmappen (VBS/.sh).
        Skriver inga filer (det gör set_enabled / verify).
        """
        if self.resolved_method() == "direct":
            return self._app_command()
        launcher = self._launcher_path()
        if CURRENT_PLATFORM == "windows":
            return f'"{self._wscript_exe()}" //nologo //B "{launcher}"'
        return f'/bin/sh "{launcher}"'

    def _build_command(self) -> str:
        return self.build_command()

    def get_command(self) -> str:
        return self.build_command()

    def plan(self) -> dict[str, Any]:
        resolved = self.resolved_method()
        return {
            "platform": CURRENT_PLATFORM,
            "method": self.method,
            "resolved_method": resolved,
            "uses_launcher": resolved == "launcher",
            "working_directory": str(self.working_directory()),
            "app_command": self._app_command(),
            "os_command": self.build_command(),
            "launcher": (
                str(self._launcher_path())
                if resolved == "launcher" else ""
            ),
            "starts_minimized": self.starts_minimized(),
            "waits_for_drive_seconds": (
                self._WAIT_SECONDS if resolved == "launcher" else 0
            ),
        }

    def user_message(self, enabled: bool) -> str:
        if not enabled:
            return (
                "Autostart är av.\n"
                "Programmet startar inte längre vid inloggning."
            )
        p = self.plan()
        if p["resolved_method"] == "direct":
            return (
                "Autostart är på (direktstart, utan VBS).\n\n"
                "Vid inloggning:\n"
                "• OS startar Python direkt — ingen startfil behövs\n"
                "• startar gömd i systemfältet, utan konsolfönster\n"
                "• arbetsmapp = appmappen, aldrig System32\n\n"
                f"Arbetsmapp: {p['working_directory']}\n"
                f"Kommando: {p['os_command']}"
            )
        return (
            "Autostart är på.\n\n"
            "Vid inloggning:\n"
            "• väntar upp till 90 sekunder om disken inte är redo "
            "(t.ex. om E: inte hunnit monteras)\n"
            "• startar gömd i systemfältet, utan konsolfönster\n"
            "• arbetsmapp = appmappen, aldrig System32\n\n"
            f"Arbetsmapp: {p['working_directory']}\n"
            f"Startfil: {p['launcher']}"
        )

    # ── Startfil i appmappen ─────────────────────────────────────────────

    def _write_launcher(self) -> Path:
        """Skriver startfilen. Alltid inuti appmappen."""
        path = self._launcher_path()
        _ensure_dir(path.parent)
        _ensure_dir(BASE_DIR / "logs")
        if CURRENT_PLATFORM == "windows":
            path.write_text(self._vbs_text(), encoding="utf-16")
        else:
            path.write_text(self._sh_text(), encoding="utf-8")
            try:
                os.chmod(path, 0o755)
            except OSError:
                pass
        note = path.parent / "LAS_MIG.txt"
        note.write_text(
            "Startfil för autostart. Skapas av programmet.\n"
            "OS-posten pekar bara hit. Logg: logs/autostart.log\n"
            "Exporter och data skrivs aldrig här.\n"
            "Startfilen hittar appmappen själv (ingen fast sökväg).\n"
            "Python saknas: använd startfilen för ditt operativsystem i appmappen.\n"
            "När Python finns visas inget erbjudande om Pythoninstallation.\n",
            encoding="utf-8",
        )
        log.info("AUTOSTART_LAUNCHER: %s", path)
        return path

    def _launcher_is_current(self) -> bool:
        path = self._launcher_path()
        if not path.exists():
            return False
        try:
            if path.suffix.lower() == ".vbs":
                text = path.read_text(encoding="utf-16")
            else:
                text = path.read_text(encoding="utf-8")
        except OSError:
            return False
        # Startfilen får inte innehålla en fast enhetsbeteckning.
        # Den hittar mappen själv (PORTABEL) så USB-bokstaven kan bytas.
        return (
            "PORTABEL" in text
            and "--minimized" in text
            and (
                "ScriptFullName" in text
                or "dirname" in text
            )
        )

    @staticmethod
    def _sh_quote(value: str) -> str:
        return "'" + value.replace("'", "'\"'\"'") + "'"

    def _sh_text(self) -> str:
        wait = self._WAIT_SECONDS // 2
        # PORTABEL: mappen är alltid föräldern till den här filen.
        return (
            "#!/bin/sh\n"
            "# Fakturabunten — gömd autostart. PORTABEL.\n"
            "HERE=$(CDPATH= cd -- \"$(dirname \"$0\")\" && pwd)\n"
            "APP_DIR=$(CDPATH= cd -- \"$HERE/..\" && pwd)\n"
            "LOG=\"$APP_DIR/logs/autostart.log\"\n"
            "i=0\n"
            f"while [ \"$i\" -lt {wait} ]; do\n"
            "  if [ -d \"$APP_DIR\" ] && [ -f \"$APP_DIR/main.py\" ]; then\n"
            "    break\n"
            "  fi\n"
            "  i=$((i + 1))\n"
            "  sleep 2\n"
            "done\n"
            "if [ ! -f \"$APP_DIR/main.py\" ]; then\n"
            "  mkdir -p \"$(dirname \"$LOG\")\" 2>/dev/null\n"
            "  echo \"$(date '+%Y-%m-%d %H:%M:%S')  FAIL appmappen inte redo: $APP_DIR\" >> \"$LOG\" 2>/dev/null\n"
            "  exit 1\n"
            "fi\n"
            "cd \"$APP_DIR\" || exit 1\n"
            "mkdir -p \"$APP_DIR/logs\"\n"
            "STARTER=\"$APP_DIR/Starta Fakturabunten.sh\"\n"
            "if [ ! -f \"$STARTER\" ]; then\n"
            "  echo \"$(date '+%Y-%m-%d %H:%M:%S')  FAIL startfilen saknas: $STARTER\" >> \"$LOG\"\n"
            "  exit 1\n"
            "fi\n"
            "echo \"$(date '+%Y-%m-%d %H:%M:%S')  OK cwd=$APP_DIR --minimized\" >> \"$LOG\"\n"
            "exec /bin/sh \"$STARTER\" --no-prompt --minimized >> \"$LOG\" 2>&1\n"
        )

    def _vbs_text(self) -> str:
        """VBS utan fast enhetsbeteckning; använder bara installerad system-Python."""
        loops = self._WAIT_SECONDS // 2
        return (
            "' Fakturabunten — gömd autostart. PORTABEL.\n"
            "Option Explicit\n"
            "Dim fso, sh, appDir, autoDir, pythonw, script, logFile, i, ready, cmd, q\n"
            "Dim pyRoots, pyRoot, folder, name, candidate, ver, bestVer\n"
            "Set fso = CreateObject(\"Scripting.FileSystemObject\")\n"
            "Set sh = CreateObject(\"WScript.Shell\")\n"
            "autoDir = fso.GetParentFolderName(WScript.ScriptFullName)\n"
            "appDir = fso.GetParentFolderName(autoDir)\n"
            "logFile = appDir & \"\\logs\\autostart.log\"\n"
            "q = Chr(34)\n"
            "\n"
            "Sub WriteLog(msg)\n"
            "    On Error Resume Next\n"
            "    Dim ts, folder\n"
            "    folder = fso.GetParentFolderName(logFile)\n"
            "    If Not fso.FolderExists(folder) Then\n"
            "        If fso.FolderExists(appDir) Then fso.CreateFolder folder\n"
            "    End If\n"
            "    If fso.FolderExists(folder) Then\n"
            "        Set ts = fso.OpenTextFile(logFile, 8, True)\n"
            "        ts.WriteLine Year(Now) & \"-\" & Right(\"0\" & Month(Now), 2) & \"-\" & Right(\"0\" & Day(Now), 2) & \" \" & Right(\"0\" & Hour(Now), 2) & \":\" & Right(\"0\" & Minute(Now), 2) & \":\" & Right(\"0\" & Second(Now), 2) & \"  \" & msg\n"
            "        ts.Close\n"
            "    End If\n"
            "End Sub\n"
            "\n"
            "ready = False\n"
            f"For i = 1 To {loops}\n"
            "    If fso.FolderExists(appDir) Then\n"
            "        If fso.FileExists(appDir & \"\\main.py\") Or fso.FileExists(appDir & \"\\main.pyw\") Then\n"
            "            ready = True\n"
            "            Exit For\n"
            "        End If\n"
            "    End If\n"
            "    WScript.Sleep 2000\n"
            "Next\n"
            "\n"
            "If Not ready Then\n"
            "    WriteLog \"FAIL: appmappen inte redo efter 90s: \" & appDir\n"
            "    WScript.Quit 1\n"
            "End If\n"
            "\n"
            "script = appDir & \"\\main.pyw\"\n"
            "If Not fso.FileExists(script) Then script = appDir & \"\\main.py\"\n"
            "pythonw = \"\"\n"
            "If pythonw = \"\" Then\n"
            "    bestVer = 0\n"
            "    pyRoots = Array( _\n"
            "        sh.ExpandEnvironmentStrings(\"%LocalAppData%\") & \"\\Programs\\Python\", _\n"
            "        sh.ExpandEnvironmentStrings(\"%ProgramFiles%\"), _\n"
            "        sh.ExpandEnvironmentStrings(\"%ProgramFiles(x86)%\") _\n"
            "    )\n"
            "    For Each pyRoot In pyRoots\n"
            "        If fso.FolderExists(pyRoot) Then\n"
            "            For Each folder In fso.GetFolder(pyRoot).SubFolders\n"
            "                candidate = folder.Path & \"\\pythonw.exe\"\n"
            "                If fso.FileExists(candidate) Then\n"
            "                    ver = 0\n"
            "                    On Error Resume Next\n"
            "                    name = Replace(Replace(Replace(folder.Name, \"Python\", \"\"), \" \", \"\"), \".\", \"\")\n"
            "                    ver = CLng(name)\n"
            "                    On Error GoTo 0\n"
            "                    If ver > bestVer Then\n"
            "                        bestVer = ver\n"
            "                        pythonw = candidate\n"
            "                    End If\n"
            "                End If\n"
            "            Next\n"
            "        End If\n"
            "    Next\n"
            "End If\n"
            "\n"
            "sh.CurrentDirectory = appDir\n"
            "If pythonw = \"\" Then\n"
            "    WriteLog \"FAIL: Python hittades inte. Använd Starta Fakturabunten.bat i appmappen.\"\n"
            "    WScript.Quit 1\n"
            "End If\n"
            "\n"
            "cmd = q & pythonw & q & \" \" & q & script & q & \" --minimized\"\n"
            "sh.Run cmd, 0, False\n"
            "WriteLog \"OK cwd=\" & appDir & \" cmd=\" & cmd\n"
        )

    # ── Läs OS-status ────────────────────────────────────────────────────

    def is_enabled(self) -> bool:
        try:
            if CURRENT_PLATFORM == "windows":
                return self._win_check()
            if CURRENT_PLATFORM == "linux":
                return self._linux_path().exists()
            if CURRENT_PLATFORM == "macos":
                return self._macos_path().exists()
        except Exception as exc:
            log.warning("AutostartManager.is_enabled: %s", exc)
        return False

    def get_registered_command(self) -> str:
        """Returnera Run-värdet, eller det avsedda kommandot för en .lnk.

        En genvägs existens säger i sig inte vad dess fält innehåller;
        för den kan kommandot därför inte beskrivas som ett registervärde.
        """
        if CURRENT_PLATFORM != "windows":
            return ""
        # Bakåtkompatibelt API: ett befintligt .lnk ger avsett kommando.
        try:
            if self._startup_shortcut_path().exists():
                return self.build_command()
        except Exception:
            pass
        try:
            import winreg

            key = None
            try:
                key = winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    self._WIN_RUN_KEY,
                    0,
                    winreg.KEY_READ,
                )
                val, _ = winreg.QueryValueEx(key, self._app_name)
                return str(val)
            finally:
                if key is not None:
                    winreg.CloseKey(key)
        except Exception:
            return ""

    # ── Ändra OS-status ──────────────────────────────────────────────────

    def legacy_is_enabled(self) -> bool:
        """True om en gammal autostart-post från förra namnet finns."""
        if CURRENT_PLATFORM == "windows":
            try:
                import winreg

                key = winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER, self._WIN_RUN_KEY, 0,
                    winreg.KEY_READ,
                )
                try:
                    for old in (
                        "FakturaBetalaren Pro",
                        "FakturaBetalarenPro",
                        "FakturaRäknaren",
                        "FakturaRaknaren",
                    ):
                        try:
                            val, _ = winreg.QueryValueEx(key, old)
                            if val:
                                return True
                        except FileNotFoundError:
                            pass
                finally:
                    winreg.CloseKey(key)
            except Exception:
                return False
        old_desk = Path.home() / ".config" / "autostart" / "FakturaBetalaren.desktop"
        old_plist = (
            Path.home() / "Library" / "LaunchAgents"
            / "com.fakturabetalarenpro.plist"
        )
        return old_desk.exists() or old_plist.exists()

    def migrate_legacy_if_present(self) -> None:
        """Flyttar gammal autostart till Fakturabunten, tar bort dubletten."""
        if self.legacy_is_enabled() and not self.is_enabled():
            log.info("AUTOSTART: flyttar gammal post till %s", self._app_name)
            self.set_enabled(True)
        else:
            self._retire_legacy_autostart()

    def _retire_legacy_autostart(self) -> None:
        """Tar bort gamla poster från namnet FakturaBetalaren Pro."""
        if CURRENT_PLATFORM == "windows":
            try:
                import winreg

                key = winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    self._WIN_RUN_KEY,
                    0,
                    winreg.KEY_SET_VALUE,
                )
                try:
                    for old in ("FakturaBetalaren Pro", "FakturaBetalarenPro"):
                        if old == self._app_name:
                            continue
                        try:
                            winreg.DeleteValue(key, old)
                            log.info("AUTOSTART: gammal registerpost borttagen: %s", old)
                        except FileNotFoundError:
                            pass
                finally:
                    winreg.CloseKey(key)
            except Exception as exc:
                log.debug("AUTOSTART legacy windows: %s", exc)
        for old in (
            Path.home() / ".config" / "autostart" / "FakturaBetalaren.desktop",
            Path.home() / ".config" / "autostart" / "FakturaBetalarenPro.desktop",
            Path.home() / ".config" / "autostart" / "FakturaRaknaren.desktop",
        ):
            try:
                if old.exists() and old != self._linux_path():
                    old.unlink()
                    log.info("AUTOSTART: gammal .desktop borttagen: %s", old)
            except OSError:
                pass
        for old_plist in (
            Path.home() / "Library" / "LaunchAgents" / "com.fakturabetalarenpro.plist",
            Path.home() / "Library" / "LaunchAgents" / "com.fakturaraknaren.plist",
        ):
            try:
                if old_plist.exists() and old_plist != self._macos_path():
                    self._launchctl("unload", old_plist)
                    old_plist.unlink()
                    log.info("AUTOSTART: gammal plist borttagen")
            except OSError:
                pass

    def set_enabled(self, enable: bool) -> bool:
        try:
            self._retire_legacy_autostart()
            if enable and self.resolved_method() == "launcher":
                self._write_launcher()
            if CURRENT_PLATFORM == "windows":
                ok = self._win_set(enable)
            elif CURRENT_PLATFORM == "linux":
                ok = self._linux_set(enable)
            elif CURRENT_PLATFORM == "macos":
                ok = self._macos_set(enable)
            else:
                log.warning(
                    "AutostartManager: okänd plattform %s",
                    CURRENT_PLATFORM,
                )
                return False
            if ok:
                log.info(
                    "AUTOSTART: %s (%s) cwd=%s launcher=%s os=%s",
                    "på" if enable else "av",
                    CURRENT_PLATFORM,
                    self.working_directory(),
                    self._launcher_path(),
                    self.build_command() if enable else "–",
                )
            return ok
        except Exception as exc:
            log.error("AutostartManager.set_enabled: %s", exc)
            return False

    def enable(self) -> bool:
        return self.set_enabled(True)

    def disable(self) -> bool:
        return self.set_enabled(False)

    def toggle(self) -> bool:
        new_state = not self.is_enabled()
        self.set_enabled(new_state)
        return new_state

    def verify_and_update(self) -> bool:
        """Kontrollera OS-posten och uppdatera den för den valda metoden."""
        self._retire_legacy_autostart()
        if not self.is_enabled():
            return False
        if self.resolved_method() == "launcher" and not self._launcher_is_current():
            log.info("AUTOSTART: startfil saknas eller är gammal → skriver om")
            try:
                self._write_launcher()
            except Exception as exc:
                log.error("AUTOSTART: startfil kunde inte skrivas: %s", exc)
                return False

        if CURRENT_PLATFORM == "windows":
            # Skapa bara om genvägen om målet eller filen har ändrats.
            # En äldre Run-post städas även när genvägen är oförändrad.
            return self._win_set(True)

        if CURRENT_PLATFORM == "linux":
            p = self._linux_path()
            try:
                content = p.read_text(encoding="utf-8")
            except OSError:
                content = ""
            expected_exec = f"Exec={self._desktop_exec_value()}"
            expected_path = f"Path={BASE_DIR}"
            if expected_exec not in content or expected_path not in content:
                log.info("AUTOSTART: .desktop föråldrad → uppdaterar")
                return self._linux_set(True)

        if CURRENT_PLATFORM == "macos":
            p = self._macos_path()
            try:
                content = p.read_text(encoding="utf-8")
            except OSError:
                content = ""
            if (
                "<string>--minimized</string>" not in content
                and "--minimized" not in content
            ) or f"<string>{BASE_DIR}</string>" not in content:
                log.info("AUTOSTART: plist föråldrad → uppdaterar")
                return self._macos_set(True)
        return True

    # ── Windows ──────────────────────────────────────────────────────────

    def _win_check(self) -> bool:
        # Genvägen i Autostart-mappen räknas först (huvudvägen).
        try:
            if self._startup_shortcut_path().exists():
                return True
        except Exception:
            pass
        try:
            import winreg

            key = None
            try:
                key = winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    self._WIN_RUN_KEY,
                    0,
                    winreg.KEY_READ,
                )
                val, _ = winreg.QueryValueEx(key, self._app_name)
                return bool(val)
            finally:
                if key is not None:
                    winreg.CloseKey(key)
        except Exception:
            return False

    # ── Windows: genväg i Autostart-mappen (egen ikon) ────────────────
    #
    # En Run-registerpost som pekar på pythonw.exe visas i Windows
    # Start-lista/aktivitetshanteraren som "Python" med ormloggan.
    # En genväg (.lnk) i användarens Autostart-mapp bär i stället
    # app_icon.ico och namnet Fakturabunten — appens egen ikon överallt.

    @staticmethod
    def _native_startup_folder() -> Path | None:
        """Fråga Windows om den faktiska, eventuellt flyttade Startup-mappen."""
        if os.name != "nt":
            return None
        try:
            from windows_shortcut import startup_folder

            return startup_folder()
        except Exception as exc:
            log.warning(
                "AUTOSTART: Windows kunde inte ange Startup-mappen: %s; "
                "provar standardmappen i APPDATA", exc,
            )
            return None

    def _startup_folder(self) -> Path:
        """Windows Startup-mapp; APPDATA är reserv om Windows-anropet fallerar."""
        folder = self._native_startup_folder()
        if folder is not None:
            return folder
        appdata = os.environ.get("APPDATA", "")
        base = (
            Path(appdata) if appdata
            else Path.home() / "AppData" / "Roaming"
        )
        return (
            base / "Microsoft" / "Windows" / "Start Menu"
            / "Programs" / "Startup"
        )

    def _startup_shortcut_path(self) -> Path:
        return self._startup_folder() / f"{self._app_name}.lnk"

    @staticmethod
    def _shortcut_fingerprint_path() -> Path:
        """Lokal cache för den senast skapade Windows-genvägen."""
        return DATA_DIR / "autostart_windows.json"

    def _shortcut_spec(self) -> dict[str, str]:
        """Inställningarna som appen använde när genvägen skapades."""
        target, args = self._shortcut_target()
        return {
            "target": str(target),
            "arguments": str(args),
            "workdir": str(BASE_DIR),
            "icon": str(BASE_DIR / "app_icon.ico") + ",0",
            "description": self._app_name,
            "window_style": "7",
            "method": self.resolved_method(),
        }

    def _shortcut_digest(self) -> str:
        """Hash av själva .lnk-filen, inte bara dess namn eller tidsstämpel."""
        digest = hashlib.sha256()
        with self._startup_shortcut_path().open("rb") as link:
            for chunk in iter(lambda: link.read(64 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def _shortcut_is_current(self) -> bool:
        """Oförändrad sedan appen skapade den med nuvarande inställningar.

        En cache utan hash, ett läsfel eller en externt ändrad genväg
        innebär att den måste skapas om. Cachefilen är inte en läsning
        av Windows-genvägens individuella fält.
        """
        try:
            if not self._startup_shortcut_path().is_file():
                return False
            stored = json.loads(
                self._shortcut_fingerprint_path().read_text(encoding="utf-8")
            )
            return (
                isinstance(stored, dict)
                and stored.get("version") == 1
                and stored.get("spec") == self._shortcut_spec()
                and stored.get("sha256") == self._shortcut_digest()
            )
        except (OSError, ValueError, TypeError):
            return False

    def _remember_shortcut(self) -> None:
        """Spara fingeravtrycket först efter en lyckad genvägsskrivning."""
        try:
            state = {
                "version": 1,
                "spec": self._shortcut_spec(),
                "sha256": self._shortcut_digest(),
            }
            _save_json(self._shortcut_fingerprint_path(), state)
        except (OSError, ValueError, TypeError) as exc:
            # Nästa start försöker då skapa genvägen igen; ingen cache
            # får anses giltig om själva filen inte gick att läsa.
            log.debug("AUTOSTART: kunde inte spara genvägsstatus: %s", exc)

    def _shortcut_target(self) -> tuple[str, str]:
        """(målprogram, argument) för autostart-genvägen."""
        if self.resolved_method() == "launcher":
            return (
                self._wscript_exe(),
                f'//nologo //B "{self._launcher_path()}"',
            )
        if self._main_py:
            return self._python_exe, f'"{self._main_py}" --minimized'
        return self._python_exe, "--minimized"

    @staticmethod
    def _powershell_quote(value: object) -> str:
        """PowerShell-literal som även klarar apostrof i sökvägar."""
        return "'" + str(value).replace("'", "''") + "'"

    def _shortcut_powershell(self, destination: Path | None = None) -> str:
        """PowerShell som skapar genvägen — med appens egen ikon."""
        target, args = self._shortcut_target()
        lnk = destination or self._startup_shortcut_path()
        ico = BASE_DIR / "app_icon.ico"
        q = self._powershell_quote
        return (
            "$ErrorActionPreference = 'Stop'; "
            "$w = New-Object -ComObject WScript.Shell; "
            f"$s = $w.CreateShortcut({q(lnk)}); "
            f"$s.TargetPath = {q(target)}; "
            f"$s.Arguments = {q(args)}; "
            f"$s.WorkingDirectory = {q(BASE_DIR)}; "
            f"$s.IconLocation = {q(str(ico) + ',0')}; "
            "$s.WindowStyle = 7; "
            f"$s.Description = {q(self._app_name)}; "
            "$s.Save()"
        )

    @staticmethod
    def _vbs_quote(value: object) -> str:
        """Citerar en sträng säkert som VBScript-literal."""
        return '"' + str(value).replace('"', '""') + '"'

    def _shortcut_vbscript(self, destination: Path | None = None) -> str:
        """COM-reservväg utan PowerShell; genvägen får fortfarande appikonen."""
        target, args = self._shortcut_target()
        lnk = destination or self._startup_shortcut_path()
        ico = BASE_DIR / "app_icon.ico"
        q = self._vbs_quote
        return "\r\n".join((
            'Set shell = CreateObject("WScript.Shell")',
            f"Set shortcut = shell.CreateShortcut({q(lnk)})",
            f"shortcut.TargetPath = {q(target)}",
            f"shortcut.Arguments = {q(args)}",
            f"shortcut.WorkingDirectory = {q(BASE_DIR)}",
            f"shortcut.IconLocation = {q(str(ico) + ',0')}",
            "shortcut.WindowStyle = 7",
            f"shortcut.Description = {q(self._app_name)}",
            "shortcut.Save",
        ))

    @staticmethod
    def _shortcut_process_failure(result: Any) -> str:
        """Kort feltext från ett misslyckat PowerShell-/skriptanrop."""
        output = getattr(result, "stderr", b"") or getattr(result, "stdout", b"")
        if isinstance(output, bytes):
            try:
                output = output.decode("utf-8")
            except UnicodeDecodeError:
                output = output.decode("cp1252", errors="replace")
        text = " ".join(str(output or "").split())[:500]
        code = getattr(result, "returncode", "okänd")
        return f"exitkod {code}" + (f": {text}" if text else "")

    def _write_startup_shortcut(self) -> bool:
        """Skapa en genväg med appikon; ersätt aldrig en fungerande i förtid."""
        self._shortcut_last_failure = ""
        lnk = self._startup_shortcut_path()
        icon = BASE_DIR / "app_icon.ico"
        if not icon.is_file():
            self._shortcut_last_failure = f"appikonen saknas: {icon}"
            return False
        failures: list[str] = []

        def remember_failure(method: str, exc: Exception) -> None:
            detail = " ".join(str(exc).split())[:600] or type(exc).__name__
            failures.append(f"{method}: {detail}")

        try:
            _ensure_dir(lnk.parent)
            # Samma volym som Startup, men utanför Startup-mappen så att
            # en avbruten skapelse aldrig blir en extra autostartpost.
            with tempfile.TemporaryDirectory(
                prefix=f".{self._app_name}-", dir=str(lnk.parent.parent),
                ignore_cleanup_errors=True,
            ) as staging:
                staged_link = Path(staging) / lnk.name
                common = {
                    "cwd": str(BASE_DIR),
                    "check": False,
                    "capture_output": True,
                    "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
                }
                startupinfo_cls = getattr(subprocess, "STARTUPINFO", None)
                if os.name == "nt" and startupinfo_cls is not None:
                    info = startupinfo_cls()
                    info.dwFlags |= getattr(subprocess, "STARTF_USESHOWWINDOW", 1)
                    info.wShowWindow = getattr(subprocess, "SW_HIDE", 0)
                    common["startupinfo"] = info

                def activate() -> None:
                    if not staged_link.is_file() or staged_link.stat().st_size == 0:
                        raise OSError("ingen komplett genvägsfil skapades")
                    staged_link.replace(lnk)

                def clean_stage() -> None:
                    # Ett misslyckat försök får inte lämna en fil som
                    # nästa försök kan misstas för en lyckad genväg.
                    staged_link.unlink(missing_ok=True)

                try:
                    # Windows Shell API: ingen PowerShell eller WScript krävs.
                    from windows_shortcut import create_shortcut

                    target, args = self._shortcut_target()
                    create_shortcut(
                        staged_link, target=target, arguments=args,
                        workdir=str(BASE_DIR), icon=str(icon),
                        description=self._app_name,
                    )
                    activate()
                    log.debug("AUTOSTART: genväg skapad med Windows Shell")
                    return True
                except Exception as exc:
                    remember_failure("Windows Shell", exc)
                    clean_stage()

                try:
                    result = subprocess.run(
                        [
                            "powershell", "-NoProfile", "-ExecutionPolicy",
                            "Bypass", "-Command",
                            self._shortcut_powershell(staged_link),
                        ], timeout=30, **common,
                    )
                    if result.returncode != 0:
                        raise OSError(self._shortcut_process_failure(result))
                    activate()
                    log.debug("AUTOSTART: genväg skapad med PowerShell")
                    return True
                except Exception as exc:
                    remember_failure("PowerShell", exc)
                    clean_stage()

                try:
                    script_path = Path(staging) / "create_shortcut.vbs"
                    script_path.write_text(
                        self._shortcut_vbscript(staged_link), encoding="utf-16"
                    )
                    # cscript ger konsolfel som kan fångas; wscript är
                    # reserv för system där bara den finns tillgänglig.
                    host = (shutil.which("cscript.exe")
                            or shutil.which("wscript.exe") or "cscript.exe")
                    result = subprocess.run(
                        [host, "//nologo", "//B", str(script_path)],
                        timeout=20, **common,
                    )
                    if result.returncode != 0:
                        raise OSError(self._shortcut_process_failure(result))
                    activate()
                    log.debug("AUTOSTART: genväg skapad med Windows Script Host")
                    return True
                except Exception as exc:
                    remember_failure("Windows Script Host", exc)
        except Exception as exc:
            remember_failure("Förberedelse", exc)
        self._shortcut_last_failure = "; ".join(failures) or "okänt fel"
        return False

    def _remove_startup_shortcut(self) -> bool:
        # Försök ta bort båda även om den ena inte är åtkomlig. Att
        # cachefilen inte kan raderas betyder inte att OS-posten finns kvar.
        shortcut = self._startup_shortcut_path()
        removed = True
        for path in (shortcut, self._shortcut_fingerprint_path()):
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                log.warning("Kunde inte ta bort autostart-fil %s: %s", path, exc)
                if path == shortcut:
                    removed = False
        return removed

    def _win_set(self, enable: bool) -> bool:
        try:
            import winreg

            key = None
            try:
                key = winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    self._WIN_RUN_KEY,
                    0,
                    winreg.KEY_SET_VALUE,
                )
                if enable and self._shortcut_is_current():
                    # Filen och den sparade specifikationen är oförändrade:
                    # ingen PowerShell, men ett gammalt Run-värde städas.
                    try:
                        winreg.DeleteValue(key, self._app_name)
                    except Exception:
                        pass
                    log.debug(
                        "Windows autostart: genvägen är aktuell (%s)",
                        self._startup_shortcut_path(),
                    )
                    return True
                if enable:
                    # FÖRSTAHANDSVAL: genväg i Autostart-mappen med
                    # appens egen ikon — ingen pythonw/Python-ikon i
                    # Start-listan. Run-värdet rensas alltid så appen
                    # aldrig startar dubbelt.
                    shortcut_ok = False
                    try:
                        shortcut_ok = bool(self._write_startup_shortcut())
                    except Exception as shortcut_exc:
                        log.warning(
                            "Windows autostart: genvägsskapelse felade: %s",
                            shortcut_exc,
                        )
                    if shortcut_ok:
                        try:
                            winreg.DeleteValue(key, self._app_name)
                        except Exception:
                            pass
                        self._remember_shortcut()
                        log.info(
                            "Windows autostart: genväg %s (egen ikon)",
                            self._startup_shortcut_path(),
                        )
                        return True
                    # 100%-FALLBACK: om genvägen med appikon inte kan
                    # skapas (behörighets-/Shell-fel) skrivs den
                    # klassiska Run-posten (pythonw + main.pyw) i stället
                    # — autostart nekas ALDRIG helt. Run-posten visar
                    # Python-ikonen, men funktionen är identisk.
                    if self._shortcut_last_failure:
                        log.warning(
                            "Windows autostart: genvägsskapelse felade "
                            "(orsak): %s", self._shortcut_last_failure,
                        )
                    try:
                        run_cmd = self._app_command()
                        try:
                            winreg.SetValueEx(
                                key, self._app_name, 0,
                                winreg.REG_SZ, run_cmd,
                            )
                            log.info(
                                "Windows autostart: fallback till "
                                "Run-post (genväg kunde inte skapas): %s",
                                run_cmd,
                            )
                            return True
                        except Exception as reg_exc:
                            log.error(
                                "Windows autostart: Run-post kunde inte "
                                "skrivas: %s", reg_exc,
                            )
                    except Exception:
                        pass
                    try:
                        winreg.DeleteValue(key, self._app_name)
                    except Exception:
                        pass
                    existing = self._startup_shortcut_path().is_file()
                    log.error(
                        "Windows autostart: varken genväg eller Run-post "
                        "kunde skapas. %s Orsak: %s",
                        ("Befintlig genväg är kvar men kan vara föråldrad."
                         if existing else "Autostart kunde inte aktiveras."),
                        self._shortcut_last_failure or "ingen detalj tillgänglig",
                    )
                    return False
                else:
                    # Bort med BÅDA: genvägen och ett eventuellt Run-värde.
                    removed = self._remove_startup_shortcut()
                    try:
                        winreg.DeleteValue(key, self._app_name)
                        log.info("Windows registry DELETE: %s", self._app_name)
                    except FileNotFoundError:
                        log.debug("Registry DELETE: nyckel fanns inte")
                    return removed
            finally:
                if key is not None:
                    winreg.CloseKey(key)
        except PermissionError as exc:
            log.error("_win_set: Åtkomst nekad: %s", exc)
            return False
        except Exception as exc:
            log.error("_win_set: %s", exc)
            return False

    # ── Linux ────────────────────────────────────────────────────────────

    def _desktop_exec_value(self) -> str:
        """Exec-värdet för en .desktop-post, citerat enligt specen.

        Desktop Entry-specifikationen kräver att varje argument citeras
        för sig och att ``\\``, ``"``, ``$`` och ``\``` escapas inuti
        citattecknen — annars tappas sökvägar med mellanslag och
        skaltecken tolkas av GNOME/KDE i stället för att skickas vidare.
        """
        import shlex

        try:
            argv = shlex.split(self.build_command())
        except ValueError:
            argv = [self.build_command()]
        quoted: list[str] = []
        for token in argv:
            escaped = (
                str(token)
                .replace("\\", "\\\\")
                .replace('"', '\\"')
                .replace("`", "\\`")
                .replace("$", "\\$")
            )
            quoted.append(f'"{escaped}"')
        return " ".join(quoted)

    @staticmethod
    def _linux_path() -> Path:
        return (
            Path.home() / ".config" / "autostart"
            / "Fakturabunten.desktop"
        )

    def _linux_set(self, enable: bool) -> bool:
        p = self._linux_path()
        if enable:
            if self.resolved_method() == "launcher":
                self._write_launcher()
            _ensure_dir(p.parent)
            icon = BASE_DIR / "app_icon.png"
            icon_line = f"Icon={icon}\n" if icon.exists() else ""
            tryexec_line = (
                f"TryExec={self._python_exe}\n" if self._python_exe else ""
            )
            exec_line = self._desktop_exec_value()
            p.write_text(
                "[Desktop Entry]\n"
                "Type=Application\n"
                "Version=1.0\n"
                f"Name={self._app_name}\n"
                f"Exec={exec_line}\n"
                f"{tryexec_line}"
                f"Path={BASE_DIR}\n"
                f"{icon_line}"
                "Terminal=false\n"
                "StartupNotify=false\n"
                "StartupWMClass=Fakturabunten\n"
                "X-GNOME-Autostart-enabled=true\n"
                "X-GNOME-Autostart-Delay=8\n"
                "X-KDE-Autostart=true\n"
                "Hidden=false\n"
                "Categories=Office;Finance;\n"
                f"Comment={self._app_name} startar gömd från appmappen\n",
                encoding="utf-8",
            )
            try:
                os.chmod(p, 0o755)
            except OSError:
                pass
        else:
            p.unlink(missing_ok=True)
        return True

    # ── macOS ────────────────────────────────────────────────────────────

    @staticmethod
    def _macos_path() -> Path:
        return (
            Path.home() / "Library" / "LaunchAgents"
            / "com.fakturabunten.plist"
        )

    def _macos_set(self, enable: bool) -> bool:
        p = self._macos_path()
        if enable:
            if self.resolved_method() == "launcher":
                self._write_launcher()
            _ensure_dir(p.parent)
            launcher = self._launcher_path()
            p.write_text(
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"\n'
                '  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                '<plist version="1.0">\n'
                "<dict>\n"
                "  <key>Label</key>\n"
                "  <string>com.fakturabunten</string>\n"
                "  <key>ProgramArguments</key>\n"
                "  <array>\n"
                + (
                    "    <string>/bin/sh</string>\n"
                    f"    <string>{launcher}</string>\n"
                    if self.resolved_method() == "launcher"
                    else f"    <string>{self._python_exe}</string>\n"
                    + (
                        f"    <string>{self._main_py}</string>\n"
                        if self._main_py else ""
                    )
                    + "    <string>--minimized</string>\n"
                )
                + "  </array>\n"
                "  <key>WorkingDirectory</key>\n"
                f"  <string>{BASE_DIR}</string>\n"
                "  <key>RunAtLoad</key>\n"
                "  <true/>\n"
                "  <key>KeepAlive</key>\n"
                "  <false/>\n"
                "  <key>LimitLoadToSessionType</key>\n"
                "  <string>Aqua</string>\n"
                "  <key>StandardOutPath</key>\n"
                f"  <string>{BASE_DIR / 'logs' / 'autostart.log'}</string>\n"
                "  <key>StandardErrorPath</key>\n"
                f"  <string>{BASE_DIR / 'logs' / 'autostart.log'}</string>\n"
                "</dict>\n"
                "</plist>\n",
                encoding="utf-8",
            )
            self._launchctl("load", p)
        else:
            self._launchctl("unload", p)
            p.unlink(missing_ok=True)
        return True

    @staticmethod
    def _launchctl(action: str, plist: Path) -> None:
        """Laddar/lossar LaunchAgent — modernt först, äldre som reserv.

        ``launchctl bootstrap gui/<uid>`` är det som gäller från macOS
        10.10 och framåt; ``load``/``unload`` finns kvar som reserv på
        äldre system och i miljöer där bootstrap nekas.
        """
        try:
            uid = os.getuid()  # type: ignore[attr-defined]
        except Exception:
            uid = None
        commands: list[list[str]] = []
        if action in ("load", "bootstrap") and uid is not None:
            commands.append(
                ["launchctl", "bootstrap", f"gui/{uid}", str(plist)]
            )
        if action in ("unload", "bootout") and uid is not None:
            commands.append(
                ["launchctl", "bootout", f"gui/{uid}", str(plist)]
            )
        commands.append(["launchctl", action, str(plist)])
        for cmd in commands:
            try:
                result = subprocess.run(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                )
                if result.returncode == 0:
                    log.debug("launchctl %s: ok", " ".join(cmd[1:]))
                    return
            except Exception as exc:
                log.debug("launchctl %s: %s", " ".join(cmd[1:]), exc)
        log.warning("launchctl %s misslyckades för %s", action, plist)

    def status(self) -> dict[str, Any]:
        info = self.plan()
        info["enabled"] = self.is_enabled()
        info["registered_command"] = self.get_registered_command()
        if CURRENT_PLATFORM == "windows":
            shortcut = self._startup_shortcut_path()
            info["target"] = (
                str(shortcut) if shortcut.is_file()
                else "HKCU\\" + self._WIN_RUN_KEY
            )
        else:
            info["target"] = str(
                self._linux_path()
                if CURRENT_PLATFORM == "linux"
                else self._macos_path()
            )
        return info

# ═════════════════════════════════════════════════════════════════════
#  SETTINGS MANAGER
# ═════════════════════════════════════════════════════════════════════


class SettingsManager:
    """
    Hanterar appinställningar i settings.json (trådsäker).

    AUTOSTART-SYNK VID START (load):
        • startup=True  + OS saknas   → registrera med OS
        • startup=True  + OS felaktig → uppdatera registret
        • startup=False + OS finns    → synka settings till True
        • startup=False + OS saknas   → inget

    set("startup", True/False) synkar ALLTID direkt med OS.
    autostart-property läser FAKTISK OS-status.
    """

    def __init__(self, path: Path = SETTINGS_FILE) -> None:
        self._path: Path = path
        self._data: dict[str, Any] = {}
        self._callbacks: list[Callable] = []
        self._lock = threading.RLock()
        self._autostart = AutostartManager()
        self.load()
        self._sync_autostart_method()

    def _sync_autostart_method(self) -> None:
        """Håller AutostartManager.method = settings autostart_method."""
        try:
            self._autostart.method = AutostartManager.normalize_method(
                str(self.get("autostart_method", "auto"))
            )
        except Exception:
            pass

    # ── Läs / spara ──────────────────────────────────────────────────────

    def _read_raw(self) -> dict[str, Any]:
        """
        Läser settings.json rå.

        Korrupt JSON (trasig/halvskriven fil) → filen namnbyts till
        settings.json.corrupt-<timestamp> så att inget går förlorat,
        och appen startar vidare med standardvärden.
        """
        if not self._path.exists():
            return {}
        try:
            with open(self._path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except Exception as exc:
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            corrupt = self._path.with_name(
                self._path.name + f".corrupt-{stamp}"
            )
            try:
                self._path.rename(corrupt)
                log.error(
                    "SETTINGS_CORRUPT: %s är trasig (%s) → sparad som "
                    "%s, startar med standardvärden",
                    self._path.name, exc, corrupt.name,
                )
            except OSError:
                log.error(
                    "SETTINGS_CORRUPT: %s är trasig (%s) och kunde "
                    "inte namnbytas", self._path.name, exc,
                )
            return {}

    def load(self) -> None:
        """
        Laddar settings med schema-validering + auto-reparation och
        synkar autostart-status mot OS.
        """
        with self._lock:
            raw = self._read_raw()
            clean, repairs = validate_settings(raw)
            self._data = clean
            if repairs:
                _save_json(self._path, self._data)

        if repairs:
            log.warning(
                "SETTINGS_REPAIR: %d värde(n) reparerade — %s",
                len(repairs), "; ".join(repairs),
            )

        # OS-synken nedan måste använda den sparade metoden redan under
        # första starten, innan en genväg skrivs eller verifieras.
        self._sync_autostart_method()

        # Gammal registerpost (FakturaBetalaren Pro) flyttas till det nya namnet
        # så autostart inte startar två gånger.
        try:
            self._autostart.migrate_legacy_if_present()
        except Exception as exc:
            log.debug("AUTOSTART migrate: %s", exc)

        startup_in_settings = bool(self._data.get("startup", False))
        startup_in_os = self._autostart.is_enabled()

        if startup_in_settings:
            try:
                if not startup_in_os:
                    log.info(
                        "Autostart: settings=True, OS-post saknas "
                        "→ registrerar nu"
                    )
                    self._autostart.set_enabled(True)
                else:
                    self._autostart.verify_and_update()
            except Exception as exc:
                # Ett OS-/filfel i autostarten får inte hindra att appen öppnas.
                log.error("Autostart-synk vid inläsning misslyckades: %s", exc)
        elif startup_in_os:
            log.info(
                "Autostart: OS-post finns men settings=False "
                "→ synkar settings till True"
            )
            with self._lock:
                self._data["startup"] = True

    def save(self) -> None:
        """Sparar till disk och notifierar callbacks."""
        with self._lock:
            _save_json(self._path, self._data)
        self._notify()

    # ── CRUD ─────────────────────────────────────────────────────────────

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.get(key, default)

    def _sync_autostart_setting(
        self, enabled: bool, old: Any, *, force: bool = False,
    ) -> bool:
        """Synka ett önskat läge, och prova igen efter ett tidigare fel."""
        needs_sync = force or enabled != bool(old)
        if not needs_sync:
            try:
                needs_sync = self._autostart.is_enabled() != enabled
                if enabled and CURRENT_PLATFORM == "windows":
                    # Existens räcker inte: en äldre .lnk kan ha bevarats
                    # efter en misslyckad uppdatering. En giltig cache betyder
                    # bara att fil och avsedd spec är oförändrade.
                    needs_sync = (
                        needs_sync or not self._autostart._shortcut_is_current()
                        or (self._autostart.resolved_method() == "launcher"
                            and not self._autostart._launcher_is_current())
                    )
            except Exception as exc:
                log.debug("Autostart-status kunde inte läsas: %s", exc)
                needs_sync = True
        if not needs_sync:
            return True
        ok = bool(self._autostart.set_enabled(enabled))
        if not ok:
            log.warning(
                "AutostartManager.set_enabled(%s) misslyckades", enabled
            )
        return ok

    def set(self, key: str, value: Any) -> bool | None:
        """Spara inställningen; för startup returneras resultatet från OS-synken."""
        with self._lock:
            old = self._data.get(key)
            self._data[key] = value
        result = None
        if key == "startup":
            self._sync_autostart_method()
            result = self._sync_autostart_setting(bool(value), old)
        self.save()
        return result

    def update(self, mapping: dict[str, Any]) -> None:
        startup_requested: bool | None = None
        old_startup: Any = None
        method_changed = False
        with self._lock:
            for k, v in mapping.items():
                old = self._data.get(k)
                self._data[k] = v
                if k == "startup":
                    startup_requested, old_startup = bool(v), old
                elif k == "autostart_method":
                    method_changed = v != old
        if "autostart_method" in mapping or startup_requested is not None:
            self._sync_autostart_method()
        if startup_requested is not None:
            self._sync_autostart_setting(
                startup_requested, old_startup,
                force=method_changed and startup_requested,
            )
        self.save()

    def all(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._data)

    def reset(self) -> None:
        with self._lock:
            self._data = DEFAULT_SETTINGS.copy()
        self.save()

    # ── Callbacks ────────────────────────────────────────────────────────

    def on_change(self, callback: Callable) -> None:
        if callback not in self._callbacks:
            self._callbacks.append(callback)

    def _notify(self) -> None:
        snapshot = self.all()
        for cb in self._callbacks:
            try:
                cb(snapshot)
            except Exception as exc:
                log.warning("Settings callback error: %s", exc)

    # ── Properties ───────────────────────────────────────────────────────

    @property
    def theme(self) -> str:
        t = self._data.get("theme", "dark")
        return t if t in VALID_THEMES else "dark"

    @theme.setter
    def theme(self, value: str) -> None:
        self.set("theme", value if value in VALID_THEMES else "dark")

    @property
    def autostart(self) -> bool:
        """Returnerar FAKTISK OS-status (inte bara settings-värdet)."""
        return self._autostart.is_enabled()

    @autostart.setter
    def autostart(self, value: bool) -> None:
        self.set("startup", value)

    @property
    def start_minimized(self) -> bool:
        return bool(self._data.get("start_minimized", True))

    @property
    def close_to_tray(self) -> bool:
        return bool(self._data.get("close_to_tray", True))

    def get_autostart_manager(self) -> AutostartManager:
        self._sync_autostart_method()
        return self._autostart


# ═════════════════════════════════════════════════════════════════════
#  CHANGE LOG
# ═════════════════════════════════════════════════════════════════════


class ChangeLog:
    """Append-only ändringslogg lagrad i changelog.json."""

    def __init__(self, path: Path) -> None:
        self._path = path
        _ensure_dir(path.parent)

    def record(
        self,
        action: str,
        entity: str,
        entity_id: str,
        details: dict | None = None,
    ) -> None:
        entry = {
            "timestamp": _now_iso(),
            "action":    action,
            "entity":    entity,
            "id":        entity_id,
            "details":   details or {},
            "platform":  CURRENT_PLATFORM,
        }
        existing = _load_json(self._path, [])
        if not isinstance(existing, list):
            existing = []
        existing.append(entry)
        _save_json(self._path, existing)

    def all(self) -> list[dict]:
        result = _load_json(self._path, [])
        return result if isinstance(result, list) else []

    def recent(self, n: int = 50) -> list[dict]:
        return self.all()[-n:]

    def clear(self) -> None:
        _save_json(self._path, [])


# ═════════════════════════════════════════════════════════════════════
#  JSON DATA STORE
# ═════════════════════════════════════════════════════════════════════


class DataStore:
    """
    Generisk JSON-lagrad CRUD-store.

    • UUID-identitet — aldrig index-baserat CRUD.
    • Atomisk skrivning (.tmp → rename).
    • Change-loggning av alla mutationer.
    • on_change-callbacks för vyer/plugins.
    • Senast ändrad post sist i all()/search()/filter_by() (MUST-023).
    • Trådsäker via RLock.
    """

    def __init__(
        self,
        name: str,
        db_path: Path,
        schema: dict[str, Any],
        changelog: ChangeLog,
    ) -> None:
        self._name = name
        self._file = db_path / f"{name}.json"
        self._schema = schema
        self._log = changelog
        self._records: list[dict] = []
        self._callbacks: list[Callable] = []
        self._lock = threading.RLock()
        #: False om filen inte gick att läsa — då får _save inte tömma den.
        self._load_ok: bool = True
        self._load()

    @property
    def file(self) -> Path:
        """JSON-filen den här storen läser och skriver."""
        return self._file

    # ── Persistens ───────────────────────────────────────────────────────

    def _load(self) -> None:
        data, status = read_json_any(self._file)
        if status == "parse_error":
            self._load_ok = False
            log.error(
                "DataStore[%s] behåller minnet — %s kunde inte läsas",
                self._name, self._file,
            )
            return
        records = unwrap_records(data, self._file.name) if status == "ok" else []
        with self._lock:
            self._records = records
            self._load_ok = True
            count = len(self._records)
        log.info(
            "DataStore[%s] laddade %d poster från %s",
            self._name, count, self._file,
        )

    def _save(self) -> None:
        if not self._load_ok and not self._records:
            log.error(
                "DATA_SKYDD: skriver inte tom lista över oläsbar fil %s",
                self._file,
            )
            return
        with self._lock:
            _save_json(self._file, self._records)
        self._load_ok = True
        self._notify()

    def reload(self) -> None:
        """Läser om från disk (t.ex. efter backup-restore)."""
        self._load()
        self._notify()

    # ── Callbacks ────────────────────────────────────────────────────────

    def on_change(self, callback: Callable) -> None:
        if callback not in self._callbacks:
            self._callbacks.append(callback)

    def _notify(self) -> None:
        with self._lock:
            snapshot = list(self._records)
        for cb in self._callbacks:
            try:
                cb(self._name, snapshot)
            except Exception as exc:
                log.warning(
                    "DataStore[%s] callback error: %s", self._name, exc
                )

    # ── CRUD ─────────────────────────────────────────────────────────────

    def add(self, data: dict) -> dict:
        """Lägger till post. UUID + timestamps sätts automatiskt."""
        with self._lock:
            record = dict(self._schema)
            record.update(data)
            if not record.get("id"):
                record["id"] = _new_id()
            record["created_at"] = record.get("created_at") or _now_iso()
            record["updated_at"] = _now_iso()
            self._records.append(record)
        self._save()
        self._log.record("ADD", self._name, record["id"], data)
        return dict(record)

    def update(self, record_id: str, data: dict) -> dict | None:
        """Uppdaterar post. updated_at sätts automatiskt."""
        with self._lock:
            for record in self._records:
                if record.get("id") == record_id:
                    record.update(data)
                    record["id"] = record_id
                    record["updated_at"] = _now_iso()
                    result = dict(record)
                    break
            else:
                result = None
        if result is None:
            log.warning(
                "DataStore[%s] UPDATE — ej funnen: %s",
                self._name,
                record_id,
            )
            return None
        self._save()
        self._log.record("UPDATE", self._name, record_id, data)
        return result

    def delete(self, record_id: str) -> bool:
        """Tar bort post. Returnerar True om något togs bort."""
        with self._lock:
            before = len(self._records)
            self._records = [
                r for r in self._records if r.get("id") != record_id
            ]
            deleted = len(self._records) < before
        if deleted:
            self._save()
            self._log.record("DELETE", self._name, record_id)
            return True
        log.warning(
            "DataStore[%s] DELETE — ej funnen: %s", self._name, record_id
        )
        return False

    def bulk_add(self, items: list[dict]) -> list[dict]:
        """Lägger till flera poster i EN skrivning."""
        now = _now_iso()
        added: list[dict] = []
        with self._lock:
            for data in items:
                record = dict(self._schema)
                record.update(data)
                if not record.get("id"):
                    record["id"] = _new_id()
                record["created_at"] = record.get("created_at") or now
                record["updated_at"] = now
                self._records.append(record)
                added.append(dict(record))
        self._save()
        return added

    def clear(self) -> None:
        """Tömmer hela store:n."""
        with self._lock:
            self._records = []
        self._save()
        log.warning("DataStore[%s] TÖMD", self._name)

    # ── Läsning (senast ändrad sist, MUST-023) ───────────────────────────

    def get(self, record_id: str) -> dict | None:
        with self._lock:
            for r in self._records:
                if r.get("id") == record_id:
                    return dict(r)
        return None

    def all(self) -> list[dict]:
        """Alla poster — senast ändrad sist."""
        with self._lock:
            records = [dict(r) for r in self._records]
        return _sort_newest_last(records)

    def count(self) -> int:
        with self._lock:
            return len(self._records)

    def is_empty(self) -> bool:
        return self.count() == 0

    def search(
        self, query: str, fields: list[str] | None = None
    ) -> list[dict]:
        """Enkel contains-sökning i valda fält. Senast ändrad sist."""
        q = query.strip().lower()
        fields = fields or list(self._schema.keys())
        if not q:
            return self.all()
        with self._lock:
            matches = [
                dict(r)
                for r in self._records
                if any(q in str(r.get(f, "")).lower() for f in fields)
            ]
        return _sort_newest_last(matches)

    def filter_by(self, **kwargs: Any) -> list[dict]:
        """Exakt matchning på ett eller flera fält. Senast ändrad sist."""
        with self._lock:
            results = list(self._records)
            for key, value in kwargs.items():
                results = [r for r in results if r.get(key) == value]
            matches = [dict(r) for r in results]
        return _sort_newest_last(matches)

    def find_one(
        self, predicate: Callable[[dict], bool]
    ) -> dict | None:
        with self._lock:
            for r in self._records:
                if predicate(r):
                    return dict(r)
        return None

    def find_duplicates(
        self,
        match_fields: list[str],
        candidate: dict,
        exclude_id: str = "",
    ) -> list[dict]:
        """Hittar poster som matchar candidate i alla match_fields."""

        def _eq(a: Any, b: Any) -> bool:
            return str(a).lower().strip() == str(b).lower().strip()

        with self._lock:
            matches = [
                dict(r)
                for r in self._records
                if r.get("id") != exclude_id
                and all(
                    _eq(r.get(f, ""), candidate.get(f, ""))
                    for f in match_fields
                )
            ]
        return _sort_newest_last(matches)

    # ── Export / import / integritet ─────────────────────────────────────

    def checksum(self) -> str:
        """MD5 över innehållet — för ändringsdetektering."""
        with self._lock:
            raw = json.dumps(
                self._records, sort_keys=True, ensure_ascii=False
            )
        return hashlib.md5(raw.encode()).hexdigest()

    def export_json(self) -> str:
        with self._lock:
            return json.dumps(
                self._records, indent=4, ensure_ascii=False, default=str
            )

    def import_json(self, raw: str) -> int:
        """Importerar JSON-lista. Returnerar antal tillagda poster."""
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                return len(self.bulk_add(data))
        except Exception as exc:
            log.error("import_json: %s", exc)
        return 0


# ═════════════════════════════════════════════════════════════════════
class SupplierArchiveStore:
    """Exporterade/betalda fakturor — en JSON-fil per leverantör.

    Filerna bor i <datamapp>/betalda/<leverantör>.json och är
    registret bakom Historik-fliken. EN post bor i exakt EN av
    huvudfilen och leverantörsfilen (InvoiceEngine håller det så).
    Vid import/skanning söks BÅDA registren igenom så en redan
    betald faktura känns igen som dubblett och aldrig registreras
    igen. En oläsbar fil skrivs aldrig över (samma skydd som
    DataStore har).
    """

    def __init__(self, archive_dir: Path, changelog: Any = None) -> None:
        self._dir = Path(archive_dir)
        self._log = changelog
        self._lock = threading.RLock()
        self._files: dict[str, Path] = {}
        self._records: dict[str, list[dict]] = {}
        self._load_ok: dict[str, bool] = {}
        self._load_all()

    # ── Lastning/sparning ──────────────────────────────────────────

    def _load_all(self) -> None:
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            paths = sorted(self._dir.glob("*.json"))
        except Exception as exc:
            log.warning("ARKIV: kan inte lista %s: %s", self._dir, exc)
            return
        for path in paths:
            slug = path.stem
            data, status = read_json_any(path)
            if status == "parse_error":
                self._load_ok[slug] = False
                self._files[slug] = path
                log.error("ARKIV: %s oläsbar — skrivs aldrig över", path)
                continue
            self._files[slug] = path
            self._records[slug] = (
                unwrap_records(data, path.name) if status == "ok" else []
            )
            self._load_ok[slug] = True
        total = sum(len(v) for v in self._records.values())
        log.info(
            "ARKIV: %d betalda/exporterade i %d leverantörsfil(er) (%s)",
            total, len(self._records), self._dir,
        )

    def _save_slug(self, slug: str) -> None:
        records = self._records.get(slug, [])
        if not self._load_ok.get(slug, True):
            log.error(
                "DATA_SKYDD: skriver inte över oläsbar "
                "arkivfil för %s",
                slug,
            )
            return
        path = self._files.get(slug) or (self._dir / f"{slug}.json")
        self._files[slug] = path
        _save_json(path, records)
        self._load_ok[slug] = True

    @classmethod
    def memory(cls) -> "SupplierArchiveStore":
        """Tomt minnesarkiv (fristående användning/tester):
        rör aldrig disk."""
        obj = cls.__new__(cls)
        obj._dir = Path(ARCHIVE_DIR_NAME)
        obj._log = None
        obj._lock = threading.RLock()
        obj._files = {}
        obj._records = {}
        obj._load_ok = {}

        def _noop_save(slug: str) -> None:
            return None

        obj._save_slug = _noop_save  # type: ignore[method-assign]
        return obj

    def reload(self) -> None:
        """Läser om alla leverantörsfiler från disk."""
        with self._lock:
            self._files = {}
            self._records = {}
            self._load_ok = {}
            self._load_all()

    # ── Läsning ────────────────────────────────────────────────────

    def get(self, record_id: str) -> dict | None:
        with self._lock:
            for records in self._records.values():
                for r in records:
                    if r.get("id") == record_id:
                        return dict(r)
        return None

    def all(self) -> list[dict]:
        with self._lock:
            out = [
                dict(r) for recs in self._records.values() for r in recs
            ]
        return _sort_newest_last(out)

    def by_supplier(self, supplier: str) -> list[dict]:
        with self._lock:
            recs = self._records.get(_slugify_supplier(supplier), [])
            out = [dict(r) for r in recs]
        return _sort_newest_last(out)

    def count(self) -> int:
        with self._lock:
            return sum(len(v) for v in self._records.values())

    def files(self) -> dict[str, Path]:
        """slug → fil (diagnostik/gränssnitt)."""
        return dict(self._files)

    # ── Mutationer ─────────────────────────────────────────────────

    def move_in(self, record: dict) -> dict:
        """Tar emot en post (id/timestamps bevaras). Samma id
        ersätter — aldrig två kopior av samma faktura i arkivet."""
        with self._lock:
            rid = str(record.get("id") or "")
            slug = _slugify_supplier(str(record.get("supplier", "")))
            recs = self._records.setdefault(slug, [])
            if rid:
                recs[:] = [r for r in recs if r.get("id") != rid]
            recs.append(dict(record))
            self._save_slug(slug)
        if self._log is not None:
            try:
                self._log.record(
                    "ARCHIVE_IN", "invoices_archive",
                    str(record.get("id", "")), {},
                )
            except Exception:
                pass
        return dict(record)

    def update(self, record_id: str, data: dict) -> dict | None:
        """Uppdaterar en arkiverad post på plats i sin fil."""
        with self._lock:
            for slug, records in self._records.items():
                for r in records:
                    if r.get("id") == record_id:
                        r.update(data)
                        r["id"] = record_id
                        r["updated_at"] = _now_iso()
                        result = dict(r)
                        self._save_slug(slug)
                        return result
        log.warning("ARKIV UPDATE — ej funnen: %s", record_id)
        return None

    def take_out(self, record_id: str) -> dict | None:
        """Plockar ut en post ur arkivet (återställning till
        huvudregistret). Tom leverantörsfil tas bort."""
        with self._lock:
            for slug, records in list(self._records.items()):
                for i, r in enumerate(records):
                    if r.get("id") == record_id:
                        rec = records.pop(i)
                        if not records:
                            del self._records[slug]
                            path = self._files.pop(slug, None)
                            if path is not None:
                                try:
                                    path.unlink(missing_ok=True)
                                except Exception:
                                    pass
                        else:
                            self._save_slug(slug)
                        return dict(rec)
        return None


#  INVOICE ENGINE — affärslogik ovanpå DataStore
# ═════════════════════════════════════════════════════════════════════


class InvoiceEngine:
    """Faktura-affärslogik: typer, filter, summor, status, dubbletter."""

    def __init__(
        self,
        store: DataStore,
        archive: "SupplierArchiveStore | None" = None,
    ) -> None:
        self._store = store
        # Arkivet (data/betalda/): FakturaApp skickar in den
        # riktiga filbutiken. Utan angivet arkiv används ett tomt
        # minnesarkiv — fristående motoranvändning (tester) rör
        # aldrig disk oombedd.
        self._archive = archive if archive is not None else \
            SupplierArchiveStore.memory()
        # (beskod 63) app-koppling sätts av FakturaApp via bind_app()
        # — utan koppling (fristående tester) rör originalflytten
        # aldrig disk, som innan.
        self._app_host: Any | None = None

    # ── CRUD ─────────────────────────────────────────────────────────────

    def add(self, data: dict) -> dict:
        data.setdefault("status", "Obetald")
        data.setdefault("invoice_type", "Faktura")
        self._sync_type(data)
        if data.get("status") == "Arkiverad":
            rec = dict(data)
            if not rec.get("id"):
                rec["id"] = _new_id()
            rec.setdefault("created_at", _now_iso())
            rec["updated_at"] = _now_iso()
            return self._archive.move_in(rec)
        return self._store.add(data)

    def update(self, record_id: str, data: dict) -> dict | None:
        if "total_amount" in data:
            self._sync_type(data)
        if self._store.get(record_id) is not None:
            if data.get("status") == "Arkiverad":
                # Exporterad → flytta till leverantörsfilen.
                # Övriga fält i samma anrop (t.ex. payment_date)
                # appliceras FÖRST — annars tappades de i flytten.
                rest = {
                    k: v for k, v in data.items() if k != "status"
                }
                if rest:
                    self._store.update(record_id, rest)
                self.mark_archived([record_id])
                return self._archive.get(record_id)
            return self._store.update(record_id, data)
        # Posten bor i arkivet — uppdatera på plats där
        return self._archive.update(record_id, data)

    def delete(self, record_id: str) -> bool:
        if self._store.get(record_id) is not None:
            return self._store.delete(record_id)
        return self._archive.take_out(record_id) is not None

    def get(self, record_id: str) -> dict | None:
        return (
            self._store.get(record_id)
            or self._archive.get(record_id)
        )

    def all(self) -> list[dict]:
        """Hela registret: huvudfil + arkiv (samma id → huvudfilen
        vinner; en post bor normalt i exakt en av dem)."""
        merged: dict[str, dict] = {}
        for r in self._archive.all():
            merged[str(r.get("id", ""))] = r
        for r in self._store.all():
            merged[str(r.get("id", ""))] = r
        return _sort_newest_last(list(merged.values()))

    def count(self) -> int:
        return self._store.count() + self._archive.count()

    def archived_records(self) -> list[dict]:
        """Bara arkivet: betalda/exporterade (Historik-fliken)."""
        return self._archive.all()

    def main_records(self) -> list[dict]:
        """Bara huvudfilen: det aktiva registret (Fakturor)."""
        return self._store.all()

    def archive_files(self) -> dict[str, Path]:
        return self._archive.files()

    _SEARCH_FIELDS = [
        "supplier",
        "invoice_number",
        "ocr",
        "invoice_type",
        "reference",
        "note",
        "category",
        "status",
        "payment_date",
    ]

    def search(self, query: str) -> list[dict]:
        """Söker i BÅDA registren — även vid import ska en redan
        betald faktura hittas (dubblettskyddet)."""
        hits = self._store.search(query, fields=self._SEARCH_FIELDS)
        seen = {str(r.get("id", "")) for r in hits}
        q = str(query or "").strip().lower()
        for r in self._archive.all():
            if str(r.get("id", "")) in seen:
                continue
            if not q or any(
                q in str(r.get(f, "")).lower()
                for f in self._SEARCH_FIELDS
            ):
                hits.append(r)
        return _sort_newest_last(hits)

    # ── Typsynk ──────────────────────────────────────────────────────────

    @staticmethod
    def _sync_type(data: dict) -> None:
        """
        Sätter invoice_type utifrån total_amount och normaliserar beloppet.

        Positivt belopp → "Faktura"
        Negativt belopp → "Kreditfaktura"
        """
        total = _to_float(data.get("total_amount", 0))
        data["total_amount"] = total
        if total < 0:
            data["invoice_type"] = "Kreditfaktura"
        elif total > 0:
            data["invoice_type"] = "Faktura"

    # ── Filter ───────────────────────────────────────────────────────────

    def active(self) -> list[dict]:
        """Aktiva för ATT BETALA: bara HUVUDFILEN, utom
        Arkiverad/Makulerad. Arkivet (data/betalda/) räknas aldrig
        in — ATT BETALA gäller bara det som ska betalas."""
        return [
            r
            for r in self._store.all()
            if r.get("status") not in NON_ACTIVE_STATUSES
        ]

    def archived(self) -> list[dict]:
        return [r for r in self.all() if r.get("status") == "Arkiverad"]

    def unpaid(self) -> list[dict]:
        """Alla utom Betald / Makulerad / Arkiverad."""
        return [
            r for r in self.all() if r.get("status") not in NON_UNPAID_STATUSES
        ]

    def overdue(self) -> list[dict]:
        """Obetalda med passerat förfallodatum (tomt datum = ej förfallen)."""
        today = datetime.date.today().isoformat()
        return [
            r
            for r in self.unpaid()
            if (r.get("due_date") or "") and r["due_date"] < today
        ]

    def due_today(self) -> list[dict]:
        today = datetime.date.today().isoformat()
        return [r for r in self.unpaid() if r.get("due_date") == today]

    def due_this_week(self) -> list[dict]:
        today = datetime.date.today()
        today_s = today.isoformat()
        end = (today + datetime.timedelta(days=7)).isoformat()
        return [
            r
            for r in self.unpaid()
            if today_s <= (r.get("due_date") or "9999") <= end
        ]

    def due_this_month(self) -> list[dict]:
        today = datetime.date.today()
        start = today.replace(day=1).isoformat()
        if today.month == 12:
            end = today.replace(year=today.year + 1, month=1, day=1)
        else:
            end = today.replace(month=today.month + 1, day=1)
        end_s = end.isoformat()
        return [
            r
            for r in self.unpaid()
            if start <= (r.get("due_date") or "9999") < end_s
        ]

    def invoices_only(self) -> list[dict]:
        return [r for r in self.all() if _to_float(r.get("total_amount")) >= 0]

    def credits_only(self) -> list[dict]:
        return [r for r in self.all() if _to_float(r.get("total_amount")) < 0]

    def by_status(self, status: str) -> list[dict]:
        return self._store.filter_by(status=status)

    def by_supplier(self, supplier: str) -> list[dict]:
        target = supplier.lower().strip()
        return [
            r
            for r in self.all()
            if r.get("supplier", "").lower().strip() == target
        ]

    # ── Summor (Fakturor + / Krediter − / NETTO) ─────────────────────────

    def total_amount(self, records: list[dict] | None = None) -> float:
        """Summa av alla belopp (fakturor + krediter = NETTO)."""
        data = records if records is not None else self.all()
        return round(sum(_to_float(r.get("total_amount")) for r in data), 2)

    def total_positive(self, records: list[dict] | None = None) -> float:
        """Summa av enbart fakturor (positiva belopp)."""
        data = records if records is not None else self.all()
        return round(
            sum(
                amt
                for amt in (_to_float(r.get("total_amount")) for r in data)
                if amt > 0
            ),
            2,
        )

    def total_negative(self, records: list[dict] | None = None) -> float:
        """Summa av enbart krediter (negativa belopp)."""
        data = records if records is not None else self.all()
        return round(
            sum(
                amt
                for amt in (_to_float(r.get("total_amount")) for r in data)
                if amt < 0
            ),
            2,
        )

    def total_unpaid(self) -> float:
        return self.total_amount(self.unpaid())

    def total_overdue(self) -> float:
        return self.total_amount(self.overdue())

    def att_betala(self) -> float:
        """ATT BETALA = netto av alla AKTIVA fakturor + krediter."""
        return round(self.total_amount(self.active()), 2)

    # ── Sammanställningar ────────────────────────────────────────────────

    def summary_by_supplier(self) -> dict[str, dict]:
        result: dict[str, dict] = {}
        for r in self.all():
            s = r.get("supplier") or "Okänd"
            amt = _to_float(r.get("total_amount"))
            row = result.setdefault(
                s,
                {"count": 0, "invoices": 0.0, "credits": 0.0,
                 "netto": 0.0, "unpaid": 0.0},
            )
            row["count"] += 1
            if amt >= 0:
                row["invoices"] = round(row["invoices"] + amt, 2)
            else:
                row["credits"] = round(row["credits"] + amt, 2)
            row["netto"] = round(row["invoices"] + row["credits"], 2)
            if r.get("status") not in NON_UNPAID_STATUSES:
                row["unpaid"] = round(row["unpaid"] + amt, 2)
        return result

    def summary_by_month(self) -> dict[str, dict]:
        result: dict[str, dict] = {}
        for r in self.all():
            month = str(r.get("date", ""))[:7]
            if len(month) < 7:
                month = "Okänd"
            amt = _to_float(r.get("total_amount"))
            row = result.setdefault(
                month,
                {"count": 0, "invoices": 0.0, "credits": 0.0, "netto": 0.0},
            )
            row["count"] += 1
            if amt >= 0:
                row["invoices"] = round(row["invoices"] + amt, 2)
            else:
                row["credits"] = round(row["credits"] + amt, 2)
            row["netto"] = round(row["invoices"] + row["credits"], 2)
        return dict(sorted(result.items()))

    def count_by_status(self) -> dict[str, int]:
        result: dict[str, int] = {}
        for r in self.all():
            s = r.get("status", "Okänd")
            result[s] = result.get(s, 0) + 1
        return result

    def count_by_type(self) -> dict[str, int]:
        result: dict[str, int] = {}
        for r in self.all():
            t = r.get("invoice_type") or "Faktura"
            result[t] = result.get(t, 0) + 1
        return result

    # ── Dubblettkontroller ───────────────────────────────────────────────

    def check_duplicate_number(
        self,
        invoice_number: str,
        supplier: str,
        exclude_id: str = "",
    ) -> list[dict]:
        """Samma fakturanummer + leverantör = möjlig dubblett.
        Söker i BÅDA registren: en redan exporterad/betald faktura
        i data/betalda/ är fortfarande en dubblett."""
        hits = self._store.find_duplicates(
            ["invoice_number", "supplier"],
            {"invoice_number": invoice_number, "supplier": supplier},
            exclude_id=exclude_id,
        )
        num = str(invoice_number or "").strip().lower()
        sup = str(supplier or "").strip().lower()
        for r in self._archive.all():
            if exclude_id and r.get("id") == exclude_id:
                continue
            if (
                str(r.get("invoice_number", "")).strip().lower() == num
                and str(r.get("supplier", "")).strip().lower() == sup
            ):
                hits.append(r)
        return hits

    def check_duplicate_amount(
        self,
        supplier: str,
        total_amount: float,
        exclude_id: str = "",
    ) -> list[dict]:
        """
        Samma belopp + samma leverantör = möjlig dubblett.

        Jämför numeriskt (±0.005) i stället för som strängar —
        100 och 100.0 räknas som samma belopp.
        """
        target = _to_float(total_amount, default=float("nan"))
        supplier_norm = str(supplier).lower().strip()
        matches: list[dict] = []
        for r in self.all():
            if exclude_id and r.get("id") == exclude_id:
                continue
            if str(r.get("supplier", "")).lower().strip() != supplier_norm:
                continue
            if abs(_to_float(r.get("total_amount")) - target) <= 0.005:
                matches.append(r)
        return matches

    # ── (beskod 63) app-koppling för originalflytt ──────────────────────

    def bind_app(self, app_host: Any) -> None:
        """Kopplar motorn till FakturaApp: _sort_paid_original behöver
        export_dir_chosen/supplier_paid_dir (beskod 58/59) som bor på
        applikationsobjektet. Utan koppling rör metoden aldrig disk."""
        self._app_host = app_host

    def export_dir_chosen(self) -> bool:
        """Delegat → FakturaApp (beskod 63). Ingen koppling → False
        (spärren beskod 58: inget flyttas förrän exportmapp valts)."""
        fn = getattr(self._app_host, "export_dir_chosen", None)
        try:
            return bool(fn()) if callable(fn) else False
        except Exception:
            return False

    def supplier_paid_dir(self, supplier_name: str) -> str:
        """Delegat → FakturaApp (beskod 63). Ingen koppling → ""
        (uppringaren faller tillbaka till bevakad rot, beskod 51)."""
        fn = getattr(self._app_host, "supplier_paid_dir", None)
        if not callable(fn):
            return ""
        try:
            return str(fn(supplier_name) or "")
        except Exception:
            return ""

    # ── Statusändringar ──────────────────────────────────────────────────

    def _sort_paid_original(
        self, rid: str, rec: dict, *, archived: bool = False,
    ) -> None:
        """(beskod 65/68, användarbeslut) MATCHAD fakturas original
        (betalda som obetalda) årsarkiveras i IMPORTÅRARKIVET:
        <leverantörens bevakade importmapp>/<år>/. Utan EGEN mapp
        stannar originalet LÖST (beskod 68) — ingen
        <bevakad rot>/<leverantör>/ skapas automatiskt.
        Hit: vid registrering/matchning (SCAN_CREATE), vid
        klarmarkering (Betald/Arkiverad, beskod 63-flödet) och i
        svepet. Originalet under VALD exportmapp är gammalt hem och
        lämnas ALDRIG (beskod 65). Obestämda (leverantör/datum
        saknas) stannar lösa. Fel får aldrig stoppa markeringen —
        bilagevägen uppdateras i registret (med återställning om
        den inte kan sparas)."""
        if _sort_paid_fn is None or not isinstance(rec, dict):
            return
        att = str(rec.get("attachment", "") or "").strip()
        if not att:
            return
        src = Path(att)
        if not src.is_file():
            return
        # (beskod 65) leverantör och datum måste vara kända —
        # obestämda stannar lösa i importmappen (beskod 45).
        supplier = str(rec.get("supplier", "") or "").strip()
        if not supplier:
            return
        date = str(
            rec.get("date", "") or rec.get("invoice_date", "") or ""
        ).strip()
        if not date:
            return  # (beskod 68) obestämda (inget datum) stannar
            # lösa — aldrig mtime-årsfallback för matchade obetalda.
        host = self._app_host
        # (beskod 65/68) målet är IMPORTÅRARKIVET:
        # <leverantörens bevakade importmapp>/<år>/ — utan egen
        # mapp returneras (filen stannar löst, beskod 68).
        # ALDRIG exportmappen: originalet under VALD
        # exportmapp är ett gammalt hem (beskod 55/56-eran) och
        # lämnas orörd — redan arkiverade stannar.
        try:
            export_fn = getattr(host, "export_dir", None)
            if callable(export_fn):
                export_root = Path(str(export_fn() or ""))
                if (
                    export_root.is_dir()
                    and src.resolve().is_relative_to(
                        export_root.resolve()
                    )
                ):
                    return
        except Exception:
            pass
        base_dir = ""
        folder_lookup = getattr(host, "watched_folder_lookup", None)
        if callable(folder_lookup):
            try:
                folder = folder_lookup(supplier)
                if folder:
                    base_dir = str(folder)
            except Exception as exc:
                log.warning(
                    "Importårarkiv: leverantörsmapp %s: %s",
                    supplier, exc,
                )
        if not base_dir:
            return  # (beskod 68) ingen egen mapp → stannar löst
        new_path = _sort_paid_fn(src, date, base_dir=base_dir or None)
        if not new_path:
            return
        try:
            if Path(new_path).resolve() == src.resolve():
                return
            data = {"attachment": new_path}
            updated = (
                self._archive.update(rid, data)
                if archived
                else self.update(rid, data)
            )
            if not updated:
                raise RuntimeError(
                    "attachment path was not persisted"
                )
            log.info(
                "Betalda fakturans original årssorterat %s -> %s",
                src, new_path,
            )
        except Exception as exc:
            log.error(
                "mark_paid: bilageväg kunde inte uppdateras %s: %s",
                new_path, exc,
            )
            try:
                os.replace(new_path, str(src))
                log.info("Originalflytt rullad tillbaka: %s", src)
            except Exception as exc2:
                log.error(
                    "Återställning av original misslyckades: %s", exc2,
                )

    def mark_paid(self, ids: list[str], payment_date: str = "") -> int:
        """Markerar betalda + sätter betalningsdatum. Posten
        STANNAR i huvudfilen tills den exporteras — flytten till
        leverantörsfilen (data/betalda/) sker först vid export
        (då med status Betald via mark_exported_paid). Markera
        betald ensam flyttar alltså aldrig posten ur
        huvudregistret. Originalbilagan flyttas till
        <leverantör>/<år>/ i vald exportmapp (beskod 56/59) FÖRST
        när en exportmapp är vald i Inställningar (beskod 58) —
        annars stannar den kvar orörd."""
        date = payment_date or datetime.date.today().isoformat()
        count = 0
        for rid in ids:
            rec = self._store.get(rid)
            if rec is None:
                continue
            if not self.update(
                rid, {"status": "Betald", "payment_date": date}
            ):
                continue
            count += 1
            self._sort_paid_original(rid, rec)
        return count

    def mark_archived(self, ids: list[str]) -> int:
        """Arkiverar fakturor: posten FLYTTAS till leverantörens
        fil i data/betalda/ med status Arkiverad."""
        count = 0
        for rid in ids:
            rec = self._store.get(rid)
            if rec is None:
                continue
            moved = dict(rec)
            moved["status"] = "Arkiverad"
            self._archive.move_in(moved)
            self._store.delete(rid)
            count += 1
        return count

    def mark_exported_paid(
        self, ids: list[str], payment_date: str = ""
    ) -> int:
        """Efter LYCKAD export: posten markeras Betald med
        exportens betalningsdatum och FLYTTAS i samma steg till
        leverantörens fil i data/betalda/ (Historik). Därifrån
        ser importens dubblettskydd den — en exporterad faktura
        kan aldrig registreras igen. Poster som redan bor i
        arkivet uppdateras på plats till Betald."""
        date = payment_date or datetime.date.today().isoformat()
        count = 0
        for rid in ids:
            rec = self._store.get(rid)
            if rec is None:
                arch_rec = self._archive.get(rid)
                if arch_rec is not None:
                    self._archive.update(
                        rid,
                        {"status": "Betald", "payment_date": date},
                    )
                    count += 1
                    self._sort_paid_original(
                        rid, dict(arch_rec), archived=True
                    )
                continue
            moved = dict(rec)
            moved["status"] = "Betald"
            moved["payment_date"] = date
            moved["updated_at"] = _now_iso()
            self._archive.move_in(moved)
            self._store.delete(rid)
            count += 1
            self._sort_paid_original(rid, moved, archived=True)
        return count

    def restore_from_archive(self, ids: list[str]) -> int:
        """Återställer arkiverade/betalda till Obetald — posten
        flyttas tillbaka till huvudfilen."""
        count = 0
        for rid in ids:
            rec = self._archive.take_out(rid)
            if rec is None:
                continue
            rec["status"] = "Obetald"
            self._store.add(rec)
            count += 1
        return count

    def mark_status(self, ids: list[str], status: str) -> int:
        """Sätter valfri giltig status på flera fakturor.
        Arkiverad flyttar posten till leverantörsfilen; annan
        status på en arkiverad post flyttar tillbaka den."""
        if status not in VALID_INVOICE_STATUSES:
            raise ValueError(f"Ogiltig status: {status}")
        if status == "Arkiverad":
            return self.mark_archived(ids)
        count = 0
        for rid in ids:
            if self._archive.get(rid) is not None:
                back = self._archive.take_out(rid)
                if back is not None:
                    back["status"] = status
                    self._store.add(back)
                    count += 1
                continue
            if self.update(rid, {"status": status}):
                count += 1
        return count

    # ── Session-betalningsdatum helpers ──────────────────────────────────

    @staticmethod
    def format_session_due_date(
        session_due: datetime.date | None,
    ) -> str:
        """
        Formaterar session_due_date till YYYY-MM-DD-sträng.

        Returnerar '' om None. Används av InvoicesView för att sätta
        default i QDateEdit.
        """
        if session_due is None:
            return ""
        return session_due.isoformat()

    @staticmethod
    def parse_due_date(value: str) -> datetime.date | None:
        """Parsar YYYY-MM-DD till datetime.date. None vid fel."""
        try:
            return datetime.date.fromisoformat(value.strip())
        except Exception:
            return None


# ═════════════════════════════════════════════════════════════════════
#  PAYMENT ENGINE — betalbatchar
# ═════════════════════════════════════════════════════════════════════


class PaymentEngine:
    """Hanterar betalbatchar (grupper av fakturor med betalningsdatum)."""

    def __init__(
        self, store: DataStore, invoice_engine: InvoiceEngine
    ) -> None:
        self._store = store
        self._invoices = invoice_engine

    def create_batch(
        self,
        invoice_ids: list[str],
        payment_date: str = "",
        note: str = "",
    ) -> dict:
        """Skapar en betalbatch och markerar fakturorna som Planerade."""
        date = payment_date or datetime.date.today().isoformat()

        invoices: list[dict] = []
        for i in invoice_ids:
            inv = self._invoices.get(i)
            if inv:
                invoices.append(inv)

        total = self._invoices.total_amount(invoices)
        batch = self._store.add(
            {
                "invoice_ids":  invoice_ids,
                "payment_date": date,
                "total_amount": total,
                "status":       "Planerad",
                "note":         note,
            }
        )
        self._invoices.mark_status(invoice_ids, "Planerad")
        log.info(
            "Betalbatch: %d fakturor, totalt %s", len(invoice_ids), total
        )
        return batch

    def all(self) -> list[dict]:
        return self._store.all()

    def get(self, batch_id: str) -> dict | None:
        return self._store.get(batch_id)

    def count(self) -> int:
        return self._store.count()


# ═════════════════════════════════════════════════════════════════════
#  BACKUP MANAGER
# ═════════════════════════════════════════════════════════════════════


class BackupManager:
    """
    Skapar och hanterar ZIP-backuper av datamappen.

    • Backup-filer hamnar i mappen 'bak' (eller settings backup_path).
    • Restore är Zip Slip-säker (inga sökvägar utanför målmappen).
    """

    def __init__(self, settings: SettingsManager) -> None:
        self._settings = settings

    def _backup_dir(self) -> Path:
        p = confine_under("bak", self._settings.get("backup_path"))
        _ensure_dir(p)
        return p

    def _db_dir(self) -> Path:
        return confine_to_app(self._settings.get("db_path"), DATA_DIR)

    def create(self, label: str = "") -> Path | None:
        """Skapar en ZIP-backup. Returnerar sökvägen, eller None vid fel."""
        try:
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            name = f"backup_{ts}" + (f"_{label}" if label else "")
            arc = self._backup_dir() / name
            result = shutil.make_archive(
                str(arc), "zip", str(self._db_dir())
            )
            log.info("Backup skapad: %s", result)
            self._prune()
            return Path(result)
        except Exception as exc:
            log.error("Backup misslyckades: %s", exc)
            return None

    def _prune(self) -> None:
        """Behåller högst backup_keep antal backuper (äldst tas bort)."""
        keep = int(self._settings.get("backup_keep", 10))
        archives = sorted(self._backup_dir().glob("backup_*.zip"))
        while len(archives) > keep:
            old = archives.pop(0)
            old.unlink(missing_ok=True)
            log.debug("Rensade backup: %s", old.name)

    def archive_old(self, days: int | None = None) -> int:
        """
        Flyttar backuper äldre än *days* dagar (settings:
        archive_backups_days, standard 3) till egen mapp:
        <backup_dir>/Arkiv/.

        0 = avstängt. Returnerar antal flyttade filer.
        Fail-safe: kastar aldrig.
        """
        if days is None:
            try:
                days = int(self._settings.get("archive_backups_days", 3))
            except Exception:
                days = 3
        if days <= 0:
            return 0

        cutoff = datetime.datetime.now() - datetime.timedelta(days=days)
        archive_dir = self._backup_dir() / "Arkiv"
        moved = 0
        try:
            for bak in sorted(self._backup_dir().glob("backup_*.zip")):
                try:
                    mtime = datetime.datetime.fromtimestamp(
                        bak.stat().st_mtime
                    )
                except OSError:
                    continue
                if mtime < cutoff:
                    archive_dir.mkdir(parents=True, exist_ok=True)
                    bak.rename(archive_dir / bak.name)
                    moved += 1
        except Exception as exc:
            log.warning("archive_old (backuper): %s", exc)
        if moved:
            log.info(
                "Arkiverade %d gamla backuper till %s", moved, archive_dir
            )
        return moved

    def list_backups(self) -> list[Path]:
        """Alla backuper, nyast först."""
        return sorted(
            self._backup_dir().glob("backup_*.zip"), reverse=True
        )

    def restore(
        self, archive: Path, target: Path | None = None
    ) -> bool:
        """
        Återställer en backup (Zip Slip-säker).

        Varje arkivmedlems sökväg verifieras mot målmappen INNAN
        uppackning — poster som pekar utanför blockeras.
        """
        import zipfile

        try:
            dst = (target or self._db_dir()).resolve()
            base = str(dst)
            with zipfile.ZipFile(str(archive)) as zf:
                for member in zf.namelist():
                    member_path = (dst / member).resolve()
                    inside = str(member_path) == base or str(
                        member_path
                    ).startswith(base + os.sep)
                    if not inside:
                        log.error(
                            "Restore BLOCKERAD (Zip Slip): %s", member
                        )
                        return False
                zf.extractall(dst)
            log.info("Restore klar: %s → %s", archive, dst)
            return True
        except Exception as exc:
            log.error("Restore misslyckades: %s", exc)
            return False


# ═════════════════════════════════════════════════════════════════════
#  PLUGIN LOADER
# ═════════════════════════════════════════════════════════════════════


class PluginLoader:
    """
    Laddar Python-plugins från plugins/.

    • Hoppar över filer som börjar med '_' eller slutar '_helpers.py'
      (hjälpmoduler registreras inte som egna plugins).
    • Ett plugin som kraschar stoppar aldrig de andra (fail-safe).
    • 3-STRIKES-RECOVERY (idén från PDF reader Pro SPEC v2.1, punkt 2.7):
      varje plugin har en kraschräknare i settings.json (plugin_strikes).
      När samma plugin kraschar 3 gånger avaktiveras det permanent
      (disabled_plugins) tills användaren återställer det via
      Inställningar-fliken. Vid lyckad laddning nollställs räknaren.
    """

    #: Antal raka krascher innan ett plugin avaktiveras.
    MAX_STRIKES: int = 3

    def __init__(
        self,
        plugin_dir: Path = PLUGIN_DIR,
        settings: "SettingsManager | None" = None,
    ) -> None:
        self._dir = plugin_dir
        self._settings = settings
        self._modules: list = []
        _ensure_dir(plugin_dir)

    # ── Strike-hantering ─────────────────────────────────────────────

    def _strikes(self) -> dict[str, int]:
        if self._settings is None:
            return {}
        try:
            data = self._settings.get("plugin_strikes", {})
            return {str(k): int(v) for k, v in (data or {}).items()}
        except Exception:
            return {}

    def _disabled(self) -> list[str]:
        if self._settings is None:
            return []
        try:
            return [str(x) for x in self._settings.get("disabled_plugins", []) or []]
        except Exception:
            return []

    def _bump_strike(self, name: str) -> int:
        """Ökar kraschräknaren. Avaktiverar vid MAX_STRIKES."""
        if self._settings is None:
            return 0
        strikes = self._strikes()
        strikes[name] = strikes.get(name, 0) + 1
        count = strikes[name]
        self._settings.set("plugin_strikes", strikes)
        if count >= self.MAX_STRIKES:
            disabled = self._disabled()
            if name not in disabled:
                disabled.append(name)
                self._settings.set("disabled_plugins", disabled)
            log.error(
                "PLUGIN_DISABLED: '%s' har kraschat %d gånger i rad "
                "→ avaktiverat tills det återställs via Inställningar",
                name, count,
            )
        return count

    def _clear_strike(self, name: str) -> None:
        """Nollställer kraschräknaren efter lyckad laddning."""
        if self._settings is None:
            return
        strikes = self._strikes()
        if name in strikes:
            strikes.pop(name)
            self._settings.set("plugin_strikes", strikes)

    def reenable_all(self) -> None:
        """Återställer alla avaktiverade plugins (nästa start försöker igen)."""
        if self._settings is not None:
            self._settings.set("plugin_strikes", {})
            self._settings.set("disabled_plugins", [])
        log.info("PLUGIN_REENABLE: alla avaktiverade plugins återställda")

    def status(self) -> dict[str, Any]:
        """Diagnostik: laddade plugins, strikes, avaktiverade."""
        return {
            "loaded": [getattr(m, "__name__", "?") for m in self._modules],
            "strikes": self._strikes(),
            "disabled": self._disabled(),
        }

    # ── Laddning ─────────────────────────────────────────────────────

    def load_all(self) -> list:
        self._modules = []
        if not self._dir.exists():
            return self._modules
        disabled = set(self._disabled())
        for f in sorted(self._dir.glob("*.py")):
            if f.name.startswith("_") or f.name.endswith("_helpers.py"):
                log.debug("PluginLoader hoppar över: %s", f.name)
                continue
            if f.stem in disabled:
                log.warning(
                    "PLUGIN_DISABLED: '%s' laddas inte (3-strikes, "
                    "återställ via Inställningar)", f.stem,
                )
                continue
            self._load_one(f)
        log.info(
            "PluginLoader: %d plugin(s) från %s",
            len(self._modules),
            self._dir,
        )
        return self._modules

    def _load_one(self, path: Path) -> None:
        try:
            spec = importlib.util.spec_from_file_location(path.stem, path)
            if spec is None or spec.loader is None:
                log.warning("Kan inte ladda plugin: %s", path.name)
                return
            module = importlib.util.module_from_spec(spec)
            # Registrera i sys.modules under sitt namn så att andra
            # moduler (main.py, självtest) kan importera/hitta DETTA
            # plugin via `import advanced_logger` utan dublett-laddning.
            sys.modules[path.stem] = module
            try:
                spec.loader.exec_module(module)  # type: ignore
            except Exception:
                # Halvladdad modul ska aldrig bli kvar i sys.modules
                if sys.modules.get(path.stem) is module:
                    sys.modules.pop(path.stem, None)
                raise
            self._modules.append(module)
            self._clear_strike(path.stem)
            log.info("Plugin laddad: %s", path.name)
        except Exception as exc:
            count = self._bump_strike(path.stem)
            log.error(
                "Plugin load error (%s) — strike %d/%d: %s",
                path.name, count, self.MAX_STRIKES, exc,
            )

    def register_all(self, app: "FakturaApp") -> None:
        """Fas 1: register(app) för alla plugins."""
        for m in self._modules:
            if hasattr(m, "register"):
                try:
                    m.register(app)
                    log.info(
                        "Plugin registrerat (fas 1): %s",
                        getattr(m, "__name__", "?"),
                    )
                except Exception as exc:
                    log.error(
                        "Plugin register error (%s): %s",
                        getattr(m, "__name__", "?"),
                        exc,
                    )

    def register_ui_all(self, main_window: Any) -> None:
        """Fas 2: register_ui(main_window) för alla plugins."""
        for m in self._modules:
            if hasattr(m, "register_ui"):
                try:
                    m.register_ui(main_window)
                    log.info(
                        "Plugin UI registrerat (fas 2): %s",
                        getattr(m, "__name__", "?"),
                    )
                except Exception as exc:
                    log.error(
                        "Plugin register_ui error (%s): %s",
                        getattr(m, "__name__", "?"),
                        exc,
                    )

    @property
    def modules(self) -> list:
        return list(self._modules)


# ═════════════════════════════════════════════════════════════════════
#  STAGETIMER — init-mätning (idén från PDF reader Pro SPEC v2.1 §2.10)
# ═════════════════════════════════════════════════════════════════════


class StageTimer:
    """
    Mäter och loggar hur lång tid varje initieringsfas tar.

    Användning:
        t = StageTimer("settings")
        ... arbete ...
        t.stop()          → loggar INIT_STAGE settings klar på N.N ms
    """

    def __init__(self, stage: str) -> None:
        self.stage = stage
        self._t0 = time.perf_counter()

    def stop(self) -> float:
        ms = (time.perf_counter() - self._t0) * 1000.0
        log.info("INIT_STAGE %s klar på %.1f ms", self.stage, ms)
        return ms


# ═════════════════════════════════════════════════════════════════════
#  FREEZEWATCHDOG — GUI-frysningsvakt (idén från PDF reader Pro §2.9)
# ═════════════════════════════════════════════════════════════════════


class FreezeWatchdog:
    """
    Varnar om GUI-händelseslingan fryser.

    GUI-tråden anropar beat() via en QTimer (var 5:e sekund). En egen
    daemon-tråd kontrollerar att beat fortsätter komma. Om GUI-tråden
    hängt sig (oändlig loop, blockerande I/O på UI-tråden) uteblir
    beat → GUI_FREEZE loggas med tystnadens längd. När beat kommer
    tillbaka loggas GUI_RECOVER automatiskt.

    Vakten AVSLUTAR aldrig programmet — den ger bara spårbarhet i
    loggen (en AI/utvecklare kan se exakt när och hur länge det frös).
    """

    def __init__(self, interval: float = 5.0, limit: float = 30.0) -> None:
        self._interval = float(interval)
        self._limit = float(limit)
        self._last_beat = time.monotonic()
        self._running = False
        self._reported = False
        self._thread: threading.Thread | None = None

    def beat(self) -> None:
        """Hjärtat slag — anropas från GUI-trådens QTimer."""
        self._last_beat = time.monotonic()
        if self._reported:
            self._reported = False
            log.info("GUI_RECOVER: händelseslingan svarar igen")

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._last_beat = time.monotonic()
        self._thread = threading.Thread(
            target=self._run, name="FreezeWatchdog", daemon=True
        )
        self._thread.start()
        log.debug(
            "FreezeWatchdog startad (kontroll var %.0f s, gräns %.0f s)",
            self._interval, self._limit,
        )

    def stop(self) -> None:
        self._running = False

    def _run(self) -> None:
        while self._running:
            time.sleep(self._interval)
            if not self._running:
                break
            silent = time.monotonic() - self._last_beat
            if silent >= self._limit and not self._reported:
                self._reported = True
                log.warning(
                    "GUI_FREEZE: händelseslingan har inte svarat på "
                    "%.0f s (gräns %.0f s) — möjlig frysning",
                    silent, self._limit,
                )


# ═════════════════════════════════════════════════════════════════════
#  SHORTCUT MANAGER — konfigurerbara kortkommandon i shortcuts.json
#  (idén från PDF reader Pro SPEC v2.1, punkt 2.7)
# ═════════════════════════════════════════════════════════════════════

#: Standardkortkommandon + svenska etiketter för Inställningar-fliken.
DEFAULT_SHORTCUTS: dict[str, str] = {
    "ny_leverantor":  "Ctrl+L",
    "ny_faktura":     "Ctrl+N",
    "skapa_backup":   "Ctrl+B",
    "exportera_pdf":  "Ctrl+E",
    "uppdatera":      "F5",
    "avsluta":        "Ctrl+Q",
    "tab_dashboard":  "Ctrl+1",
    "tab_fakturor":   "Ctrl+2",
    "tab_historik":   "Ctrl+3",
    "tab_leverantorer": "Ctrl+4",
    "tab_import":     "Ctrl+5",
    "tab_logg":       "Ctrl+6",
    "tab_installningar": "Ctrl+7",
}

SHORTCUT_LABELS: dict[str, str] = {
    "ny_leverantor":    "Ny leverantör",
    "ny_faktura":       "Ny faktura",
    "skapa_backup":     "Skapa backup",
    "exportera_pdf":    "Exportera alla aktiva till PDF",
    "uppdatera":        "Uppdatera alla vyer",
    "avsluta":          "Avsluta programmet helt",
    "tab_dashboard":    "Hoppa till Dashboard",
    "tab_fakturor":     "Hoppa till Fakturor",
    "tab_historik":     "Hoppa till Historik",
    "tab_leverantorer": "Hoppa till Leverantörer",
    "tab_import":       "Hoppa till Import",
    "tab_logg":         "Hoppa till Logg",
    "tab_installningar": "Hoppa till Inställningar",
}


class ShortcutManager:
    """
    Konfigurerbara kortkommandon lagrade i shortcuts.json (appmappen).

    • get(action)    → aktuell sekvens (standard om ej ändrad)
    • set(action, s) → ändrar + sparar atomärt
    • reset_all()    → återställer alla till standard
    Ogiltiga/tomma sekvenser ignoreras alltid (fail-safe).
    """

    def __init__(self, path: Path | None = None) -> None:
        self._path: Path = Path(path) if path else BASE_DIR / "shortcuts.json"
        self._data: dict[str, str] = dict(DEFAULT_SHORTCUTS)
        self._load()

    def _load(self) -> None:
        stored = _load_json(self._path, {})
        if isinstance(stored, dict):
            for key, value in stored.items():
                if key in DEFAULT_SHORTCUTS and isinstance(value, str):
                    if value.strip():
                        self._data[key] = value
                    else:
                        # Tom sträng = "ingen tangent" — tillåtet val
                        self._data[key] = ""

    def get(self, action: str) -> str:
        return self._data.get(action, DEFAULT_SHORTCUTS.get(action, ""))

    def set(self, action: str, sequence: str) -> None:
        if action not in DEFAULT_SHORTCUTS:
            log.warning("ShortcutManager: okänd åtgärd '%s'", action)
            return
        self._data[action] = str(sequence or "")
        self._save()
        log.info(
            "SHORTCUT_SET: %s → '%s'", action, self._data[action] or "(ingen)"
        )

    def reset_all(self) -> None:
        self._data = dict(DEFAULT_SHORTCUTS)
        self._save()
        log.info("SHORTCUT_RESET: alla kortkommandon återställda")

    def all(self) -> dict[str, str]:
        return dict(self._data)

    def _save(self) -> bool:
        return _save_json(self._path, self._data)


# ═════════════════════════════════════════════════════════════════════
#  DIAGNOSTIK — "Kopiera diagnostik" (idén från PDF reader Pro §2.3)
# ═════════════════════════════════════════════════════════════════════


def collect_diagnostics(app_core: Any) -> str:
    """
    Samlar ALL relevant diagnostik till en text som kan kopieras till
    urklipp och klistras in i en felrapport/AI-chatt.

    Innehåll: versioner, plattform, tema, sökvägar + status,
    dataantal, plugin-hälsa, inställningar och de senaste loggraderna.
    """
    lines: list[str] = []
    add = lines.append

    add(f"{APP_NAME} — DIAGNOSTIK")
    add(f"Genererad : {_now_iso()}")
    add(f"Copyright : {COPYRIGHT}")
    add(f"Version   : {APP_VERSION}")
    add(f"Plattform : {CURRENT_PLATFORM} ({platform.platform()})")
    add(f"Python    : {sys.version.split()[0]} ({sys.executable})")

    try:
        import PySide6

        add(f"PySide6   : {getattr(PySide6, '__version__', '?')}")
    except Exception:
        add("PySide6   : ej installerad")

    # ── Sökvägar & status ────────────────────────────────────────────
    add("")
    add("── Sökvägar ──")
    add(f"Appmapp   : {BASE_DIR}")
    try:
        usage = shutil.disk_usage(str(BASE_DIR))
        add(f"Disk ledigt: {usage.free / (1024 ** 3):.1f} GB")
    except OSError:
        pass

    settings: SettingsManager | None = getattr(app_core, "settings", None)
    if settings is not None:
        for key in ("db_path", "backup_path", "export_path"):
            p = confine_to_app(settings.get(key), BASE_DIR)
            inside = "inne" if _is_inside(p, BASE_DIR) else "UTANFÖR"
            add(f"{key:10}: {p}  ({'finns' if p.exists() else 'SAKNAS'}, {inside})")
        try:
            plan = settings.get_autostart_manager().plan()
            add(
                "Autostart : "
                f"cwd={plan['working_directory']}  "
                f"väntar={plan['waits_for_drive_seconds']}s  "
                f"startfil={plan['launcher']}"
            )
        except Exception:
            pass
        log_file = BASE_DIR / "logs" / "app.log"
        add(f"{'log_path':10}: {log_file}  "
            f"({'finns' if log_file.exists() else 'SAKNAS'})")

    # ── Data ─────────────────────────────────────────────────────────
    add("")
    add("── Data ──")
    try:
        add(f"Fakturor      : {app_core.invoices.count()}")
        add(f"Leverantörer  : {app_core.suppliers_store.count()}")
        add(f"Betalbatchar  : {app_core.payments_store.count()}")
        add(f"Ändringslogg  : {len(app_core.changelog.all())} rader")
    except Exception as exc:
        add(f"Data räknare  : fel — {exc}")

    # ── Bevakade mappar (varför en fil inte lästs in) ────────────
    add("")
    add("── Bevakade mappar ──")
    try:
        from ui.watch_folders import watch_diagnostic_lines

        wcfg_path = DATA_DIR / "watch_folders.json"
        wcfg: dict = {}
        if wcfg_path.is_file():
            loaded = _load_json(wcfg_path)
            if isinstance(loaded, dict):
                wcfg = loaded
        # Malldiagnosen per parkerad fil behöver registret och
        # mallarna (samma underlag som tolkningen).
        _suppliers: list = []
        try:
            _suppliers = list(app_core.get_suppliers() or [])
        except Exception:
            pass
        _templates: dict = {}
        try:
            import scan_import as _si

            _templates = _si.load_templates(
                DATA_DIR / "invoice_templates.json"
            )
        except Exception:
            pass
        for wline in watch_diagnostic_lines(
            wcfg, suppliers=_suppliers, templates=_templates
        ):
            add(wline)
    except Exception as exc:
        add(f"Bevakningsdiagnos: fel — {exc}")

    # ── Plugins (3-strikes-hälsa) ────────────────────────────────────
    add("")
    add("── Plugins ──")
    try:
        status = app_core.plugin_loader.status()
        add(f"Laddade     : {', '.join(status['loaded']) or '(inga)'}")
        if status["strikes"]:
            add(f"Strikes     : {status['strikes']}")
        if status["disabled"]:
            add(f"Avaktiverade: {', '.join(status['disabled'])}")
        else:
            add("Avaktiverade: (inga)")
    except Exception as exc:
        add(f"Pluginstatus: fel — {exc}")

    # ── Inställningar ────────────────────────────────────────────────
    add("")
    add("── Inställningar ──")
    if settings is not None:
        data = settings.all()
        # Skriv inte ut fönstergeometri-brus — bara meningsfulla nycklar
        for key in (
            "theme", "pdf_rounding", "startup", "start_minimized",
            "close_to_tray", "auto_backup", "backup_keep",
            "archive_backups_days", "archive_exports_days",
            "pycache_keep_days", "notify_due_days", "font_size",
            "schema_version", "log_trace", "clean_cache_on_exit",
        ):
            add(f"{key:20}: {data.get(key)}")
        add(f"hidden_tabs         : {data.get('hidden_tabs', [])}")
        add(f"company_name        : {data.get('company_name', '')!r}")

    # ── Autostart ────────────────────────────────────────────────────
    add("")
    add("── Autostart ──")
    try:
        mgr = settings.get_autostart_manager() if settings else None
        if mgr is not None:
            add(f"OS-registrerad: {mgr.is_enabled()}")
            add(f"Kommando      : {mgr.build_command()}")
    except Exception as exc:
        add(f"Autostart     : fel — {exc}")

    # ── Senaste loggrader ────────────────────────────────────────────
    add("")
    add("── Senaste 5 loggrader (logs/app.log) ──")
    log_file = BASE_DIR / "logs" / "app.log"
    try:
        if log_file.exists():
            tail = log_file.read_text(
                encoding="utf-8", errors="replace"
            ).splitlines()[-5:]
            for row in tail:
                add(row[:400])
        else:
            add("(loggen saknas)")
    except OSError as exc:
        add(f"(kunde inte läsa loggen: {exc})")

    return "\n".join(lines)


# ═════════════════════════════════════════════════════════════════════
#  FAKTURA APP — central singleton
# ═════════════════════════════════════════════════════════════════════


class FakturaApp:
    """
    Centralt applikationsobjekt — singleton.

    SESSION-BETALNINGSDATUM
    ───────────────────────
    • session_due_date (datetime.date | None) sätts av main.py via
      set_session_due_date() EN gång per programstart.
    • Lagras ALDRIG i JSON — nollställs automatiskt vid nästa start.
    • InvoicesView läser värdet som default-förfallodatum i dialogen.
    • Läs som sträng via session_due_date_str (YYYY-MM-DD).
    """

    _instance: "FakturaApp | None" = None

    def __new__(cls) -> "FakturaApp":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self) -> None:
        if getattr(self, "_initialized", False):
            return
        self._initialized = True

        # Session-betalningsdatum: None = ej satt ännu
        # (InvoicesView faller tillbaka på idag).
        self.session_due_date: datetime.date | None = None

        _init_start = time.perf_counter()
        log.info(
            "%s v%s startar på %s …",
            APP_NAME,
            APP_VERSION,
            CURRENT_PLATFORM,
        )

        # ── Settings + autostart ─────────────────────────────────────────
        _t = StageTimer("settings")
        self.settings = SettingsManager(SETTINGS_FILE)
        self._apply_export_base()
        _t.stop()

        # ── Kortkommandon (shortcuts.json) ──────────────────────────────
        _t = StageTimer("genvagar")
        self.shortcuts = ShortcutManager()
        _t.stop()

        # ── Datalager ────────────────────────────────────────────────────
        _t = StageTimer("data")
        # Alltid <appmappen>/data. En tom data/suppliers.json ([])
        # är inte "vi har data" — ui/data och andra kopior slås ihop
        # in i data/ innan storen öppnas.
        db_path = DATA_DIR
        _ensure_dir(db_path)
        self.data_report = {}
        for fname, kind in (
            ("suppliers.json", "suppliers"),
            ("invoices.json", "invoices"),
            ("payments.json", "payments"),
        ):
            try:
                self.data_report[kind] = adopt_store_file(
                    BASE_DIR, fname, kind
                )
            except Exception as exc:
                log.error("DATA_LOAD %s: %s", fname, exc)

        self.changelog = ChangeLog(db_path / "changelog.json")
        self.invoices_store = DataStore(
            "invoices", db_path, INVOICE_SCHEMA, self.changelog
        )
        self.suppliers_store = DataStore(
            "suppliers", db_path, SUPPLIER_SCHEMA, self.changelog
        )
        self.payments_store = DataStore(
            "payments", db_path, PAYMENT_SCHEMA, self.changelog
        )
        _t.stop()

        # ── Motorer ──────────────────────────────────────────────────────
        self.invoices_archive = SupplierArchiveStore(
            db_path / ARCHIVE_DIR_NAME, self.changelog
        )
        self.invoices = InvoiceEngine(
            self.invoices_store, self.invoices_archive
        )
        # (beskod 63) motorn når export_dir_chosen/supplier_paid_dir —
        # utan detta kastade _sort_paid_original AttributeError och
        # originalen flyttades aldrig (varken vid markering eller svep).
        self.invoices.bind_app(self)
        # (beskod 71) DAGLIG STATUSBACKUP per leverantör: en .jsonl
        # per leverantör i <data>/status_backup/ — fylls PÅ (aldrig
        # nya filer), högst en rad per dygn och bara vid förändring
        # (bet/obetald m.m.). Kört även vid start → fångar upp
        # ändringar sedan senaste körningen.
        self.status_backup = None
        try:
            import importlib as _imp

            _sb = _imp.import_module("plugins.status_backup")
            self.status_backup = _sb.StatusBackupManager(db_path)
            self.invoices_store.on_change(self._status_backup_hook)
            self.status_backup.check(self)
        except Exception as exc:
            log.warning("status_backup init: %s", exc)
            self.status_backup = None
        # Engångsflytt: befintliga exporterade/betalda ur
        # huvudfilen till en JSON per leverantör i data/betalda/.
        try:
            self._migrate_invoice_archive()
        except Exception as exc:
            log.warning("ARKIV-migrering: %s", exc)
        self.payments = PaymentEngine(self.payments_store, self.invoices)

        # ── Backup + plugins (3-strikes-recovery) ───────────────────────
        _t = StageTimer("plugins")
        self.backup = BackupManager(self.settings)
        self.plugin_loader = PluginLoader(PLUGIN_DIR, self.settings)
        self.plugin_loader.load_all()
        self.plugin_loader.register_all(self)
        _t.stop()

        # ── Auto-backup vid start ────────────────────────────────────────
        if self.settings.get("auto_backup", True):
            self.backup.create()

        # ── Exportmapp + auto-arkivering av gamla exporter ─────────────
        # Alltid <appmappen>/exports — aldrig en sökväg utanför.
        _ensure_dir(safe_app_root("exports"))
        self._archive_old_exports()

        # ── Självreparera settings: alla sökvägar inom appmappen ──────
        try:
            self._normalize_settings_paths()
        except Exception as exc:
            log.warning("Normalisering av settings-sökvägar: %s", exc)

        # ── Arkivera gamla backuper (3 d) + städa __pycache__ (3 d) ──
        _t = StageTimer("hushall")
        try:
            self.backup.archive_old()
        except Exception as exc:
            log.warning("Backup-arkivering: %s", exc)
        try:
            cleanup_pycache(
                BASE_DIR,
                int(self.settings.get("pycache_keep_days", 3)),
            )
        except Exception as exc:
            log.warning("pycache-städning: %s", exc)
        # SMARTFILTER-dygnsrensning: automatiskt 1 gång/dygn
        # (cachefiler äldre än 1 dygn; se maybe_daily_cache_clean).
        try:
            self.maybe_daily_cache_clean()
        except Exception as exc:
            log.warning("dygnsrensning av cache: %s", exc)
        # Legacy-loggar från äldre versioner: root-startup-loggen flyttas
        # till logs/ och gamla splittrade loggar städas bort.
        try:
            clean_legacy_logs()
        except Exception as exc:
            log.warning("legacy-loggrensning: %s", exc)
        _t.stop()

        self.init_ms = (time.perf_counter() - _init_start) * 1000.0
        log.info(
            "INIT_DONE: %s redo på %.0f ms (data=%s, plugins=%d, "
            "autostart=%s)",
            APP_NAME,
            self.init_ms,
            db_path,
            len(self.plugin_loader.modules),
            self.settings.autostart,
        )

    def register_plugins_ui(self, main_window: Any) -> None:
        """Fas 2 för alla plugins — anropas av main.py."""
        self.plugin_loader.register_ui_all(main_window)

    def reenable_plugins(self) -> None:
        """Återställer alla 3-strikes-avaktiverade plugins."""
        self.plugin_loader.reenable_all()

    def diagnostics(self) -> str:
        """Komplett diagnostiktext (för 'Kopiera diagnostik'-knappen)."""
        return collect_diagnostics(self)

    def clean_caches_on_exit(self) -> dict[str, Any]:
        """
        SMART CACHE-RENSARE vid avslut (settings: clean_cache_on_exit).

        Tömmer __pycache__/*.pyc/tmp-lämmar så att appmappen hålls ren
        mellan sessionerna. Data, settings, loggar och backuper röras
        aldrig. Returnerar statistik (tom dict om avstängt).
        """
        try:
            enabled = bool(self.settings.get("clean_cache_on_exit", True))
        except Exception:
            enabled = True
        if not enabled:
            log.debug("CACHE_CLEAN: avstängt i settings, hoppar över")
            return {}
        try:
            return clean_caches(BASE_DIR)
        except Exception as exc:
            log.warning("clean_caches_on_exit: %s", exc)
            return {}

    def clean_caches_now(self, mode: str = "old") -> dict[str, Any]:
        """
        Manuell SMARTFILTER-rensning (Inställningar-menyn).

        mode="old": rensa bara cachefiler ÄLDRE än 1 dygn (det
            smartfiltret tar hand om även i dygnsautomatiken).
        mode="all": rensa ALL cache nu (som avslutrensningen).
        Rör aldrig data, settings, loggar eller backuper.
        Returnerar statistik — tom dict vid okänt läge.
        """
        try:
            if mode == "all":
                return clean_caches(BASE_DIR)
            if mode == "old":
                return clean_caches_smart(BASE_DIR, days=1)
        except Exception as exc:
            log.warning("clean_caches_now(%s): %s", mode, exc)
        return {}

    def maybe_daily_cache_clean(self) -> dict[str, Any] | None:
        """
        Automatisk SMARTFILTER-rensning EN gång per dygn.

        Körs vid första starten på dagen (stämpeln
        cache_last_daily_clean sparas först NÄR rensningen
        genomförts, så ett misslyckande förbrukar inte dagens
        rensning). Rensar bara cachefiler äldre än 1 dygn —
        samma smartfilter som det manuella valet.
        Returnerar statistiken, eller None om dagens rensning
        redan är gjord.
        """
        try:
            last = str(
                self.settings.get("cache_last_daily_clean", "") or ""
            )
            try:
                last_dt = datetime.datetime.fromisoformat(last)
            except Exception:
                last_dt = None
            now = datetime.datetime.now()
            if last_dt is not None and (
                now - last_dt
            ) < datetime.timedelta(hours=24):
                return None
            stats = clean_caches_smart(BASE_DIR, days=1)
            self.settings.set(
                "cache_last_daily_clean", now.isoformat()
            )
            log.info(
                "CACHE_DAILY_CLEAN: dygnsrensning gjord "
                "(%d __pycache__, %d pyc, %d tmp)",
                stats["pycache_mappar"],
                stats["pyc_filer"],
                stats["tmp_filer"],
            )
            return stats
        except Exception as exc:
            log.warning("maybe_daily_cache_clean: %s", exc)
            return None

    # ── Session-betalningsdatum API ──────────────────────────────────────

    def set_session_due_date(
        self, value: datetime.date | str | None
    ) -> None:
        """
        Sätter session-betalningsdatum för denna körning.

        Accepterar:
            • datetime.date     → används direkt
            • str (YYYY-MM-DD)  → parsas till datetime.date
            • None              → nollställer

        Sparar ALDRIG i JSON. Nollställs automatiskt vid nästa start.
        """
        if value is None:
            self.session_due_date = None
            log.info("session_due_date: nollställd")
            return
        if isinstance(value, datetime.datetime):
            value = value.date()
        if isinstance(value, datetime.date):
            self.session_due_date = value
            log.info("session_due_date: %s", value)
            return
        if isinstance(value, str):
            parsed = InvoiceEngine.parse_due_date(value)
            if parsed:
                self.session_due_date = parsed
                log.info("session_due_date (parsad): %s", parsed)
            else:
                log.warning(
                    "set_session_due_date: kunde inte parsa '%s'", value
                )
            return
        log.warning("set_session_due_date: okänd typ %s", type(value))

    @property
    def session_due_date_str(self) -> str:
        """session_due_date som YYYY-MM-DD ('' om ej satt)."""
        return InvoiceEngine.format_session_due_date(self.session_due_date)

    @property
    def has_session_due_date(self) -> bool:
        """True om session_due_date är satt."""
        return self.session_due_date is not None

    # ── Fakturor ─────────────────────────────────────────────────────────

    def add_invoice(self, data: dict) -> dict:
        return self.invoices.add(data)

    def update_invoice(self, record_id: str, data: dict) -> dict | None:
        return self.invoices.update(record_id, data)

    def sort_matched_original(
        self, rid: str, rec: dict, *, archived: bool = False,
    ) -> None:
        """(beskod 65/68) Publik ingång: årsarkivera en MATCHAD
        fakturas original i importmappen (<leverantörens
        importmapp>/<år>/; utan egen mapp stannar den löst,
        beskod 68). Anropas direkt
        vid registrering/matchning (SCAN_CREATE) och av svepet; vid
        klarmarkering via _sort_paid_original. Motorn har logiken
        (import-folder-lookup + export-skydd via bind_app)."""
        try:
            self.invoices._sort_paid_original(rid, rec, archived=archived)
        except Exception as exc:
            log.warning("sort_matched_original %s: %s", rid, exc)

    def _sort_paid_original(
        self, rid: str, rec: dict, *, archived: bool = False,
    ) -> None:
        """(beskod 63/65) Delegat: svepet (ui.scan_import_view)
        anropar app._sort_paid_original — samma mål som
        sort_matched_original (importårarkivet)."""
        self.sort_matched_original(rid, rec, archived=archived)

    def relocate_invoice_attachment(
        self, record_id: str, new_path: str,
    ) -> bool:
        """Uppdaterar bilagevägen för en faktura i huvudfilen ELLER
        arkivet (besked 27: självhelning före export). Retunerar
        True när någon post uppdaterades med den nya vägen."""
        data = {"attachment": str(new_path or "")}
        if self.invoices.update(record_id, data):
            return True
        if self._archive.get(record_id) is not None:
            return bool(self._archive.update(record_id, data))
        return False

    def delete_invoice(self, record_id: str) -> bool:
        return self.invoices.delete(record_id)

    def get_invoices(self) -> list[dict]:
        return self.invoices.all()

    def get_archived_invoices(self) -> list[dict]:
        """Betalda/exporterade ur leverantörsfilerna i
        data/betalda/ — underlaget för Historik-fliken."""
        return self.invoices.archived_records()

    def get_active_invoices(self) -> list[dict]:
        """Bara huvudfilen (det som ännu inte exporterats) —
        Fakturor-flikens register."""
        return self.invoices.main_records()

    def _migrate_invoice_archive(self) -> None:
        """Engångsflytt av befintliga Arkiverad/Betald-poster ur
        huvudfilen till data/betalda/<leverantör>.json. Backup av
        huvudfilen sparas först (invoices.json.bak-arkivflytt);
        arkivfilerna följer sedan med i den vanliga ZIP-backupen.
        Idempotent: finns inget att flytta händer ingenting."""
        main = [
            r for r in self.invoices_store.all()
            if r.get("status") in ARCHIVE_STATUSES
        ]
        if not main:
            return
        try:
            shutil.copy2(
                self.invoices_store.file,
                self.invoices_store.file.with_name(
                    "invoices.json.bak-arkivflytt"
                ),
            )
        except Exception as exc:
            log.warning("ARKIV backup före flytt: %s", exc)
        moved = 0
        for rec in main:
            try:
                self.invoices_archive.move_in(dict(rec))
                self.invoices_store.delete(str(rec.get("id", "")))
                moved += 1
            except Exception as exc:
                log.warning("ARKIV flytt %s: %s", rec.get("id"), exc)
        if moved:
            log.info(
                "ARKIV: %d befintliga betalda/exporterade flyttade "
                "till leverantörsfiler i data/betalda/",
                moved,
            )

    def get_invoice(self, record_id: str) -> dict | None:
        return self.invoices.get(record_id)

    def search_invoices(self, query: str) -> list[dict]:
        return self.invoices.search(query)

    # ── Leverantörer ─────────────────────────────────────────────────────

    def add_supplier(self, data: dict) -> dict:
        return self.suppliers_store.add(data)

    def update_supplier(self, record_id: str, data: dict) -> dict | None:
        return self.suppliers_store.update(record_id, data)

    def delete_supplier(self, record_id: str) -> bool:
        return self.suppliers_store.delete(record_id)

    def get_suppliers(self) -> list[dict]:
        return self.suppliers_store.all()

    def rescan_data(self) -> str:
        """
        Läser om data/ från disk och slår ihop kopior (ui/data m.fl.).

        Anropas av Uppdatera och när filen ändras utanför appen
        (t.ex. sparad i Notepad++).
        """
        parts: list[str] = []
        for fname, kind, store_name in (
            ("suppliers.json", "suppliers", "suppliers_store"),
            ("invoices.json", "invoices", "invoices_store"),
            ("payments.json", "payments", "payments_store"),
        ):
            try:
                report = adopt_store_file(BASE_DIR, fname, kind)
                self.data_report[kind] = report
                store = getattr(self, store_name, None)
                if store is not None:
                    store.reload()
                parts.append(f"{kind} {report.get('count', 0)}")
            except Exception as exc:
                log.error("rescan_data %s: %s", fname, exc)
                parts.append(f"{kind} fel")
        try:
            self.invoices_archive.reload()
            parts.append(f"arkiv {self.invoices_archive.count()}")
        except Exception as exc:
            log.error("rescan_data arkiv: %s", exc)
        summary = "Läste om data/: " + ", ".join(parts)
        log.info("DATA_RESCAN: %s", summary)
        return summary

    def data_load_summary(self) -> str:
        """Kort text till statusfältet: var leverantörerna lästes ifrån."""
        report = getattr(self, "data_report", {}) or {}
        sup = report.get("suppliers") or {}
        count = sup.get("count", 0)
        sources = sup.get("sources") or []
        if not sources:
            return (
                f"Leverantörer: {count} — data/suppliers.json är tom. "
                "Spara filen och tryck Uppdatera."
            )
        where = ", ".join(f"{p} ({n})" for p, n in sources)
        return f"Leverantörer: {count} från {where}"

    def get_supplier(self, record_id: str) -> dict | None:
        return self.suppliers_store.get(record_id)

    def search_suppliers(self, query: str) -> list[dict]:
        return self.suppliers_store.search(
            query, ["name", "org_number", "email", "phone"]
        )

    # ── Betalningar ──────────────────────────────────────────────────────

    def create_payment_batch(
        self,
        invoice_ids: list[str],
        payment_date: str = "",
        note: str = "",
    ) -> dict:
        return self.payments.create_batch(invoice_ids, payment_date, note)

    def get_payments(self) -> list[dict]:
        return self.payments.all()

    def get_payment(self, batch_id: str) -> dict | None:
        return self.payments.get(batch_id)

    # ── Dashboard ────────────────────────────────────────────────────────

    def dashboard_data(self) -> dict[str, Any]:
        """Alla nyckeltal för dashboard-vyn i en dict."""
        overdue = self.invoices.overdue()
        paid = self.invoices_store.filter_by(status="Betald")
        active = self.invoices.active()
        archived = self.invoices.archived()

        return {
            # Belopp
            "total_invoices":      self.invoices.total_positive(),
            "total_credits":       self.invoices.total_negative(),
            "netto":               self.invoices.total_amount(),
            "att_betala":          self.invoices.att_betala(),
            "total_unpaid":        self.invoices.total_unpaid(),
            "total_overdue":       self.invoices.total_overdue(),
            # Antal
            "count":               self.invoices.count(),
            "count_active":        len(active),
            "count_archived":      len(archived),
            "count_invoices":      len(self.invoices.invoices_only()),
            "count_credits":       len(self.invoices.credits_only()),
            "count_unpaid":        len(self.invoices.unpaid()),
            "count_overdue":       len(overdue),
            "count_paid":          len(paid),
            "count_by_status":     self.invoices.count_by_status(),
            "count_by_type":       self.invoices.count_by_type(),
            # Förfallna / kommande
            "due_today":           self.invoices.due_today(),
            "due_this_week":       self.invoices.due_this_week(),
            "due_this_month":      self.invoices.due_this_month(),
            "overdue_invoices":    overdue,
            # Senast registrerade (nyast först)
            "recent_invoices":     sorted(
                self.invoices.all(),
                key=lambda r: r.get("created_at", ""),
                reverse=True,
            )[:10],
            # Sammanställningar
            "summary_by_supplier": self.invoices.summary_by_supplier(),
            "summary_by_month":    self.invoices.summary_by_month(),
            # Session
            "session_due_date":    self.session_due_date_str,
            "platform":            CURRENT_PLATFORM,
            "generated_at":        _now_iso(),
        }

    # ── Settings ─────────────────────────────────────────────────────────

    def get_setting(self, key: str, default: Any = None) -> Any:
        return self.settings.get(key, default)

    def set_setting(self, key: str, value: Any) -> None:
        self.settings.set(key, value)
        if key == "export_path":
            # (beskod 57) ny mapp → cacherna måste om
            self._export_dir_cache = None
            self._export_dir_ready = False
            self._export_fail_until = 0.0
            self._supplier_dir_cache = {}
            self._apply_export_base()

    # ── Exportmapp (beskod 55/56 — valbar i Inställningar) ──────────

    def export_dir_chosen(self) -> bool:
        """(beskod 58) True först när användaren valt exportmapp i
        Inställningar — förrän dess flyttas INGET (betalda +
        dubbletter stannar där de ligger)."""
        return export_path_chosen(self.settings.get("export_path", ""))

    def supplier_paid_dir(self, supplier_name: str) -> str:
        """(beskod 58/59) Leverantörens mapp i VALD exportmapp:
        <exportmappen>/<leverantör> — betalda årarkiveras i
        <leverantör>/<år>/ och dubbletter hamnar i
        <leverantör>/dublett/ under den. "" när ingen exportmapp
        är vald (beskod 58) eller mappen inte kan skapas —
        uppringaren faller isåfall tillbaka till bevakad rot.
        Cachad per leverantör (beskod 57): mkdir EN gång."""
        if not self.export_dir_chosen():
            return ""
        supplier_name = str(supplier_name or "").strip()
        cache = getattr(self, "_supplier_dir_cache", None)
        if cache is None:
            cache = self._supplier_dir_cache = {}
        if supplier_name in cache:
            return cache[supplier_name]
        try:
            folder = (
                _supplier_folder(supplier_name)
                if _supplier_folder is not None
                else "Okänd leverantör"
            )
            d = self.export_dir() / folder
            d.mkdir(parents=True, exist_ok=True)
            cache[supplier_name] = str(d)
            return cache[supplier_name]
        except OSError as exc:
            log.warning("Exportmapp/<leverantör>: %s", exc)
            return ""

    def supplier_for_file(self, path) -> str:
        """(beskod 59) Leverantören för en registrerad bilaga (för
        per-leverantör-routing av gamla filer). "" om ej hittad."""
        target = str(path or "").strip().casefold()
        if not target:
            return ""
        for engine in (self.invoices, self._archive):
            all_fn = getattr(engine, "all", None)
            if not callable(all_fn):
                continue
            try:
                records = all_fn()
            except Exception:
                continue
            for rec in records or ():
                att = str(
                    (rec or {}).get("attachment", "") or ""
                ).strip()
                if att.casefold() == target:
                    return str(
                        (rec or {}).get("supplier", "") or ""
                    ).strip()
        return ""

    def export_dir(self) -> Path:
        """Exportmappen: settings["export_path"] (valfri mapp, t.ex.
        på USB-disken) eller <appmappen>/exports som standard.
        (beskod 57) CACHAD: mkdir sker EN gång per val — inte per
        fil — så ett långsamt/nerkoplat disk-jobb aldrig blockar
        svepet. Ogiltig/nerkopplad mapp → standard, med 60
        sekunders minne så att ett dött disk-jobb inte prickas
        om och om igen per fil."""
        value = str(
            self.settings.get("export_path", "") or ""
        ).strip()
        if value:
            p = Path(value)
            if not p.is_absolute():
                p = BASE_DIR / p
            if (
                getattr(self, "_export_dir_cache", None) is not None
                and str(getattr(self, "_export_dir_cache")) == str(p)
                and getattr(self, "_export_dir_ready", False)
            ):
                return self._export_dir_cache
            now = time.monotonic()
            if now < getattr(self, "_export_fail_until", 0.0):
                return confine_under("exports", None)
            try:
                p.mkdir(parents=True, exist_ok=True)
                self._export_dir_cache = p
                self._export_dir_ready = True
                self._export_fail_until = 0.0
                return p
            except OSError as exc:
                if now >= getattr(self, "_export_fail_until", 0.0):
                    log.warning(
                        "EXPORT_PATH oanvändbar (%s): %s → standard",
                        value, exc,
                    )
                self._export_fail_until = now + 60.0
        return confine_under("exports", None)

    # ── (beskod 64) Säkerhetsmarkör för vald exportmapp ─────────────

    def _export_choice_marker_path(self) -> Path:
        """Markörfilen: data/export_chosen.json (data/ bevaras av
        uppdateraren — valet överlever ALLTID en uppdatering)."""
        return DATA_DIR / "export_chosen.json"

    def _read_export_choice_marker(self) -> str:
        """Läser senast bekräftat val ur markörfilen. Tomt om den
        saknas/är ogiltig/innehåller ett icke-valt värde."""
        try:
            p = self._export_choice_marker_path()
            if p.is_file():
                raw = json.loads(
                    p.read_text(encoding="utf-8")
                )
                val = str(
                    (raw or {}).get("path", "") or ""
                ).strip()
                if export_path_chosen(val):
                    return val
        except Exception:
            pass
        return ""

    def _write_export_choice_marker(self, value: str) -> None:
        """Sparar vald exportmapp i markörfilen (idempotent). Körs
        vid varje bekräftat val/start — ALDRIG med ett icke-valt
        värde (markören nollställs bara av ett NYTT val)."""
        if not export_path_chosen(value):
            return
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            self._export_choice_marker_path().write_text(
                json.dumps(
                    {"path": str(value)}, ensure_ascii=False, indent=2
                )
                + "\n",
                encoding="utf-8",
            )
        except Exception as exc:
            log.warning("export_chosen marker: %s", exc)

    def _apply_export_base(self) -> None:
        """Synkar PDF-exportens basmapp (ui.invoices_helpers) med
        settings["export_path"] — beskod 56: valbar i Inställningar.
        (beskod 57) nollställer mapp-cacherna vid start/byte;
        (beskod 59) skannings-vägen hoppar över exportmappen (betalda
        original i <leverantör>/<år> ska aldrig skannas om).
        (beskod 64) SJÄLVHELNING: har settings.json tappat valet
        (gammal bygge som normaliserade sökvägen, korrupt fil som
        ersatts, manuell ruta) återställs valet från markörfilen i
        data/ — valet ändras ALDRIG av sig självt, bara av ett nytt
        val i Inställningar."""
        self._export_dir_cache = None
        self._export_dir_ready = False
        self._export_fail_until = 0.0
        self._supplier_dir_cache = {}
        if _set_export_base is None:
            return
        value = str(
            self.settings.get("export_path", "") or ""
        ).strip()
        chosen = export_path_chosen(value)
        if chosen:
            # (beskod 64) valet gäller — uppdatera säkerhetsmarkören
            self._write_export_choice_marker(value)
        else:
            saved = self._read_export_choice_marker()
            if saved:
                log.warning(
                    "EXPORTMAPP ÅTERSTÄLLD: settings.json tappade "
                    "valet → %s (markören i data/, beskod 64)", saved,
                )
                try:
                    self.settings.set("export_path", saved)
                    value = saved
                    chosen = True
                except Exception as exc:
                    log.warning(
                        "export_chosen återställning: %s", exc
                    )
        try:
            if chosen:
                _set_export_base(value)
            else:
                _set_export_base(None)
        except Exception as exc:
            log.warning("export_base %s: %s", value, exc)
        try:  # (beskod 59) skanningen hoppar över exportmappen
            try:
                from ui.watch_folders import (
                    set_scan_export_skip as _set_skip,
                )
            except ImportError:
                from watch_folders import (
                    set_scan_export_skip as _set_skip,
                )
            skip_dir = ""
            if chosen:
                try:
                    skip_dir = str(self.export_dir())
                except Exception:
                    skip_dir = ""
            _set_skip(skip_dir or None)
        except Exception as exc:
            log.warning("scan_export_skip: %s", exc)

    def get_all_settings(self) -> dict[str, Any]:
        return self.settings.all()

    # ── Changelog / Backup ───────────────────────────────────────────────

    def get_changelog(self) -> list[dict]:
        return self.changelog.all()

    def get_recent_changes(self, n: int = 50) -> list[dict]:
        return self.changelog.recent(n)

    def _status_backup_hook(self, *args) -> None:
        """(beskod 71) DataStore.on_change → daglig statusvakten.

        Kallas vid varje sparning av huvudfilen; vakten själv har
        dygns- och förändringsgrinden (fyller på EN rad per dygn och
        leverantör när status ändrats). Kastar aldrig."""
        try:
            if self.status_backup is not None:
                self.status_backup.check(self)
        except Exception as exc:
            log.warning("status_backup hook: %s", exc)

    def import_status_backup(self, folder: Path) -> dict:
        """(beskod 71) Importera statusbackup (vid ominstallation):
        applicera sparade bet/obetald-statusar på registren. Skapar
        aldrig nya poster — saknade rapporteras."""
        import importlib as _imp

        sb = _imp.import_module("plugins.status_backup")
        return sb.import_status_backup(self, Path(str(folder or "")))

    def status_backup_dir(self) -> Path:
        """Mappen med statusbackup-filerna (en fil per leverantör)."""
        try:
            if self.status_backup is not None:
                return Path(self.status_backup._dir)
        except Exception:
            pass
        return self._db_dir() / "status_backup"

    def create_backup(self, label: str = "") -> Path | None:
        return self.backup.create(label)

    def list_backups(self) -> list[Path]:
        return self.backup.list_backups()

    def restore_backup(self, archive: Path) -> bool:
        """Återställer backup och laddar om alla stores."""
        success = self.backup.restore(archive)
        if success:
            self.invoices_store.reload()
            self.suppliers_store.reload()
            self.payments_store.reload()
            log.info("Alla stores omladdade efter backup-restore")
        return success

    # ── Export ───────────────────────────────────────────────────────────

    def export_data(self, fmt: str = "json") -> str | None:
        """Exporterar all data till JSON i exportmappen."""
        if fmt != "json":
            return None
        data = {
            "invoices":    self.get_invoices(),
            "suppliers":   self.get_suppliers(),
            "payments":    self.get_payments(),
            "settings":    self.get_all_settings(),
            "exported_at": _now_iso(),
            "app_version": APP_VERSION,
            "platform":    CURRENT_PLATFORM,
        }
        export_dir = self.export_dir()  # (beskod 56) valbar mapp
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        path = confine_export_file(
            export_dir / "Data" / datetime.date.today().isoformat()
            / f"data_export_{ts}.json"
        )
        if _save_json(path, data):
            log.info("Data exporterad: %s", path)
            return str(path)
        return None

    # ── Auto-arkivering av gamla exporter ────────────────────────────────

    def archive_old_exports(self, days: int | None = None) -> int:
        """
        Flyttar exporterade PDF:er äldre än *days* dagar till
        exports/Arkiv/ (settings: archive_exports_days, standard 10).

        (beskod 62) Fakturalistor som ströar i en VALD exportmapp
        flyttas hem till appmappens exports direkt (relativ
        struktur bevaras). (beskod 60) ENDAST äkta exporterade
        fakturalistor (``fakturalista_*.pdf`` / ``-delNavN``)
        arkiveras —
        LEVERANTÖRSARKIVET (<leverantör>/<år>/ + <leverantör>/
        dublett/) är PERMANENT: originalen har gamla datum och får
        ALDRIG flyttas till gamla-exporter-Arkiv (rot-orsaken till
        att originalen följde inte med vid export). Klara-nivån
        (beskod 55) likaså permanent.

        0 = avstängt. Returnerar antal flyttade filer.
        """
        if days is None:
            days = int(self.settings.get("archive_exports_days", 10))
        if days <= 0:
            return 0

        export_dir = self.export_dir()  # (beskod 56) valbar mapp
        if not export_dir.exists():
            return 0

        # (beskod 62) appmappens EGEN exports — den genererade
        # fakturalista-PDF:en hör hemma där, aldrig i den valda
        # exportmappen (som enligt beskod 59 EXAKT är
        # <leverantör>/<år> + <leverantör>/dublett för originalen).
        try:
            from ui.invoices_helpers import get_app_export_base
            app_export = get_app_export_base()
        except Exception:
            app_export = confine_under("exports", None)
        chosen_is_app = (
            os.path.normcase(str(export_dir))
            == os.path.normcase(str(app_export))
        )

        archive_dir = export_dir / "Arkiv"
        cutoff = datetime.datetime.now() - datetime.timedelta(days=days)
        moved = 0
        try:
            for pdf in export_dir.rglob("*.pdf"):
                if "Arkiv" in pdf.parts:
                    continue
                # (beskod 55) Klara-arkivet (betalda original) är
                # permanent — flyttas aldrig till gamla-exporter-Arkiv.
                if "Klara" in pdf.parts:
                    continue
                parts_lower = [q.lower() for q in pdf.parts[:-1]]
                if "dublett" in parts_lower or "dubbletter" in parts_lower:
                    continue  # (beskod 59) dublett-arkiv — permanent
                # (beskod 60) endast ÄKTA exporter arkiveras: filnamnet
                # börjar alltid med "fakturalista_" (build_export_path +
                # "-delNavN"-chunkar). Leverantörernas original i
                # <leverantör>/<år>/ har andra namn + gamla datum.
                if not pdf.name.startswith("fakturalista_"):
                    continue
                if not chosen_is_app:
                    # (beskod 62) HEMFÖRSLASNING: en fakturalista som
                    # ströat i den valda exportmappen (regression
                    # beskod 56) flyttas hem till appmappens exports
                    # — relativ struktur (<lev>/<datum>/) bevaras,
                    # aldrig skriv över, shutil.move klarar skift
                    # mellan diskstationer (D: → C:).
                    rel = pdf.relative_to(export_dir)
                    dest = app_export / rel
                    counter = 2
                    while dest.exists():  # aldrig skriv över
                        dest = dest.with_name(
                            f"{dest.stem} ({counter}){dest.suffix}"
                        )
                        counter += 1
                    try:
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(pdf), str(dest))
                        moved += 1
                        log.info(
                            "Fakturalista flyttad hem: %s -> %s", pdf, dest
                        )
                    except OSError as exc:
                        log.warning(
                            "archive_old_exports hemförslasning: "
                            "%s -> %s: %s", pdf, dest, exc,
                        )
                    continue
                try:
                    mtime = datetime.datetime.fromtimestamp(
                        pdf.stat().st_mtime
                    )
                except OSError:
                    continue
                if mtime < cutoff:
                    archive_dir.mkdir(parents=True, exist_ok=True)
                    dest = archive_dir / pdf.name
                    counter = 2
                    while dest.exists():  # aldrig skriv över
                        dest = archive_dir / (
                            f"{pdf.stem} ({counter}){pdf.suffix}"
                        )
                        counter += 1
                    try:
                        pdf.rename(dest)
                        moved += 1
                    except OSError as exc:
                        log.warning(
                            "archive_old_exports: %s -> %s: %s",
                            pdf, dest, exc,
                        )
        except Exception as exc:
            log.warning("archive_old_exports: %s", exc)
        if moved:
            log.info(
                "Arkiverade %d gamla exporter till %s", moved, archive_dir
            )
        return moved

    def _archive_old_exports(self) -> None:
        """Auto-arkivering vid start (fel får aldrig stoppa starten)."""
        try:
            self.archive_old_exports()
        except Exception as exc:
            log.warning("Auto-arkivering av exporter: %s", exc)

    def _normalize_settings_paths(self) -> None:
        """
        ALLT ska köras inom appmappen, oavsett var mappen ligger.

        settings.json sparar RELATIVA namn (data, bak). En gammal
        absolut sökväg från en annan dator eller en annan USB-bokstav
        skrivs om. Då följer datan med mappen.

        (beskod 63) UNDANTAG: export_path är användarens VALDA
        exportmapp (beskod 58) — absolut sökväg sparas och åter-
        skrivs ALDRIG här (tidigare försvann valet vid omstart).
        """
        relative = {
            "db_path": "data",
            "backup_path": "bak",
            # (beskod 63) export_path RÖRS ALDRIG här: en vald
            # exportmapp (beskod 58, Inställningar → VÄLJ mapp) ska
            # sparas EXAKT som användaren valde den — även utanför
            # appmappen (t.ex. D:\Orginalfakturor). Tidigare skrevs
            # valet över till "exports" vid varje start — valet
            # försvann alltså i smyg vid omstart.
        }
        # Säkerställ att mapparna finns här, inte på den gamla platsen.
        confine_to_app(self.settings.get("db_path"), DATA_DIR)
        self.backup._backup_dir()
        safe_app_root("exports")
        updates: dict[str, str] = {}
        for key, rel in relative.items():
            if str(self.settings.get(key) or "") != rel:
                updates[key] = rel
        if updates:
            self.settings.update(updates)
            log.info(
                "SÖKVÄG_PORTABEL: %s (relativt appmappen, inte en fast disk)",
                ", ".join(f"{k}={v}" for k, v in updates.items()),
            )

    # ── App-info ─────────────────────────────────────────────────────────

    @staticmethod
    def app_info() -> dict[str, str]:
        return {
            "name":      APP_NAME,
            "version":   APP_VERSION,
            "copyright": COPYRIGHT,
            "platform":  CURRENT_PLATFORM,
            "python":    sys.version.split()[0],
        }


# ═════════════════════════════════════════════════════════════════════
#  SELF-TEST  (python app.py)
# ═════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    print("=" * 65)
    print(f"  {APP_NAME} v{APP_VERSION} — app.py självtest")
    print(f"  {COPYRIGHT}")
    print(f"  Platform : {CURRENT_PLATFORM}")
    print(f"  Python   : {sys.version.split()[0]}")
    print("=" * 65)

    fa = FakturaApp()

    # ── Session-betalningsdatum ────────────────────────────────────────
    print("\n  ── Session-betalningsdatum ──")
    print(f"  Initialt         : {fa.session_due_date}")
    print(f"  has_session_due  : {fa.has_session_due_date}")
    # Framtida datum: självtestet ska inte skriva "PASSERAT"-varningar
    # som ser ut som ett fel i loggen.
    _future = datetime.date.today() + datetime.timedelta(days=30)
    fa.set_session_due_date(_future.isoformat())
    print(f"  Efter set (str)  : {fa.session_due_date}")
    print(f"  Som sträng       : {fa.session_due_date_str}")
    fa.set_session_due_date(_future + datetime.timedelta(days=15))
    print(f"  Efter set (date) : {fa.session_due_date}")
    fa.set_session_due_date(None)
    print(f"  Efter nollst.    : {fa.session_due_date}")
    print(f"  has_session_due  : {fa.has_session_due_date}")

    # ── Autostart ──────────────────────────────────────────────────────
    mgr = fa.settings.get_autostart_manager()
    print("\n  ── Autostart ──")
    print(f"  Kommando         : {mgr.build_command()}")
    print(f"  Python-exe       : {mgr._python_exe}")
    print(f"  main.py          : {mgr._main_py}")
    print(f"  OS-registrerad   : {mgr.is_enabled()}")
    if CURRENT_PLATFORM == "windows":
        # Genvägen är huvudvägen. get_registered_command() räknar ut
        # kommandot när .lnk finns, det läser INTE genvägens innehåll.
        shortcut = mgr._startup_shortcut_path()
        print(f"  Autostart-genväg : {shortcut}")
        if shortcut.is_file():
            unchanged = mgr._shortcut_is_current()
            print(f"  Oförändrad       : {unchanged}")
            print(f"  Avsett kommando  : {mgr.build_command()}")
            if unchanged:
                print("  Status           : ✔ Oförändrad sedan appen skapade den")
            else:
                print("  Status           : – Genvägens innehåll ej bekräftat")
        else:
            current = mgr.get_registered_command()
            print(f"  Äldre Run-värde  : {current or '(ej registrerad)'}")
            if current and current == mgr.build_command():
                print("  Status           : ✔ Run-värdet stämmer")
            elif current:
                print("  Status           : ✘ Run-värdet pekar fel")
            else:
                print("  Status           : – Ej registrerad")

    # ── Datastatus ─────────────────────────────────────────────────────
    print("\n  ── Data ──")
    print(f"  Settings startup : {fa.settings.get('startup')}")
    print(f"  Autostart (OS)   : {fa.settings.autostart}")
    print(f"  Fakturor         : {fa.invoices.count()}")
    print(f"  Leverantörer     : {len(fa.get_suppliers())}")
    print(f"  Plugins          : {len(fa.plugin_loader.modules)}")

    print("\n✅  app.py självtest klart.")
