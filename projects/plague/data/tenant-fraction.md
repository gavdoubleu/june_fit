# Tenant fraction: value and reasoning

Figures marked † come from memory of the literature and have not yet been checked against a page. All other figures are cited with page numbers.

## Decision

- **Current value: 1/13 (≈ 0.077), set 2026-12-16:** each Court-roll death stands for R = 13 deaths in the population. Passed as `--tenant-fraction 0.07692307692307693` (the evaluate default is `1 / 13`). This is below the 0.13 sensitivity bound reasoned below. The `*_study1.yaml` specs keep 0.2, as that is what those Studies ran.
- **Earlier central value: 0.2**, one value for every **Court roll** entry (South-West and Norfolk alike). Rounded up from the reasoned 0.18 (below) on 2026-12-13: a round value, within the literature range, with the sensitivity fits covering the spread. Court-roll feasibility figures ([court-roll-feasibility.md](court-roll-feasibility.md), [court-roll-windows.md](court-roll-windows.md)) restated at 0.2: 18 of 77 manors above 0.2 × base population (20 at 0.18).
- **Sensitivity bounds: 0.13 and 0.25.** These are separate fits; the uncertainty is not a prior.

## Framing

A court roll records a death when a holding passes on (heriot, entry fine): "Nothing was recorded of the deaths of those who held no land" (Lock 1992, p. 317). The simulation counts every resident. So:

    Tenant fraction = roll-recorded deaths / all deaths
                    = (tenants / population) × (tenant mortality / population mortality)

## Direct estimate: Walsham-le-Willows, Suffolk, 1349 (Lock 1992)

Lock reconstructs the whole village from the rolls of two manors, covering 1,027 named persons.

| Quantity | Value | Page |
|---|---|---|
| Deaths recorded in the rolls, 1349 | 119 (105 tenants; 14 non-tenants, mostly heirs or co-holders who also died) | pp. 317–319, Tables I, IVa, IVb |
| Tenant population just before the Black Death | 176 | p. 318 |
| Tenants who died | 105 of 176, i.e. 60% | p. 318 |
| Total population, early 1349 | "at least 1,250 … could have been as high as 1,500" | p. 321 |
| Population mortality | "between 45 and 55 per cent" | p. 321 |

This gives total deaths of 1,250–1,500 × 0.45–0.55, i.e. 563–825. So:

- **Fraction = 119 / 825 to 119 / 563 = 0.14–0.21. Midpoint (1,375 people × 50%): 0.17.**
- Tenants made up only 12–14% of the population, i.e. **7–8.5 people per tenant**. That is far above the conventional household multiplier of 4.75, which Lock rejects for a single village (p. 318). The gap is made up of the landless: 375 recorded non-tenants against 176 tenants (Table IVb, p. 319). Most of the non-tenants were under 16, whom Lock estimates at about 35–40% of the population (p. 320).
- Tenants died at a higher rate than the population as a whole (60% against 45–55%, a ratio of about 1.1–1.3). They were older: Lock calls tenants an "unsuitable" sample because of their age and sex skew (p. 319). This partly offsets their small share of the population.

## Cross-check: household multipliers

- The conventional later-medieval multiplier is 4.5–5.0 people per household (Darby 1977, as given in Broadberry, Campbell and van Leeuwen 2011, p. 4). If every household held land, the fraction would be about 0.20–0.22. That is an upper end, because it ignores landless households.
- Smallholding and landless people are under-recorded in sources built around head tenants (Harvey 1988, as given in Broadberry et al. 2011, p. 4). An omissions allowance of up to 25–40% is discussed there.
- With 30–50% landless households of about 3 people each†, there are 6–8 people per tenant, giving a fraction of about 0.13–0.17. This matches Walsham.
- National Black Death population fall: about 46% in three years (Broadberry et al. 2011, p. 9).

## Choice of values

- **0.18** (reasoned value, since rounded to 0.2): the Walsham midpoint (0.17), raised slightly towards the multiplier figure (0.20). Walsham was a crowded East Anglian village with partible inheritance and many landless people. Manors elsewhere, including the South-West with its standard virgate holdings†, may have had more tenants per person.
- **0.13**: below the Walsham minimum (1,500 people at 55% mortality gives 0.14), allowing for manors with even more landless people.
- **0.25**: above the Walsham maximum (0.21) and the all-landholding multiplier case (0.22).

## Regional note

One value is used for every entry. Walsham is East Anglian, as most of the roll data is (Norfolk). The idea that the South-West had a higher share of tenants is unverified (†). Coltishall, Norfolk, had 198 tenants, of whom more than 50% died in 1349 (Campbell 1984, p. 96, as given in Lock p. 321), but no population figure is given for it.

## Keep separate

- **Under-recording.** Lower-bound entries, and courts that missed deaths, are handled in the court-roll windows ticket (#42), not here, so they are not counted twice. Lock's 119 is a full reconstruction from all rolls. A single raw roll count may be lower: for example, the Walsham court of 15 June listed 103 deaths (p. 316).
- **Non-tenant deaths in the rolls.** These are already included: 14 of Lock's 119.

## Sources

- Lock, R. (1992), "The Black Death in Walsham-le-Willows", *Proceedings of the Suffolk Institute of Archaeology and History* 37(4), 316–337. [PDF](https://suffolkinstitute.pdfsrv.co.uk/customers/Suffolk%20Institute/2014/01/10/Volume%20XXXVII%20Part%204%20(1992)_The%20Black%20Death%20in%20Walsham-le-Willows%20R%20Lock_316%20to%20337.pdf)
- Broadberry, S., Campbell, B. M. S. and van Leeuwen, B. (2011), "English medieval population: reconciling time series and cross sectional evidence", working paper, 3 March 2011. [PDF](https://warwick.ac.uk/fac/soc/economics/seminars/seminars/conferences/venice3/programme/english_medieval_population.pdf)
- Campbell, B. M. S. (1984), p. 96, cited by Lock (p. 321); not read. Title†: "Population pressure, inheritance and the land market in a fourteenth-century peasant community", in Smith (ed.), *Land, Kinship and Life-Cycle*.
- Not yet read: Razi (1980), *Life, Marriage and Death in a Medieval Parish* (Halesowen); Benedictow, *The Complete History of the Black Death*, England chapter; Poos (1991), *A Rural Society after the Black Death* (Essex landless).
