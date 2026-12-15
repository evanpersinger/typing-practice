"""The once-a-day database backup taken at startup."""

import sqlite3

import pytest

from backend import db

pytestmark = pytest.mark.usefixtures("temp_db")


def test_a_second_backup_the_same_day_is_skipped() -> None:
    db.add_word("necessary")

    first = db.backup_daily()
    second = db.backup_daily()

    assert first is not None and second is None
    rows = sqlite3.connect(first).execute("SELECT word FROM words").fetchall()
    assert rows == [("necessary",)]


def test_only_the_newest_backups_are_kept() -> None:
    folder = db.active_profile().db.parent / "backups"
    folder.mkdir()
    for day in range(1, 6):
        (folder / f"test-2020-01-0{day}.db").touch()

    today = db.backup_daily(keep=3)

    assert sorted(p.name for p in folder.iterdir()) == [
        "test-2020-01-04.db",
        "test-2020-01-05.db",
        today.name,
    ]
