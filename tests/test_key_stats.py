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
