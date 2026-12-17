"""POST /text-drills: pasted text in, typable sentences out."""

import pytest
from fastapi.testclient import TestClient

from backend import db
from backend.main import (
    MAX_DRILLS_PER_SUBMIT,
    MAX_PASTED_SENTENCE,
    app,
    split_pasted_text,
)

HEADERS = {"X-Profile": "testing"}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("It’s a “test”—really…", ["It's a \"test\" - really..."]),
        ("Meet at the café 🎉 today.", ["Meet at the cafe today."]),
        ("One  wrapped\nline. Is it two?\tYes!", ["One wrapped line.", "Is it two?", "Yes!"]),
        ('She said "go." Then left.', ['She said "go."', "Then left."]),
        ("A heading\r\n\r\nThe body.", ["A heading", "The body."]),
        ("First.\n\n* * *\n\nSecond.", ["First.", "Second."]),
    ],
)
def test_pasted_text_becomes_typable_sentences(text: str, expected: list[str]) -> None:
    assert split_pasted_text(text) == expected


def test_a_long_sentence_is_split_without_losing_words() -> None:
    text = "well-known words " * 40

    sentences = split_pasted_text(text)

    assert max(map(len, sentences)) <= MAX_PASTED_SENTENCE
    assert " ".join(sentences).split() == text.split()


@pytest.mark.usefixtures("temp_db")
def test_a_tracked_word_missed_in_pasted_text_counts_against_it() -> None:
    db.add_word("separate")
    db.add_word("files")
    db.ignore_word("files")

    with TestClient(app) as client:
        response = client.post(
            "/text-drills", json={"text": "Keep the files Separate."}, headers=HEADERS
        )
        drill = response.json()["drills"][0]
        result = {**drill, "typed": "Keep the files seperate.", "duration_ms": 4000}
        client.post("/results", json={"results": [result]}, headers=HEADERS)

    assert drill["target_words"] == ["separate"]
    row = next(w for w in db.get_all_words() if w["word"] == "separate")
    assert (row["attempts"], row["misses"]) == (1, 1)


@pytest.mark.usefixtures("temp_db")
@pytest.mark.parametrize("text", ["", " \n ", "🎉", "Go now. " * (MAX_DRILLS_PER_SUBMIT + 1)])
def test_text_that_cannot_make_a_session_is_refused(text: str) -> None:
    with TestClient(app) as client:
        response = client.post("/text-drills", json={"text": text}, headers=HEADERS)

    assert response.status_code == 400
