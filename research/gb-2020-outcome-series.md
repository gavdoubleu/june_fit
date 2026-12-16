# GB 2020 death and hospital-admission series to fit against

Issue: #74 (child of #73, "COVID 2020: plan the first Fit"). Question: which official series of COVID deaths and hospital admissions cover GB from February to July 2020 and could be Targets? For each: definition, geography and how it maps to the world's 11 **Regions** (the 9 English ONS regions + Wales + Scotland), date basis, earliest date, revisions/lags, download location, and coverage per **Nation**.

Run window: 2020-02-01 to 2020-07-31. The choice of Targets is left to #77. This note lists what exists and how good each series is.

## Starting point (my_june, branch `covid-2020-policy-timeline`)

- `data/infection_seeds_evidence/` already extracts the **UKHSA archive's redistribution of the ONS/NRS death-certificate series** (`newDailyNsoDeathsByDeathDate`) for all 11 Regions, daily, by date of occurrence, by usual residence, COVID "involving" basis. It reconciles to the ONS Aug-2020 release within 0–1.6% per region for March, and to NRS Table 11 exactly for Scotland. [my_june README][mj-seeds]
- `data/infection_outcome_rates_evidence/` extracted `nation_newAdmissions` and found the archive's **age-banded admissions files empty** and the nations' admission definitions incomparable. [my_june outcome sources][mj-outcome]
- `docs/covid_uk_case_numbers_timeline.txt` says hospital admissions and ONS occurrence deaths "not looked at for this window". It also says the live UKHSA API is England-only since Dec 2023. **So use the archive zips, not the live API, for Scotland and Wales.** [timeline][mj-timeline]

New work for this note: I downloaded `deaths.zip` and `healthcare.zip` from the UKHSA archive, the NHS England sitrep workbooks and the NHS England hospital-deaths file, and queried PHS open data. Totals quoted below are my sums over 2020-02-01 to 2020-07-31 of the file named.

## Deaths

### D1. Death-certificate deaths by date of occurrence (ONS / NRS), via the UKHSA archive

- **Definition:** deaths where COVID-19 is mentioned anywhere on the death certificate ("involving"). No test needed. All settings (hospital, care home, home). [dashboard metric doc `deathsDailyNSO`][meta-nso]
- **Geography:** England by the 9 ONS regions (`region_newDailyNsoDeathsByDeathDate.csv`); Wales and Scotland in `nation_newDailyNsoDeathsByDeathDate.csv`. Allocated to **usual residence**. [meta-nso] **Maps 1:1 onto all 11 Regions.**
- **Date basis:** date of death (occurrence). ONS counts occurrences "based on deaths registered up to a later registration date to take into account registration delay". [meta-nso]
- **Earliest date:** England 2020-01-30 (first non-zero, South East); Scotland 2020-03-12; Wales 2020-03-15. Every day of the run window has a row for England and its regions. Scotland and Wales rows start on their first death.
- **Feb–Jul 2020 totals:** England 49,660; Scotland 4,213; Wales 2,547. The nine region files sum to England.
- **Revisions/lags:** at the time, deaths registered by a Friday were published 11 days later. [meta-nso] Late registrations raise occurrence counts, so early vintages undercount. The archive is frozen in late 2023 (last date 2023-11-17), so the 2020 values are effectively final. my_june measured a +0–1.6% revision between the Aug-2020 ONS vintage and the archive. [mj-seeds]
- **Download:** `https://archive.ukhsa-dashboard.data.gov.uk/coronavirus-dashboard/deaths.zip` (≈73 MB). [archive page][ukhsa-archive] Already extracted to `my_june/data/infection_seeds_evidence/deaths_by_xlgu.csv` (`source_id = ukhsa_archive_nso_daily`). The archive page warns the datasets were not fully validated and that regional totals may fall short of England's. [ukhsa-archive]
- **Primary producers:** ONS "Deaths registered weekly in England and Wales" / "Death registrations and occurrences by local authority and health board". NRS "Deaths involving coronavirus (COVID-19) in Scotland", whose weekly workbook Table 11 gives daily occurrences from 12 Mar 2020. [mj-sources]
- **Nations:** England ✓ (by region), Scotland ✓, Wales ✓.
- **Related cuts:** the place of death (hospital / care home / home) is published weekly, not daily. ONS LAHB occurrences cover the 9 regions and Wales; NRS Table 4 covers Scotland, on a registration basis only. **No region × age cut below annual exists.** [mj-seeds]

### D2. Deaths within 28 days of a positive test, by date of death (UKHSA / PHS / PHW)

- **Definition, England:** a positive test, then death within 28 days of the first positive test, from any cause. Produced by UKHSA from linked sources. [dashboard metric doc `deaths28Days`][meta-28]
- **Definition, Scotland:** NRS-registered deaths in all settings with a lab-confirmed positive test in the 28 days before death. [meta-28]
- **Definition, Wales — not like-for-like:** PHW counts deaths of hospitalised patients in Welsh hospitals, or of care-home residents, with a lab-confirmed positive test where the clinician suspects COVID-19 was a causative factor. It **excludes other settings and Welsh residents who died outside Wales**. "The majority" of these deaths occur within 28 days of a positive test. [meta-28]
- **Geography:** England by the 9 ONS regions (`region_newDeaths28DaysByDeathDate.csv`), by residence. **Maps 1:1** onto the English Regions; Scotland and Wales are national files. On 16 June 2021 the regional allocation changed to use address at registration first, which revised historical regional counts. [meta-28]
- **Date basis:** date of death (`…ByDeathDate`). A `…ByPublishDate` variant also exists; the archive page says publish date "is not a reliable indicator of trends over time". [ukhsa-archive]
- **Earliest date:** England 2020-03-02; Scotland 2020-03-12. Wales has a lone 1 on 2020-01-02, then zeros to 2020-03-16. That looks like a data artefact.
- **Feb–Jul 2020 totals:** England 36,721; Scotland 2,549; Wales 1,567. That is **74%, 61% and 62%** of D1 respectively. The gap is the deaths with no test, largely in care homes during spring 2020, when community testing was scarce.
- **Revisions:** by-death-date values were "continually updated". The archive vintage is final.
- **Download:** same `deaths.zip`.
- **Nations:** England ✓ (by region), Scotland ✓, Wales ✓ but on a different definition.
- **Fitting implication:** this series counts the **ascertainment** of deaths as well as the deaths. Early in 2020 that depended on test availability, which the model does not represent.

### D3. Legacy "deaths with a positive test" by date of death (England)

`region_newDeathsByDeathDate.csv` / `nation_newDeathsByDeathDate.csv` hold the pre-August-2020 England definition: any death after a positive test, with no time limit. It runs 2020-02-19 to 2021-06-22. Feb–Jul England total: 41,809. Scotland is blank; Wales duplicates its D2 figures. It is superseded by D2 and uses the same ascertainment logic, so it is **not a candidate**. It is listed only so the file is not mistaken for something else.

### D4. NHS England hospital deaths (COVID-19 Patient Notification System)

- **Definition:** deaths **in hospitals in England** of patients who tested positive. From 19 June 2020, only a positive test within 28 days of death, or COVID on the certificate. Deaths with COVID on the certificate but no positive test are reported separately, for deaths from 24 Apr 2020, in the region table only. **Excludes care homes and other settings.** [NHSE deaths page][nhse-deaths]
- **Geography:** 7 **NHS regions**, NHS trust, and age group. Assigned by the **provider (hospital) location**, not residence.
- **Date basis:** date of death. Recent days were revised as test results arrived. [nhse-deaths]
- **Earliest date:** 2020-03-01. Discontinued; the last file is 30 Mar 2023.
- **Feb–Jul 2020 totals (positive-test table):** England 29,455. By region: East of England 3,421; London 6,170; Midlands 5,882; North East and Yorkshire 4,303; North West 4,854; South East 3,544; South West 1,281.
- **Download:** `https://www.england.nhs.uk/statistics/wp-content/uploads/sites/2/2023/03/COVID-19-total-announced-deaths-30-March-2023.xlsx`. Sheets `Tab1 Deaths by region`, `Tab3 Deaths by age`, `Tab4 Deaths by trust`.
- **Nations:** England only.
- **Fitting implication:** this is the closest match to the engine's `dead_hospital` tag. But the geography is NHS-region and provider-based, it has the same test-ascertainment issue as D2, and it has no Scotland or Wales counterpart.

## Hospital admissions

### A1. England: NHS England COVID-19 daily sitrep (admissions + inpatient diagnoses)

- **Definition:** two collected items.
  - "Patients admitted with COVID-19 in last 24 hours": known positive at admission.
  - "Inpatients diagnosed with COVID-19 in last 24 hours": the first positive test within the admission, counted when the result reached the trust. It includes patients tested before admission whose result came back afterwards. [NHSE publication definitions][nhse-defs]
  - The dashboard's `newAdmissions` for England combines the two. Inpatients diagnosed after admission are reported as admitted on the day before their diagnosis. Coverage is all NHS acute, mental health and LD trusts plus NHS-commissioned independent providers. [dashboard metric doc `admissions`][meta-adm]
  - **Diagnoses include hospital-acquired infections**, so the series is not purely community-to-hospital flow. In the sitrep workbook, diagnoses are 87,612 of the 112,481 combined total for 19 Mar–31 Jul (78%).
- **Geography:** 7 **NHS England regions** and NHS trust, by **provider location**. In the archive, `nhsRegion_newAdmissions.csv` has the regions and `nhsTrust_newAdmissions.csv` has the trusts. **The archive's `region_newAdmissions.csv` (9 ONS regions) exists but is blank for every 2020 row.** There is no residence-based or ONS-region admissions series for 2020.
- **Mapping NHS regions to Regions (not 1:1):**
  - Midlands = East Midlands + West Midlands.
  - North East and Yorkshire = North East + Yorkshire and The Humber, **plus North Cumbria**. The workbook files North Cumbria Integrated Care (RNN) under NE&Y, although Cumbria is in the ONS North West.
  - London, South West, South East, East of England and North West are near-coterminous, with edge effects. For example, Milton Keynes University Hospital (ONS South East) is filed under NHS East of England. Tameside and Glossop (Glossop is in ONS East Midlands) is filed under North West.
  - So the 9 English Regions collapse to **7 NHS-region targets**. The model's Regions would be summed (EM+WM, NE+Y&H) and the small boundary mismatches accepted. A trust-to-region reassignment is possible but still provider-based.
- **Date basis:** report date, with each day's figure covering the previous 24 hours. The dashboard shifts it one day back to the admission date ("On 21 August 2020 a 1 day lag behind NHS reporting was corrected"). [meta-adm] My comparison of the sitrep workbook with the archive's England series matches best at a one-day shift (mean absolute difference 28/day at lag −1, against 66/day unshifted). It is not identical, because the two are different vintages.
- **Earliest date:**
  - The current collection began 20 March 2020. [NHSE hospital activity][nhse-ha]
  - The regional and trust workbook starts 2020-03-19. The archive's England and NHS-region series starts 2020-03-17.
  - A separate England-only "March 2020" sheet runs from 2020-03-10. Its own note says data before 20 March come from three successive collection systems with "data quality issues", and that the admissions definition changed on 17 March. [nhse-ha]
  - **Nothing exists before 10 March, and nothing usable before about 19 March.**
- **Age:** the sitrep workbook has admissions and diagnoses in **age bands 0–5, 6–17, 18–64, 65–84, 85+, by NHS region and trust, from 19 Mar 2020**. The archive's `…ByAge` files are empty (my_june's negative result); NHS England's own workbook is not.
- **Revisions:** management information. "No revisions have been made to the dataset"; trusts correct errors in the next day's data. [nhse-defs] One known gap: on 9 Apr 2020 the dashboard added an estimated 597 Barts patients that the NHSE file does not include. That note is about beds occupied. (sitrep workbook, 'Data quality notes' sheet)
- **Feb–Jul 2020 totals (archive `nhsRegion_newAdmissions`):**

  | NHS region | admissions |
  | --- | ---: |
  | London | 25,008 |
  | Midlands | 21,842 |
  | North West | 18,892 |
  | North East and Yorkshire | 16,731 |
  | South East | 14,202 |
  | East of England | 10,318 |
  | South West | 6,107 |
  | **England** | **113,100** |

- **Download:**
  - The NHS England "COVID-19 Hospital Activity" page; the file for this window is `Covid-Publication-06-04-2021-up-to-200731-DQnotes.xlsx`, sheets `Admissions Total`, `Diagnoses Total` and age sheets. [nhse-ha]
  - The NHSE `March-20-data.xlsx`.
  - Or `healthcare.zip` in the UKHSA archive (≈29 MB).
- **Nations:** England only.

### A2. Scotland: Public Health Scotland daily COVID-19 admissions

- **Definition:** admissions of patients who tested positive in the 14 days before admission, on the day of admission, or during their stay. [meta-adm] The weekly health-board measure that started in Sept 2020 uses a different definition. [PHS open data][phs]
- **Geography:** **Scotland only** for daily 2020 data. Health-board admissions are weekly, from 11 Sep 2020. That is fine for this fit: Scotland is a single Region.
- **Date basis:** admission date.
- **Earliest date:** 2020-03-01.
- **Revisions — large:** the UKHSA archive's Scotland series sums to **6,023** for Feb–Jul 2020. The current PHS open-data file (`daily_covid_admissions_20231004.csv`, archived 12 Oct 2023) sums to **4,515** for the same window. That is a 25% downward restatement, with the peak on 1 Apr 2020 at 187. I did not find the change log that explains it; likely candidates are relinkage or a definition change. **Whichever vintage is used must be pinned.**
- **Download:** PHS open data "COVID-19 in Scotland", resource "Daily COVID-19 Hospital Admissions" (`bb4d083b-7b92-4722-85a3-a9b58af1f794`), or the UKHSA archive's `nation_newAdmissions.csv`. [phs]

### A3. Wales: Welsh Government COVID-19 related admissions

- **Definition:** **suspected or confirmed** COVID-19 admissions. These are daily management information from health boards, counted 9am to 9am. [Welsh Government release][wg]
- **Definition changes inside the run window:**
  - From June 2020, elective patients suspected of COVID-19 were counted even if they later tested negative.
  - From 29 June, electives were counted only if positive on arrival, and transfers between acute and community hospitals were excluded.
  - From 3 July, only emergency admissions were counted. [wg] [meta-adm]
  - The dashboard says plainly: "The numbers of admissions are not comparable with other nations." [meta-adm]
- **Geography:** Wales, and by Local Health Board on StatsWales. Wales is one Region.
- **Earliest date:** StatsWales and Welsh Government series begin **1 April 2020**. [wg] The UKHSA archive has Wales from 2020-03-22.
- **Feb–Jul 2020 total (archive):** 12,542. That is about 4.9 admissions per death-certificate death, against 2.3 for England. The ratio shows the suspected-case inflation. [mj-outcome]
- **Download:** StatsWales "NHS activity and capacity during the coronavirus pandemic" catalogue; or UKHSA archive `nation_newAdmissions.csv`.
- **Fitting implication:** a weak Target for this window. Confirmed-only admissions for Wales from spring 2020 were not found.

### A4. Patients in hospital (bed occupancy), all three Nations

This is not an admissions series. It is listed because it is the one hospital measure every Nation published. Sources: `nation_hospitalCases.csv` (England from 2020-03-20, Wales from 2020-03-23, Scotland from 2020-03-27) and `nhsRegion_hospitalCases.csv` (England, 7 NHS regions, from 2020-03-20). Using it as a Target needs the model to emit occupancy, i.e. length of stay. The definitions also differ by nation: England counts confirmed only, Wales confirmed plus suspected, and Scotland's definition changed during 2020. The Scotland definition was not verified here.

## Comparison

| Series | Definition | Geography → Regions | Date basis | Starts (non-zero) | Feb–Jul 2020 E / S / W | Nations | Revisions |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **D1** ONS/NRS death certificates (UKHSA archive) | COVID on certificate, any setting | 9 ONS regions + W + S = **all 11, 1:1**, residence | occurrence | E 30 Jan, S 12 Mar, W 15 Mar | 49,660 / 4,213 / 2,547 | E S W | late registrations; archive vintage final |
| D2 Deaths ≤28 d of positive test | test + death ≤28 d (W: PHW clinician-attributed, hospital + care home) | 9 ONS regions + W + S, residence | death date | E 2 Mar, S 12 Mar, W 16 Mar | 36,721 / 2,549 / 1,567 | E S W (W not comparable) | regional reallocation 2021; final |
| D4 NHSE hospital deaths | in-hospital, positive test | 7 NHS regions / trusts, provider | death date | 1 Mar | 29,455 / – / – | E only | revised as tests arrive; final |
| **A1** NHSE admissions + diagnoses | confirmed; includes hospital-onset | 7 NHS regions / trusts, provider; **9 → 7, not 1:1** | admission (report − 1 day) | 17–19 Mar (unusable before ≈19 Mar) | 113,100 / – / – | E only | none (management information) |
| A2 PHS admissions | positive ≤14 d before or during stay | Scotland | admission | 1 Mar | – / 6,023 (archive) or 4,515 (PHS 2023) / – | S | **restated −25%** |
| A3 Welsh Government admissions | confirmed **+ suspected**; rule changes 29 Jun and 3 Jul | Wales (LHB available) | 9am–9am report | 1 Apr (StatsWales), 22 Mar (archive) | – / – / 12,542 | W | management information |

## Which look strongest as Targets (input to #77, not a decision)

- **Deaths: D1 is the clear front-runner.**
  - It is the only series that is consistent across all 11 Regions at Region resolution, by residence, and on an occurrence basis.
  - It does not depend on test availability, the key distortion in spring 2020.
  - It matches what the engine emits (deaths by date of occurrence, charged to home Region). It is already extracted and reconciled in my_june.
  - Its known gaps: there is no age cut below annual, and no daily place-of-death cut. Place of death is weekly, and registration-based for Scotland.
- **Admissions: there is only one usable series, A1, and it covers England only, at NHS-region (7) resolution, by provider, from about 19 March.**
  - Scotland (A2) is national, needs a pinned vintage, and is roughly comparable to England in definition.
  - Wales (A3) counts suspected cases, starts 1 April, and changes definition mid-window. It is a poor Target.
  - The realistic options for #77 are:
    1. admissions as a Target for England only, at NHS-region level, with model Regions summed EM+WM and NE+Y&H;
    2. the same at England level;
    3. England (NHS regions) + Scotland, with Wales omitted.
  - In every case the window starts about 19 March, so admissions say nothing about February or early March growth. Deaths must carry that.
- **Open question:** A1 includes hospital-onset diagnoses (78% of the combined count were inpatient diagnoses in this window; that item mixes community infections whose result arrived after admission with genuinely hospital-acquired ones, and the sitrep does not separate them). If the model only produces community-acquired admissions, there is a definitional mismatch to resolve in #77.

## Sources

[mj-seeds]: ~/Work/my_june/data/infection_seeds_evidence/README.md
[mj-sources]: ~/Work/my_june/data/infection_seeds_evidence/sources.csv
[mj-outcome]: ~/Work/my_june/data/infection_outcome_rates_evidence/sources.csv (row `ukhsa_dashboard_archive`)
[mj-timeline]: ~/Work/my_june/docs/covid_uk_case_numbers_timeline.txt
[ukhsa-archive]: https://ukhsa-dashboard.data.gov.uk/covid-19-archive-data-download (zips at https://archive.ukhsa-dashboard.data.gov.uk/coronavirus-dashboard/{deaths,healthcare}.zip)
[meta-nso]: https://github.com/UKHSA-Internal/coronavirus-dashboard-metadata/blob/master/modals/base/deathsDailyNSO.md
[meta-28]: https://github.com/UKHSA-Internal/coronavirus-dashboard-metadata/blob/master/modals/base/deaths28Days.md
[meta-adm]: https://github.com/UKHSA-Internal/coronavirus-dashboard-metadata/blob/master/modals/base/admissions.md
[nhse-ha]: https://www.england.nhs.uk/statistics/statistical-work-areas/covid-19-hospital-activity/ (files `Covid-Publication-06-04-2021-up-to-200731-DQnotes.xlsx`, `March-20-data.xlsx`)
[nhse-defs]: https://www.england.nhs.uk/statistics/wp-content/uploads/sites/2/2022/04/Publication-definitions-Apr22.pdf
[nhse-deaths]: https://www.england.nhs.uk/statistics/statistical-work-areas/covid-19-deaths/
[phs]: https://www.opendata.nhs.scot/dataset/covid-19-in-scotland/resource/bb4d083b-7b92-4722-85a3-a9b58af1f794
[wg]: https://gov.wales/node/39837 (Welsh Government, "NHS activity and capacity during the coronavirus (COVID-19) pandemic: 10 June 2021"); StatsWales catalogue https://statswales.gov.wales/Catalogue/Health-and-Social-Care/NHS-Hospital-Activity/nhs-activity-and-capacity-during-the-coronavirus-pandemic

Not verified here: the reason for PHS's 25% restatement; Scotland's 2020 occupancy definition; NISRA (Northern Ireland, out of scope).
