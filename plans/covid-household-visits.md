# Report: household visits in the COVID model

> Decisions from the design session of 2026-12-18. Both kinds of visit and the lockdown reduction are built
> and measured (`projects/covid/README.md`, "Step 2" and "Step 3"). Open inputs are marked `[GUESS]`. Terms:
> `projects/covid/CONTEXT.md`. Evidence: `research/covid-household-visits-evidence.md`. Engine behaviour was read from
> JUNE2 at `0072654`.

## In short

Add Household visits, hosted at homes, as coordinated encounters, and a Policy that cuts them from 23 March. Friend
visits come first, on the current world. Family visits follow, on a synthetic `relatives` network added to a copy of it.
Both go into the second Fit, alongside its Non-residential factor.

## Decisions

### Which Fit

Visits join the **second Fit** (`plans/covid-second-fit.md`), which waits for the slot split, both kinds of visit and
the `relatives` network. Consequences for that plan:

- It is no longer the first Fit with extra parameters, so the first Fit's Trials can't seed it. Best losses can still be
  compared, because the Evaluator and Targets are the same.
- The visit rate and its reduction are **fixed, not Fit parameters**. The aim is the best match, not attribution: visits
  and the Non-residential factor both add contrast between transmission before and during lockdown, and deaths can't
  separate them.
- Its initial values and bounds were estimated without visits, so they need checking again.

### What a visit is

- **Two kinds.** The world's `friendships` network is close in age (sampled median gap 3 years, almost none of 20 or
  more), so it cannot stand for relatives. Friend visits use it; Family visits need their own network.
- **Two steps.** Build and measure Friend visits, then add Family visits.
- **`relatives` network:** described below. JUNE2 reads any person property holding a list of IDs as a network, so a
  script can add it without rebuilding the world. Estimated extra memory: about 2 GB.

### The `relatives` network

Parents and their adult children only, for simplicity. The world doesn't record relatives, so every link is invented.

- **Links:** each adult gets at most one parental home in another household. If a couple lives there, both are linked.
- **Age gap:** 20-40 years, centred near 28 `[GUESS]`.
- **Number:** about 2 adult children per older person. Adults whose parents have died get none, so links thin out with
  age.
- **Distance:** mostly nearby with a long-distance tail, from a published source.
- **Direction:** either side can host. Ages 10-17 are in their grandparents' lists but have no list themselves, so they
  can be guests and never host. Under-10s have no links.
- **Left out:** siblings, cousins and other relatives. Family visits are then almost all between generations, which may
  overstate contact between younger and older people, and so deaths. This is the main risk in the design.

Before building, look for published figures on distance, number of children and surviving parents. Mark anything not
found as `[GUESS]`.

### Who takes part

| Age | Visits |
|---|---|
| Under 10 | None of their own. The follow rule takes them along with a parent |
| 10-17 | Host and visit friends; can be guests on Family visits |
| 18 and over | Host and visit friends and family |

Known limits:

- Invitations can't be filtered by age, but under-10s have their own schedules without visits, so they always refuse.
- Children follow one fixed parent, the household's lowest-ID adult.

**Care home residents** can be guests on Friend visits until 15 May 2020, the day the Health Secretary spoke of a
"protective ring" around care homes, and not from then on. They never host. Applied across GB.

### When

- **Own activity,** not `leisure`. `stay_at_home_*` then leaves visits alone, but the symptom-isolation Policies must
  name the new activity. Shielding already covers every activity.
- **Allowed** on weekday evenings, at weekends, and on weekday daytimes for people with no work or school.
- **Weekday 09:00-17:00 is split for everyone** into 09-13 and 13-17, because JUNE2 needs the same slot boundaries in
  every schedule. 40 slots a week instead of 35.
- **The split is its own step,** with a before-and-after run without visits. Check that hybrid workers still make one
  choice for the whole day.

### How often, before lockdown

Match the **number of people** hosting or visiting: 25% a day (21% weekdays, 32% weekends, 32% of over-65s; UK Time Use
Survey 2014-15, "visiting and feasts", which includes celebrations). Chosen over matching hours because the Fit cannot
recover contacts with people who are never met.

The cost: real participants spent 1 h 32 min, and visits here last a slot of about 3.5 h, about **2.3 times** as long.
This is accepted, because household contact rates per hour are low (next section).

**The 25% counts everyone present at a visit,** not only the host and guest: anyone at home in that slot mixes with the
guest. Counting only host and guest would put about 1.5 times as many people in visits as the survey (a couple and one
guest). The proposal rate therefore starts from an estimate and is corrected after measuring a test run. Known limit:
people at home who didn't take part, and so didn't report a visit, are counted too.

### How many guests

- **Invitations:** Poisson with mean parameter 1.84. JUNE2 raises 0 to 1 and caps at the size of the host's network, so
  the average is 2 (about 1.8 for over-65s, most of whom have 3 friends). It stands in for a geometric distribution with
  mean 2, which JUNE2 lacks. The 2 is a `[GUESS]`.
- **Acceptance** 1.0, so the proposal rate alone sets how often visits happen. Invitations still fail if the guest is
  busy or their schedule doesn't allow it; measure this in the test run.
- **Known limits:** guests usually come from different homes, so an average visit mixes about three households, and
  couples can't visit together. There are few large gatherings (about 1% have six or more guests).

### Contact rates during a visit

Visits use the **household matrix, unchanged**. An adult's rate with other adults there is 0.16 weighted contacts an hour
(unit betas, physical contacts counted double), against 0.58 in an office and 1.12 in a pub. JUNE1 spreads household
contacts over 12 hours at home, much of it spent apart, while a visit is mostly face to face. The long slots partly make
up for that: 0.56 weighted contacts in a 3.5 h visit. So 2-hour visit slots were considered and dropped.

- A separate visit matrix would need virtual encounters, which leave out the rest of the host's household.
- Guests take the host's age group in the matrix. Adult and older-adult rates are nearly equal, so this hardly matters.
- The matrix sets contacts per age group, shared among those present, so guests partly displace contacts between the
  hosts instead of adding to them.
- In the test run, check visits' share of infections before and during lockdown. Change the rates only if it is
  implausible.

### Friends against family

**Desired:** take the split of the 25% from the UK Time Use Survey 2014-15 microdata (UK Data Service SN 8128, needs
registration), by age, and visiting against hosting if it allows. Not obtained yet, and not yet confirmed to hold the
split. It matters for deaths, because Family visits are the main new route from younger to older people.

**The second Fit doesn't wait for it.** Use the microdata's split if it is known before launch. Otherwise launch at 50/50,
marked `[GUESS]`: half of the people in visits on an average day are in Family visits. This is an overall target, not one
at every age, because guests come from the host's network. The split stays fixed once the Fit has launched. If it was a
guess, rerun the best Trial at 30% and 70% Family visits to see how much it changes deaths.

### The lockdown reduction

A dedicated Policy, the same across GB, defined by the fall in **people going to someone else's
home**, the closest match to what ONS asked:

| Dates | Fall in visits | Compliance per person |
|---|---|---|
| 23 March - 31 May | 90% | 0.75 |
| 1 - 30 June | 70% | 0.53 |

- **Compliance** is calculated for the guests per visit measured in step 2 (mean 1.47 over a week, both kinds), not the
  2 invited above. Host and guests are checked separately, and a visit goes
  ahead with any two of them, so two guests who don't comply still visit a host who does. With probability s of not
  complying, a guest in a party of G goes with probability s(1 - (1 - s)^G). Recalculate if the guest numbers change.
  Measured falls: 90.8% and 71.8%, slightly above target because shielding also removes some visits.
- **The encounter log can't show the fall:** JUNE2 logs visits when they are agreed, before Policies act. Step 3 uses a
  test build that also logs who attends.
- **The falls are estimates, not ONS measurements.** For April to mid May, ONS implies 94-99% and CoMix 74-87%. The June
  figure is the weakest: the data include garden visits.
- **No phase for 16-22 March,** on purpose: there is little evidence, and the stay-at-home order came on 23 March. Say
  so in the Policy comment.
- **No split by Nation:** the Welsh and Scottish samples are too small.
- Compliance is fixed per person within a phase, so remaining visits are among the same people (about 25% of them in
  the first phase). It is redrawn on 1 June.

## Constraints

- Don't edit `projects/covid/templates/` or rebuild `~/Work/JUNE/JUNE2/build/disease_sim` while the first Fit is live.
  Work in a copy of the templates.
