"""A missing value is missing however it is spelt.

The 22:45 run on a Happy Valley night scores the card while part of it has
results and part has not. A runner with no positions reached the parser as a
pandas NaN, was read as the text "nan", and failed the SARR step for the whole
card -- "bad position 'nan' in nan" on 4 Nov, 11 Nov and 9 Dec 2026 -- and the
messenger buzzed "nightly failed" each time.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from hkrd.derive.pace import classify_style
from hkrd.store.coerce import is_absent, parse_running_positions, parse_section_times


def test_nan_is_absent_and_parses_to_nothing():
    assert is_absent(float("nan")) and is_absent(np.nan)
    assert parse_running_positions(float("nan")) == ()
    assert parse_section_times(np.nan) == ()


def test_a_frame_with_a_missing_cell_classifies_instead_of_failing():
    d = pd.DataFrame({"running_positions": ["1 1 1", None, "9 9 8"],
                      "field_size": [12, 12, 12]})
    d = d.reindex([0, 1, 2, 3])                 # the reindex that turns None into NaN
    d["field_size"] = d["field_size"].fillna(12)
    styles = d.apply(lambda r: classify_style(r["running_positions"], int(r["field_size"])),
                     axis=1).tolist()
    assert styles == ["Leader", "Unknown", "Closer", "Unknown"]


def test_real_values_still_parse_and_dashes_are_still_absent():
    assert parse_running_positions("10 9 6 3 2") == (10, 9, 6, 3, 2)
    assert parse_running_positions("4; 4; 4; 1") == (4, 4, 4, 1)
    assert is_absent("---") and not is_absent("3")
