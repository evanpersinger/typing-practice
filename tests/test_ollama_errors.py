"""What the local provider says when Ollama can't write the sentences.

The two failures need different fixes, so they need different messages: a
server that isn't running, and a server that is running but refuses the request
(most often because the model isn't pulled).
"""

import pytest
import requests

from backend import agent


class FakeResponse:
    def __init__(self, status_code: int, body, text: str = "") -> None:
        self.status_code = status_code
        self.ok = status_code < 400
        self._body = body
        self.text = text

    def json(self):
        if self._body is None:
            raise ValueError("not json")
        return self._body


@pytest.fixture
def local_provider(monkeypatch):
    monkeypatch.setattr(agent, "active", agent.ActiveModel("local", "qwen3.5:4b"))


@pytest.mark.parametrize(
    ("host", "url"),
    [
        ("", "http://localhost:11434"),  # not set
        ("127.0.0.1:11434", "http://127.0.0.1:11434"),
        ("0.0.0.0", "http://0.0.0.0:11434"),
        ("https://ollama.example.com", "https://ollama.example.com"),  # a full URL is left alone
    ],
)
def test_ollama_host_works_the_way_ollama_writes_it(host: str, url: str) -> None:
    assert agent._ollama_url(host) == url


def test_server_down_says_to_start_ollama(monkeypatch, local_provider) -> None:
    def refuse(*args, **kwargs):
        raise requests.exceptions.ConnectionError("connection refused")

    monkeypatch.setattr(agent.requests, "post", refuse)
    with pytest.raises(RuntimeError, match="not reachable.*ollama serve"):
        agent.generate_drills(["necessary"])


def test_missing_model_says_to_pull_it_not_to_start_ollama(
    monkeypatch, local_provider
) -> None:
    monkeypatch.setattr(
        agent.requests,
        "post",
        lambda *a, **k: FakeResponse(404, {"error": "model 'qwen3.5:4b' not found"}),
    )
    with pytest.raises(RuntimeError) as caught:
        agent.generate_drills(["necessary"])

    message = str(caught.value)
    assert "model 'qwen3.5:4b' not found" in message
    assert "ollama pull qwen3.5:4b" in message
    assert "not reachable" not in message


def test_other_ollama_error_passes_its_message_through(monkeypatch, local_provider) -> None:
    monkeypatch.setattr(
        agent.requests,
        "post",
        lambda *a, **k: FakeResponse(500, {"error": "out of memory"}),
    )
    with pytest.raises(RuntimeError, match=r"^Ollama returned 500: out of memory\.$"):
        agent.generate_drills(["necessary"])


def test_non_json_error_body_is_not_shown(monkeypatch, local_provider) -> None:
    # The message reaches the UI as is, so a raw HTML page must not end up in it.
    monkeypatch.setattr(
        agent.requests,
        "post",
        lambda *a, **k: FakeResponse(502, None, text="<html>Bad Gateway</html>"),
    )
    with pytest.raises(RuntimeError, match=r"^Ollama returned 502: no details\.$"):
        agent.generate_drills(["necessary"])
