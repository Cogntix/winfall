"""0.8: drawing in Paint without the model, stop everywhere, retries, the celebration."""

import base64
import io
import json
import threading

import httpx
import pytest
from PIL import Image, ImageDraw

from winfall import canvas, drawjob, sketches
from winfall.addressing import is_stop, quick_intent
from winfall.agent import Agent, Env, PrintUI
from winfall.capture import Frame
from winfall.celebrate import DURATION, Celebration
from winfall.commands import parse_line
from winfall.config import Settings
from winfall.executor import Executor, RecordingInput
from winfall.providers import Provider, ProviderError, make_provider


# ---- built-in drawings --------------------------------------------------------------
@pytest.mark.parametrize("name", sorted(sketches.LIBRARY))
def test_every_drawing_fits_its_box(name):
    st = sketches.strokes(name, 100, 50, 600, 400)
    assert st and all(len(s) >= 2 for s in st)
    xs = [p[0] for s in st for p in s]
    ys = [p[1] for s in st for p in s]
    assert min(xs) >= 99 and max(xs) <= 701 and min(ys) >= 49 and max(ys) <= 451
    assert all(len(s) <= 400 for s in st)  # each stroke is one valid draw line


def test_aliases_and_unknown():
    assert sketches.canonical("a big Elephant") == "elephant"
    assert sketches.known("the baby elephant") and sketches.known("kitten")
    assert sketches.strokes("giraffe", 0, 0, 100, 100) is None


def test_parse_grid_from_model_text():
    g = sketches.parse_grid("```\ns 10 10 50 5 90 10\nhello\np 1 2 3 4 5\nc 50 50 8\n```")
    assert g == [("s", [10, 10, 50, 5, 90, 10]), ("p", [1, 2, 3, 4]), ("c", [50, 50, 8])]


# ---- matching "draw an elephant in Paint" ----------------------------------------------
@pytest.mark.parametrize("text,want", [
    ("create the draw the elephant in the open the paint application", ("elephant", "")),
    ("draw an elephant in paint", ("elephant", "")),
    ("Open Paint and draw a red house", ("house", "red")),
    ("sketch an elephant using MS Paint", ("elephant", "")),
    ("draw me a nice giraffe please", ("giraffe", "")),
    ("draw a house in google docs", None),
    ("open notepad and type hello", None),
])
def test_drawjob_match(text, want):
    assert drawjob.match(text) == want


def test_draw_is_a_command_for_winfall():
    assert quick_intent("draw an elephant in paint") is True


# ---- canvas -----------------------------------------------------------------------------
def _paint_screen(w=1280, h=800):
    im = Image.new("RGB", (w, h), (243, 243, 243))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, w, 34), fill=(32, 32, 32))
    d.rectangle((0, 34, w, 140), fill=(249, 249, 249))
    d.rectangle((200, 180, 1100, 740), fill=(255, 255, 255))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=70)
    return Frame(base64.b64encode(buf.getvalue()).decode(), w, h, 0, 0, w, h, 0.0, "x")


def test_canvas_found_in_paint_like_screen():
    x, y, w, h = canvas.find_in_frame(_paint_screen())
    assert 195 <= x <= 215 and 175 <= y <= 195 and 860 <= w <= 905 and 530 <= h <= 565


def test_no_canvas_on_a_busy_screen():
    im = Image.effect_noise((400, 300), 80).convert("RGB")
    assert canvas.find(im) is None


# ---- the Paint flow ----------------------------------------------------------------------
def _agent(fg=("", "Untitled - Paint", "mspaint.exe")):
    s = Settings()
    rec = RecordingInput()
    ex = Executor(rec, opener=None)
    env = Env(grab=_paint_screen, foreground=lambda: fg)
    return Agent(s, provider=None, executor=ex, env=env, ui=PrintUI()), rec


def test_drawjob_draws_elephant_in_paint():
    agent, rec = _agent()
    r = drawjob.run(agent, "elephant", "")
    assert r.ok and "elephant" in r.summary
    strokes = [e for e in rec.events if e[0] == "stroke"]
    assert len(strokes) == len(sketches.LIBRARY["elephant"][1])
    pts = [p for e in strokes for p in e[1]]
    assert all(200 <= x <= 1100 and 180 <= y <= 740 for x, y in pts)  # inside the canvas


def test_drawjob_stops_on_stop():
    agent, rec = _agent()
    n = {"k": 0}
    real = rec.__getattr__("stroke")

    def stroke(pts):
        n["k"] += 1
        real(pts)
        if n["k"] == 3:
            agent.stop("Stopped by voice")

    rec.stroke = stroke
    r = drawjob.run(agent, "elephant", "")
    assert not r.ok and r.summary == "Stopped by voice" and n["k"] == 3
    assert rec.aborted  # live input told to stop mid-stroke


def test_drawjob_falls_back_without_canvas():
    agent, _ = _agent()
    agent.env.grab = lambda: Frame(base64.b64encode(_noise_jpeg()).decode(), 400, 300, 0, 0, 400, 300, 0.0, "y")
    with pytest.raises(drawjob.Fallback):
        drawjob.run(agent, "elephant", "")


def _noise_jpeg():
    buf = io.BytesIO()
    Image.effect_noise((400, 300), 80).convert("RGB").save(buf, "JPEG")
    return buf.getvalue()


def test_sketch_command_uses_model_sketch_for_unknown_subject():
    rec = RecordingInput()
    ex = Executor(rec, opener=None)
    ex.sketcher = lambda subject: [("s", [10, 50, 50, 10, 90, 50]), ("c", [50, 60, 10])]
    f = Frame("", 1000, 800, 0, 0, 1000, 800, 0.0)
    out = ex.run(parse_line('sketch "giraffe" 100 100 600 500'), f, "drive")
    assert "2 strokes" in out and sum(1 for e in rec.events if e[0] == "stroke") == 2


# ---- stop -----------------------------------------------------------------------------------
@pytest.mark.parametrize("t", ["stop", "please stop", "okay stop it", "WinFall stop now", "cancel that",
                               "that's enough", "Stop.", "can you stop"])
def test_stop_phrases(t):
    assert is_stop(t)


@pytest.mark.parametrize("t", ["don't stop", "draw a bus stop in paint", "open notepad"])
def test_not_stop(t):
    assert not is_stop(t)


def test_stop_closes_a_silent_model_stream(monkeypatch):
    """The model sends nothing for a long time (thinking): "stop" must not wait for it."""
    from winfall import net

    gate = threading.Event()

    class Slow(httpx.SyncByteStream):
        def __iter__(self):
            gate.wait(5)
            yield b"data: {}\n\n"

        def close(self):
            gate.set()

    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    monkeypatch.setattr(net, "_client", httpx.Client(transport=httpx.MockTransport(
        lambda req: httpx.Response(200, stream=Slow()))))
    cancel = threading.Event()
    threading.Timer(0.2, cancel.set).start()
    import time
    t0 = time.monotonic()
    assert "".join(make_provider("openrouter:a/b").stream("s", "u", None, cancel)) == ""
    assert time.monotonic() - t0 < 2


# ---- retries and limits -------------------------------------------------------------------
def test_retries_a_busy_provider(monkeypatch):
    from winfall import net, providers

    monkeypatch.setattr(providers, "RETRY_WAIT", (0.01, 0.01, 0.01))
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    calls = []

    def handler(req):
        calls.append(json.loads(req.content))
        if len(calls) < 3:
            return httpx.Response(503, content=b"overloaded")
        return httpx.Response(200, content=b'data: {"choices":[{"delta":{"content":"done \\"ok\\""}}]}\n\n')

    monkeypatch.setattr(net, "_client", httpx.Client(transport=httpx.MockTransport(handler)))
    out = "".join(make_provider("openrouter:a/b").stream("s", "u", None, threading.Event()))
    assert out == 'done "ok"' and len(calls) == 3
    assert calls[0]["max_tokens"] == 4096 and calls[0]["reasoning"]["effort"] == "low"


def test_drops_reasoning_settings_when_refused(monkeypatch):
    from winfall import net

    monkeypatch.setenv("OPENAI_API_KEY", "k")
    calls = []

    def handler(req):
        calls.append(json.loads(req.content))
        if "reasoning_effort" in calls[-1]:
            return httpx.Response(400, content=b"Unsupported parameter: reasoning_effort")
        return httpx.Response(200, content=b'data: {"choices":[{"delta":{"content":"hi"}}]}\n\n')

    monkeypatch.setattr(net, "_client", httpx.Client(transport=httpx.MockTransport(handler)))
    assert "".join(make_provider("openai:gpt-5-mini").stream("s", "u", None, threading.Event())) == "hi"
    assert len(calls) == 2


def test_no_retry_when_out_of_credit(monkeypatch):
    from winfall import net

    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    calls = []
    monkeypatch.setattr(net, "_client", httpx.Client(transport=httpx.MockTransport(
        lambda req: (calls.append(1), httpx.Response(429, content=b"insufficient credits"))[1])))
    with pytest.raises(ProviderError):
        "".join(make_provider("openrouter:a/b").stream("s", "u", None, threading.Event()))
    assert len(calls) == 1


class _Empty(Provider):
    name = "empty"

    def __init__(self):
        self.n = 0

    def stream(self, *a, **k):
        self.n += 1
        if self.n < 3:
            return iter(())
        return iter(['done "ok"\n'])


def test_agent_recovers_from_empty_replies():
    s = Settings()
    f = Frame("", 100, 100, 0, 0, 100, 100, 0.0)
    a = Agent(s, _Empty(), Executor(RecordingInput(), opener=None), Env(grab=lambda: f), PrintUI())
    r = a.run("anything", "drive")
    assert r.ok and r.summary == "ok"


def test_cut_off_stroke_still_draws():
    c = parse_line("draw 10 10 20 20 30")
    assert c.args["points"] == [(10, 10), (20, 20)]


# ---- celebration --------------------------------------------------------------------------
def test_celebration_frames():
    c = Celebration(1.0, 30, seed=1)
    first, mid = c.frame(0.05), c.frame(1.0)
    assert first.size == (c.W, c.H) and mid.getbbox() is not None
    assert c.frame(DURATION) is None and c.frame(-0.1) is None
    # the window is mostly see-through, so it never hides what is under it
    alpha = mid.getchannel("A")
    assert sum(alpha.histogram()[1:]) < 0.25 * c.W * c.H
