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


def supplier_archive_folder_name(supplier: str) -> str:
    """(beskod 56) Mappnamn för en leverantör i Klara-arkivet.

    Ogiltiga tecken (<>:"/\\|?*) ersätts med ``_``, inledande/
    avslutande mellanslag och punkter strippas; tomt/blankt →
    ``Okänd leverantör``. Qt-fri ren funktion.
    """
    name = str(supplier or "").strip()
    if not name:
        return "Okänd leverantör"
    cleaned = "".join(
        ch if (ch.isalnum() or ch in " -_") else "_"
        for ch in name
    )
    cleaned = cleaned.strip("_")
    return cleaned or "Okänd leverantör"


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
    """Flyttar en betald fakturas original till ``<mapp>/<år>/``.

    (beskod 51) INGEN Arkiv-nivå: betalda original hamnar i
    års-mappen DIREKT i importmappen. Tillhör filen en bevakad
    mapp skickas roten in som ``base_dir`` — originalen hamnar i
    ``<importmappen>/<år>/``. Utan ``base_dir`` används filens
    egen mapp, lyft ur 4-siffriga årsmappar OCH ur gamla
    Arkiv/-nivåer (beskod 51: Arkiv-mappen tas bort) — mappen
    filen lästes från går också att skriva till.
    Redan i rätt årsmapp → oförändrad (aldrig " (2)" på sig
    själv). Året = fakturadatumets år (fallback: filens
    ändringstid). Namnkrockar löses med `` (2)``, `` (3)`` …
    Returnerar den nya vägen, eller "" om flytten misslyckades
    (filen stannar kvar).
    """
    src = Path(path)
    if not src.is_file():
        return ""
    # (beskod 51) gamla Arkiv/-nivåer LYFTS UT i stället för att
    # skyddas — Arkiv-mappen ska inte finnas alls.
    year = paid_archive_year(invoice_date, src)
    if not year.isdigit() or not 1900 <= int(year) <= 9999:
        return ""
    try:
        if base_dir:
            base = Path(str(base_dir))
        else:
            # Lyft ur årsmappar och gamla Arkiv/-nivåer (beskod 51).
            base = src.parent
            for _ in range(4):
                if base.name.casefold() == (
                    PAID_ARCHIVE_FOLDER_NAME.casefold()
                ) or (
                    base.name.isdigit() and len(base.name) == 4
                ):
                    base = base.parent
                else:
                    break
        dest_dir = base / year  # (beskod 51) direkt i importmappen
        dest_dir.mkdir(parents=True, exist_ok=True)
        try:
            if src.parent.resolve() == dest_dir.resolve():
                return str(src)  # redan rätt — ingen " (2)" på sig själv
        except OSError:
            pass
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
    target_dir: Path | str | None = None,
) -> "list[tuple[str, str]]":
    """(beskod 50/51) Rättar gammal kapsling — FLYTTA ALLT redan nu.

    Gamla versioner skapade ``dubbletter/dubbletter/…``-kedjor och
    ``dubbletter/<år>/``. Allt innehåll under alla dubbletter-mappar
    i ``root`` flyttas till dubblett-mappen (EN nivå): som standard
    ``<root>/dubbletter/``, eller ``target_dir`` (beskod 56:
    ``<exportmappen>/Klara/dubbletter/`` i exportmappen). Tomma
    mappar tas bort. Idempotent: filer direkt i målmappen rörs
    aldrig (men undermappar i den plattas ut); ett nytt anrop utan
    gamla kedjor returnerar []. Bounded walk (max_dirs). Returnerar
    [(gammal väg, ny väg), …] i flyttordning.
    """
    base = Path(root)
    if not base.is_dir():
        return []
    target = (
        Path(str(target_dir)) if target_dir
        else base / DUPLICATE_FOLDER_NAME
    )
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
    zone.add(target_resolved)  # målmappens undermappar plattas ut
    while stack and checked < max_dirs:
        current = stack.pop(0)
        try:
            resolved = current.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        checked += 1
        in_zone = resolved in zone
        at_target = resolved == target_resolved
        try:
            for child in sorted(current.iterdir()):
                if child.is_dir():
                    try:
                        child_resolved = child.resolve()
                    except OSError:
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
                if in_zone and not at_target:
                    # filer direkt i målmappen är redan rätt
                    dest = _collision_free(target, child.name)
                    try:
                        shutil.move(str(child), str(dest))
                    except OSError:
                        continue
                    moves.append((str(child), str(dest)))
        except OSError:
            continue
    # Tommade mappar bort — djupast först så kedjor kollapsar.
    # Målmappen tas ALDRIG bort, men dess tommå undermappar
    # (gamla års-mappar/kedjor) städas likaså.
    for dub in sorted(dub_dirs, key=lambda p: len(p.parts), reverse=True):
        if not dub.exists():
            continue
        try:
            for sub, _dirs, _files in os.walk(str(dub), topdown=False):
                try:
                    sub_path = Path(sub)
                    if sub_path.resolve() == target_resolved:
                        continue
                    sub_path.rmdir()
                except OSError:
                    pass
        except OSError:
            continue
    return moves


def lift_arkiv_folder(
    root: Path | str, max_dirs: int = 600,
) -> "list[tuple[str, str]]":
    """(beskod 51) Gamla Arkiv/-nivån tas bort — FLYTTA ALLT ut.

    Äldre versioner (beskod 24/50) sparade betalda original i
    ``<importmappen>/Arkiv/<år>/`` och dubbletter i
    ``<importmappen>/Arkiv/dubbletter/``. Nu gäller: betalda
    direkt i ``<importmappen>/<år>/`` och dubbletter direkt i
    ``<importmappen>/dubbletter/`` — hela Arkiv-mappen lyfts ut
    vid start och den toms bort. Okända undermappar bevaras som
    grupper (flyttas som de är). Idempotent: saknas Arkiv/
    returneras []. Bounded walk (max_dirs); krocknamn " (2)" …
    Returnerar [(gammal väg, ny väg), …] i flyttordning.
    """
    base = Path(root)
    arkiv = base / PAID_ARCHIVE_FOLDER_NAME
    if not arkiv.is_dir():
        return []
    moves: "list[tuple[str, str]]" = []
    seen: set[Path] = set()
    stack: list[Path] = [arkiv]
    checked = 0
    while stack and checked < max_dirs:
        current = stack.pop(0)
        try:
            resolved = current.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        checked += 1
        rel_parts = [
            part.casefold()
            for part in current.parts[len(arkiv.parts):]
        ]
        try:
            for child in sorted(current.iterdir()):
                if child.is_dir():
                    stack.append(child)
                    continue
                if any(
                    part == DUPLICATE_FOLDER_NAME
                    for part in rel_parts
                ):
                    dest_dir = base / DUPLICATE_FOLDER_NAME
                elif (
                    rel_parts
                    and rel_parts[-1].isdigit()
                    and len(rel_parts[-1]) == 4
                ):
                    dest_dir = base / rel_parts[-1]
                elif rel_parts:
                    dest_dir = base / current.name
                else:
                    year = paid_archive_year("", child)
                    dest_dir = (
                        base / year if year.isdigit() else base
                    )
                try:
                    dest_dir.mkdir(parents=True, exist_ok=True)
                except OSError:
                    continue
                dest = _collision_free(dest_dir, child.name)
                try:
                    shutil.move(str(child), str(dest))
                except OSError:
                    continue
                moves.append((str(child), str(dest)))
        except OSError:
            continue
    try:
        for sub, _dirs, _files in os.walk(str(arkiv), topdown=False):
            try:
                Path(sub).rmdir()
            except OSError:
                pass
    except OSError:
        pass
    return moves


def remove_empty_year_folders(
    root: Path | str, max_dirs: int = 400,
) -> int:
    """(beskod 56) Tar bort TOMMA årsmappar i importmappen.

    Klara filer bor i Klara-arkivet (beskod 55/56) — årsmappar som
    blivit tomma efter flytten städas bort (endast exakt-tomma
    4-siffriga mappar; aldrig rekursivt innehåll). Bounded walk.
    Returnerar antal borttagna mappar.
    """
    base = Path(root)
    if not base.is_dir():
        return 0
    removed = 0
    dirs: list[Path] = []
    seen: set[Path] = set()
    stack: list[Path] = [base]
    checked = 0
    while stack and checked < max_dirs:
        current = stack.pop(0)
        try:
            resolved = current.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        checked += 1
        try:
            for child in current.iterdir():
                if child.is_dir() and child.name.casefold() not in (
                    DUPLICATE_FOLDER_NAME,
                    PAID_ARCHIVE_FOLDER_NAME.lower(),
                ):
                    dirs.append(child)
                    stack.append(child)
        except OSError:
            continue
    for d in sorted(dirs, key=lambda p: len(p.parts), reverse=True):
        if (
            d.name.isdigit()
            and len(d.name) == 4
            and d.is_dir()
        ):
            try:
                next(d.iterdir())
                continue  # inte tom — lämnas
            except StopIteration:
                pass
            except OSError:
                continue
            try:
                d.rmdir()
                removed += 1
            except OSError:
                continue
    return removed


def _inside_duplicate_folder(src: Path) -> bool:
    """Sant när filen redan ligger under en dubbletter/-mapp."""
    return any(
        part.lower() == DUPLICATE_FOLDER_NAME for part in src.parts[:-1]
    )


def archive_duplicate_copy(
    path: Path | str, invoice_date: str = "",
    base_dir: Path | str | None = None,
) -> str:
    """Flyttar en dubblettkopia till ``<mapp>/dubbletter/``.

    Användarkrav (besked 50/51): EN enda mapp — ``dubbletter``
    DIREKT i importmappens rot (ingen Arkiv-parent) — INGA
    årsundermappar och ALDRIG kapslade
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
        # (beskod 50/51) EN enda mapp: dubbletter DIREKT i
        # importmappen — inga årsundermappar, ingen Arkiv-parent.
        dest_dir = base / DUPLICATE_FOLDER_NAME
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
