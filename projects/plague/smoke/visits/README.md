# Plague visit schedules for the sticky_venues port

Answers [Write the plague visit schedules for the sticky_venues port](https://github.com/gavdoubleu/june_fit/issues/62). Run 2026-12-12.

## What ran

- JUNE2 pin `sticky-venues-port` `a5fe82d` (worktree `../JUNE2-sticky`, `build-sim/disease_sim`), serial.
- World: lay-subsidies full world, `~/Documents/MAY2/MAY/output/Medieval_lay_subsidies/world_state_medieval_with_fairs_full.h5` (3.57 M people, 93 activities), with the calendar CSVs beside it (`calendar_events.csv`, `calendar_event_catchment_rules.csv`; fairs only, no markets).
- Config: `config/` here, a copy of `JUNE2-sticky/configs/config_plague_visits/` (untracked in JUNE2). Made from `JUNE2/configs/config_plague_rats_smoke_main`. Full diff: `config.diff`.
- **Rats plugin off** (`compartmental_model_sidecar` removed): the rat network for this world isn't built yet ([Rebuild the rat network for the lay-subsidies world](https://github.com/gavdoubleu/june_fit/issues/63)). Policies as in the rats smoke run (no `freeze_traveller_when_sick`). 1 week, 1348-06-01 → 06-08, seed 1348.

```bash
cd ../JUNE2-sticky
./build-sim/disease_sim --world <lay-subsidies world.h5> \
  --config configs/config_plague_visits/simulation.yaml \
  --runs-dir <dir> --run-id <id> --seed 1348
```

## Visit design

| Visit | Encounter | Trigger activity | Hop | Slots offered |
|---|---|---|---|---|
| local, near | `social_contacts_local`, `_near` | same | none (one slot, in place) | unchanged |
| medium, day (80 %) | `social_contacts_med` | `social_contacts_med` | none: one slot at the host's, sleeps at home | daytime only: rest-day `day`; merchant workday `primary_activity` |
| medium, overnight (20 %) | `social_contacts_med_overnight` | `social_contacts_med_overnight` | `overnight_trip` | daytime slots as above **and** rest-day `evening` (every evening start is overnight) |

- `overnight_trip`: temporary, 3 flat slots, all `remain_at_previous_venue`. The encounter slot is slot 0; the invitee then stays at the host's for two more slots and is home by the next morning (or next workday `primary_activity` for an evening start). The hop's last slot always has a venue.
- `coordinated_invitee_only_activities` on standard_worker workday `primary_activity`: both medium triggers. A worker on shift accepts but never proposes.
- `remain_at_previous_venue`: only in `overnight_trip` (and `freeze_in_place`, unchanged).
- No `day_trip` / `long_trip` schedules any more. `social_contacts_far` dropped everywhere: the world has no `social_contacts_far` network and no encounter used it.

### Rates

Both medium encounters use **`rate_source: participation`** and share a budget-only frequency group `social_contacts_med_budget` (at most one medium proposal per host per day; overnight runs first). Per schedule type and day type, total per-day rate *p*:

- `social_contacts_med_overnight` = 0.2 *p*
- `social_contacts_med` = 0.8 *p* / (1 − 0.2 *p*)

| Schedule | *p* workday | *p* rest_day | Source |
|---|---|---|---|
| standard_worker | — (invitee only) | 0.015714 | old CSV rate, unchanged |
| merchant | 0.10 | 0.15 | per-day-type rates the old merchant CSV row (0.107143) was blended from |
| sailor, traveller | — | 0.004286 | old CSV rate, unchanged |

- **Merchants: yes, participation.** The world has no `occupation` property, so the CSV row never matched and merchants got the default 0.0157. Participation reads the schedule type, so the merchant rate is back.
- Non-merchants keep the per-day rate they had (only the rest day can host). `social_contacts_travel_rates.csv` is gone; `social_contacts_local_rates.csv` stays for local/near.
- Workday rows of 0.0 exist where no slot offers the trigger: harmless.

## Results (1 week)

| | baseline (rats smoke config, no hop, no invitee-only) | visits config |
|---|---|---|
| Loads | yes | yes |
| Wall time / peak RSS | 3 m 00 s / 6.6 GB | 3 m 28 s / 7.5 GB |
| Medium visits per workday (finalised) | ~23 (1,024 of 1,255 proposals rejected on schedule) | ~5,300 (≈1,070 overnight, ≈4,240 day) |
| Medium visits on the rest day | 36,118 | 38,839 (8,570 overnight, 30,269 day) |
| Overnight share of proposals | — | 20.1 % workday, 21.8 % rest day |

- Hops work: rest day, 4,266 invitees are at the host's in the evening (day starts) and 8,484 overnight (day + evening starts); on a workday, 1,034 in the evening and night. All are home at the next morning slot. No warnings.
- Day visits aren't stamped in the slot activity counts (only hop encounters stamp their trigger activity).
- Rest-day total rose 7.5 %: merchants' rest-day rate went from 0.0157 to 0.15.

## What goes into the templates

- `schedules.yaml` and `coordinated_encounters.yaml` from `config/` as they are, with paths templated (`config_paths`, `schedule_csv`, frequency-group `csv`).
- Constants, not Fit parameters: overnight share 0.2, the totals *p* above, acceptance 0.8. If the share or totals ever become Fit parameters, write the participation values as Jinja: `{{ 0.2 * p }}` and `{{ 0.8 * p / (1 - 0.2 * p) }}`.
- Add only at the end of the encounter list, or expect different draws for later encounters (the draw key counts enabled encounters in order; participation rolls are name-keyed and unaffected).

## Flags for later tickets

- **Seeding:** `bulk_seeds_plague.csv` seeds 100 at `TEMP005602`; on the lay-subsidies world nobody is eligible there (`[SEED SHORTFALL] … placed 0`). For [Revisit run window, seeding and initial values for the full world](https://github.com/gavdoubleu/june_fit/issues/59).
- **Full-world smoke run:** use this config as the base, plus rats sidecar, `freeze_traveller_when_sick` and the seed. Memory: 7.5 GB for the people alone, before the rats ODE.
- **Policies:** if `reduce_leaving_town_once_bad` returns, cover `social_contacts_med` and `social_contacts_med_overnight` (not `day_trip`/`overnight_trip`, which are no longer activities).
- `schedules.yaml` still holds `travel_80day_trip`, `Market_day` and their activities, which the world doesn't use. Harmless.
