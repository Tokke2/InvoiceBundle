"""Avancerat dagligt loggsystem + omstart efter ALLA uppdateringar.

Användarkrav (besked 29) — kontrakt som ska hålla:

1. **Dagens logg = exakt 3 filer:** ``logs/app.log`` (JSONL-huvudlogg),
   ``logs/autostart.log`` och ``logs/felsamling.log`` (samlad fellogg
   med alla EJ åtgärdade fel).
2. **Gårdagens loggar arkiveras** vid dygnsskiftet till
   ``logs/archive/app-<datum>.jsonl`` / ``autostart-<datum>.log``,
   **7 dagar** retention, därefter raderade
   (``ARCHIVE_RETENTION_DAYS = 7`` + ``prune_archive_logs``).
3. **Åtgärdade fel lämnar felloggen automatiskt**
   (``resolve_stale_error_issues`` + ``auto_clean_resolved_errors`` →
   ``felsamling-atgardade.log``).
4. **Automatisk omstart + start efter ALLA uppdateringar:** den
   manuella dialogen gör tyst omstart efter lyckad installation
   (``_schedule_silent_restart`` → huvudfönstret startar om via
   ``schedule_restart``), den dagliga 00:00-uppdateringen samma
   (``schedule_restart(PROJECT_DIR, 3.0)``) — och omstarten startar
   alltid minimerat, fönsterlös (``--minimized``, pythonw,
   CREATE_NO_WINDOW).

Qt-fria text-lås + funktionstester av arkivrensningen.
"""

from __future__ import annotations

import datetime
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from plugins.log_archive import (  # noqa: E402
    prune_archive_logs,
)

UPD_DIALOG = PROJECT_DIR / "ui" / "update_dialog.py"
MAIN = PROJECT_DIR / "ui" / "main_window.py"
ALOG = PROJECT_DIR / "plugins" / "advanced_logger.py"
ECOL = PROJECT_DIR / "plugins" / "error_collect.py"
LARCH = PROJECT_DIR / "plugins" / "log_archive.py"


def _src(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ── 1. Dagens logg: exakt 3 filer ───────────────────────────────────


def test_daily_log_is_exactly_three_active_files():
    t = _src(ALOG)
    assert 'LOG_FILE: Path = LOG_DIR / "app.log"' in t
    ec = _src(ECOL)
    # autostart.log + felsamling.log är de andra två aktiva filerna
    assert "logs/autostart.log" in _src(PROJECT_DIR / "app.py")
    assert '"felsamling.log"' in ec or "felsamling.log" in ec
    # Huvudloggen är JSONL (en rad per händelse)
    assert "JSONL" in t


# ── 2. Arkivering + 7-dagars retention ──────────────────────────────


def test_yesterday_is_archived_and_pruned_after_seven_days():
    la = _src(LARCH)
    assert "ARCHIVE_RETENTION_DAYS = 7" in la
    assert "def prune_archive_logs(" in la
    assert "def archive_previous_day_logs(" in la
    # Arkivnamn: app-<datum>.jsonl / autostart-<datum>.log
    assert 'f"app-{day.isoformat()}.jsonl"' in la
    assert 'f"autostart-{day.isoformat()}.log"' in la


def test_prune_deletes_old_but_keeps_exactly_seven_days(tmp_path):
    archive = tmp_path / "logs" / "archive"
    archive.mkdir(parents=True)
    today = datetime.date(2026, 11, 25)  # deterministisk (inte klockan)
    old = today - datetime.timedelta(days=8)
    edge = today - datetime.timedelta(days=7)  # exakt 7 dagar = behålls
    (archive / f"app-{old.isoformat()}.jsonl").write_text("{}\n")
    (archive / f"app-{edge.isoformat()}.jsonl").write_text("{}\n")
    (archive / f"autostart-{old.isoformat()}.log").write_text("x\n")
    (archive / f"autostart-{edge.isoformat()}.log").write_text("x\n")
    removed = prune_archive_logs(
        tmp_path / "logs", now=today,
    )
    assert removed == 2
    names = sorted(p.name for p in archive.iterdir())
    assert names == [
        f"app-{edge.isoformat()}.jsonl",
        f"autostart-{edge.isoformat()}.log",
    ]


# ── 3. Samlad fellogg + automatisk rensning av åtgärdade ────────────


def test_error_log_contract_unresolved_in_resolved_auto_removed():
    ec = _src(ECOL)
    # Samlad fellogg: alla aktiva (ej åtgärdade) fel
    assert '"felsamling.log"' in ec
    # Åtgärdade flyttas automatiskt till sitt arkiv
    assert '"felsamling-atgardade.log"' in ec
    assert "def resolve_stale_error_issues(" in ec
    assert "def auto_clean_resolved_errors(" in ec
    # Kallas vid dygnsarkiveringen (alltid på)
    la = _src(LARCH)
    assert "resolve_stale_error_issues" in la
    assert "auto_clean_resolved_errors" in la


# ── 4. Omstart + start efter ALLA uppdateringar ─────────────────────


def test_dialog_restarts_silently_after_successful_install():
    t = _src(UPD_DIALOG)
    assert "def _schedule_silent_restart(self) -> None:" in t
    assert "startar appen om av sig själv" in t
    assert "QTimer.singleShot(1500, self._restart)" in t


def test_main_window_relaunches_after_dialog_restart():
    t = _src(MAIN)
    # Båda dialogvägarna (erbjud + manuell koll)
    assert t.count('if getattr(dlg, "restart_requested", False):') == 2
    assert t.count("if schedule_restart(PROJECT_DIR):") == 2


def test_daily_flow_also_restarts():
    t = _src(MAIN)
    assert "schedule_restart(PROJECT_DIR, delay_seconds=3.0)" in t
    assert "def _on_daily_apply_done(self, report: dict) -> None:" in t


def test_restart_starts_minimized_and_windowless():
    t = _src(UPD_DIALOG)
    # pythonw + CREATE_NO_WINDOW + --minimized i omstarten
    assert "'--minimized'" in t
    assert "pythonw.exe" in t
    assert "CREATE_NO_WINDOW" in t
    assert "SW_HIDE" in t


def test_changed_files_still_compile():
    for path in (UPD_DIALOG, MAIN, ALOG, ECOL, LARCH):
        compile(_src(path), str(path), "exec")


def test_rules_codify_log_and_restart_contracts():
    """Reglerna (AGENTS.md §2 + ARBETSREGELER.md regel 3) låser
    loggsystemet och omstarten — regel 8: till GitHub direkt."""
    agents = _src(PROJECT_DIR / "AGENTS.md")
    assert "Avancerat dagligt loggsystem" in agents
    assert "Automatisk omstart + start efter ALLA uppdateringar" in agents
    arb = _src(PROJECT_DIR / "ARBETSREGELER.md")
    assert "Loggkontrakt: dagens logg = 3 filer" in arb
    assert "startar appen om av sig själva" in arb
