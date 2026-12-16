# Plague cost method: decisions

Outcome of the grilling for [Plague cost method: port the conformal p-value cost or redesign](https://github.com/gavdoubleu/june_fit/issues/41), 2026-12-10. Spec: [cost-method-prd.md](cost-method-prd.md).

## 1. Redesign on the core, don't port

**Decision:** each **Data source** gets a likelihood on the deviance scale. Each is normalised by its observation count and weighted by its **Share** through core `combine`.

**Why:** the old cost added a conformal p-value term (about 10³) to raw squared rate errors (about 10⁻³) with hand-tuned weights, so the relative weights had no meaning. The concern was that a source with many correlated points (e.g. many priests at one settlement) would dominate a plain summed likelihood.

**Options weighed:**
- Plain joint likelihood assuming independence: has that very dominance problem.
- **Weighted composite or power likelihood** (Varin, Reid & Firth 2011; Bissiri, Holmes & Walker 2016): chosen. Shares act as per-source learning rates, i.e. the effective information each source carries. The result is still a (tempered) likelihood. The optimum depends only on weight ratios; posteriors would need a curvature adjustment (Ribatet et al. 2012).
- Modelling correlation inside each source (negative binomial, Dirichlet-multinomial), Francis-style reweighting (Francis 2011), and synthetic likelihood (Wood 2010). These are kept for grounding the Shares later: see `docs/v2-goals.md`, "Loss and Shares". Synthetic likelihood would need many seed repeats per Trial, which is too costly at about 1 h 40 m per run.

## 2. Priest deaths: a log-density per death, with a lag kernel and a floor

**Decision:** one term per Priest death: −2 log f(r). f is the settlement's simulated death times convolved with a one-sided lag kernel for the date's reference type, mixed with a uniform **Background floor** (ε).

**Why:**
- The conformal p-value is not a likelihood, and it saturates at 1/(N+1).
- A density is a likelihood. The floor keeps it robust: a stray date, or a settlement with very few deaths, costs a finite amount.
- Each death keeps its own term. Shares, not per-settlement averaging, handle the correlation.

**Lag kernel:** the recorded date is usually the date a replacement was presented or instituted, which comes *after* the death. A symmetric bandwidth around a filled-in date (the old 1.5 d) is the wrong shape.

Evidence (report on `~/Documents/Black_Death/Deaths/`):
- Death to institution, Lichfield BG2, n = 228: median 21 d, mean 37 d, 5th–95th percentile 6–142 d, right-skewed. Lognormal σ = 0.94, scale = 23 d fits well; an inverse Gaussian fits about as well.
- Presentation to institution: n = 187, lognormal σ = 0.82, scale = 14.7 d.
- Death to presentation: only n = 9 direct samples (8 distinct), median about 16 d. A free deconvolution is ill-posed (median about 2 d), so the median is fixed at 5 d and the deconvolution fits only σ: lognormal σ 1.82, scale 5 d (`data/raw/README.md`, 2026-12-13).
- Recorded death dates: normal, sd 1 d (the date is known).
- South-West: 1,116 institution-based dates, 92 presentation-based dates, no recorded deaths.

So the Evaluator scores from the **raw reference date** (presentation if present, else institution) with the matching kernel. The filled-in date had two problems: it used the −21 d and −7 d offsets, and it took institution over presentation even where both existed.

**Background floor ε = 0.01** (chosen in the Evaluator build, 2026-12-13). Floor density ε/L, L = 609 d (1348-06-01 to the 1350-01-30 Data cut-off): a floor-only Priest death costs −2 log(ε/L) ≈ 22, against about 14 per death on the full-window smoke run (seed 1348).
- Why 0.01: the floor is a tail guard, not a share of the fit. At 0.01 it dominates 717 of 4,875 Priest deaths on that run (622 at 0.001, 988 at 0.05, 1,227 at 0.1); larger ε lets more records go unexplained at small cost, flattening the pull of the dates.
- Sensitivity: the chosen Day-0 shift moves with ε on that run: 55 d (0.001), 64 d (0.01), 76 d (0.05), 80 d (0.1). Records far after the simulated deaths in their Region pull the shift later once the floor caps their cost. ε is a flag on the evaluate command, so a sensitivity fit or a rescore is cheap.
- Not grounded in data: background (non-plague) priest deaths and matching errors would argue for a larger ε; unmeasured.

**Recorded-death kernel width:** normal, sd 1 d (the plan's draft lognormal of scale ≈ 3 d was dropped: the date is the death itself, so the lag can fall either side of 0 only by dating error).

**Exclusions:** records "collated by lapse" (a lag of about six months, of unknown length) and records whose institution date is before their presentation date (year errors).

**Known limits:** lags lengthen later in the epidemic (r = 0.14), and BG2 comes from Lichfield, not the South-West.

## 3. Regions with no simulated deaths

**Decision:** their Priest deaths score at the Background floor. Priests outside the **Medieval world** are dropped when the Target is prepared.

**Why:** the old cost skipped such settlements, which rewarded Trials where plague never arrived. The floor penalises them heavily but finitely, with no special case.

**Excluded counties (2026-12-16):** Kent, Durham, Herefordshire and Cheshire, whose world populations are mostly guessed, have their Court rolls left out: the 11 entries of Boxley (Kent, 97 recorded deaths), the only manor matched there. Their 415 Priest deaths (Kent 254, Herefordshire 96, Cheshire 57, Durham 8) are still scored, since the Priest-death score normalises each Region's deaths and so measures timing, not level. The counties are still simulated and their deaths still count in the overall rates.

## 4. Court rolls: Poisson with a fixed Tenant fraction

**Decision:**
- Expected count = **Tenant fraction** × simulated deaths in the window.
- Exact entries: Poisson deviance, μ floored at about 0.01.
- Lower bounds: censored, −2 log P(Y ≥ y).
- Interval entries: lower bound plus −2 log P(Y ≤ y | μ_taper) (Lost-court taper; `data/court-roll-windows.md` rule 3).
- A simulated death at time t falls on calendar day ⌊t⌋ + shift; a window (start, end] counts the Manor base's deaths on days in it, and the taper age is end − that day.

**Full-window smoke run (seed 1348), Evaluator build 2026-12-13:** Tenant-fraction-implied 2,239 against 2,419 recorded court-roll deaths at the chosen shift. Court rolls alone choose a Day-0 shift of 10 d, Priest deaths alone 64 d; with Shares 0.5 / 0.5 the combined loss picks 10 d, since a court entry weighs about 17 times a Priest death (court weighted contribution 120,625 against 37,956). The two sources disagree on timing by about 8 weeks on this run.

**Why fixed, not profiled:** the rolls are real records, and the overall rates are ball-park guesses. Profiling the fraction would hand the death level to the rates, which is backwards. Value 1/13 (R = 13 deaths per Court-roll death, 2026-12-16; was 0.2, rounded from the reasoned 0.18, 2026-12-13), with sensitivity fits at 0.13 and 0.25 (Walsham-le-Willows reconstruction plus household multipliers): see `projects/plague/data/tenant-fraction.md`. A small floor matters because many entries record 0 deaths.

## 5. Overall rates: off at first

**Decision:**
- Both rates are built as Gaussian terms ((sim − target)/sd)², but start at Share 0.
- Simulated rates always go to diagnostics.
- Starting Shares: Priest deaths 0.5, Court rolls 0.5.
- Observation count = number of scored observations.

**Why:**
- To see where the records alone take the fit.
- An sd makes "ball-park" an honest likelihood.
- Because settings sit on the evaluate command, turning the rates on later changes the **Evaluator id**, and earlier Trials can be rescored.

## 6. Day-0 shift and anchor

**Decision:**
- Calendar date = run `start_date` + event time + shift (JUNE2 event `time` counts days from `start_date`; 1348-06-01 for the fit). The old 1348-06-13 anchor is gone. Correction from [Revisit run window and Day-0 shift after the rat-coupled smoke run](https://github.com/gavdoubleu/june_fit/issues/48): an earlier draft said 1348-01-01, the old smoke config's start.
- The Evaluator tries every whole-day shift in range, picks the lowest combined loss, and records the loss curve.
- If the best shift sits on a range edge, the Trial gets a flag in diagnostics, not a failure.

The range itself is settled in [Plague Fit parameters and templates](https://github.com/gavdoubleu/june_fit/issues/43) and confirmed in [Revisit run window and Day-0 shift after the rat-coupled smoke run](https://github.com/gavdoubleu/june_fit/issues/48): rat seasonality is on and keyed to `start_date`, so a shift also moves the epidemic against the rat seasons; accepted for the first fit.

## 7. Seed noise: one run per Trial

**Decision:** no repeat runs and no pooling.

**Why:**
- Optuna's samplers cope with noise (TPE does not interpolate loss values), and nearby Trials are worth more than repeats.
- A lucky seed is acceptable because the RNG seed is recorded.
- Re-running the top Trials with several seeds after the fit is out of scope for now.
