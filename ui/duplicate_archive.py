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
import re
from typing import Callable
import shutil
from pathlib import Path

logger = logging.getLogger("watch_folders")

#: Namnet på den egna undermappen för arkiverade dubbletter.
#: Motsvarar Arkiv/-konventionen: mappen hoppas över av alla skanningar.
DUPLICATE_FOLDER_NAME = "dubbletter"  # gamla kedjor — känns igen
# (beskod 59) kanonisk per-leverantör-mapp i exportmappen:
DUBLETTE_FOLDER_NAME = "dublett"
_DUB_NAMES = (DUPLICATE_FOLDER_NAME, DUBLETTE_FOLDER_NAME)
_KLARA_FOLDER_NAME = "Klara"  # gammal nivå (beskod 56) — lyfts bort

# (beskod 62) tomma datummappar (den genererade fakturalistans
# struktur i appmappens exports: <leverantör>/<YYYY-MM-DD>/)
# städas likaså bort:
_DATE_DIR_RE = re.compile(r"^\d{4}-\d{2}(-\d{2})?$")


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
                        "dubbletter", "dublett",
                    ):  # (beskod 59) dublett-arkiv — aldrig original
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


def _migrate_routed(
    base: Path, max_dirs: int, router,
) -> "list[tuple[str, str]]":
    """(beskod 59) Routad migrering: filer under DUBNAMN-mappar
    (dubbletter/ + dublett/, alla djup) skickas per fil till
    routerns målmapp. Filer som redan ligger i sin målmapp (t.ex.
    kanonisk <leverantör>/dublett) röras ALDRIG. Kedjor städas."""
    moves: "list[tuple[str, str]]" = []
    seen: set[Path] = set()
    dub_dirs: list[Path] = []
    zone: set[Path] = set()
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
        in_zone = resolved in zone
        try:
            for child in sorted(current.iterdir()):
                if child.is_dir():
                    try:
                        child_resolved = child.resolve()
                    except OSError:
                        continue
                    if child.name.casefold() in _JUNK_DIRS:
                        continue
                    if child.name.casefold() in _DUB_NAMES:
                        dub_dirs.append(child)
                        zone.add(child_resolved)
                        stack.append(child)
                        continue
                    if in_zone:
                        zone.add(child_resolved)
                    stack.append(child)
                    continue
                if not in_zone:
                    continue
                try:
                    dest_dir = router(child)
                except Exception:
                    dest_dir = None
                if not dest_dir:
                    continue
                dest_dir = Path(str(dest_dir))
                try:
                    if dest_dir.resolve() == child.parent.resolve():
                        continue  # redan i sin målmapp
                except OSError:
                    pass
                dest = _collision_free(dest_dir, child.name)
                try:
                    dest_dir.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(child), str(dest))
                except OSError:
                    continue
                moves.append((str(child), str(dest)))
        except OSError:
            continue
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


def lift_klara_level(
    export_root: Path | str, supplier_for=None, max_files: int = 1500,
) -> "list[tuple[str, str]]":
    """(beskod 59) Tar bort Klara-nivån (beskod 56) ur exportmappen:
    <export>/Klara/<leverantör>/<år>/ → <export>/<leverantör>/<år>/;
    Klara/<leverantör>/dubbletter[/…]/ → <export>/<leverantör>/
    dublett/; Klara/dubbletter[/…]/ (okänd leverantör) routas via
    ``supplier_for`` (annars "Okänd leverantör"). Lösa filer under
    en leverantör årarkiveras efter filens datum. Bounded
    (max_files) — resten nästa start (idempotent). Returnerar
    [(gammal väg, ny väg), …]."""
    base = Path(export_root)
    klara = base / _KLARA_FOLDER_NAME
    if not klara.is_dir():
        return []
    moves: "list[tuple[str, str]]" = []
    count = 0
    for dirpath, _dirs, files in os.walk(str(klara)):
        for name in sorted(files):
            if count >= max_files:
                return moves
            src = Path(dirpath) / name
            try:
                rel = src.relative_to(klara)
            except ValueError:
                continue
            parts = rel.parts[:-1]
            if not parts:
                # lösa fil direkt i Klara/ — routa per leverantör
                sup_fn = supplier_for(src) if supplier_for else None
                sup = supplier_archive_folder_name(str(sup_fn or ""))
                dest_dir = base / sup / paid_archive_year("", src)
                try:
                    dest_dir.mkdir(parents=True, exist_ok=True)
                except OSError:
                    continue
                dest = _collision_free(dest_dir, name)
                try:
                    shutil.move(str(src), str(dest))
                except OSError:
                    continue
                moves.append((str(src), str(dest)))
                count += 1
                continue
            first = str(parts[0]).casefold()
            if first in _DUB_NAMES:
                sup_fn = supplier_for(src) if supplier_for else None
                sup = supplier_archive_folder_name(
                    str(sup_fn or "")
                )
                dest_dir = base / sup / DUBLETTE_FOLDER_NAME
            elif (
                len(parts) >= 2
                and str(parts[1]).casefold() in _DUB_NAMES
            ):
                sup = supplier_archive_folder_name(str(parts[0]))
                dest_dir = base / sup / DUBLETTE_FOLDER_NAME
            elif len(parts) >= 2 and str(parts[1]).isdigit() and len(
                str(parts[1])
            ) == 4:
                sup = supplier_archive_folder_name(str(parts[0]))
                dest_dir = base / sup / str(parts[1])
            else:
                sup = supplier_archive_folder_name(str(parts[0]))
                dest_dir = base / sup / paid_archive_year("", src)
            try:
                dest_dir.mkdir(parents=True, exist_ok=True)
            except OSError:
                continue
            dest = _collision_free(dest_dir, name)
            try:
                shutil.move(str(src), str(dest))
            except OSError:
                continue
            moves.append((str(src), str(dest)))
            count += 1
    # Tomt Klara-träd bort (filer kvar → mappen lever → nästa start)
    for sub, _d, _f in os.walk(str(klara), topdown=False):
        try:
            Path(sub).rmdir()
        except OSError:
            pass
    return moves


def flatten_export_duplicates(
    export_root: Path | str, supplier_for=None, max_files: int = 800,
) -> "list[tuple[str, str]]":
    """(beskod 59) Städar exportmappens dublett-mappar så strukturen
    är EXAKT <leverantör>/dublett (och <leverantör>/<år> för betalda):
    gamla dubbletter/-mappar (alla djup — även dubbletter/dubbletter),
    rot-nivåns dubbletter/dublett och kapslade dublett-kedjor plattas
    per leverantör via ``supplier_for`` (annars "Okänd leverantör").
    Kanoniska <leverantör>/dublett röras ej. Bounded (max_files);
    idempotent. Returnerar [(gammal väg, ny väg), …]."""
    base = Path(export_root)
    if not base.is_dir():
        return []
    try:
        base_res = base.resolve()
        klara_res = (base / _KLARA_FOLDER_NAME).resolve()
    except OSError:
        return []
    # 1) samla kedjor som ska tömmas (kanoniska <lev>/dublett står kvar)
    route_dirs: set[Path] = set()
    for dirpath, dirs, _files in os.walk(str(base)):
        current = Path(dirpath)
        try:
            if current.resolve() == klara_res:
                dirs[:] = []  # Klara tas av lift_klara_level
                continue
        except OSError:
            pass
        for name in list(dirs):
            cf = name.casefold()
            if cf not in _DUB_NAMES:
                continue
            child = current / name
            try:
                cres = child.resolve()
            except OSError:
                continue
            canonical = (
                cf == DUBLETTE_FOLDER_NAME
                and child.parent.name.casefold() not in _DUB_NAMES
                and child.parent != base
                and child.parent.parent.resolve() == base_res
            )
            if not canonical:
                route_dirs.add(cres)
    if not route_dirs:
        return []
    # 2) töm kedjorna rekursivt — per leverantör
    moves: "list[tuple[str, str]]" = []
    count = 0
    for rd in sorted(route_dirs, key=lambda q: len(q.parts)):
        for dirpath, _dirs, files in os.walk(str(rd)):
            for name in sorted(files):
                if count >= max_files:
                    return moves
                src = Path(dirpath) / name
                sup_fn = supplier_for(src) if supplier_for else None
                sup = supplier_archive_folder_name(str(sup_fn or ""))
                dest_dir = base / sup / DUBLETTE_FOLDER_NAME
                try:
                    if dest_dir.resolve() == src.parent.resolve():
                        continue
                    dest_dir.mkdir(parents=True, exist_ok=True)
                except OSError:
                    continue
                dest = _collision_free(dest_dir, name)
                try:
                    shutil.move(str(src), str(dest))
                except OSError:
                    continue
                moves.append((str(src), str(dest)))
                count += 1
    return moves


def prune_empty_dirs(
    export_root: Path | str, max_dirs: int = 400,
) -> int:
    """(beskod 59) Städar exportmappen så strukturen är som den ska:
    tomma Klara-/dubbletter-/dublett-mappar (och HELA deras tomma
    delträd — gamla kedje-namn som "gamla"/årsmappar i en kedja
    likaså) + tomma årsmappar + tomma datummappar (YYYY-MM /
    YYYY-MM-DD — den genererade fakturalistans struktur,
    beskod 62). Tar ALDRIG bort mappar med filer, aldrig
    exportroten själv. Bounded walk. Returnerar antal borttagna
    mappar."""
    base = Path(export_root)
    if not base.is_dir():
        return 0
    # 1) zon = hela delträd under Klara-/dublett-/dubbletter-namn
    zone: set[Path] = set()
    stack: list[tuple[Path, bool]] = [(base, False)]
    checked = 0
    while stack and checked < max_dirs:
        current, in_zone = stack.pop()
        checked += 1
        name_cf = (
            current.name.casefold() if current != base else ""
        )
        here_zone = (
            in_zone or name_cf in _DUB_NAMES or name_cf == "klara"
        )
        if here_zone and current != base:
            try:
                zone.add(current.resolve())
            except OSError:
                pass
        try:
            for child in current.iterdir():
                if child.is_dir():
                    stack.append((child, here_zone))
        except OSError:
            continue
    if not zone:
        return 0
    # 2) ta bort TOMMA mappar — zon-mappar + namngivna (årsmappar)
    removed = 0
    checked = 0
    for dirpath, _dirs, _files in os.walk(str(base), topdown=False):
        checked += 1
        if checked > max_dirs:
            break
        current = Path(dirpath)
        if current == base:
            continue
        name_cf = current.name.casefold()
        try:
            in_zone = current.resolve() in zone
        except OSError:
            in_zone = False
        if not (
            in_zone
            or name_cf in _DUB_NAMES
            or name_cf == "klara"
            or (name_cf.isdigit() and len(name_cf) == 4)
            or _DATE_DIR_RE.match(name_cf) is not None
        ):
            continue
        try:
            next(current.iterdir())
            continue  # inte tom — rör ej
        except StopIteration:
            pass
        except OSError:
            continue
        try:
            current.rmdir()
            removed += 1
        except OSError:
            pass
    return removed


def migrate_duplicate_folders(
    root: Path | str, max_dirs: int = 600,
    target_dir: Path | str | None = None,
    router: "Callable[[Path], Path | None] | None" = None,
) -> "list[tuple[str, str]]":
    """(beskod 50/51) Rättar gammal kapsling — FLYTTA ALLT redan nu.

    Gamla versioner skapade ``dubbletter/dubbletter/…``-kedjor och
    ``dubbletter/<år>/``. Allt innehåll under alla dubbletter-mappar
    i ``root`` flyttas till dubblett-mappen (EN nivå): som standard
    ``<root>/dubbletter/``, eller ``target_dir`` (beskod 56),
    eller per fil via ``router`` (beskod 59: filen → dess
    leverantörs ``<exportmapp>/<leverantör>/dublett/``). Tomma
    mappar tas bort. Idempotent: filer direkt i målmappen rörs
    aldrig (men undermappar i den plattas ut); filer som routern
    placerar i deras nuvarande mapp rörs aldrig; ett nytt anrop
    utan gamla kedjor returnerar []. Bounded walk (max_dirs).
    Returnerar [(gammal väg, ny väg), …] i flyttordning.
    """
    base = Path(root)
    if not base.is_dir():
        return []
    if router is not None:
        return _migrate_routed(
            base, max_dirs=max_dirs, router=router,
        )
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
    """Sant när filen redan ligger under en dubbletter/- eller
    dublett/-mapp (beskod 59: båda namnen känns igen — gamla
    kedjor likaså, inget flyttas någonsin djupare)."""
    return any(
        part.casefold() in _DUB_NAMES for part in src.parts[:-1]
    )


def archive_duplicate_copy(
    path: Path | str, invoice_date: str = "",
    base_dir: Path | str | None = None,
) -> str:
    """Flyttar en dubblettkopia till ``<bas>/dublett/`` (beskod 59
    — per leverantör; ``bas`` är leverantörens mapp i exportmappen).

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
        # (beskod 50/51/59) EN enda mapp PER LEVERANTÖR: dublett/
        # direkt under leverantörens mapp i exportmappen
        # (<bas> = <exportmapp>/<leverantör>) — inga
        # årsundermappar, ingen Arkiv-parent, ingen kapsling.
        dest_dir = base / DUBLETTE_FOLDER_NAME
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
