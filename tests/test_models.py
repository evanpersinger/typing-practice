"""GET /models and PUT /models/active, with Ollama and the API keys faked."""

import pytest
from fastapi.testclient import TestClient

from backend import agent
from backend.main import app

START = agent.ActiveModel("local", "qwen3.5:4b")


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(agent, "active", START)
    monkeypatch.setattr(agent, "_local_models", lambda: {"qwen3.5:4b": "qwen3.5:4b"})
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret-key")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    # Not a `with`: that runs startup, which opens the real databases
    return TestClient(app)


def test_the_list_says_which_providers_are_ready_and_never_shows_a_key(
    client: TestClient,
) -> None:
    response = client.get("/models")

    body = response.json()
    assert body["active"] == START._asdict()
    ready = {p["provider"]: p["ready"] for p in body["providers"]}
    assert ready == {"local": True, "anthropic": True, "openai": False}
    assert "secret-key" not in response.text


def test_picking_a_model_changes_what_the_next_call_runs_on(client: TestClient) -> None:
    choice = {"provider": "anthropic", "model": "claude-sonnet-5-6"}

    response = client.put("/models/active", json=choice)

    assert response.json() == choice
    assert agent.active == ("anthropic", "claude-sonnet-5-6")


@pytest.mark.parametrize(
    ("provider", "model"),
    [
        ("openai", "gpt-6-luna"),  # no key
        ("anthropic", "gpt-6-luna"),  # another provider's model
        ("nobody", "qwen3.5:4b"),
    ],
)
def test_a_model_that_cannot_run_is_refused(
    client: TestClient, provider: str, model: str
) -> None:
    response = client.put("/models/active", json={"provider": provider, "model": model})

    assert response.status_code == 400
    assert agent.active == START
