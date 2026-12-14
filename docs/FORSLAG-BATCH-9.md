# Förslag batch 9 (ID 96–105) — beskod 80

> Kopia för arkivet. Förslaglistan levereras ALLTID i chatten
> (hård regel, beskod 12) — denna fil är bara en kopia.
> Tema: fördjupning av beskod 80 — import, matchning och manuell
> registrering (stavfel-tolerans, parkeringsstäd, redigeringsdublett
> levererade i beskod 80; följande tar steget vidare).

## 96. Matchningsdialog visar känd post som förslag
När fakturanumret i en osäker fil redan finns i registret (annan leverantör/belopp) visar matchningsdialogen den kända posten som rad: «Fakturanr finns: X AB, 4 500,00, 2026-11-30 — registrera likadant?» Ett klick istället för att skriva om allt.

## 97. Senaste-värden förifylls per leverantör
Manuell registrering förifyller kategori, betalvillkor/förfallodagar och kurs från leverantörens FÖREGÅENDE registrerade faktura — tre fält som redan är rätt sju gånger av tio.

## 98. Släpp PDF:n på registreringsdialogen
Dra in en PDF på den manuella dialogen och appen läser av fakturanummer, belopp, datum och OCR som FÖRSLAG (fälten redigeras — det du skriver vinner alltid). Snabbaste vägen för fakturor som aldrig går via bevakningen.

## 99. «Osäkra»-kön får försökräknare + «hoppa över alltid»
Varje osäker fil visar hur många gånger den frågat; en knapp «Hoppa över alltid» (per fil, återkallbar i Inställningar) dödar eviga frågor om filer du medvetet lämnar.

## 100. Bulk-koppling av parkerade rader
Markera N osäkra rader i Import och välj «Koppla till leverantör…» — alla markerade får samma leverantör i EN dialog (t.ex. 12 Pilkington-filer på ett klick), sedan registreras de som vanligt rad för rad.

## 101. Veckosammanfattning i Loggen
En rad per vecka i Loggen: «N nya fakturor, M osäkra kvar, K mallträffar, J parkerade städade» — enkel uppföljning av att matchningen blir bättre, utan att läsa råloggen.

## 102. Dublett-frågan visar VILKEN post som krockar
Dubblettvarningen (ny registrering OCH redigering) visar kropposten: «X AB · 4 500,00 · registrerad 2026-11-30 (Obetald)» — så man ser direkt om det är en verklig dublett eller bara ett återanvänt nummer.

## 103. OCR-prefix som inlärt kännetecken
När en leverantör bekräftas flera gånger lär sig appen leverantörens OCR-nummer-prefix (t.ex. inledande siffergrupp) som extra identifierare — fler fakturor kopplas själva utan namnträff.

## 104. Prognosrad i Import-statusen
Statusraden visar var skanningsbatchen är på väg: «Tolkade 7 av 10 — 5 klarar sig själva, 2 frågor väntar» — ingen mer undran över vad skanningen hittat.

## 105. Självtest-knapp för mallvarianter
Knapp i mallvyn som kör LEVERANTÖRENS alla varianter mot de senaste registrerade fakturorna och flaggar varianter som «läser komplett men fel» (källan till fastnade osäkra filer) — städa i ett svep istället för att möta dem som frågor.
