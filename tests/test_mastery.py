"""The Progress tab's punctuation bars, from Practice, Punctuation and Free Type."""

import pytest
from fastapi.testclient import TestClient

from backend.main import app

pytestmark = pytest.mark.usefixtures("temp_db")

HEADERS = {"X-Profile": "testing"}


def test_each_mark_gains_a_step_when_right_and_loses_one_when_missed() -> None:
    # Lowercase "wait": Practice ignores case, so it can't cost a capital
    practice = {
        "sentence": "Wait, then go.",
        "typed": "wait, then go.",
        "duration_ms": 4000,
        "target_words": ["then"],
    }
    punctuation = [
        # One apostrophe right and one dropped: +1 and -1
        {"sentence": "Yes, it's Sam's.", "typed": "Yes, its Sam's."},
        # A dropped hyphen on an empty bar stays at 0
        {"sentence": "A well-known name.", "typed": "A well known name."},
    ]
    free_type = {"word": "don't", "typed": "don't", "correct": True, "duration_ms": 1000}

    with TestClient(app) as client:
        client.post("/results", json={"results": [practice]}, headers=HEADERS)
        client.post("/punctuation-results", json={"results": punctuation}, headers=HEADERS)
        client.post("/free-type-words", json=free_type, headers=HEADERS)
        body = client.get("/mastery", headers=HEADERS).json()

    steps = {mark["mark"]: mark["steps"] for mark in body["punctuation"]}
    assert body["steps"] == 100
    assert steps == {
        "period": 3,
        "comma": 2,
        "apostrophe": 1,
        "question mark": 0,
        "exclamation mark": 0,
        "quotation mark": 0,
        "hyphen": 0,
        "colon": 0,
        "semicolon": 0,
        "capital": 3,
    }


def test_each_phrase_length_gains_a_step_when_clean_and_loses_one_per_wrong_word() -> None:
    def drill(sentence: str, typed: str, target: str) -> dict:
        return {"sentence": sentence, "typed": typed, "duration_ms": 4000, "target_words": [target]}

    three = "Go home now."
    four = "We can go home."
    results = [
        # 3 words: two clean, then one wrong word
        drill(three, three, "home"),
        drill(three, three, "home"),
        drill(three, "Go hme now.", "home"),
        # 4 words: four clean, then all four wrong, which costs only 3
        *[drill(four, four, "home")] * 4,
        drill(four, "Wx cxn gx hxme.", "home"),
        # 5 words: two wrong on an empty bar stays at 0
        drill("I like to read books.", "I lke to red books.", "books"),
    ]

    with TestClient(app) as client:
        client.post("/results", json={"results": results}, headers=HEADERS)
        body = client.get("/mastery", headers=HEADERS).json()

    assert body["phrase_steps"] == 20
    assert body["phrases"] == [
        {"words": 3, "steps": 1},
        {"words": 4, "steps": 1},
        {"words": 5, "steps": 0},
    ]
