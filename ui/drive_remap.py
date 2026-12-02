"""AUTO-IGENKÄNNING av flyttade bevakade mappar (beskod 43).

Externa USB-diskar byter enhetsbokstav mellan inkopplingar
(användarens Seagate Backup Plus har visats både som E: och Z:).
En bevakad mapp blir då "död" tills användaren kopplar om manuellt.

Denna modul hittar den flyttade rotmappen igen: signaturen (set av
första undermappsnivåns namn) jämförs mellan den gamla roten (ur
appens egna registrerade sökvägar — ingen diskläsning behövs) och
kandidatroten på nu-montade enheter. Jaccard-likhet >= 0,6 → träff.

Qt-fri och importbar i sandbox-tester.
"""

from __future__ import annotations

import os
import string
from pathlib import Path
from typing import Iterable

SKIP_DIRS = {
    "$recycle.bin", "system volume information", "windows",
    "program files", "program files (x86)", "programdata",
    "arkiv", "dubbletter",
}


def _as_path(text: str | Path) -> Path:
    """Normaliserar bakslag till framslag (korsplattform jämförbart)."""
    return Path(str(text).replace("\\", "/"))


def signature_from_paths(
    paths: Iterable[str | Path], old_root: str | Path,
) -> set[str]:
    """Första undermappsnivå under old_root ur insamlade sökvägar.

    Källan är appens egna registrerade sökvägar (parked/processed)
    — den gamla roten behöver inte finnas på disken.
    """
    root = _as_path(old_root)
    out: set[str] = set()
    for raw in paths or ():
        try:
            rel = _as_path(raw).relative_to(root)
        except (ValueError, TypeError):
            continue
        parts = rel.parts
        if parts:
            out.add(parts[0].casefold())
    return out


def signature_from_disk(
    path: str | Path, max_dirs: int = 200,
) -> set[str]:
    """Första undermappsnivån som faktiskt finns på disken (bounded)."""
    out: set[str] = set()
    try:
        for child in sorted(_as_path(path).iterdir()):
            if child.is_dir() and child.name.casefold() not in SKIP_DIRS:
                out.add(child.name.casefold())
                if len(out) >= max_dirs:
                    break
    except OSError:
        pass
    return out


def similarity(a: set[str], b: set[str]) -> float:
    """Jaccard: |snitt| / |union| (0 när någon mängd är tom)."""
    if not a or not b:
        return 0.0
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def candidate_drive_roots() -> list[str]:
    """Roten av varje monterad enhet (Windows: A-Z som finns)."""
    roots: list[str] = []
    if os.name == "nt":
        for letter in string.ascii_uppercase:
            root = f"{letter}:\\"
            if Path(root).is_dir():
                roots.append(root)
    else:
        for cand in ("/", "/media", "/mnt", "/Volumes"):
            if Path(cand).is_dir():
                roots.append(cand)
    return roots


def _candidate_sub_roots(
    drive: str | Path, max_total: int = 400,
) -> list[str]:
    """Enhetens rot + undermappar upp till två nivåer (bounded)."""
    out: list[str] = []
    base = _as_path(drive)
    try:
        level1 = [c for c in sorted(base.iterdir())
                  if c.is_dir()
                  and c.name.casefold() not in SKIP_DIRS]
    except OSError:
        return out
    for first in level1:
        out.append(str(first))
        if len(out) >= max_total:
            return out
        try:
            for second in sorted(first.iterdir()):
                if second.is_dir():
                    out.append(str(second))
                    if len(out) >= max_total:
                        return out
        except OSError:
            continue
    return out


def find_remapped_folder(
    old_root: str | Path,
    recorded_paths: Iterable[str | Path],
    *,
    candidate_roots: list[str] | None = None,
    min_similarity: float = 0.6,
) -> str:
    """Bästa nya rot för en försvunnen bevakad mapp — eller "".

    Kandidater: rötterna av montade enheter (eller uttryckligen
    givna candidate_roots) plus undermappar två nivåer ner.
    Bästa Jaccard-träff >= min_similarity vinner.
    """
    old_sig = signature_from_paths(recorded_paths, old_root)
    if not old_sig:
        return ""
    best, best_score = "", 0.0
    for drive in (candidate_roots or candidate_drive_roots()):
        for cand in [drive, *_candidate_sub_roots(drive)]:
            score = similarity(old_sig, signature_from_disk(cand))
            if score >= min_similarity and score > best_score:
                best, best_score = str(_as_path(cand)), score
    return best
