"""Per-key misses for the Stats tab, against a throwaway database."""

import pytest

from backend import db

pytestmark = pytest.mark.usefixtures("temp_db")


def test_a_missed_letter_counts_against_its_key_out_of_every_time_it_came_up() -> None:
    # "worl" for "work": k missed once, out of the 2 k's in the sentence
    db.record_drill("work kit", "worl kit", 5000)
    # The extra n is a key hit by mistake, not one missed
    db.record_drill("next", "nnext", 5000)

    assert db.get_key_stats() == [{"key": "k", "misses": 1, "seen": 2, "rate": 50}]


def test_a_swapped_pair_counts_out_of_every_time_the_pair_came_up() -> None:
    db.record_drill("keep the two files separate.", "keep teh two fiels separate.", 5000)
    db.record_drill("then", "then", 5000)  # "he" again, typed right
    db.record_drill("work", "worl", 5000)  # a wrong key, not a swap

    assert db.get_swap_stats() == [
        {"pair": "le", "swaps": 1, "seen": 1, "rate": 100},
        {"pair": "he", "swaps": 1, "seen": 2, "rate": 50},
    ]
