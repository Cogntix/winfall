import json
import math
import random

import httpx
import pytest

from winfall import listen, net
from winfall.addressing import is_stop, split_wake, yes_no
from winfall.config import Settings
from winfall.listen import FRAME_BYTES, RATE, Segmenter, transcribe, voice_source


# ---------------- wake word ----------------
@pytest.mark.parametrize("text,rest", [
    ("WinFall, open Notepad", "open Notepad"),
    ("Hey WinFall open notepad", "open notepad"),
    ("windfall open the downloads folder.", "open the downloads folder."),
    ("Win fall: scroll down", "scroll down"),
    ("okay winfall what's the weather", "what's the weather"),
    ("Winfal search for flights", "search for flights"),
    ("WinFall", ""),
])
def test_wake(text, rest):
    ok, r = split_wake(text)
    assert ok and r == rest


@pytest.mark.parametrize("text", ["open notepad", "I fell in the window", "we will fall behind", "Wind is strong today",
                                  "can you pass the salt"])
def test_not_addressed(text):
    assert split_wake(text)[0] is False


def test_stop_and_yes_no():
    for t in ["stop", "Stop!", "WinFall stop", "cancel that", "wait", "hold on"]:
        assert is_stop(t), t
    for t in ["open notepad", "don't stop the music"]:
        assert not is_stop(t), t
    assert yes_no("yes please") is True
    assert yes_no("Go ahead") is True
    assert yes_no("no") is False
    assert yes_no("don't send it") is False
    assert yes_no("what is this") is None


# ---------------- segmentation ----------------
def frames(kind, ms, amp=6000, seed=1):
    rnd = random.Random(seed)
    out = []
    n = ms // 30
    for f in range(n):
        samples = []
        for i in range(FRAME_BYTES // 2):
            t = (f * (FRAME_BYTES // 2) + i) / RATE
            if kind == "speech":
                v = amp * (0.6 * math.sin(2 * math.pi * 220 * t) + 0.4 * math.sin(2 * math.pi * 660 * t))
            else:
                v = rnd.gauss(0, amp)
            samples.append(int(max(-32767, min(32767, v))))
        out.append(b"".join(s.to_bytes(2, "little", signed=True) for s in samples))
    return out


def run(seg, fs):
    evs = []
    for fr in fs:
        e = seg.feed(fr)
        if e:
            evs.append(e)
    return evs


def test_segmenter_finds_one_utterance():
    seg = Segmenter(use_webrtc=False)
    fs = frames("noise", 900, amp=60) + frames("speech", 1200) + frames("noise", 900, amp=60)
    evs = run(seg, fs)
    assert evs == ["start", "end"]
    pcm = seg.pop()
    assert 1.0 < len(pcm) / (RATE * 2) < 1.8  # speech plus a little pre-roll, trailing silence trimmed


def test_segmenter_ignores_steady_noise():
    seg = Segmenter(use_webrtc=False)
    assert run(seg, frames("noise", 3000, amp=120)) == []


def test_segmenter_max_length():
    seg = Segmenter(use_webrtc=False, max_s=1.0)
    evs = run(seg, frames("noise", 300, amp=50) + frames("speech", 2000))
    assert evs[:2] == ["start", "end"]


# ---------------- voice source: same provider ----------------
def S(provider, stt="auto"):
    return Settings(provider=provider, stt=stt)


def test_voice_source_same_provider():
    assert voice_source(S("openrouter:google/gemini-3.1-flash-lite")).model == "google/gemini-3.1-flash-lite"
    src = voice_source(S("openrouter:anthropic/claude-haiku-5.5"))
    assert src.vendor == "openrouter" and src.model.startswith("google/gemini")
    assert voice_source(S("gemini:gemini-3.1-flash-lite")).vendor == "gemini"
    assert voice_source(S("openai:gpt-6-luna")).model == "gpt-4o-mini-transcribe"
    assert voice_source(S("groq:x")).model.startswith("whisper")
    assert voice_source(S("anthropic:claude-haiku-5-5")).kind == "windows"
    assert voice_source(S("ollama:qwen2.5vl:7b")).kind == "windows"
    assert voice_source(S("openrouter:x/y", stt="windows")).kind == "windows"


@pytest.fixture
def mock(monkeypatch):
    calls = []

    def install(handler):
        c = httpx.Client(transport=httpx.MockTransport(lambda req: (calls.append(req), handler(req))[1]))
        monkeypatch.setattr(net, "_client", c)
        return calls

    return install


PCM = frames("speech", 600)[0] * 20


def test_transcribe_openrouter_audio(mock, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    calls = mock(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": "WinFall open notepad"}}]}))
    out = transcribe(PCM, voice_source(S("openrouter:google/gemini-3.1-flash-lite")))
    assert out == "WinFall open notepad"
    body = json.loads(calls[0].content)
    part = body["messages"][0]["content"][1]
    assert part["type"] == "input_audio" and part["input_audio"]["format"] == "wav"


def test_transcribe_gemini(mock, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    calls = mock(lambda r: httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "hello"}]}}]}))
    assert transcribe(PCM, voice_source(S("gemini:gemini-3.1-flash-lite"))) == "hello"
    assert ":generateContent" in str(calls[0].url)


def test_transcribe_openai_and_errors(mock, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    mock(lambda r: httpx.Response(200, json={"text": " hi there "}))
    assert transcribe(PCM, voice_source(S("openai:gpt-x"))) == "hi there"
    mock(lambda r: httpx.Response(401, json={}))
    with pytest.raises(listen.VoiceError):
        transcribe(PCM, voice_source(S("openai:gpt-x")))


def test_transcribe_short_audio_is_empty():
    assert transcribe(b"\x00" * 100, voice_source(S("openai:x"))) == ""


def test_no_speech_answer_is_empty(mock, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    mock(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": "(no speech)"}}]}))
    assert transcribe(PCM, voice_source(S("openrouter:google/gemini-3.1-flash-lite"))) == ""


# ---------------- live model lists ----------------
def test_model_lists(mock, monkeypatch):
    from winfall import models

    def handler(r):
        u = str(r.url)
        if "openrouter" in u:
            return httpx.Response(200, json={"data": [
                {"id": "old/vision", "created": 1, "architecture": {"input_modalities": ["text", "image"]}},
                {"id": "new/vision", "created": 9, "architecture": {"input_modalities": ["text", "image"]}},
                {"id": "new/text-only", "created": 10, "architecture": {"input_modalities": ["text"]}}]})
        if "anthropic" in u:
            return httpx.Response(200, json={"data": [{"id": "claude-a", "created_at": "2025"},
                                                      {"id": "claude-b", "created_at": "2026"}]})
        if "googleapis" in u:
            return httpx.Response(200, json={"models": [
                {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-3.1-flash-lite", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]}]})
        if "openai.com" in u:
            return httpx.Response(200, json={"data": [{"id": "gpt-6-luna", "created": 5}, {"id": "whisper-1", "created": 9},
                                                      {"id": "gpt-4o-realtime", "created": 8}]})
        return httpx.Response(404)

    mock(handler)
    assert models.fetch("openrouter") == ["new/vision", "old/vision"]
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    assert models.fetch("anthropic") == ["claude-b", "claude-a"]
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    assert models.fetch("gemini") == ["gemini-3.1-flash-lite", "gemini-2.5-flash"]
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    assert models.fetch("openai") == ["gpt-6-luna"]
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(models.ModelListError):
        models.fetch("groq")


def test_quick_intent():
    from winfall.addressing import quick_intent

    for t in ["open notepad", "Can you open Chrome", "please scroll down", "search for flights to Colombo",
              "how do I change my wallpaper", "Write an email to John", "close this window"]:
        assert quick_intent(t) is True, t
    for t in ["yeah", "ok", "hmm", "", "thanks", "old"]:
        assert quick_intent(t) is False, t
    for t in ["old whose lives", "I was telling my friend about it", "the weather was nice yesterday"]:
        assert quick_intent(t) is None, t


def test_is_for_assistant(monkeypatch):
    from winfall import providers

    class P:
        def __init__(self, ans):
            self.ans = ans

        def stream(self, *a):
            yield self.ans

    monkeypatch.setattr(providers, "make_provider", lambda spec, base="": P("Yes."))
    assert providers.is_for_assistant("open my mail", "x:y") is True
    monkeypatch.setattr(providers, "make_provider", lambda spec, base="": P("no"))
    assert providers.is_for_assistant("old whose lives", "x:y") is False


def test_phantom_transcripts_dropped():
    from winfall.listen import _clean

    assert _clean("Notepad, Chrome, Edge, File Explorer, Downloads, Excel, Word, PowerPoint") == ""
    assert _clean("Thank you.") == "" and _clean("you") == "" and _clean("[BLANK_AUDIO]") == ""
    assert _clean("Open Chrome and check the weather") == "Open Chrome and check the weather"
    assert _clean("open notepad, then excel") == "open notepad, then excel"
