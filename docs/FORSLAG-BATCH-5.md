# Förslag batch 5 — ID 56–65 (levererat vid beskod 40)

Milstolpe 40: 10 nya förslag som konkurrenterna saknar, lokalt-först.
Inga återbruk — ID 1–55 är låsta (`docs/25-NYA-FORSLAG.md`,
`docs/FORSLAG-BATCH-2.md`, `docs/FORSLAG-BATCH-3.md`,
`docs/FORSLAG-BATCH-4.md`).

## 56. Betalningsavstämning via bankexport

- **Vad:** Importera bankfil (CSV/camt.053) → inbetalningar auto-
  matchas mot öppna fakturor (fakturanummer/OCR/belopp+datum-
  heuristik i lokal regel-motor) och markeras Betald med
  betaldatum; oklara visad som lista för manuellt klick.
- **Varför:** Manuell Betald-markering försvinner; bokförings-
  jättar kräver full integration — lokal filimport saknas.
- **Prio:** P1.

## 57. Automatisk filnamnsstandard vid arkivering

- **Vad:** Arkiverade original döps om till valbar mall, t.ex.
  `Pilkington_2055227948_2024-05-03.pdf` (leverantör, fakturanr,
  datum) — sökbara i Utforskaren och i backup.
- **Varför:** Filnamn som `2055227948.pdf` säger inget; ingen
  konkurrent renamnar vid arkivering.
- **Prio:** P1.

## 58. Påminnelseflöde (svenska nivåer)

- **Vad:** Påminnelse → kravbrev per obetald faktura: generera
  påminnelse-PDF med dröjsmålsränta/avgift enligt svenska rutiner,
  spåra nivå per faktura, knappar i Fakturor.
- **Varför:** Kunder som betalar sent hanteras idag utanför appen.
- **Prio:** P2.

## 59. Års-/månadsspend-graf per leverantör

- **Vad:** 12-månaders stapeldiagram per leverantör (och totalt),
  trend mot föregående år, exportbar som PNG/CSV.
- **Varför:** Inköpsmönster syns idag bara som tal i tabeller.
- **Prio:** P2.

## 60. Foto → faktura (mobilkamera-inläsning)

- **Vad:** Fotografera pappersfaktura med mobilen (delad mapp)
  → perspektivrätning + skärpa före OCR-kedjan; träning av
  kant-/skugg-tolerans.
- **Varför:** Kvitton/pappersfakturor på språng; konkurrenter kräver
  skanner eller molntjänst.
- **Prio:** P2.

## 61. Kommandopalett (Ctrl+K)

- **Vad:** Ctrl+K öppnar sökbar palett med alla åtgärder (matcha,
  exportera, öppna mapp, bevakningar, inställningar) + senaste +
  favoriter; tangentbordsstyrd körning.
- **Varför:** Power-användare; ingen bokföringsapp har palett.
- **Prio:** P2.

## 62. Schemalagd lokal backup-zip av data/

- **Vad:** Valbar mapp + intervall: zip av hela `data/` (register,
  mallar, inlärning, felstatus) med N kvarvarande generationer;
  körs vid avslut eller tidpunkt.
- **Varför:** Release-backuper skyddar programmet — detta skyddar
  DATA; lokalt-först utan moln.
- **Prio:** P1.

## 63. Snabbfilter-favoriter

- **Vad:** Spara filterkombinationer med namn ("Pilkington obetalda
  >30d", "Krediter 2024") — ett klick återställer; favoriten
  visas som chip.
- **Varför:** Återkommande vyer klickas upp varje gång idag.
- **Prio:** P3.

## 64. Utskriftskö för original

- **Vad:** Välj flera fakturor → "Skriv ut original": alla i ordning
  i EN utskriftsdialog (duplex/sortering), koll att filerna finns.
- **Varför:** Pappersarkiv-typen vill skriva ut i bulk; idag är det
  en-faktura-i-taget.
- **Prio:** P3.

## 65. Auto-skapade leverantörsundermappar i Skanna-in-rot

- **Vad:** Ny leverantör registrerad → valbar rot "Skanna-in" får
  automatiskt en undermapp per leverantör (erbjuds, skapas inte
  tyst); bevakning av roten plus alla undermappar.
- **Varför:** Fysiska dokument sorteras i förväg rätt — matchar
  appens en-mapp-per-leverantör-modell.
- **Prio:** P3.

**Prioritering:** P1: 56, 57, 62 · P2: 58, 59, 60, 61 · P3: 63, 64, 65.
