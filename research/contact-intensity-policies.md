# Contact-intensity measures as JUNE2 Policies

Resolves #82 (child of #73, "COVID 2020: plan the first Fit"). The question: how could face coverings, distancing and similar measures become Policies for the GB 2020 first-wave Fit (run window 2020-02-01 to 2020-07-31)?

Sources: local checkouts of JUNE2 (HEAD `0072654`) and my_june (branch `covid-2020-policy-timeline`), the gb_2020 world (`/nobackup/klcn31/covid_fit/gb_2020/world_state_gb_2020.h5`), legislation.gov.uk and gov.scot / gov.wales, and the primary studies cited in section 4. I changed nothing in JUNE2 or my_june. Paths are relative to each repo's root.

## TL;DR

- **JUNE2 can already express these measures.** It does not need a new `PolicyAction` field. Since `c68958f` "Add transmission policy modifiers (#32)" (2026-09-18), a temporal policy can carry a `transmission_effects_file`. That is a CSV of multipliers on four channels: `source_infectiousness` and `target_susceptibility` (person scope), and `contact_intensity` and `environmental_risk` (venue scope). Venue rows are selected by `filter.venue_type` and `filter.geo_unit.XLGU`. This is the "dated per-venue beta multiplier", and it is configuration only.
- **my_june's `docs/inexpressible_measures.md` §3 is stale.** It was verified at JUNE2 `47e8193` (2026-08-19), which predates `c68958f`. `policies.yaml`'s header was re-verified at `4589299`, which includes the feature, but the inexpressible doc and CONTEXT.md "Expressible" were not updated. Face coverings and the 2 m / 1 m+ rule are now Expressible as venue-scope `contact_intensity` multipliers. Rule of 6, curfews and outdoor-only hospitality are still not, and are out of the window anyway.
- **Recommended encoding:** transmission-only temporal policies, one per Nation × measure × start date, with no `applies_to` and `compliance_rate: 1`. Each gets venue rows on the `respiratory` mode, with the population's wearing rate folded into the multiplier: `m = (1 − c·s)(1 − c·w)` for masks. That comes to about 5 policies and a CSV of about 50 rows. No engine change is needed.
- **The measures barely touch the window.** Transport masks run 15 Jun (England), 22 Jun (Scotland) and 27 Jul (Wales) to 31 Jul. Shop masks run 10 Jul (Scotland) and 24 Jul (England). Wales has none in the window. That is the last 5–47 days of a 182-day run, while incidence was at its trough. The 1 m+ relaxation (England 4 Jul, Scotland 10 Jul) lands in the same weeks.
- **The evidence supports a modest effect.** For community masks, the randomised evidence is a 0–20% reduction in infection, and the observational evidence is roughly 20–50% of R. Distancing has only one meta-analysis (Chu 2020), and it is observational and of low certainty. On transport and grocery venues alone, the whole-population effect will be small.
- **Recommendation (the include/exclude decision is still to be made):** if masks are included, include them as fixed, non-fitted multipliers. Do not fit them: one or two late-window weeks cannot identify them. Defer distancing. A constant 2 m effect from 23 Mar is degenerate with the lockdown compliance rates and with β. The 1 m+ step is confounded with hospitality reopening, which the config already models at full intensity.

## 1. Measures in force in GB, 1 Feb – 31 Jul 2020

The world has three Nations (11 XLGUs: 9 English regions, `Wales`, `Scotland`; there is no NI). The venue types the measures touch exist in it. `bus_line` (17,716), `train_line` (3,806) and `tube_line` (144) are the transport venues. `grocery` (16,601) is the only shop type: non-essential retail is absent, as `inexpressible_measures.md` §6 notes. `pub` and `cinema` are the hospitality types. All of these sit at MGU geography with no parent venue, so an XLGU ancestor filter resolves for each of them. I measured this from the world file.

| Measure | England | Scotland | Wales | Venues in world | Source |
|---|---|---|---|---|---|
| Face coverings mandatory on public transport | 15 Jun | 22 Jun | 27 Jul | `bus_line`, `train_line`, `tube_line` | my_june timeline rows 15 Jun, 19–22 Jun; Wales: SI 2020/803 reg 3, in force 27 Jul, inserting reg 12A into SI 2020/725 ([legislation.gov.uk](https://www.legislation.gov.uk/wsi/2020/803/2020-07-25); [gov.wales](https://gov.wales/all-passengers-wear-face-coverings-public-transport-wales-monday-july-27)) |
| Face coverings mandatory in shops | 24 Jul | 10 Jul | none in window (14 Sep) | `grocery` | my_june timeline row 24 Jul ("Wales then had no equivalent shop mandate") |
| 2 m distancing | from 23 Mar (advice from 16 Mar) | same | same; Wales kept 2 m in regulation (SI 2020/725 reg 12) through the window | all non-household venues that stay open | timeline rows 16 Mar, 13 May |
| Relaxation to "1 m+" with mitigation | 4 Jul (announced 23 Jun) | 10 Jul (SSI 2020/210, in force 10 Jul; sector exemptions for transport, hospitality and retail) | none in window | `pub`, `cinema`, `grocery`, transport | timeline rows 23 Jun → 4 Jul; [SSI 2020/210](https://legislation.gov.uk/ssi/2020/210/regulation/2/made?view=plain); [gov.scot Phase 3 update](https://gov.scot/publications/coronavirus-covid-19-framework-decision-making-scotlands-route-map-through-out-crisis-phase-3-update/pages/2) |
| "COVID-secure" venue conditions (table service, capacity limits) | 4 Jul with reopening | 15 Jul indoor hospitality | 3 Aug (outside the window) | `pub`, `cinema` | `inexpressible_measures.md` §5 |

The Scottish hospitality 1 m exemption has conflicting dates within the gov.scot Phase 3 update: 10 Jul on one page and 15 Jul on another. Indoor hospitality reopened on 15 Jul, and `policies.yaml` already uses that date, so take 15 Jul for pubs. The 24 Sep expansion of mask rules, Rule of 6 and curfews all fall after the window.

**Days in the window each measure covers** (the window ends 31 Jul): transport masks cover 47 days in England, 40 in Scotland and 5 in Wales. Shop masks cover 8 days in England and 22 in Scotland. The 1 m+ relaxation covers 28 days in England and 22 in Scotland. That is at most 26% of the run, all of it in the low-incidence tail.

**Compliance data.** The ONS figures are already quoted in the timeline. In late July, 74% of adults in England and 97% in Scotland had worn a face covering while shopping. By August, at least 95% of GB adults who left home used one. The figures for June transport are in section 4.

## 2. What JUNE2 offers today

### The mechanism

- `PolicyTransmissionEffect` covers four channels and two scopes (`include/epidemiology/transmission_modifiers.h:14-34`).
- The YAML key is `transmission_effects_file`, on symptom or temporal policies (`src/loaders/policy_loader.cpp:715-724`, `:758-767`). A policy with the file and no location action gets `has_location_override = false` (`policy_loader.cpp:717`, `:760`). `actionApplies` then returns false at once (`include/epidemiology/policy.h:849`), so the policy only changes transmission.
- The CSV parser is `parseEffects` (`src/loaders/policy_loader_transmission.cpp:128-210`). Its required columns are `scope, transmission_mode, effect_channel, multiplier`. It takes an optional `policy` column, so one shared CSV can serve many policies, and `filter.*` columns as criteria. Rank 0 reads the file and broadcasts it (`:230-279`), so it is MPI-safe.
- Venue effects are rebuilt per venue whenever the set of active policy windows changes (`src/epidemiology/policy.cpp:601-625`, `:650-660`). They are applied in the force of infection at `src/interaction/interaction_manager_venue.cpp:418-421`, which is `weighted *= contact_intensity * environmental_risk` per mode. They also apply in the carriage (partial-presence) path that transport lines use (`interaction_manager_partial_presence.cpp:121-124`), and to sibling-subvenue transmission through the **parent** venue (`interaction_manager_venue.cpp:494-497`).
- Venue criteria accept `venue_type`, `geo_unit_id`, `id`, `properties.*` and `geo_unit.<LEVEL>` (`src/core/config.cpp:554-600`, `:1403-1425`).
- USER_GUIDE.md:736-780 documents the feature, and `configs/config_2021/policies.csv` is a worked example. It ships `mask_wearing` (person, 0.70 source / 0.80 target) and `social_distancing` (venue `contact_intensity` 0.75).

### Constraints that shape the design

1. **A venue effect must sit on a temporal policy with `compliance_rate: 1` and no `applies_to`** (`policy_loader_transmission.cpp:185-192`; `policy.cpp:502-515`). Partial compliance therefore cannot be latched per person on a venue effect. Fold it into the multiplier as an expected value instead. Masks act on the source and the target independently, so the mean pair factor at a venue where a fraction `c` wear masks is `(1 − c·s)(1 − c·w)`, where `s` is source control and `w` is wearer protection. That is exact in expectation for a mean-field venue. Per-person heterogeneity is lost, but within a well-mixed bin it would only matter through the variance.
2. **A person-scope effect applies at every venue, including the household** (`policy.cpp:560-599` builds one modifier per person, whatever the venue). Person-scope masks would therefore wrongly suppress household transmission. They can be used for a symptom-scoped measure, but not for "masks on buses".
3. **A CSV `filter.*` cell only parses as `==`** (or as numeric `<`, `>` or ranges; `src/utils/filtering.cpp:16-90`). There is no `in` or `!=` for names. England is nine XLGUs, so each England row has to be repeated nine times with `filter.geo_unit.XLGU = London`, `North West`, and so on. For example, transport masks in England take 3 venue types × 9 regions = 27 rows. This is mechanical but easy to get wrong. Generate the rows with a script, or check that every row has a `policy` value.
4. **Every venue-effect policy takes one of each person's 32 applicable-policy slots.** With no `applies_to`, `precomputePolicyApplicability` sets the policy's bit for every person (`policy.cpp:957-966`). The cap is `kMaxApplicablePoliciesPerKind = 32` (`include/core/applicable_policy_state.h:21`). `policies.yaml` says nobody matches more than 17 today. Five more policies leave headroom, but this is the budget ADR 0001 is already watching, and the 128-policy list cap (41 used) is also involved.
5. **Sibling subvenues read the parent's modifier.** None of the venue types above has a parent, but a distancing row for `office` or `classroom` would also need a row for `company` or `school`. Without it, cross-subvenue transmission is not scaled.
6. **Multipliers multiply.** All active matching rows from all active policies multiply together (USER_GUIDE.md:776). A "2 m" policy and a "masks" policy overlapping on `grocery` compound, which is the intended behaviour. A single venue/channel/criteria tuple duplicated within one policy is rejected.
7. **Mode choice.** The 2020 disease has the modes `respiratory` and `physical_contact` (`my_june/configs/config_2020_covid/disease.yaml:368-372`). Transport lines already have `physical_contact` β = 0 (`contact_matrices.yaml:279-317`). Masks should touch only `respiratory`. Distancing arguably touches both.
8. **There is no latching or precomputed-mask problem.** The issue raised compliance latching and precomputed applicability masks. Neither bites for venue effects, because they carry no per-person draw and the venue criteria are static attributes. The rebuild happens only when a window opens or closes, it is deterministic, and it uses no RNG, so it stays rank-independent.

## 3. Design options

| Option | What it needs | Size | Verdict |
|---|---|---|---|
| **A. Venue-scope `contact_intensity` rows on transmission-only temporal policies** | Config only: about 5 temporal policies in `policies.yaml` (`masks_transport_england` 15 Jun, `_scotland` 22 Jun, `_wales` 27 Jul, `masks_shops_scotland` 10 Jul, `masks_shops_england` 24 Jul), plus one `transmission_effects.csv` of about 50 rows, compliance folded in. Optional dated steps to follow rising compliance (each step is one more policy). | Roughly an hour of config and a generator script. No C++. Update `inexpressible_measures.md` §3 and CONTEXT.md "Expressible" in my_june. | **Use this.** It is exactly the "dated per-venue beta multiplier". |
| B. Person-scope `source_infectiousness` / `target_susceptibility` with latched compliance, gated by the venue the person occupies | An engine change. The modifier lookup in the binning path (`interaction_manager_venue_bins.cpp:259` stores the person's set id) would have to become venue-type-conditional, either through a venue gate on `PolicyTransmissionEffect` or by interning per (person set × venue type). The loader, validation and tests change too. | About 150–300 lines plus tests, touching the hot interaction path. | Not worth it for this Fit. Its only gain over A is per-person heterogeneity in who wears a mask, which a mean-field bin barely feels. |
| C. A new multiplier field on `PolicyAction` | Duplicates what #32 already built. | — | Rejected; superseded by the existing mechanism. |
| D. Approximation through activity overrides (send a fraction of people home from transport or grocery) | Already expressible. | Config only. | Wrong physics: it removes contact rather than scaling it, and it shifts people into households. Not recommended. |
| E. Edit per-venue β in `contact_matrices.yaml` | Has no date. It would need two configs and a restart at the switch date. | — | Inferior to A. |

### Sketch for Option A (illustrative; not added to my_june)

```yaml
# policies.yaml, temporal_policies
- name: "masks_transport_scotland"
  start_date: "2020-06-22"
  end_date: "2020-07-31"
  compliance_rate: 1.0   # venue effects require 1; wearing rate is in the multiplier
  transmission_effects_file: transmission_effects.csv
```

```csv
policy,filter.venue_type,filter.geo_unit.XLGU,scope,transmission_mode,effect_channel,multiplier
masks_transport_scotland,bus_line,Scotland,venue,respiratory,contact_intensity,0.79
masks_transport_scotland,train_line,Scotland,venue,respiratory,contact_intensity,0.79
masks_transport_england,bus_line,London,venue,respiratory,contact_intensity,0.79
# ... x9 English XLGUs x3 transport types; tube_line exists only in London
```

0.79 is `(1 − 0.13 × 0.86)²`. Section 4 explains how it is derived. The two columns in each CSV row are ANDed. Whether a row whose criteria match no venue is reported or silently ignored has not been checked. A misspelt region would fail at `resolveVenueOrThrow` only if the unit name is checked, and `geo_unit` names are resolved with `resolveOrThrow`, so it should abort at load. Confirm both in a smoke run.

## 4. Effect sizes from the evidence

Checked against primary abstracts and full texts (Europe PMC), and against GOV.UK and ONS pages.

### Face coverings

| Study | Design / setting | Effect (95% CI) | What it measures | DOI / URL |
|---|---|---|---|---|
| Chu et al. 2020, *Lancet* | Meta-analysis of 44 observational studies (SARS, MERS, COVID-19; mostly healthcare) | Masks aOR 0.15 (0.07–0.34) | Infection risk per exposure. Inflated for community use | 10.1016/S0140-6736(20)31142-9 |
| Bundgaard et al. 2021 (DANMASK-19), *Ann Intern Med* | Individual RCT, Denmark, Apr–May 2020, n = 4,862 | OR 0.82 (0.54–1.23): 1.8% vs 2.1% infected | Wearer protection only; source control not tested | 10.7326/M20-6817 |
| Abaluck et al. 2022, *Science* | Cluster RCT, 600 villages in Bangladesh, 342k adults | Proper wearing rose by 29 pp. Symptomatic seroprevalence aPR 0.91 (0.82–1.00) for all arms and 0.89 (0.78–1.00) for surgical masks; ≥60 y surgical 0.65 (0.45–0.85) | Population infection risk for a 29 pp rise in uptake (source plus wearer) | 10.1126/science.abi9069 |
| Jefferson et al. 2023, Cochrane | Meta-analysis of RCTs | ILI/COVID-like illness RR 0.95 (0.84–1.09); lab-confirmed RR 1.01 (0.72–1.42) | Wearer risk, intention-to-treat, low adherence | 10.1002/14651858.CD006207.pub6 |
| Brainard et al. 2020, *Eurosurveillance* | Rapid review of 33 studies | RCTs OR 0.94 (0.75–1.19); observational 0.39–0.85; authors' summary "probably 6–15%" | Infection risk | 10.2807/1560-7917.ES.2020.25.49.2000725 |
| Leech et al. 2022, *PNAS* | Bayesian model of 92 regions, May–Sep 2020, with survey wearing data | Mean observed wearing gives a 19% fall in R. 0→100% wearing gives 25% [6%, 43%]. Mandates raised wearing by only 8.6% | Population R against wearing level | 10.1073/pnas.2119266119 |
| Mitze et al. 2020, *PNAS* | Synthetic control, Jena; masks on transport and in shops | Daily case growth rate down about 47%; new infections down 15–75% over 20 days | Population growth rate | 10.1073/pnas.2015954117 |
| Lyu & Wehby 2020, *Health Affairs* | Event study of US state mandates, Apr–May 2020 | Daily growth rate down 0.9 pp at days 1–5, rising to 2.0 pp at day 21+ | Population growth rate | 10.1377/hlthaff.2020.00818 |
| DELVE / Royal Society, 4 May 2020 (SAGE S0206) | Evidence review | Surgical masks cut exhaled viral copies 3.4-fold (1.8–6.3). Cloth masks filter at about 50–100% of surgical efficiency | Mechanistic source control | [report](https://rs-delve.github.io/reports/2020/05/04/face-masks-for-the-general-public.html) |

### Distancing

| Source | Effect | Note |
|---|---|---|
| Chu et al. 2020, *Lancet* | ≥1 m vs <1 m: aOR 0.18 (0.09–0.38). Protection rises by RR 2.02 per extra metre (p = 0.041) | Observational, mostly healthcare and SARS/MERS; low certainty |
| EMG–SAGE, 4 Jun 2020 (S0484) | "risk is substantially reduced at 1m and 2m provides a further 2x reduction" | [PDF](https://assets.publishing.service.gov.uk/media/5ee3798ed3bf7f1ebc0c3ac1/S0484_Transmission_of_SARS-CoV-2_and_Mitigating_Measures.pdf) |
| Cabinet Office, *Review of two metre social distancing guidance*, 24 Jun 2020 | Risk at 1 m is "2-10 times higher" than at 2 m without mitigation. With mitigation, 1 m+ is "broadly equivalent" to 2 m | [PDF](https://assets.publishing.service.gov.uk/media/5ef35729d3bf7f713d3a28ec/6.6731_CO_Review_of_two_metre_Social_Distancing_Guidance_FINAL_v3_WEB_240620.pdf) |

The government's own position was that 1 m+ with mitigation was risk-neutral. On that basis a "1 m+ relaxation" multiplier is about 1, with an unbounded uncertainty band of up to ×2–10 where mitigation fails. This is a further reason not to model the relaxation separately.

### Wearing rates in Great Britain (ONS Opinions and Lifestyle Survey)

| Fieldwork | On public transport (base: users) | In shops (base: shoppers) | Outside home |
|---|---|---|---|
| 11–14 Jun | 62% | – | 40% of all adults |
| 18–21 Jun | 86% | – | 44% of all adults |
| 8–12 Jul | 83% (England 82%) | 43% (England 40%, Scotland 77%, Wales 30%) | 61% of those leaving home |
| 22–26 Jul | 89% | 76% (England 74%, Scotland 97%, Wales 58%) | 84% of those leaving home |

Sources: ONS *Coronavirus and the social impacts on Great Britain* bulletins of [26 Jun](https://www.ons.gov.uk/peoplepopulationandcommunity/healthandsocialcare/healthandwellbeing/bulletins/coronavirusandthesocialimpactsongreatbritain/26june2020), [17 Jul](https://www.ons.gov.uk/peoplepopulationandcommunity/healthandsocialcare/healthandwellbeing/bulletins/coronavirusandthesocialimpactsongreatbritain/17july2020) and [31 Jul](https://www.ons.gov.uk/peoplepopulationandcommunity/healthandsocialcare/healthandwellbeing/bulletins/coronavirusandthesocialimpactsongreatbritain/31july2020). The base for "outside home" changes between June and July. Wearing in Welsh shops was already 58% with no mandate, so leaving Wales out of the shop policies slightly overstates Welsh grocery transmission.

### Turning the evidence into multipliers

- **Wearer protection.** The randomised evidence bounds it at about 20% or less (DANMASK, Cochrane).
- **Combined source and wearer effect.** It is larger, but only the observational and quasi-experimental studies estimate it. The most usable figure is Leech's 25% [6, 43] fall in R at 100% wearing. Abaluck's per-uptake result is consistent with it.
- **Per-pair parameters.** Taking a per-pair factor of 0.75 when both people wear masks gives `s = w ≈ 0.13`. The venue multiplier is then `(1 − 0.13c)²`:

| Venue (Nation) | Wearing rate `c` | Multiplier |
|---|---|---|
| Transport (England, Scotland) | 0.86 | 0.79 |
| Transport (Wales, from 27 Jul) | about 0.89 | 0.78 |
| Grocery, England (from 24 Jul) | 0.74 | 0.82 |
| Grocery, Scotland (from 10 Jul) | 0.77, rising to 0.97 | 0.78–0.76 |

- **Plausible range.** Across the evidence the plausible range is 0.65 to 0.95. Chu's 0.15 is healthcare-dominated and should not be used for community masks.
- **Population scale.** These figures only scale transmission on the masked venue types. The whole-population effect is their share of transmission (see "Open questions") times 15–25%.

## 5. Recommendation for #73

1. **Mark face coverings and 1 m/2 m as Expressible.** Ask my_june to update `inexpressible_measures.md` §3 and CONTEXT.md "Expressible": JUNE2 ≥ `c68958f` has venue-scope `contact_intensity`. Group-size caps and partial-day curfews remain Inexpressible.
2. **First Fit: optional, fixed masks; no distancing policy.** If they are included, use Option A with fixed multipliers from section 4: transport from the June dates, `grocery` from 10/24 Jul. Hold them as fixed config, not Fit parameters. They act only in the last 1–7 weeks, at the incidence trough, on venue types that carry a minor share of transmission, so a posterior on them would just return the prior. Leaving them out biases late-July incidence upward by a small amount. That is comparable to, and in the opposite direction from, the full-intensity hospitality reopening the config already accepts (§5 of the inexpressible doc).
3. **Distancing:** do not add a constant 2 m multiplier from 23 Mar. A venue multiplier that starts with lockdown is degenerate with the [GUESS] compliance rates and with the fitted transmissibility scale. The only identifiable part is the 1 m+ relaxation, and that coincides with the reopenings already in `policies.yaml`. If it is wanted later, model it as one "COVID-secure" `contact_intensity` multiplier on `pub` and `cinema` (and `grocery`) from each Nation's reopening date, either fixed or with a tight prior.

## Open questions / follow-ups

- What share of simulated infections occur in `bus_line`/`train_line`/`tube_line`/`grocery` in late June–July? It decides whether masks matter at all. It can be read from a baseline run's `infection` events by venue type.
- Does a CSV row whose criteria match zero venues pass silently? A typo like `Yorkshire & The Humber` could otherwise drop a region without any error. This needs a check in a smoke run before relying on 27 hand-repeated rows.
- Is the policy column's name-matching exact? `parseEffects` skips rows whose `policy` value differs from the referencing policy's name (`policy_loader_transmission.cpp:154-157`). A misspelt `policy` cell therefore makes the row silently unused.
