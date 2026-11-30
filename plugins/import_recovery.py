"""IMPORT-ÅTERHÄMTNING: MemoryError vid tunga modulimporter.

Användarkrav (beskod 30, "bättre minneshantering"): de stora
UI-modulerna (ui.invoices_view, ui.scan_import_view — flera tusen
rader) kan misslyckas med MemoryError när maskinen står under
minnespress. Felet är ofta övergående: en full gc-samling + rensning
av det halvfärdiga modulträdet i sys.modules räcker för att ett
andre försök ska lyckas.

robust_import() är en drop-in-ersättning för
importlib.import_module():
  • försöker igen vid MemoryError (default 1 extra försök),
  • rensar det delvis importerade modulträdet ur sys.modules
    (Python lämnar halvfärdiga moduler där vid importfel — utan
    rensning skulle retryn bli meningslöst),
  • kör full gc-samling (två varv, gen2) mellan försöken,
  • lyfter det sista MemoryError vidare om även retryn misslyckas —
    anroparens befintliga fellogg-fält behövs inte ändras.

Qt-fri och importbar i sandbox-tester.
"""

from __future__ import annotations

import gc
import importlib
from importlib import import_module
import sys
from typing import Any, Callable, Optional


def purge_module_tree(name: str) -> int:
    """Tar bort `name` (och dess submoduler) ur sys.modules.

    Returnerar antal borttagna modulobjekt. Vid en misslyckad
    import lämnar Python ofta det halvfärdiga modulobjektet kvar i
    sys.modules — ett vanligt retrön skulle då misslyckas igen
    (eller slänga nytt fel) utan att någonsin köra modulen.
    """
    targets = [
        key
        for key in list(sys.modules)
        if key == name or key.startswith(name + ".")
    ]
    for key in targets:
        try:
            sys.modules.pop(key, None)
        except Exception:
            pass
    return len(targets)


def robust_import(
    name: str,
    retries: int = 1,
    *,
    logger: Optional[Callable[..., Any]] = None,
) -> Any:
    """import_module(name) med MemoryError-återhämtning.

    Lyckas som vanligt → modulobjektet. MemoryError → rensa
    modulträd + full gc → försök igen (totalt `retries + 1` försök).
    Fortfarande MemoryError efter sista försöket → felet lyfts
    vidare (samma semantik som import_module).
    """
    attempts = max(0, int(retries)) + 1
    last_exc: Optional[MemoryError] = None
    for attempt in range(1, attempts + 1):
        try:
            importlib.invalidate_caches()
            return import_module(name)
        except MemoryError as exc:
            last_exc = exc
            purged = purge_module_tree(name)
            for _ in range(2):
                gc.collect()
            if logger is not None:
                try:
                    # Logger-objekt (logg.warning) eller ren funktion
                    warn = getattr(logger, "warning", logger)
                    warn(
                        "IMPORT-ÅTERHÄMTNING: MemoryError vid import av %s "
                        "(försök %d/%d) — rensade %d halvfärdiga modulobjekt "
                        "+ full gc, försöker igen",
                        name, attempt, attempts, purged,
                    )
                except Exception:
                    pass
    assert last_exc is not None  # garanti: endast nås via MemoryError
    raise last_exc
