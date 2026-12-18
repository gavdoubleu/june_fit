"""Write the COVID contact matrices from JUNE1-style parameters.

    python build_contact_matrices.py              > ../contact_matrices_june1.yaml
    python build_contact_matrices.py --unit-beta  > ../templates/contact_matrices.yaml
    python build_contact_matrices.py --fit-betas  > ../templates_second/contact_matrices.yaml

Per venue: beta (same for both modes), tau (characteristic time, h), contacts C and proportion_physical p
(scalars or matrices). Writes
    respiratory contacts      = C * (1 - p) / tau
    physical_contact contacts = C * p / tau
so with the physical_contact mode multiplier (the Close-contact factor) at alpha = 2,
beta * (resp + alpha * phys) = beta * C * (1 + (alpha - 1) p) / tau, JUNE1's per-hour force of infection.
"""
import argparse
import sys

# Betas under --fit-betas (plans/covid-second-fit.md): these venues' are the Non-residential factor, grocery's is
# its own Fit parameter, and every other venue's stays 1.0
NON_RESIDENTIAL = {"office", "company", "classroom", "school", "uni_groups_by_year", "university", "pub", "gym",
                   "cinema", "hospital", "bus_line", "train_line", "tube_line"}
FITTED_BETAS = {name: "{{ non_residential_factor }}" for name in NON_RESIDENTIAL} | {"grocery": "{{ grocery_beta }}"}

ALPHA = 2.0  # JUNE1's physical weight: not in the contacts, quoted in the comments only


def g(x):
    s = f"{x:.6g}"
    return s if any(c in s for c in ".e") else s + ".0"


def mat(C, n):
    if not isinstance(C, list):
        return [[C] * n for _ in range(n)] if n > 1 else [[C]]
    return C


# (name, bins, beta, tau, C, p, alpha, comment lines)
V = [
    ("care_home", ["resident", "worker", "visitor"], 0.28, 24,
     [[4, 1.5, 1], [15, 15, 5], [20, 1, 0]], [[0, 1, 0.1], [1, 0.05, 0], [0.1, 0, 0]], ALPHA,
     ["JUNE1 care_home (bins [workers, residents, visitors]) reordered to the world's subsets.",
      "my_june's copy had the physical off-diagonals transposed and no visitor bin."]),
    ("office", ["worker"], 0.371, 8, 4.32, 0.07, ALPHA,
     ["JUNE1 company, with 90% of its 4.8 contacts inside the office (the other 10% are in company)."]),
    ("uni_groups_by_year", ["student"], 0.306, 8, 2, 0.25, ALPHA,
     ["JUNE1 university, same-year entry. my_june's copy had beta 1.0."]),
    ("student_dorms", ["resident"], 0.2, 12, 7.5, 0.28, ALPHA,
     ["No JUNE1 analogue; origin unrecorded. my_june fixed only beta/tau = 1/60;",
      "tau 12 h (as household) is a choice, and beta/tau is unchanged."]),
    ("boarding_school", ["resident"], 0.188571, 12, 10, 0.4, ALPHA,
     ["No JUNE1 analogue; origin unrecorded. my_june fixed only beta/tau = 0.0157143;",
      "tau 12 h (as household) is a choice, and beta/tau is unchanged."]),
    ("classroom", ["student", "worker"], 0.07, 8,
     [[2.5, 0.75], [15, 5]], [[0.15, 0.08], [0.08, 0.05]], ALPHA,
     ["JUNE1 school (bins [teachers, students]) reordered. my_june's copy had beta 0.30 and",
      "C [[10, 2.5], [25, 6]] of unrecorded origin."]),
    ("household", ["Kids", "Young Adults", "Adults", "Old Adults"], 0.208, 12,
     [[1.368, 1.297, 1.485, 1.485], [1.302, 2.477, 1.312, 1.312],
      [1.302, 0.928, 1.192, 1.192], [1.302, 0.928, 1.192, 1.305]],
     [[0.79, 0.7, 0.7, 0.7], [0.7, 0.34, 0.4, 0.4], [0.7, 0.4, 0.62, 0.62], [0.7, 0.62, 0.62, 0.45]], ALPHA,
     ["JUNE1 household (bins [kids, young_adults, adults, old_adults]). my_june's copy had beta",
      "0.808 and JUNE1's entries in shifted positions."]),
    ("pub", ["patron"], 0.42941, 3, 3, 0.12, ALPHA, ["JUNE1 pub."]),
    ("gym", ["patron"], 0.42941, 3, 3, 0.12, ALPHA, ["JUNE1 gym."]),
    ("grocery", ["patron"], 0.04137, 3, 1.5, 0.12, ALPHA, ["JUNE1 grocery."]),
    ("cinema", ["patron"], 0.157461, 3, 3, 0.12, ALPHA, ["JUNE1 cinema."]),
    ("hospital", ["worker", "patient"], 0.1168, 8,
     [[5, 10], [1, 0]], [[0.05, 1], [1, 0]], ALPHA,
     ["JUNE1 hospital without its icu_patients bin: the gb_2020 world has no ICU subset."]),
    ("coordinated_encounter", ["participant"], 1.8, 1, 4, 1.0, 1.0,
     ["Unused here: non-virtual encounters mix under the host venue's matrix.",
      "my_june's beta x contacts kept (respiratory 0, physical 7.2 per hour)."]),
    ("social_encounter", ["participant"], 0.25, 1, 6, 0.5, ALPHA,
     ["Unused here: non-virtual encounters mix under the host venue's matrix.",
      "my_june's beta x contacts kept (respiratory 0.75, physical 1.5 per hour)."]),
    ("company", ["all"], 0.371, 8, 0.48, 0.07, ALPHA,
     ["Parent of office: mixing across a company's offices. JUNE1 had one undivided company with",
      "4.8 contacts; 10% of them (0.48) are put between offices, the rest in office."]),
    ("school", ["all"], 0.07, 8, 1.71, 0.15, ALPHA,
     ["Parent of classroom: mixing across a school's classrooms. JUNE1's cross-year student",
      "contacts, 2.5 * 0.3^|year difference| (june/groups/school.py, xi), summed over the other",
      "years and averaged over a 7-year school (1.71; a 5-year school gives 1.53). JUNE2 spreads",
      "them evenly over all other classrooms, and teachers get them too."]),
    ("university", ["all"], 0.306, 8, 3, 0.25, ALPHA,
     ["Parent of uni_groups_by_year: mixing across a university's year groups. JUNE1 university:",
      "0.75 contacts with each of the 4 other years."]),
    ("train_line", ["rider"], 0.04, 1, 8, 0.0, ALPHA,
     ["Commute venues: one per transport line; carriages are runtime subsets. Contacts are",
      "per-hour starting guesses (calibrate against transit attack-rate data); no physical contact."]),
    ("tube_line", ["rider"], 0.06, 1, 12, 0.0, ALPHA, []),
    ("bus_line", ["rider"], 0.05, 1, 10, 0.0, ALPHA, []),
]

DEFAULT = ("default", ["all"], 1.0, 24, 20, 0.1, ALPHA, [])


def block(v, indent, written_beta):
    """written_beta: the beta to write in place of the venue's JUNE1 one, or None to write that."""
    name, bins, beta, tau, C, p, alpha, notes = v
    n = len(bins)
    C, P = mat(C, n), mat(p, n)
    resp = [[c * (1 - q) / tau for c, q in zip(r, s)] for r, s in zip(C, P)]
    phys = [[c * q / tau for c, q in zip(r, s)] for r, s in zip(C, P)]
    pad = " " * indent
    out = []
    for line in notes:
        out.append(f"{pad}# {line}")
    out.append(f"{pad}# beta {g(beta)}{' (as in contact_matrices_june1.yaml; not applied here)' if written_beta else ''}, tau {g(tau)} h, alpha {g(alpha)}, C {C if n > 1 else C[0][0]}, "
               f"p {P if n > 1 else P[0][0]}")
    out.append(f"{pad}modes:")
    for mode, m in (("respiratory", resp), ("physical_contact", phys)):
        out.append(f"{pad}  {mode}:")
        out.append(f"{pad}    beta: {written_beta or g(beta)}")
        out.append(f"{pad}    bins: [{', '.join(bins)}]")
        out.append(f"{pad}    contacts:")
        for row in m:
            out.append(f"{pad}    - [{', '.join(g(x) for x in row)}]")
    return out


JUNE1_HEADER = """\
# JUNE1 MIMIC: a reference copy, not loaded by any Fit. These matrices try to reproduce JUNE1's default
# interaction (IDAS-Durham/JUNE june/configs/defaults/interaction/interaction.yaml) on the gb_2020 world,
# betas included. Written by scripts/build_contact_matrices.py; ../templates/contact_matrices.yaml is
# the same with every beta set to 1.0.
#
"""

UNIT_HEADER = """\
# UNIT BETAS: every beta is 1.0 (written out, so it is plain), so no venue is weighted by a prior beta;
# transmission is scaled by the Infectiousness in disease.yaml. Contacts are JUNE1's, as in
# ../contact_matrices_june1.yaml (which keeps JUNE1's betas). Written by
# scripts/build_contact_matrices.py --unit-beta; edit that, not this file.
#
"""

FIT_HEADER = """\
# FITTED BETAS, for the second Fit: the non-residential venues' betas are the Fit parameter
# non_residential_factor, grocery's is the Fit parameter grocery_beta, and every other beta is 1.0. With both
# at 1 this is the same model as ../templates/contact_matrices.yaml. Contacts are JUNE1's, as in
# ../contact_matrices_june1.yaml (which keeps JUNE1's betas). Written by
# scripts/build_contact_matrices.py --fit-betas; edit that, not this file.
#
"""

BODY_HEADER = """\
# Every venue follows JUNE1's interaction (june/interaction/interaction.py, interactive.py), whose force
# of infection per hour present is
#     beta * C * (1 + (alpha - 1) * p) / tau
# with beta the venue's transmission rate, C the survey contacts per characteristic time tau (hours),
# p the proportion of those contacts that are physical, and alpha = 2 the weight of a physical contact.
# Here that is split into JUNE2's two modes, with beta the same in both:
#     respiratory      contacts = C * (1 - p) / tau
#     physical_contact contacts = C * p / tau
# so contacts are contacts per hour, unweighted. alpha is not in them: it is the Close-contact factor,
# disease.yaml's physical_contact mode_transmissibility_multiplier (JUNE1: 2). Each venue's comment
# gives the beta, tau, alpha, C and p it was built from.
#
# contacts is indexed [susceptible bin][infector bin]. Bins in a matrix with more than one bin must be
# subset names of the world (JUNE2 refuses others); a one-bin matrix's name is only a label.
#
# disease.yaml's respiratory mode_transmissibility_multiplier must stay 1.0; the physical_contact one
# is alpha, and must be 2.0 to reproduce JUNE1.
#
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    betas = ap.add_mutually_exclusive_group()
    betas.add_argument("--unit-beta", action="store_true", help="write beta 1.0 for every venue and mode")
    betas.add_argument("--fit-betas", action="store_true",
                       help="write the second Fit's parameters as betas, and 1.0 for the venues they don't scale")
    args = ap.parse_args()
    if args.fit_betas:
        header = FIT_HEADER
        written = {v[0]: FITTED_BETAS.get(v[0], "1.0") for v in [DEFAULT, *V]}
    elif args.unit_beta:
        header = UNIT_HEADER
        written = {v[0]: "1.0" for v in [DEFAULT, *V]}
    else:
        header = JUNE1_HEADER
        written = {}
    lines = ["default_contacts_matrix:"] + block(DEFAULT, 2, written.get("default")) + ["contact_matrices:"]
    for v in V:
        lines.append(f"  {v[0]}:")
        lines += block(v, 4, written.get(v[0]))
    title = "# Contact matrices for the 2020 COVID first wave on the gb_2020 world.\n#\n"
    sys.stdout.write(title + header + BODY_HEADER + "\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
