# Förslag batch 4 — ID 46–55 (levererat vid beskod 30)

Milstolpe 30: 10 nya förslag som konkurrenterna saknar, hämtade ur
användarens egna loggar (minnespress, nätverksdiskar) + de två
muntligt köade. Inga återbruk — ID 1–45 är låsta
(`docs/25-NYA-FORSLAG.md`, `docs/FORSLAG-BATCH-2.md`,
`docs/FORSLAG-BATCH-3.md`).

## 46. Kredit-KPI-panel

- **Vad:** Ny panel i Fakturor: åldersfördelning av obetalda
  fakturor (0–30/31–60/61–90/90+), senbetalningsgrad och genomsnittlig
  dröjtijd per kund, trend mot föregående period.
- **Varför:** Muntligt köat av användaren. Direkt affärsvärde som
  generiska bokföringsprogram inte ger i fakturaflödet.
- **Prio:** P2.

## 47. Logotyp-konfidensvisning

- **Vad:** Visar hur säker logotypmatchningen är per mall (procent +
  miniatyrbild av det som hittades) och låter användaren rätta direkt
  när konfidensen är låg, så att mallen lär sig rätt.
- **Varför:** Muntligt köat. Ingen konkurrent visar OCR/logotyp-
  säkerhet transparent — det bygger förtroende för automatiseringen.
- **Prio:** P2.

## 48. Betalningsprognos / kassaflöde 30–60–90 dagar

- **Vad:** Förväntat inflöde nästa 30/60/90 dagar, baserat på
  förfallodatum + varje kunds historiska betalningsdröjtijd.
- **Varför:** Användare med leverantörsfakturaflöden vill veta vad
  som kommer in — konkurrenter visar bara "obetalda" utan prognos.
- **Prio:** P1.

## 49. Nätverksdisk-hälsocheck

- **Vad:** Bevakade mappar på nätverksvägar (t.ex. Z:) testas innan
  varje skanningsrunda; otillgänglig disk → skanningen parkeras och
  en tydlig varning visas i stället för felstorm (som WinError 1450
  i loggen 2026-11-26), automatisk återupptagning när disken svarar.
- **Varför:** Direkt ur användarens egen fellogg — konkurrenter
  kraschar eller spammar loggen på flakande nätverksdiskar.
- **Prio:** P1.

## 50. Energisparläge vid minnespress

- **Vad:** När systemminnet är lågt: skanningsrundor pausas, full gc
  körs, tunga tidsättningsjobb skjuts upp — allt återupptas när
  minnet frigjorts. Kompletterar import-återhämtningen (beskod 30).
- **Varför:** MemoryError-loggen 2026-11-30 visar behovet; ingen
  konkurrent hanterar minnespress aktivt.
- **Prio:** P1.

## 51. Bedrägeri-/avvikelsevarningar

- **Vad:** Varningar vid ändrat bankkonto/IBAN för en känd
  leverantör, samma fakturanummer hos olika leverantörer, onormalt
  belopp jämfört med historiken.
- **Varför:** Fakturabedrägerier mot småföretag ökar; bokförings-
  jättar varnar bara om dubletter, inte om kontobytten.
- **Prio:** P2.

## 52. Leverantörs-ARB-score (arbetsbörda)

- **Vad:** Ranking: vilka leverantörer skapar mest manuellt arbete
  (matchningsfrågor, osäkra OCR-sidor, manuella rättningar) + knapp
  "Skapa mall" direkt från rankningen.
- **Varför:** Gör automatiseringen mätbar och riktad — konkurrenter
  visar ingen arbetsbörda per leverantör.
- **Prio:** P2.

## 53. Svenska OCR-nummer + autogiroreferens

- **Vad:** Generera kontrollsifferkorrigerade OCR-nummer (Länsgiro/
  Bankgiro-regler) och autogiroreferenser på utgående fakturor.
- **Varför:** Ren svensk nisch som internationella verktyg saknar.
- **Prio:** P3.

## 54. Fakturakalender (månadsvy)

- **Vad:** Månadsvy med förfallodatum och betalningar, dragspel till
  dagsvy; appens inbyggda alternativ till .ics-export (förslag 40).
- **Varför:** Visuell överblick som listvyer inte ger.
- **Prio:** P3.

## 55. Momsrapport per period

- **Vad:** Svenska momsperioder: ingående/utgående moms per kvartal
  eller månad, export CSV/PDF redo för bokföring/deklaration.
- **Varför:** Konkurrenter kräver bokföringsprogram för detta;
  lokal-först-appen kan leverera rapporten själv.
- **Prio:** P3.

**Prioritering:** P1: 49, 50, 48 · P2: 46, 47, 51, 52 · P3: 53, 54, 55.
