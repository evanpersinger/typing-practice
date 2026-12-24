"""POST /words, end to end through the app, against a throwaway database."""

import pytest
from fastapi.testclient import TestClient

from backend import db
from backend.main import MAX_WEAK_WORDS, MAX_WORD_LENGTH, app

pytestmark = pytest.mark.usefixtures("temp_db")

HEADERS = {"X-Profile": "testing"}


@pytest.mark.parametrize(
    "word", ["", "two words", "a" * (MAX_WORD_LENGTH + 1), "'-", "word1"]
)
def test_anything_but_one_word_is_rejected(word: str) -> None:
    with TestClient(app) as client:
        response = client.post("/words", json={"word": word}, headers=HEADERS)

    assert response.status_code == 400
    assert db.get_all_words() == []


@pytest.mark.parametrize(("typed", "saved"), [("dogs'", "dogs"), ("well-", "well")])
def test_a_word_is_saved_the_way_the_grader_reads_it(typed: str, saved: str) -> None:
    with TestClient(app) as client:
        response = client.post("/words", json={"word": typed}, headers=HEADERS)

    assert response.json() == {"word": saved, "added": True}
    assert [w["word"] for w in db.get_all_words()] == [saved]


def test_a_full_list_takes_no_more_words() -> None:
    for i in range(MAX_WEAK_WORDS):
        db.add_word(f"filler{i}")

    with TestClient(app) as client:
        response = client.post("/words", json={"word": "necessary"}, headers=HEADERS)

    assert response.status_code == 400
    assert db.count_drilling_words() == MAX_WEAK_WORDS
