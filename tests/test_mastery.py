"""The Progress tab's punctuation bars, from Practice, Punctuation and Free Type."""

import pytest
from fastapi.testclient import TestClient

from backend.main import app

pytestmark = pytest.mark.usefixtures("temp_db")

HEADERS = {"X-Profile": "testing"}


def test_each_mark_gains_a_step_when_right_and_loses_one_when_missed() -> None:
    # Practice's capitals count the same as Punctuation's
    practice = {
        "sentence": "Wait, then go.",
        "typed": "Wait, then go.",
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
        "parenthesis": 0,
        "capital": 4,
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


def test_each_word_length_gains_a_step_when_right_and_loses_one_when_wrong() -> None:
    # "I" is too short to count, and "international" shares the 12+ bar
    practice = {
        "sentence": "I keep the international files separate.",
        "typed": "I keep the international fiels separate.",
        "duration_ms": 4000,
        "target_words": ["separate"],
    }
    free_type = [
        {"word": "about", "typed": "about", "correct": True, "duration_ms": 1000},
        {"word": "which", "typed": "whcih", "correct": False, "duration_ms": 1000},
    ]

    with TestClient(app) as client:
        client.post("/results", json={"results": [practice]}, headers=HEADERS)
        for word in free_type:
            client.post("/free-type-words", json=word, headers=HEADERS)
        body = client.get("/mastery", headers=HEADERS).json()

    steps = {level["letters"]: level["steps"] for level in body["words"]}
    assert body["word_steps"] == 100
    # 5 letters: "fiels" -1 on an empty bar, "about" +1, then "whcih" -1
    assert steps == {3: 1, 4: 1, 5: 0, 6: 0, 7: 0, 8: 1, 9: 0, 10: 0, 11: 0, 12: 1}
