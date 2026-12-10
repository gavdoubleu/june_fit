# Rat and flea seasonal forcing: phases, amplitudes, calendar origin

Model: `rate(t) = base · (1 + A·sin(2π(t − φ)/365))`, peak at `t = φ + 91.25`, trough half a year later. Coupled JUNE2 run: `t` = days since start_date **1348-06-01**. Config: `~/Documents/Black_Death/Rats/Simulation/cpp/configs/sparse_run/run.yaml` (copy: `projects/plague/smoke/rats/config/rats_plugin.yaml`).

Figures marked † are from memory of the literature and not checked against a page this session (several flea-biology fetches were blocked).

## Verdict

**(a) Origin.** Only **t0 = 1 Jun** gives plausible timings. With t0 = 1 Jan the config puts rat and flea births at their peak on 2–12 Jan and deaths at their lowest in early Jul, the reverse of any temperate ecology. The Rats repo itself thinks in calendar day-of-year from 1 Jan (see Local findings), so the config phases only make sense if they were written for a summer start (`φ = −90` means "peak at t ≈ 0").

**(b) Peak timing for southern England (t0 = 1 Jun).**

| Rate | Config φ | Peak | Trough | Judgement |
|---|---|---|---|---|
| rat_birth | −90 | 2 Jun | 2 Dec | Plausible but ~4–8 wk early; temperate *R. rattus* breeds mainly summer–autumn |
| flea_birth | −80 | 12 Jun | 12 Dec | Early. Flea breeding follows temperature, which peaks late Jul in England (lag ≈ 1 month behind insolation)† |
| rat_natural_death | 90 | 29 Nov | 31 May | Direction right; peak should be mid/late winter (Jan–Feb, coldest and leanest)† |
| free_flea_death, larval_death, larval_competition, infectious_flea_death | 100 | 9 Dec | 10 Jun | Direction right for larval death; peak should sit in Jan; see caveats for adult and competition rates |

Net effect: flea abundance (births minus deaths) peaks roughly Jul–Aug in the model. Second Pandemic outbreaks in the British Isles peaked predominantly in **autumn (London Sep–Nov)**, with peak timing later at higher latitude (Krauer et al. 2021). A ~6–8 week later phase would move the model's vector peak towards Sep–Oct.

**(c) Amplitudes 0.3–0.35.** Defensible for rats; probably too weak for fleas.
- Rats: commensal *R. rattus* breed year-round with summer–autumn peaks (ADW). A max/min birth-rate ratio of 1.35/0.65 ≈ 2 is reasonable. The Madagascar fit found a ~53% fall from rat population maximum to minimum (Rasoamalala et al. 2025).
- Fleas: development of *X. cheopis* stalls well below ~18 °C (best egg-laying at ~18–27 °C, 65–80 °F; ADW). English winter means of ~3–5 °C† would nearly halt off-host development outside heated buildings, so flea_birth and larval_death amplitudes of **0.6–0.8** are more realistic. Madagascar: flea seasonality explained human case seasonality better than rat seasonality (Rasoamalala et al. 2025).

**(d) Suggested values for t0 = 1348-06-01** (φ = days-from-t0-to-peak − 91.25):

| Rate | A | φ | Peak date |
|---|---|---|---|
| rat_birth | 0.35 | −45 | 17 Jul |
| flea_birth | 0.6 | −30 | 1 Aug |
| rat_natural_death | 0.3 | 137 | 15 Jan |
| larval_death | 0.6 | 142 | 20 Jan |
| free_flea_death | 0.3 | 142 | 20 Jan |
| infectious_flea_death | 0.3 | 142 | 20 Jan (or A = 0; see caveats) |
| larval_competition | 0 | – | No clear seasonal driver; density already varies through larval numbers |

Equivalent day-of-year φ (t0 = 1 Jan): add 151 (e.g. rat_birth φ = 106, flea_birth φ = 121, deaths φ ≈ 288–293).

These are informed guesses, not fitted values. Calibrate the shared phase shift if the fit allows; the shape of the epidemic in 1348–49 constrains the phase better than the literature does.

## Caveats

- **Which flea.** *X. cheopis* (tropical rat flea) is mainly tropical/subtropical and "rarely found in cold areas" (ADW). In temperate Europe it survives mainly in ports and heated buildings†. *Nosopsyllus fasciatus*, the native European rat flea, copes with cold: in Shanghai *X. cheopis* flourished in the hot moist summer and *N. fasciatus* (as *C. fasciatus*) in the cold winter and spring (J. Hyg. Shanghai study). If the model flea is meant to be *N. fasciatus*, the winter flea death/birth amplitudes should be **smaller**, not larger.
- **Adult flea survival.** Cool and humid conditions prolong adult *X. cheopis* life (up to 100 days at 7–10 °C, ADW), and heat above ~29 °C or low humidity is harmful (India seasonal-prevalence study). So a winter peak in **adult** free_flea_death is not clearly supported; winter mortality mostly bites larvae and pupae. Consider a lower A (≤ 0.2) for free_flea_death and infectious_flea_death.
- **Rat-flea vector role is disputed.** Dean et al. (2018, PNAS) found human ectoparasite models fitted 7 of 9 European Second Pandemic outbreaks better than rat-flea models; Hufthammer & Walløe (2013) found black rats scarce in medieval Norway. Both are contested.
- **England 1348–49 was not a clean summer epidemic.** Arrival Jun–Aug 1348 at Melcombe; London's worst mortality Feb–May 1349; East Anglia and Yorkshire summer 1349 (Britannica). English 1348–49 manorial series peak in the warm months, Apr–Oct (Welford & Bossak 2009). Winter transmission in London is hard to get from a strongly seasonal rat-flea system, which argues against very large flea amplitudes unless another route carries winter spread.
- No published amplitude for temperate *R. rattus* breeding found. Mediterranean island data (Granjon 1987 thesis; Granjon & Cheylan 1988) exist but were not read.

## Local findings (Rats repo, read-only)

- Config phases (−90, −80, 90, 100 ×4) first appear in commit `f0355a4` (2026-04-08, "Density tests") and are copied into `configs/medieval_run/run.yaml`, `run_fast.yaml` and `sparse_run/run.yaml` (`ed77a1a`). No commit message, comment or note gives their source or origin. The YAML comment "Seasonality (all off — set amplitude > 0 to enable)" is stale: the amplitudes are non-zero.
- `cpp/docs/model_summary.md` ("Seasons") says A = 0.3, with births peaking at midsummer (**day 172**) and deaths at midwinter (**day 355**). That is a 1 Jan origin. `docs/figures/src/gen_figures.py` draws it with φ = 80.75 and 263.75, which do **not** match any config.
- `cpp/README.md` example defaults (φ 0, 36.5, 219, 182.5) come from the notebooks: `overall_seasonal_phase + {0, 0.1, 0.6, 0.5}·365` with overall phase 0 (`plague_simulation*.ipynb`). With a 1 Jan origin these give a rat birth peak of 1 Apr, deaths peaking about 1 Jul or 6 Sep, i.e. not tied to an ecological target either.
- `cpp/CONTEXT.md`: the **Seasonal disease-free state** is sampled at "day-of-year 0", and burn-in runs whole years so that t = 365·N ≡ day 0. That holds whatever the origin, provided burn-in and the run share the same t0.
- Conclusion: the repo has no documented origin; its docs assume 1 Jan, but the medieval config phases only make sense for t0 = 1 Jun. Either set φ on a day-of-year basis and add a `t_offset` (day-of-year of start_date = 152) in `seasonal_multiplier`, or keep t0-relative φ and document it next to start_date.

## Sources

- Krauer F., Viljugrein H., Dean K.R. (2021). The influence of temperature on the seasonality of historical plague outbreaks. *Proc. R. Soc. B* 288: 20202725. https://pmc.ncbi.nlm.nih.gov/articles/PMC8277479/ (British Isles autumn peaks; London Sep–Nov; median peak ~week 35; peak 1.4 wk later per 1 °C lower annual mean; positive growth 11.7–21.5 °C, max 17.3 °C).
- Welford M.R., Bossak B.H. (2009). Validation of inverse seasonal peak mortality in medieval plagues, including the Black Death. *PLoS ONE* 4(12): e8401. https://pmc.ncbi.nlm.nih.gov/articles/PMC2791870 (English 1348–49 sites peak in warm months; none in cool months; later English outbreaks peak Jul–Aug).
- Rasoamalala F. et al. (2025). Unravelling the role of rat and flea population dynamics on the seasonality of plague epidemics in Madagascar. *PNAS* 122(24): e2502161122. https://pmc.ncbi.nlm.nih.gov/articles/PMC12184415/ (seasonality via cosine carrying capacities; rats peak Jun–Jul, fleas Nov; flea seasonality more informative; ~53% annual rat fall).
- Dean K.R. et al. (2018). Human ectoparasites and the spread of plague in Europe during the Second Pandemic. *PNAS* 115(6): 1304–1309. https://pmc.ncbi.nlm.nih.gov/articles/PMC5819418 (no seasonal forcing in the models).
- Hufthammer A.K., Walløe L. (2013). Rats cannot have been intermediate hosts for *Yersinia pestis* during medieval plague epidemics in Northern Europe. *J. Archaeol. Sci.* 40(4): 1752–1759. https://uib.no/sites/w3.uib.no/files/attachments/rats-plague-arch-akh-lw.pdf
- Animal Diversity Web, *Rattus rattus*. https://animaldiversity.org/accounts/Rattus_rattus/ (year-round breeding, summer–autumn peaks; ≤5 litters/yr; displaced from temperate zones by *R. norvegicus*). Secondary source.
- Animal Diversity Web, *Xenopsylla cheopis*. https://animaldiversity.org/accounts/Xenopsylla_cheopis (mainly tropical/subtropical, rare in cold areas; egg-laying best at 65–80 °F, ~70% RH; adults survive ≤100 days at 45–50 °F). Secondary source.
- On the seasonal prevalence of plague in India. *J. Hyg.* https://cambridge.org/core/services/aop-cambridge-core/content/view/A4CF58A9FFFF07650E1D8DD2E9ECD2A2/S0022172400003314a.pdf/xxxi_on_the_seasonal_prevalence_of_plague_in_india.pdf (heat above ~85 °F and low humidity harmful to the rat flea; read through search summary only).
- The relation of rat-fleas to plague in Shanghai. *J. Hyg.* https://www.cambridge.org/core/services/aop-cambridge-core/content/view/1523053C78CFE14E531EBF2E0728963B/S0022172400009025a.pdf/relation_of_ratfleas_to_plague_in_shanghai.pdf (*X. cheopis* summer, *N. fasciatus* winter–spring; read through search summary only).
- Britannica, Black Death: cause and outbreak. https://www.britannica.com/event/Black-Death/Cause-and-outbreak (English chronology 1348–49). Secondary source.
- Keeling & Gilligan (2000) and Monecke et al. (2009) not checked this session.
