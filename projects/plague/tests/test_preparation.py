"""Target preparation stops when a source is empty.

Run (needs h5py, pandas, scipy):
    uv run --no-project --with pandas,h5py,scipy,pytest pytest projects/plague/tests
"""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "data"))
import build_court_roll_windows  # noqa: E402
import match_targets  # noqa: E402

RAW_DIRECTORY = Path(__file__).parents[1] / "data" / "raw"
REGIONS = pd.DataFrame({"geo_id": [1], "latitude": [51.0], "longitude": [-2.0], "name": ["S000001"],
                        "population": [100], "priests": [1]})


def write_header_only(source_path, destination_path):
    pd.read_csv(source_path, nrows=0).to_csv(destination_path, index=False)


def test_in_project_copy_is_read():
    for path in [build_court_roll_windows.COURT_ROLL_PATH, match_targets.COURT_ROLL_PATH,
                 match_targets.CLEANED_PRIEST_PATH, match_targets.RAW_PRIEST_PATH]:
        assert path.parent == RAW_DIRECTORY and path.is_file()


def test_empty_court_rolls_stop_window_building(tmp_path):
    empty_rolls = tmp_path / "df_total_clean.csv"
    pd.read_csv(build_court_roll_windows.COURT_ROLL_PATH, index_col=0, nrows=0).to_csv(empty_rolls)
    with pytest.raises(ValueError, match="court roll"):
        build_court_roll_windows.read_courts(empty_rolls, old_rules=False)


def test_court_rolls_with_no_located_manor_stop_window_building(tmp_path):
    rolls = pd.read_csv(build_court_roll_windows.COURT_ROLL_PATH, index_col=0)
    rolls["MDR_ID"] = "X"
    unlocated_rolls = tmp_path / "df_total_clean.csv"
    rolls.to_csv(unlocated_rolls)
    with pytest.raises(ValueError, match="court roll"):
        build_court_roll_windows.read_courts(unlocated_rolls, old_rules=False)


def test_empty_windows_stop_court_roll_matching(tmp_path):
    empty_windows = tmp_path / "court-roll-windows.csv"
    write_header_only(match_targets.WINDOWS_PATH, empty_windows)
    with pytest.raises(ValueError, match="Court roll windows"):
        match_targets.court_roll_targets(REGIONS, match_targets.COURT_ROLL_PATH, empty_windows)


def test_empty_cleaned_priest_file_stops_priest_matching(tmp_path):
    empty_priests = tmp_path / "cleaned.csv"
    pd.read_csv(match_targets.CLEANED_PRIEST_PATH, index_col=0, nrows=0).to_csv(empty_priests)
    with pytest.raises(ValueError, match="priest records"):
        match_targets.priest_death_targets(REGIONS, empty_priests, match_targets.RAW_PRIEST_PATH)


def test_empty_raw_priest_file_stops_priest_matching(tmp_path):
    empty_raw = tmp_path / "raw.csv"
    write_header_only(match_targets.RAW_PRIEST_PATH, empty_raw)
    with pytest.raises(ValueError, match="raw priest records"):
        match_targets.priest_death_targets(REGIONS, match_targets.CLEANED_PRIEST_PATH, empty_raw)
