"""Arkiv-flyttningshjälp — Qt-fri modul.

Användarkrav som här kodas:

* Besked 20: en dubblett vid import ALDRIG importeras — den
  arkiveras i egen undermapp ``dubbletter/`` bredvid filen.
* Besked 24: fakturor som markerats BETALDA får sina original
  årssorterade — ``Arkiv/<fakturadatumets år>/``.

Modulen har inga Qt-beroenden så beteendet kan testas funktionellt.
"""

from __future__ import annotations

import datetime
import logging
import os
import shutil
from pathlib import Path

logger = logging.getLogger("watch_folders")

#: Namnet på den egna undermappen för arkiverade dubbletter.
#: Motsvarar Arkiv/-konventionen: mappen hoppas över av alla skanningar.
DUPLICATE_FOLDER_NAME = "dubbletter"


#: Namnet på arkivmappen för betalda original (användarkrav 24).
PAID_ARCHIVE_FOLDER_NAME = "Arkiv"


def paid_archive_year(invoice_date: str, path: Path) -> str:
    """Fakturadatumets år (YYYY) — fallback: filens ändringstid."""
    raw = str(invoice_date or "").strip()
    if raw:
        try:
            return f"{datetime.datetime.fromisoformat(raw[:10]).year:04d}"
        except (TypeError, ValueError):
            pass
    try:
        return str(datetime.datetime.fromtimestamp(
            path.stat().st_mtime
        ).year)
    except (OSError, OverflowError, ValueError):
        return ""


def find_moved_original(
    raw: str, extra_roots: "list[Path] | tuple[Path, ...]" = (),
    max_dirs: int = 400,
) -> str:
    """Hittar ett original som flyttats (t.ex. till Arkiv/<år>/).

    Användarkrav (besked 27): när "inkludera original" är valt ska
    ALLA original följa med i exporten. Om den sparade bilagevägen
    inte längre finns (filen årssorterad, omkopplad disk) söks
    filnamnet upp under:
      1. den sparade vägens mappträd (t.ex. .../Arkiv/2021/),
      2. övriga medföljande raders bilagemappar (arkivrötterna),
    i den ordningen, begränsat till ``max_dirs`` kataloger. Returnerar
    den första träffen ("" om ingen) — uppringaren spårar vägen.
    """
    src = Path(str(raw or "").strip())
    if not src.name or src.is_file():
        return str(src) if src.is_file() else ""
    search_roots: list[Path] = [src.parent]
    search_roots.extend(Path(str(r)) for r in extra_roots)
    seen_dirs: set[Path] = set()
    checked = 0
    for root in search_roots:
        if not root.is_dir():
            continue
        stack = [root]
        while stack and checked < max_dirs:
            current = stack.pop(0)
            try:
                resolved = current.resolve()
            except OSError:
                continue
            if resolved in seen_dirs:
                continue
            seen_dirs.add(resolved)
            checked += 1
            try:
                for child in sorted(current.iterdir()):
                    if child.is_file() and child.name == src.name:
                        return str(child)
                    if child.is_dir() and child.name.lower() not in (
                        "dubbletter",
                    ):
                        stack.append(child)
            except OSError:
                continue
    return ""


def sort_paid_original_into_year_folder(
    path: Path | str, invoice_date: str = "",
    base_dir: Path | str | None = None,
) -> str:
    """Flyttar en betald fakturas original till ``Arkiv/<år>/``.

    (beskod 44) Arkiv-mappen skapas ALLTID i samma mapp som
    importmappen: tillhör filen en bevakad mapp skickas roten in
    som ``base_dir`` och originalen hamnar i
    ``<importmappen>/Arkiv/<år>/`` — aldrig nästlat inne i en
    årsmapp. Utan ``base_dir`` används filens egen mapp (lyfts ett
    steg om filen redan ligger i en 4-siffrig årsmapp) — mappen
    filen lästes från går också att skriva till.
    Ligger filen redan under en Arkiv/-mapp görs ingen ny flytt
    (beskod 33: aldrig nästlade årsmappar). Året = fakturadatumets
    år (fallback: filens ändringstid).
    Namnkrockar löses med `` (2)``, `` (3)`` … Returnerar den nya
    vägen, eller "" om flytten misslyckades (filen stannar kvar).
    """
    src = Path(path)
    if not src.is_file():
        return ""
    if any(
        part.lower() == PAID_ARCHIVE_FOLDER_NAME.lower()
        for part in src.parts[:-1]
    ):
        # Redan under Arkiv/ (beskod 33): flytta ALDRIG till
        # Arkiv/<år>/Arkiv/<år>/ — filen lämnas oförändrad.
        return str(src)
    year = paid_archive_year(invoice_date, src)
    if not year.isdigit() or not 1900 <= int(year) <= 9999:
        return ""
    try:
        base = Path(str(base_dir)) if base_dir else src.parent
        if base_dir is None and base.name.isdigit() and len(base.name) == 4:
            base = base.parent  # Arkiv aldrig nästlat i en årsmapp
        dest_dir = base / PAID_ARCHIVE_FOLDER_NAME / year
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / src.name
        counter = 2
        while dest.exists():
            dest = dest_dir / f"{src.stem} ({counter}){src.suffix}"
            counter += 1
        shutil.move(str(src), str(dest))
        logger.info(
            "Betalda fakturans original årssorterat: %s -> %s",
            src.name, dest,
        )
        return str(dest)
    except Exception as exc:
        logger.warning("Kunde inte årssortera %s: %s", src, exc)
        return ""


def _collision_free(target_dir: Path, name: str) -> Path:
    """Namn utan krock: fil (2), fil (3) … — skriver aldrig över."""
    dest = target_dir / name
    counter = 2
    while dest.exists():
        dest = (
            target_dir
            / f"{Path(name).stem} ({counter}){Path(name).suffix}"
        )
        counter += 1
    return dest


_JUNK_DIRS = {"$recycle.bin", "system volume information"}


def migrate_duplicate_folders(
    root: Path | str, max_dirs: int = 600,
) -> "list[tuple[str, str]]":
    """(beskod 50) Rättar gammal kapsling — FLYTTA ALLT redan nu.

    Gamla versioner skapade ``dubbletter/dubbletter/…``-kedjor och
    ``dubbletter/<år>/``. Allt innehåll under alla dubbletter-mappar
    i ``root`` flyttas till ``<root>/Arkiv/dubbletter/`` (EN nivå,
    besked 50) och tomma mappar tas bort. Idempotent: filer i
    målmappen rörs aldrig (den hoppas över); ett nytt anrop utan
    gamla kedjor returnerar []. Bounded walk (max_dirs). Returnerar
    [(gammal väg, ny väg), …] i flyttordning.
    """
    base = Path(root)
    if not base.is_dir():
        return []
    target = base / PAID_ARCHIVE_FOLDER_NAME / DUPLICATE_FOLDER_NAME
    target.mkdir(parents=True, exist_ok=True)
    moves: "list[tuple[str, str]]" = []
    seen: set[Path] = set()
    dub_dirs: list[Path] = []
    zone: set[Path] = set()  # inne i en dubbletter-subträd
    stack: list[Path] = [base]
    checked = 0
    try:
        target_resolved = target.resolve()
    except OSError:
        target_resolved = target
    while stack and checked < max_dirs:
        current = stack.pop(0)
        try:
            resolved = current.resolve()
        except OSError:
            continue
        if resolved in seen or resolved == target_resolved:
            continue
        seen.add(resolved)
        checked += 1
        in_zone = resolved in zone
        try:
            for child in sorted(current.iterdir()):
                if child.is_dir():
                    try:
                        child_resolved = child.resolve()
                    except OSError:
                        continue
                    if child_resolved == target_resolved:
                        continue
                    if child.name.casefold() in _JUNK_DIRS:
                        continue
                    if child.name.casefold() == DUPLICATE_FOLDER_NAME:
                        dub_dirs.append(child)
                        zone.add(child_resolved)
                        stack.append(child)
                        continue
                    if in_zone:
                        # års-undermappar i gamla dubbletter-mappar
                        zone.add(child_resolved)
                    stack.append(child)
                    continue
                if in_zone:
                    dest = _collision_free(target, child.name)
                    try:
                        shutil.move(str(child), str(dest))
                    except OSError:
                        continue
                    moves.append((str(child), str(dest)))
        except OSError:
            continue
    # Tommade mappar bort — djupast först så kedjor kollapsar.
    for dub in sorted(dub_dirs, key=lambda p: len(p.parts), reverse=True):
        if not dub.exists():
            continue
        try:
            for sub, _dirs, _files in os.walk(str(dub), topdown=False):
                try:
                    Path(sub).rmdir()
                except OSError:
                    pass
        except OSError:
            continue
    return moves


def _inside_duplicate_folder(src: Path) -> bool:
    """Sant när filen redan ligger under en dubbletter/-mapp."""
    return any(
        part.lower() == DUPLICATE_FOLDER_NAME for part in src.parts[:-1]
    )


def archive_duplicate_copy(
    path: Path | str, invoice_date: str = "",
    base_dir: Path | str | None = None,
) -> str:
    """Flyttar en dubblettkopia till ``Arkiv/dubbletter/``.

    Användarkrav (besked 50): EN enda mapp — ``Arkiv/dubbletter`` i
    importmappens rot — INGA årsundermappar och ALDRIG kapslade
    ``dubbletter/dubbletter/…`` (gamla versioner skapade den
    kapslingen). Ligger filen redan under en dubbletter/-mapp görs
    INGEN ny flytt (den är redan arkiverad; vägen returneras
    oförändrad) — upprepade skanningsrundor flyttar den aldrig
    djupare. Namnkrockar löses med `` (2)``, `` (3)`` … så ingen
    fil någonsin skrivs över. Vid fel stannar filen kvar och
    returneras "".
    Med ``base_dir`` (importmappens rot, beskod 44) ligger mappen
    alltid i importmappen; utan ``base_dir`` används filens egen
    mapp (den den lästes från — går det att läsa så går det att
    skriva).
    """
    src = Path(path)
    if _inside_duplicate_folder(src):
        # Redan arkiverad — flytta ALDRIG djupare (besked 25).
        logger.debug(
            "Dubbletten %s är redan arkiverad — lämnas oförändrad",
            src,
        )
        return str(src)
    try:
        base = Path(str(base_dir)) if base_dir else src.parent
        # (beskod 50) EN enda mapp: Arkiv/dubbletter — inga års-
        # undermappar (fakturadatum saknas ofta på kopior ändå).
        dest_dir = base / PAID_ARCHIVE_FOLDER_NAME / DUPLICATE_FOLDER_NAME
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / src.name
        counter = 2
        while dest.exists():
            dest = dest_dir / f"{src.stem} ({counter}){src.suffix}"
            counter += 1
        shutil.move(str(src), str(dest))
        logger.info(
            "Dubblett arkiverad: %s -> %s", src.name, dest,
        )
        return str(dest)
    except Exception as exc:
        logger.warning(
            "Kunde inte arkivera dubbletten %s: %s", src, exc,
        )
        return ""
