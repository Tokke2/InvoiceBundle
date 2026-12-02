# Förslag batch 6 — ID 66–75 (levererat vid beskod 50)

Milstolpe 50: 10 nya förslag som konkurrenterna saknar, lokalt-först.
Inga återbruk — ID 1–65 är låsta (`docs/25-NYA-FORSLAG.md`,
`docs/FORSLAG-BATCH-2.md`, `docs/FORSLAG-BATCH-3.md`,
`docs/FORSLAG-BATCH-4.md`, `docs/FORSLAG-BATCH-5.md`).

## 66. Årsrapport per leverantör

- **Vad:** Tabell i Historik: antal fakturor + totalbelopp per leverantör och år, klickbar rad → Historik filtrerad på den leverantören/året.
- **Nyckla:** helt lokalt ur data/suppliers + betalda-filerna; ingen grafik-motor behövs, bara summering.
- **Var unik:** konkurrerande ekonomappar kräver molnrapporter — här räcker en knapp.

## 67. Förfallna fakturor-flagga

- **Vad:** Obetalda som passerat förfallodatum får röd "Förfallen n dagar"-flagga i Fakturor + en sammanställd summa "förfallet nu" i Dashboard.
- **Nyckla:** förfallodatum finns redan per post; ingen tjänst behövs.
- **Var unik:** aviseringar i konkurrensens apper kräver e-postkoppling.

## 68. Excel/CSV-export av betalda

- **Vad:** Knapp i Historik: "Exportera CSV" — betalda per valt år (datum, leverantör, nummer, belopp, betaldatum), öppnas direkt i Excel.
- **Nyckla:** lokal filskrivning, semikolon-separerad (svenskt Excel).
- **Var unik:** bokföringskoppling utan moln — Fil/Visma-filer byggs lokalt.

## 69. Sök-/filterruta i Import-granska-listan

- **Vad:** Textfält ovanför granska-tabellen: filtrera synliga rader på leverantör/fakturanummer/belopp direkt medan man skriver.
- **Nyckla:** befintlig tabellmodell + enkel strängmatchning.
- **Var unik:** granska-hantverk i stället för att bläddra i 10-radsfönstret.

## 70. Betalningskalender (månadsvy)

- **Vad:** Månadsvy i Dashboard: kommande förfallodatum per dag med beloppssumma och leverantör, klick → fakturan.
- **Nyckla:** befintlig due_date-data; renderas som enkel kalendertabell.
- **Var unik:** kalendern är lokal och visar bara vad som faktiskt väntar.

## 71. Import-statusöversikt i Dashboard

- **Vad:** Rad i Dashboard: "Import: 10 i granska · 1 342 parkerade · 6 osäkra · 128 registrerade" — live från bevakningen.
- **Nyckla:** WatchManager-statistiken finns redan; bara summera + länk till Import.
- **Var unik:** helhetsläget på ett ställe utan att öppna Import-fliken.

## 72. Leverantörsalias-hantering

- **Vad:** Leverantörsfliken: "Lägg alias" — namnvarianter (t.ex. "Pilkington" ↔ "Pilkington Glas AB") kopplas manuellt, matchningen slår upp dem.
- **Nyckla:** aliasmappningen (supplier_template_candidate_names) finns redan — den görs redigerbar.
- **Var unik:** manuell kontroll i stället för svartlådan "vi matchar vad vi vill".

## 73. Miniatyrförhandsvisning i Fakturor

- **Vad:** Hovring över en Fakturor-rad visar sida 1 av originalet som tooltip-bild (cachead, låg DPI).
- **Nyckla:** page_image_count/render finns redan; storleksbegränsad cache (REQ-K4-minne).
- **Var unik:** ingen annan lokal app visar fakturabilden direkt i tabelltooltip.

## 74. Makulerad med egen mapp

- **Vad:** Ny status "Makulerad" som i stället för att bara flagga flyttar originalet till <importmapp>/Arkiv/Makulerade/ (bekod 50-strukturen).
- **Nyckla:** samma base_dir-mekanik som Arkiv/<år>.
- **Var unik:** avslutade ärenden försvinner ur det obetalda-flödet utan att raderas.

## 75. Zebra-rader + valbar radhöjd

- **Vad:** Läsbeklädnad: växlande radfärg i alla tabeller + inställning för radhöjd (Liten/Normal/Stor) i Inställningar.
- **Nyckla:** ren Qt-styling, minne i settings.
- **Var unik:** kvalitetsdetaljer som gör tusentals-raders granskning mindre tröttande.
