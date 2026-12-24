"""The typos you repeat, counted across Practice, One word practice and Free Type."""

import pytest
from fastapi.testclient import TestClient

from backend.main import app

pytestmark = pytest.mark.usefixtures("temp_db")

HEADERS = {"X-Profile": "testing"}


def test_the_same_typo_is_counted_across_every_kind_of_session() -> None:
    practice = {
        "sentence": "Two different files.",
        "typed": "Two differnet fiels.",
        "duration_ms": 4000,
        "target_words": ["files"],
    }
    one_word = {
        "sentence": "A different plan.",
        "typed": "A differnet plan.",
        "duration_ms": 4000,
        "target_words": ["different"],
    }
    free_type = {"word": "different", "typed": "differnet", "correct": False, "duration_ms": 1000}

    with TestClient(app) as client:
        client.post("/results", json={"results": [practice]}, headers=HEADERS)
        client.post("/results", json={"results": [one_word], "one_word": True}, headers=HEADERS)
        client.post("/free-type-words", json=free_type, headers=HEADERS)
        stats = client.get("/stats", headers=HEADERS).json()

    # "fiels" happened once: its sentence and its attempt are the same typo,
    # so it must not be counted twice and reach the threshold.
    assert stats["repeated_typos"] == [{"word": "different", "typed": "differnet", "times": 3}]


def test_a_repeated_wrong_case_is_not_a_repeated_typo() -> None:
    # A miss, but "the" listed as a misspelling of "the" says nothing
    drill = {
        "sentence": "The files are here.",
        "typed": "the files are here.",
        "duration_ms": 4000,
        "target_words": ["files"],
    }

    with TestClient(app) as client:
        client.post("/results", json={"results": [drill, drill]}, headers=HEADERS)
        stats = client.get("/stats", headers=HEADERS).json()

    assert stats["repeated_typos"] == []
