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


def move_registered_original_into_year_folder(
    path: Path | str, invoice_date: str = "",
) -> str:
    """(beskod 41) Nyimporterad fakturas original → ``<mapp>/<år>/``.

    Samma platskonvention som bevakade mappar (beskod 34): års-mappen
    direkt bredvid filen — även när filen INTE ligger i en bevakad
    mapp. Ligger filen redan i sin årsmapp görs ingen flytt; ligger
    den i FEL årsmapp (<mapp>/<fel år>/) lyfts den till rätt
    (<mapp>/<rätt år>/) — aldrig nästlade årsmappar. Året =
    fakturadatumets år (fallback: filens ändringstid). Utan något
    år alls görs inget. Namnkrockar löses med " (2)", " (3)" …
    Returnerar den nya vägen, eller "" när inget flyttades.
    """
    src = Path(path)
    if not src.is_file():
        return str(src)
    year = paid_archive_year(invoice_date, src)
    if not year.isdigit() or not 1900 <= int(year) <= 9999:
        return ""
    try:
        if src.parent.name.isdigit() and len(src.parent.name) == 4:
            if src.parent.name == year:
                return str(src)  # redan i rätt årsmapp — aldrig om
            base = src.parent.parent  # fel årsmapp → lyft till rätt
        else:
            base = src.parent
        dest_dir = base / year
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / src.name
        counter = 2
        while dest.exists():
            dest = dest_dir / f"{src.stem} ({counter}){src.suffix}"
            counter += 1
        shutil.move(str(src), str(dest))
        logger.info(
            "Nyimporterad fakturas original årssorterat: %s -> %s",
            src.name, dest,
        )
        return str(dest)
    except Exception as exc:
        logger.warning("Kunde inte årssortera %s: %s", src, exc)
        return ""


def _inside_duplicate_folder(src: Path) -> bool:
    """Sant när filen redan ligger under en dubbletter/-mapp."""
    return any(
        part.lower() == DUPLICATE_FOLDER_NAME for part in src.parts[:-1]
    )


def archive_duplicate_copy(
    path: Path | str, invoice_date: str = "",
    base_dir: Path | str | None = None,
) -> str:
    """Flyttar en dubblettkopia till ``dubbletter/<årsarkiv>/``.

    Användarkrav (besked 25): EN dubbletter/-mapp per nivå, med
    årsundermappar (``dubbletter/<fakturadatumets år>/``) — aldrig
    kapslade ``dubbletter/dubbletter/…``. Ligger filen redan under
    en dubbletter/-mapp görs INGEN ny flytt (den är redan arkiverad;
    vägen returneras oförändrad) — därmed kan upprepade skannings-
    rundor aldrig flytta den djupare. Året = fakturadatumets år
    (fallback: filens ändringstid). Namnkrockar löses med
    `` (2)``, `` (3)`` … så ingen fil någonsin skrivs över. Vid fel
    stannar filen kvar och returneras "".
    (beskod 44) Med ``base_dir`` (importmappens rot) skapas
    dubbletter/ alltid i importmappen — oavsett vilken undermapp
    kopian hittades i; utan ``base_dir`` används filens egen mapp.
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
        year = paid_archive_year(invoice_date, src)
        if not year.isdigit() or not 1900 <= int(year) <= 9999:
            year = "okänt-år"
        base = Path(str(base_dir)) if base_dir else src.parent
        dest_dir = base / DUPLICATE_FOLDER_NAME / year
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
