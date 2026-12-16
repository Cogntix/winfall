import json
import threading

import httpx
import pytest

from winfall.providers import ProviderError, make_provider


def sse(events):
    return "".join(f"data: {json.dumps(e) if not isinstance(e, str) else e}\n\n" for e in events).encode()


@pytest.fixture
def mock(monkeypatch):
    calls = []

    def install(handler):
        from winfall import net

        c = httpx.Client(transport=httpx.MockTransport(lambda req: (calls.append(req), handler(req))[1]))
        monkeypatch.setattr(net, "_client", c)
        return calls

    return install


def run(p):
    return "".join(p.stream("SYS", "USER", "aW1n", threading.Event()))


def test_openrouter(mock, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "k-test")
    body = sse([{"choices": [{"delta": {"content": "click 1"}}]}, {"choices": [{"delta": {"content": " 2\n"}}]}, "[DONE]"])
    calls = mock(lambda req: httpx.Response(200, content=body, headers={"content-type": "text/event-stream"}))
    assert run(make_provider("openrouter:a/b")) == "click 1 2\n"
    req = json.loads(calls[0].content)
    assert calls[0].url == "https://openrouter.ai/api/v1/chat/completions"
    assert calls[0].headers["authorization"] == "Bearer k-test"
    assert req["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,aW1n")


def test_anthropic(mock, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k-a")
    body = sse([{"type": "message_start"}, {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "done \"x\""}}])
    calls = mock(lambda req: httpx.Response(200, content=body))
    assert run(make_provider("anthropic:claude-x")) == 'done "x"'
    req = json.loads(calls[0].content)
    assert req["system"][0]["text"] == "SYS" and req["system"][0]["cache_control"] and req["messages"][0]["content"][0]["type"] == "image"
    assert calls[0].headers["x-api-key"] == "k-a"


def test_gemini(mock, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k-g")
    body = sse([{"candidates": [{"content": {"parts": [{"text": "thinking", "thought": True}, {"text": "press enter\n"}]}}]}])
    calls = mock(lambda req: httpx.Response(200, content=body))
    assert run(make_provider("gemini:gemini-x")) == "press enter\n"
    assert "streamGenerateContent" in str(calls[0].url)


def test_errors_are_scrubbed(mock, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secretsecretsecret")
    mock(lambda req: httpx.Response(401, content=b'{"error":"bad key sk-secretsecretsecret"}'))
    with pytest.raises(ProviderError) as e:
        run(make_provider("openai:gpt-x"))
    assert "refused" in str(e.value) and "secret" not in str(e.value)


def test_ollama_needs_no_key(mock, monkeypatch):
    body = sse([{"choices": [{"delta": {"content": "wait 10\n"}}]}])
    calls = mock(lambda req: httpx.Response(200, content=body))
    assert run(make_provider("ollama:qwen2.5vl:7b")) == "wait 10\n"
    assert "authorization" not in calls[0].headers
    assert json.loads(calls[0].content)["model"] == "qwen2.5vl:7b"


def test_cancel_stops_stream(mock, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    body = sse([{"choices": [{"delta": {"content": "a"}}]}] * 50)
    mock(lambda req: httpx.Response(200, content=body))
    ev = threading.Event()
    out = []
    for piece in make_provider("groq:m").stream("s", "u", None, ev):
        out.append(piece)
        ev.set()
    assert len(out) == 1
