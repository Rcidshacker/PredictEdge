"""
Required Phase 3 test: verify look-ahead bias enforcement in signal date selection.

This is the only required unit test for Phase 0. It must pass before
match_contracts.py is considered correct.
"""

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from match_contracts import last_complete_month_before


def test_look_ahead_bias_enforcement():
    # Contract resolves March 15 → must use February signal (not March)
    assert last_complete_month_before(date(2023, 3, 15)) == "2023-02"

    # Contract resolves April 1 → must use March signal
    assert last_complete_month_before(date(2023, 4, 1)) == "2023-03"

    # Contract resolves January 5 → must use December of prior year
    assert last_complete_month_before(date(2023, 1, 5)) == "2022-12"


def test_mid_month_resolution():
    # Resolves on the 20th — still uses prior month
    assert last_complete_month_before(date(2022, 6, 20)) == "2022-05"


def test_last_day_of_month():
    # Resolves on last day — still uses prior month (March is not yet complete)
    assert last_complete_month_before(date(2023, 3, 31)) == "2023-02"


def test_first_day_uses_prior_month():
    # Resolves on Feb 1 → January is the last complete month
    assert last_complete_month_before(date(2024, 2, 1)) == "2024-01"


def test_year_boundary():
    assert last_complete_month_before(date(2021, 1, 15)) == "2020-12"
    assert last_complete_month_before(date(2020, 1, 1)) == "2019-12"
