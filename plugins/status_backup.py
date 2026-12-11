# -*- coding: utf-8 -*-
"""Daglig statusbackup per leverantör (beskod 71).

Användarkrav: «backa upp status på fakturor, bet/obetald, ska backa
upp 1 ggr per dygn vid förändring, annars hoppar det, ska ej skapa
ny fil endast fylla på, men egen fil per leverantör» + «ska kunna
importera denna backup vid ominstallation».

Regler (exakt som användaren sa):
  • EN fil per leverantör: <data>/status_backup/<leverantör>.jsonl.
  • Fyll PÅ (append) — aldrig nya filer, aldrig skriv över.
  • Högst EN rad per DYGN och leverantör — och bara när statusen
    ÄNDRATS sedan senaste raden (annars hoppar backuppen).
  • Varje rad = full ögonblicksbild: id, fakturanummer, status,
    betalningsdatum, belopp, valuta (för både huvudfil och arkiv).
  • Import (vid ominstallation): läs filerna, matcha mot posterna
    (id, sedan leverantör+fakturanummer) och applicera statusen —
    skapar ALDRIG nya poster, rapporterar vad som saknades.

Qt-fri: ingen PySide6 här — kallas från app-kärnan (FakturaApp).
JSONL-format: en JSON-objekt per rad, robust mot halvskrivna rader
(skrivs med append + flush; en trasig rad hoppas över vid läsning).
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime
from pathlib import Path
from typing import Any

log = logging.getLogger("StatusBackup")

STATUS_BACKUP_DIR_NAME = "status_backup"

#: Nycklar som sparas per faktura i varje rad.
ENTRY_KEYS = (
    "id", "invoice_number", "status", "payment_date",
    "total_amount", "currency",
)


class StatusBackupManager:
    """Dagliga, tilläggsskrivna statusögonblicksbilder per leverantör."""

    def __init__(self, base_dir: Path) -> None:
        self._dir = Path(base_dir) / STATUS_BACKUP_DIR_NAME
        #: leverantör → {"date": "YYYY-MM-DD", "state": {nyckel: status}}
        self._last: dict[str, dict] = {}
        self._loaded = False

    # ── Lastning av senaste läge ────────────────────────────────────────

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            log.warning("status_backup: kan inte skapa %s: %s", self._dir, exc)
            return
        for path in sorted(self._dir.glob("*.jsonl")):
            last = self._read_last(path)
            if last:
                sup = str(last.get("supplier", "") or path.stem)
                self._last[sup.casefold()] = {
                    "date": str(last.get("date", "") or ""),
                    "state": self._state_of(last),
                    "supplier": sup,
                }

    @staticmethod
    def _read_last(path: Path) -> dict | None:
        """Sista GILTIGA raden i en .jsonl-fil (halvskrivna hoppas)."""
        try:
            with path.open("r", encoding="utf-8") as fh:
                last: dict | None = None
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except (ValueError, TypeError):
                        continue  # trasig rad — hoppa, skriv aldrig över
                    if isinstance(obj, dict):
                        last = obj
                return last
        except FileNotFoundError:
            return None
        except Exception as exc:
            log.warning("status_backup läsning %s: %s", path.name, exc)
            return None

    @staticmethod
    def _state_of(line: dict) -> dict:
        """Nyckel → status ur en sparad rad (id + nummer som nycklar)."""
        state: dict = {}
        for e in line.get("entries", []) or []:
            if not isinstance(e, dict):
                continue
            status = str(e.get("status", "") or "")
            for key in (
                str(e.get("id", "") or "").strip(),
                str(e.get("invoice_number", "") or "").strip().casefold(),
            ):
                if key:
                    state[key] = status
        return state

    # ── Ögonblicksbild ur appen ─────────────────────────────────────────

    @staticmethod
    def collect_entries(app: Any) -> dict[str, list[dict]]:
        """leverantör → poster (huvudfil + arkiv, samma leverantör)."""
        out: dict[str, list[dict]] = {}

        def _take(rec: dict) -> None:
            sup = str((rec or {}).get("supplier", "") or "").strip()
            if not sup:
                return
            out.setdefault(sup, []).append(
                {k: rec.get(k) for k in ENTRY_KEYS}
            )

        try:
            for rec in app.invoices_store.all() or []:
                _take(rec)
        except Exception as exc:
            log.warning("status_backup: huvudfil: %s", exc)
        arch = getattr(app, "invoices_archive", None)
        all_fn = getattr(arch, "all", None) if arch else None
        if callable(all_fn):
            try:
                raw = all_fn() or {}
                if isinstance(raw, dict):
                    # äldre form: slug → poster
                    groups = list(raw.values())
                else:
                    # (beskod 76) SupplierArchiveStore.all() returnerar
                    # en PLATT lista av poster — förut kraschade
                    # .values() på listan ("'list' object has no
                    # attribute 'values'") och ARKIVPOSTERNA backades
                    # aldrig upp (varning vid varje start).
                    groups = [list(raw)]
                for recs in groups:
                    for rec in recs or []:
                        _take(rec)
            except Exception as exc:
                log.warning("status_backup: arkiv: %s", exc)
        return out

    # ── Den dagliga vakten ──────────────────────────────────────────────

    def check(self, app: Any) -> list[str]:
        """Kör vakten: backa upp (1 rad/dygn/leverantör) vid förändring.

        Returnerar leverantörer som fick en NY rad idag. Kastar
        aldrig — backup är ett skyddsnät, aldrig ett krav.
        """
        try:
            self._ensure_loaded()
            today = date.today().isoformat()
            backed_up: list[str] = []
            for sup, entries in self.collect_entries(app).items():
                key = sup.casefold()
                last = self._last.get(key) or {}
                if last.get("date") == today:
                    continue  # redan backad idag — annars hoppar det
                state = self._state_of({"entries": entries})
                if last.get("state") == state:
                    continue  # oförändrat sedan senaste raden
                if self._append_line(sup, today, entries):
                    self._last[key] = {
                        "date": today, "state": state, "supplier": sup,
                    }
                    backed_up.append(sup)
                    log.info(
                        "STATUSBACKUP: %s — %d poster (%s)",
                        sup, len(entries), today,
                    )
            return backed_up
        except Exception as exc:
            log.warning("status_backup check: %s", exc)
            return []

    def _file_for(self, supplier: str) -> Path:
        """EN fil per leverantör — samma namn varje gång (fyll på)."""
        safe = "".join(
            ch for ch in supplier.strip() if ch not in '\\/:*?"<>|'
        ).strip().strip(".") or "Okänd leverantör"
        return self._dir / f"{safe}.jsonl"

    def _append_line(
        self, supplier: str, today: str, entries: list[dict],
    ) -> bool:
        """Lägger EN rad sist i leverantörens befintliga fil (fyll på)."""
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            path = self._file_for(supplier)
            line = json.dumps(
                {
                    "ts": datetime.now().isoformat(timespec="seconds"),
                    "date": today,
                    "supplier": supplier,
                    "count": len(entries),
                    "entries": entries,
                },
                ensure_ascii=False,
            )
            with path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
            return True
        except Exception as exc:
            log.error("status_backup skrivning %s: %s", supplier, exc)
            return False

    def history(self, supplier: str) -> list[dict]:
        """Alla rader för leverantören (äldst först)."""
        return self._read_all(self._file_for(supplier))

    def _read_all(self, path: Path) -> list[dict]:
        """Alla GILTIGA rader i en .jsonl-fil (äldst först)."""
        lines: list[dict] = []
        try:
            with Path(path).open("r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except (ValueError, TypeError):
                        continue  # trasig rad — hoppa över
                    if isinstance(obj, dict):
                        lines.append(obj)
        except FileNotFoundError:
            return []
        except Exception as exc:
            log.warning("status_backup läsning %s: %s", path.name, exc)
        return lines


# ═════════════════════════════════════════════════════════════════════
#  IMPORT (vid ominstallation)
# ═════════════════════════════════════════════════════════════════════


def import_status_backup(app: Any, folder: Path) -> dict:
    """Applicera statusbackup på registren (vid ominstallation).

    Läser alla <leverantör>.jsonl i *folder* (nya filer först så att
    nyaste värden vinner), matchar varje post mot huvudfilen/arkivet
    (id först, sedan leverantör + fakturanummer) och uppdaterar
    status (+ betalningsdatum när backupen har ett och posten
    saknar). Skapar ALDRIG nya poster — poster i backupen som inte
    matchar något rapporteras i "missing_rows".

    Returnerar stats: {"files", "applied", "payment_dates",
    "missing", "missing_rows"} (eller {"error": ...}).
    """
    stats: dict = {
        "files": 0, "applied": 0, "payment_dates": 0,
        "missing": 0, "missing_rows": [],
    }
    folder = Path(str(folder or ""))
    if not folder.is_dir():
        stats["error"] = "mappen finns inte"
        return stats

    def _key(*parts: str) -> str:
        return "|".join(p.strip().casefold() for p in parts if p)

    # Bästa (nyaste) backupvärde per nyckel: id + leverantör+nummer
    mgr = StatusBackupManager(folder.parent)
    best: dict[str, dict] = {}
    entry_keys: dict[int, tuple] = {}  # id(entry) → (id-nyckel, nr-nyckel)
    files = sorted(folder.glob("*.jsonl"))
    for path in reversed(files):  # nya filer först = nyaste värden
        stats["files"] += 1
        for line in reversed(mgr._read_all(path)):  # nya rader först
            sup = str(line.get("supplier", "") or path.stem)
            for e in line.get("entries", []) or []:
                if not isinstance(e, dict):
                    continue
                id_key = _key(e.get("id", ""))
                nr_key = _key(sup, e.get("invoice_number", ""))
                # entréns BEGGE nycklar — matchad om NÅGON träffar
                entry_keys[id(e)] = (id_key, nr_key)
                for k in (id_key, nr_key):
                    if k and k not in best:
                        best[k] = e
    if not best:
        return stats

    def _records_of(store) -> list[dict]:
        getter = getattr(store, "all", None)
        if not callable(getter):
            return []
        data = getter() or []
        if isinstance(data, dict):  # arkiv: slug → poster
            return [r for rs in data.values() for r in (rs or [])]
        return [r for r in data if isinstance(r, dict)]

    matched_keys: set[str] = set()

    def _apply(store, tag: str) -> None:
        update_fn = getattr(store, "update", None)
        if not callable(update_fn):
            return
        for rec in _records_of(store):
            sup = str(rec.get("supplier", "") or "")
            k_id = _key(rec.get("id", ""))
            k_nr = _key(sup, rec.get("invoice_number", ""))
            e = best.get(k_id) or best.get(k_nr)
            if e is None:
                continue
            matched_keys.add(k_id)
            matched_keys.add(k_nr)
            data: dict = {}
            new_status = str(e.get("status", "") or "").strip()
            if new_status and str(rec.get("status", "")) != new_status:
                data["status"] = new_status
            pd = str(e.get("payment_date", "") or "").strip()
            if pd and not str(rec.get("payment_date", "") or "").strip():
                data["payment_date"] = pd
                stats["payment_dates"] += 1
            if not data:
                stats["applied"] += 1  # redan rätt — räknas som OK
                continue
            rid = str(rec.get("id", "") or "")
            try:
                ok = update_fn(rid, data)
            except Exception as exc:
                log.warning(
                    "status_backup import update %s: %s", rid, exc,
                )
                ok = None
            if ok:
                stats["applied"] += 1
                log.info(
                    "STATUSBACKUP IMPORT %s: %s → %s (%s)",
                    tag, rec.get("invoice_number", "?"), data, sup,
                )
            else:
                stats["missing"] += 1
                if len(stats["missing_rows"]) < 10:
                    stats["missing_rows"].append(
                        f"{sup}/{rec.get('invoice_number', '?')}"
                    )

    try:
        _apply(app.invoices_store, "huvudfil")
        arch = getattr(app, "invoices_archive", None)
        if arch is not None:
            _apply(arch, "arkiv")
    except Exception as exc:
        log.warning("status_backup import: %s", exc)

    # Poster i backupen som inte matchade NÅGOT i registren — räknas
    # per ENTRÉ (en post har både id- och nummer-nyckel; bara en rad).
    seen_missing: set[int] = set()
    for e in best.values():
        if id(e) in seen_missing:
            continue
        keys = entry_keys.get(id(e), ("", ""))
        if any(k in matched_keys for k in keys if k):
            continue  # matchad via id ELLER (leverantör+nummer)
        seen_missing.add(id(e))
        stats["missing"] += 1
        if len(stats["missing_rows"]) < 10:
            stats["missing_rows"].append(
                f"{e.get('invoice_number', '?')}"
            )
    return stats
