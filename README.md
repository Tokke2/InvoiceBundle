# Fakturabunten / InvoiceBundle

Lokalt program som räknar ihop leverantörsfakturor och kreditfakturor till en summa att betala — med leverantörsregister, förfallokoll och PDF-export. Ingen prenumeration. Ingen molntjänst. All data ligger i programmappen på din dator.

A local app that totals supplier invoices and credit notes into one amount to pay — with a supplier register, due-date tracking and PDF export. No subscription. No cloud service. All data stays in the app folder on your computer.

---

## Svenska

- **Import:** bevakade mappar skannas automatiskt; dubbletter arkiveras, matchade fakturor årsarkiveras i `<leverantör>/<år>` direkt vid inläsning.
- **Export:** betallista som PDF (max 10 rader per fil) med valt betalningsdatum; obetalda original flyttas aldrig.
- **Säkert:** vald exportmapp sparas i settings och återställs automatiskt om den tappas; appen självläker saknade/korrupta programfiler vid start; inget skickas över nätet förutom uppdateringskollen mot GitHub.
- **Uppdatering:** Hjälp → Sök ny version. Användardata (settings, register, logs, exports) skrivs aldrig över av en uppdatering.
- **Språk:** Svenska / English — byts direkt i menyn Språk eller under Inställningar.
- **Kör på:** Windows, macOS och Linux (Python + PySide6). Manuell start öppnar fönstret direkt; autostart börjar minimerad i systemfältet.

## English

- **Import:** watched folders are scanned automatically; duplicates are archived, matched invoices are year-archived into `<supplier>/<year>` right at load.
- **Export:** payment list as PDF (max 10 rows per file) with the chosen payment date; unpaid originals are never moved.
- **Safe:** the chosen export folder is stored in settings and auto-restored if lost; the app self-heals missing/corrupt program files at startup; nothing is sent over the network except the update check against GitHub.
- **Update:** Help → Check for updates. User data (settings, registers, logs, exports) is never overwritten by an update.
- **Languages:** Swedish / English — switch instantly in the Language menu or Settings.
- **Runs on:** Windows, macOS and Linux (Python + PySide6). Manual start opens the window directly; autostart starts minimized in the system tray.
