"""Swapped letter pairs for the Stats tab, against a throwaway database."""

import pytest

from backend import db

pytestmark = pytest.mark.usefixtures("temp_db")


def test_a_swapped_pair_counts_out_of_every_time_the_pair_came_up() -> None:
    db.record_drill("keep the two files separate.", "keep teh two fiels separate.", 5000)
    db.record_drill("then", "then", 5000)  # "he" again, typed right
    db.record_drill("work", "worl", 5000)  # a wrong key, not a swap

    assert db.get_swap_stats() == [
        {"pair": "le", "swaps": 1, "seen": 1, "rate": 100},
        {"pair": "he", "swaps": 1, "seen": 2, "rate": 50},
    ]
