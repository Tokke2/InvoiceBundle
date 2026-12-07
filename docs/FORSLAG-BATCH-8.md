# Förslag batch 8 (ID 86–95) — beskod 70

> Kopia för arkivet. Förslaglistan levereras ALLTID i chatten
> (hård regel, beskod 12) — denna fil är bara en kopia.
> Tema: valuta/växelkurs (beskod 70 levererade valutaval med kurs)
> + arkiv/upplevelse.

## 86. Kursminne per leverantör
Leverantörsminnet (SMART IFYLLNING) sparar också leverantörens vanligaste valuta + kurs: nästa faktura från Pilkington förifylls med USD och 11,5 automatiskt — en valuta bara för den leverantören som har den.

## 87. «Hämta dagens kurs»-knapp
Valfri knapp i kursraden som slår upp dagens kurs från ECB/Riksbanken och fyller fältet (med källmärkning + datum i loggen). Kräver internet; av som standard — nuvarande manuelle kurser påverkas inte.

## 88. Valuta-kolumn i fakturalistan
Raderna visar «100 USD → 1 150 SEK» för poster i främmande valuta (kolumn Valuta/Kurs), så originalbeloppet och omvandlingen syns utan att öppna fakturan. SEK-rader visar som vanligt bara beloppet.

## 89. Kursöversikt i Inställningar
En lista över alla sparade kurser («USD: 11,5 — senast använd 2026-12-07», «GBP: 13,2 — 2026-11-14») med redigera/radera — full kontroll över vad appen förifyller, utan att vänta på nästa registrering.

## 90. Kursdatum på posten
Posten lagrar kursdatum (dagens datum som default utöver kursen) — man ser alltid VILKEN kursnivå som användes, viktigt när betalning sker veckor efter registrering.

## 91. Varning vid ovanlig kurs
Ändras kursen kraftigt mot senast använda (>2× eller <0,5×) visas en bekräftelse «Ovanlig kurs för USD (11,5 → 115,0) — stämmer det?» — skydd mot decimal- och skrivfel innan fakturan registreras.

## 92. Valuta-filter + summa per valuta i Historik
Historiken får ett valutafilter («visa bara USD») och en summarad per valuta: «USD: 4 fakturor, 500 USD (5 750,00 SEK)» — snabb avstämning mot utländska leverantörer.

## 93. Kurskolumn i årsrapporten
Årsrapporten (Leverantörsrapport) får en kolumn «i SEK» som summerar främmandevaluta-posterna omräknade med deras sparade kurser + en separat rad «varav valuta» under totalen.

## 94. Betal-kvitto med valutarad
Betalnings-PDF:en (fakturalistan) får en valutarad per främmandevaluta-rad («Pilkington 2015005897 — 100 USD @ 11,5 = 1 150,00 SEK») så avstämningen mot banken visar både valuta och kurs.

## 95. Årsskift-kontroll av valutaposter
Vår årsskift-kontroll (beskod 85) utökas: fakturor i främmande valuta utan kurs (gamla poster eller importerade) listas i Loggen så att inga poster saknar omräkningsunderlag inför bokslut.
