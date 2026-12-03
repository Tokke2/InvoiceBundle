# Förslag batch 7 (ID 76–85) — beskod 60

> Kopia för arkivet. Förslaglistan levereras ALLTID i chatten
> (hård regel, beskod 12) — denna fil är bara en kopia.

## 76. Original-kontroll i exportkvitto
Varje export visar direkt i status + logg «Original: 36/36 bifogade» (eller «34/36 — 2 saknades»). Ingen export ska kunna ske tyst utan original när «Bifoga original» är valt; saknade rader listas med fakturanummer så de kan åtgärdas direkt.

## 77. Flytt-rapport per leverantör efter start-svepet
Loggen får en sammanfattning per leverantör efter arkivsvepet («Pilkington: 412 filer → 2020–2026, 38 dubletter»), så att trädstrukturen i exportmappen alltid är verifierbar utan att bläddra i mappar.

## 78. «Öppna arkivmapp» per leverantör
Högerklick på en leverantör (Fakturor/Leverantörer) → «Öppna arkivmapp» öppnar <exportmapp>/<leverantör>/ direkt i Utforskaren — snabb kontroll av årsarkiv + dublett.

## 79. Sök i arkiverade original
Sökfältet i Historik söker även bland arkiverade original i exportmappen (<leverantör>/<år>) och visar träff med full sökväg + knapp «Öppna mapp». Ingen letning i Utforskaren behövs.

## 80. Snabbfilter «Saknas original»
Filterknapp i Fakturor-listan som visar endast rader där bilagefilen inte finns på den sparade vägen — förebyggande kontroll före export (tillsammans med #60:s självhelning).

## 81. Ny årsarkiv-mapp bekräftas
När svepet skapar en års-mapp som inte funnits förut (t.ex. 2027) visas en engångs-status «Ny årsarkiv-mapp skapad: Pilkington/2027» — användaren ser att arkivet växer som det ska.

## 82. Avstämningsrad i export-PDF:en
Sista sidan av varje fakturalista får en avstämningsrad: antal fakturor, totalt belopp, tidsstämpel och exportmapp — enklare att stämma av mot banken och mot Historiken.

## 83. Index-fil för katastrofåterställning
Exportmappen får en dold index.json (filnamn → registernyckel, leverantör, år) som uppdateras av svepet. Tappas registret kan original ändå spåras till rätt leverantör/år.

## 84. Dublett-jämförelse före arkivering
Valbart läge (Inställningar): när en dublett upptäcks visas en liten sida-vid-sida-förhandsgranskning («behåll i dublett» / «viska ändå») innan filen läggs i <leverantör>/dublett. Av som standard.

## 85. Årsväxel-hälsokontroll
Vår årsskift-kontroll: 31 december kontrollerar svepet att samtliga leverantörer har aktuell års-mapp + att inga tomma årsmappar finns i importmappen, och rapportar statusen i Loggen (engång per år).
