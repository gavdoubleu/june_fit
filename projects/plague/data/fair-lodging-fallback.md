# Fair lodging fallback and the 13 Dec lay-subsidies world

Answers [Fair_lodging hosted where the lay-subsidies world has no guest_house](https://github.com/gavdoubleu/june_fit/issues/65). Done 2026-12-13.

## Problem

JUNE2's start-up venue check failed over the full window. 30 `Fair_lodging` events (11 in the window) named `guest_house` at hosts that had none: `R000064`, `R000029` (0 households, 1 monastic_house), `S008996` (1 household, 1 monastic_house), `S005294` (1 household). Cause: the world builder (MAY2 `MedievalYaml/fair_assignment.py`) capped guest houses at `floor(0.5 × households)`. That is 0 for 0 or 1 households, but the builder wrote the lodging event anyway.

## Decision: fix in the world builder

At each fair host, lodging is provisioned once, in this order:

1. Households: convert `min(max(1, ceil(headcount / 10)), max(1, floor(0.5 × households)))` to guest houses. The cap is at least 1, not `ceil`: `ceil` would add a guest house at ~790 of 1,580 hosts. When every household is converted, no random draw is made.
2. No households but a monastic_house: write the event as schedule `Fair_lodging_monastic`, venue type `monastic_house`.
3. Neither: create one empty guest house. No host in this world needs it.

Nearest-guest-house re-hosting was dropped. JUNE2 resolves both the fair and the lodging venue at the event's one hosting settlement, so re-hosting would move the daytime fair too.

The MAY2 change is in its working tree, uncommitted, alongside other uncommitted work on `update-2021-configs`. 4 new tests; 50 pass.

## Plague config

`smoke/visits/config`: new schedule `Fair_lodging_monastic` (as `Fair_lodging`, night activity `fair_lodging_monastic`) and rule `fair_lodging_monastic_rule` (`hosting_geo_unit`, `monastic_house`, fixed). `monastic_house` has no contact matrix of its own, so it uses the default matrix, as the monks do.

## Rebuilt world

`~/Documents/MAY2/MAY/output/Medieval_lay_subsidies/` now holds the 13 Dec build (sha256 `77d6ad233bc235ff7ecf9405119f18f09befc0779f498476248c4b07088ce2e2`). The 12 Dec build (`034fd8f7…19a6`) is in `Medieval_lay_subsidies_2026-12-12_pre_lodging/`. Build: 14 m 28 s, peak RSS 20.8 GB.

Diff against 12 Dec:

- Same: geography (ids, positions), people, venue ids and positions, catchment rules, 3,651 travellers.
- 4 venues changed type: one household → guest_house in `S005294` and in `S008996` (with a fair row reordered in each).
- Calendar: 10 rows at `R000064` (5) and `R000029` (5) switched to `Fair_lodging_monastic` / `monastic_house`.
- Build RNG noise (expected; the builder isn't reproducible): social-contact networks, ~4k subset memberships, which 186 people travel.

Targets match by settlement position, so they are unaffected. The rat network pair is unaffected (no changed venue is a rat node).

## Checks

- JUNE2 `a5fe82d`, visits config + the new schedule, full window 1348-06-01 → 1350-03-01: the start-up venue check passes, without `drop_unhosted_events.py`.
- 1348-07-06 → 07-09: event 1581 (`R000064`, 1348-07-07) sends 18,861 lodgers to the monastic house on all four nights.

## Flag

All lodgers from a host's catchment share that host's few lodging venues. At `R000064` that is 18,861 people in one monastic house. Hosts that hit the household cap (most of them) are similar. This is not new, but it may make lodging a strong mixing site.
