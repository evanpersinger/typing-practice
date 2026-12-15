"""Free Type words saved one at a time, and their totals on the stats tab."""

import pytest
from fastapi.testclient import TestClient

from backend.main import app

pytestmark = pytest.mark.usefixtures("temp_db")

HEADERS = {"X-Profile": "testing"}


def test_saved_words_show_up_as_free_type_stats() -> None:
    with TestClient(app) as client:
        # 10 characters in 2 seconds is 60 wpm (five characters to a word).
        for word, typed, correct in (("about", "about", True), ("which", "whcih", False)):
            response = client.post(
                "/free-type-words",
                json={"word": word, "typed": typed, "correct": correct, "duration_ms": 1000},
                headers=HEADERS,
            )
            assert response.status_code == 200

        stats = client.get("/stats", headers=HEADERS).json()

    assert stats["free_type"] == {"words": 2, "accuracy": 50, "avg_wpm": 60}


@pytest.mark.parametrize(
    "bad",
    [
        {"word": "two words", "typed": "x", "correct": False, "duration_ms": 500},
        {"word": "about", "typed": "about", "correct": True, "duration_ms": -1},
        {"word": "about", "typed": "about", "correct": True, "duration_ms": 10 * 60 * 1000 + 1},
    ],
)
def test_an_implausible_word_is_rejected(bad: dict) -> None:
    with TestClient(app) as client:
        response = client.post("/free-type-words", json=bad, headers=HEADERS)
        stats = client.get("/stats", headers=HEADERS).json()

    assert response.status_code == 422
    assert stats["free_type"]["words"] == 0
