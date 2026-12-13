"""Build the world-free Court roll windows from the transcribed court rolls.

Rules: court-roll-windows.md ("Rules") and court-roll-feasibility.md (rules 2 to 4).
Each entry gets a window (start exclusive, end inclusive), a recorded count
and a kind: exact, interval or lower_bound. Windows ending before the run
start or after the Data cut-off are kept: the Evaluator leaves them out at
scoring (rules 7 and 12).

Reads only the in-project copy raw/df_total_clean.csv (provenance: raw/README.md).
Stops if the court rolls, or the windows built from them, are empty.

Usage (needs pandas):
    python build_court_roll_windows.py [--old-rules]
Writes court-roll-windows.csv beside this file. --old-rules keeps pure
leets, frankpledges, portmoots and views with no deaths, as before
[Court roll rules that break on the full world] (#60); it prints only.
"""
import calendar
import re
import sys
from datetime import date as Date
from pathlib import Path

import pandas as pd

EXACT_GAP_DAYS = 100
DATA_DIRECTORY = Path(__file__).parent
COURT_ROLL_PATH = DATA_DIRECTORY / "raw" / "df_total_clean.csv"

# Pure document types: with no deaths they are ignored entirely (rule 2).
PURE_DOCUMENT_TYPES = {"Leet", "Frankpledge", "Portmoot", "View with Frankpledge"}

# Dates read by hand from the date text or note (source row → (first, last)).
# Equal bounds mean an exact date.
HAND_READ_DATES = {
    102: ("1345-09-08", "1345-09-08"),  # Beckham "8/9/1945", E3 19
    149: ("1346-05-19", "1346-05-19"),  # Holverston "19/05/46", E3 20
    3: ("1349-03-01", "1349-07-31"),    # Gressenhall "between March and July 1349"
    23: ("1349-01-25", "1350-01-24"),   # F238523 "no date ... except 23": E3 23
    211: ("1349-02-01", "1349-07-31"),  # Schene/Richmond "between Feb and July E3 23"
    435: ("1349-07-12", "1349-11-23"),  # Southwick Cletus (12 Jul) or Clemens (23 Nov)
}
REGNAL_YEAR_PATTERN = re.compile(r"E3\s*(?:\([^)]*\)\s*)?(\d{2})\b")


def regnal_year_range(regnal_year):
    """Edward III year n runs 25 Jan (1326 + n) to 24 Jan (1327 + n)."""
    return Date(1326 + regnal_year, 1, 25), Date(1327 + regnal_year, 1, 24)


def read_date(row_number, date, date_text):
    """Return (first possible date, last possible date), or (None, None) if undated."""
    if row_number in HAND_READ_DATES:
        return tuple(Date.fromisoformat(value) for value in HAND_READ_DATES[row_number])
    date = "" if pd.isna(date) else str(date).strip()
    exact = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", date)
    if exact and 1340 <= int(exact.group(3)) <= 1352:
        day = Date(int(exact.group(3)), int(exact.group(2)), int(exact.group(1)))
        return day, day
    month = re.fullmatch(r"(\d{2})/(\d{4})", date)
    if month:
        year, month_number = int(month.group(2)), int(month.group(1))
        return Date(year, month_number, 1), Date(year, month_number, calendar.monthrange(year, month_number)[1])
    regnal = REGNAL_YEAR_PATTERN.search(str(date_text))
    if regnal:
        return regnal_year_range(int(regnal.group(1)))
    years = re.fullmatch(r"(\d{4})(?:-(\d{2}))?", date)
    if years:
        last_year = int(years.group(1)[:2] + years.group(2)) if years.group(2) else int(years.group(1))
        return Date(int(years.group(1)), 1, 1), Date(last_year, 12, 31)
    return None, None


def require_rows(frame, description):
    """Stop preparation if a source, or what is built from it, is empty."""
    if frame.empty:
        raise ValueError(f"No {description}: preparation would write empty Targets")
    return frame


def read_courts(court_roll_path, old_rules):
    rolls = pd.read_csv(court_roll_path, index_col=0)
    rolls = rolls[(rolls.MDR_ID != "X") & rolls.Latitude.notna() & rolls.Longitude.notna()]
    require_rows(rolls, f"located court roll entries in {court_roll_path}")
    counts = pd.to_numeric(rolls["Total Deaths"].astype(str).str.rstrip("*"), errors="coerce")
    ranges = [read_date(row_number, date, text)
              for row_number, date, text in zip(rolls.index, rolls.Date, rolls["Date – Text"])]
    courts = pd.DataFrame({
        "mdr_id": rolls.MDR_ID,
        "manor": rolls.MDR_ID.map(rolls.groupby("MDR_ID").Manor.first()),
        "document_type": rolls["Doc type"],
        "first_date": pd.Series([first for first, _ in ranges], index=rolls.index, dtype=object),
        "last_date": pd.Series([last for _, last in ranges], index=rolls.index, dtype=object),
        "recorded_deaths": counts,
    })
    courts["undated"] = courts.first_date.isna()
    courts["exactly_dated"] = ~courts.undated & (courts.first_date == courts.last_date)
    courts["ignored"] = (courts.document_type.isin(PURE_DOCUMENT_TYPES) & ~(counts > 0)
                         if not old_rules else False)
    return courts


def manor_windows(manor_courts):
    """Return the entries of one manor, ignored courts already removed."""
    exact_dates = list(manor_courts.loc[manor_courts.exactly_dated, "first_date"])
    vague = manor_courts[~manor_courts.exactly_dated & ~manor_courts.undated]
    has_undated = manor_courts.undated.any()

    def previous_exact_court(date):
        return max((exact for exact in exact_dates if exact < date), default=None)

    def vague_court_could_fall_in(start, end):
        return any(first < end and (start is None or last > start)
                   for first, last in zip(vague.first_date, vague.last_date))

    entries = []
    counted = manor_courts[manor_courts.recorded_deaths.notna() & ~manor_courts.undated]
    for date, same_day in counted[counted.exactly_dated].groupby("first_date"):
        start = previous_exact_court(date)
        merged = len(same_day) > 1
        if merged or has_undated or vague_court_could_fall_in(start, date):
            kind = "lower_bound"
        elif start is not None and (date - start).days <= EXACT_GAP_DAYS:
            kind = "exact"
        else:
            kind = "interval"
        entries.append((start, date, same_day.recorded_deaths.max(), kind, False, same_day.index))
    for row_number, court in counted[~counted.exactly_dated].iterrows():
        start = previous_exact_court(court.first_date)
        entries.append((start, court.last_date, court.recorded_deaths, "lower_bound", True, [row_number]))
    return entries


def build_windows(courts):
    rows = []
    for mdr_id, manor_courts in courts[~courts.ignored].groupby("mdr_id", sort=True):
        for start, end, recorded_deaths, kind, vague, source_rows in manor_windows(manor_courts):
            rows.append({
                "mdr_id": mdr_id, "manor": manor_courts.manor.iloc[0],
                "window_start_exclusive": start.isoformat() if start is not None else "",
                "window_end_inclusive": end.isoformat(),
                "recorded_deaths": int(recorded_deaths), "kind": kind,
                "vague": vague, "source_rows": ";".join(str(row) for row in source_rows),
            })
    windows = require_rows(pd.DataFrame(rows), "Court roll windows")
    zero_lower_bound = (windows.kind == "lower_bound") & (windows.recorded_deaths == 0)
    return require_rows(windows[~zero_lower_bound]
                        .sort_values(["mdr_id", "vague", "window_end_inclusive"], kind="stable")
                        .drop(columns="vague").reset_index(drop=True), "Court roll windows")


def main():
    old_rules = "--old-rules" in sys.argv
    courts = read_courts(COURT_ROLL_PATH, old_rules)
    windows = build_windows(courts)
    print(f"Court roll windows: {len(windows)} at {windows.mdr_id.nunique()} manors, "
          f"{windows.kind.value_counts().to_dict()}, recorded deaths {windows.recorded_deaths.sum()}; "
          f"ignored courts {int(courts.ignored.sum())}")
    if old_rules:
        return windows
    windows.to_csv(DATA_DIRECTORY / "court-roll-windows.csv", index=False)
    return windows


if __name__ == "__main__":
    main()
