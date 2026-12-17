"""The quick way to draw in Paint: "draw an elephant in Paint" runs as fixed steps,
with no back-and-forth with the model:

  open Paint -> wait for it -> maximise -> pick the Pencil (and a colour) ->
  find the white canvas -> draw the picture stroke by stroke -> done

The picture comes from the built-in drawings (sketches.py) or, for anything else,
one short request to your model for a line sketch (cached, so the second time is
instant). Every line goes through the same safety gate as model output, and
"stop" ends it mid-stroke. If a step doesn't work out (Paint is missing, no canvas
is found), the task goes to the model as usual, with a note of what was tried.
"""

from __future__ import annotations

import re
import time

from . import canvas, sketches

_VERB = r"(?:draw|sketch|doodle|paint)"
_PLACES_OTHER = re.compile(r"\b(google|docs?|document|drawings?|whiteboard|word|excel|powerpoint|slides?|figma|"
                           r"canva|notepad|browser|chrome|edge|onenote|photoshop)\b", re.I)
_PAINT = re.compile(r"\b(?:ms|microsoft)?\s*paint(?:\s+app(?:lication)?)?\b", re.I)
COLOURS = ("black", "red", "blue", "green", "yellow", "orange", "purple", "pink", "brown", "gray", "grey")
_STOP_WORDS = r"(?:in|on|using|with|inside|into|and|then|for|at|onto|via|please|now)"
_FILLER = re.compile(r"\b(?:a|an|the|some|me|my|nice|big|small|little|cute|simple|beautiful|picture|drawing|"
                     r"image|sketch|of|please)\b", re.I)


def match(text: str) -> tuple[str, str] | None:
    """(subject, colour) when `text` asks for a drawing in Paint (or a drawing with no place
    named), else None. Speech-to-text can be messy: "create the draw the elephant in the
    open the paint application" still gives ("elephant", "")."""
    t = " ".join(text.strip().rstrip(".!?").split())
    if not re.search(rf"\b{_VERB}\b", t, re.I):
        return None
    if _PLACES_OTHER.search(t):
        return None  # another app: the model handles it (it has the sketch command)
    work = t
    # "paint" as the verb ("paint a cat") vs. the app ("in paint", "open paint")
    work = re.sub(r"\b(?:open|launch|start|use|in|on|using|with|into)\s+(?:the\s+)?(?:ms\s+|microsoft\s+)?paint"
                  r"(?:\s+app(?:lication)?)?\b", " ", work, flags=re.I)
    m = None
    for m in re.finditer(rf"\b{_VERB}\b\s+(.+)", work, re.I):
        pass
    if not m:
        return None
    rest = re.split(rf"\b{_STOP_WORDS}\b", m.group(1), maxsplit=1, flags=re.I)[0]
    rest = _PAINT.sub(" ", rest)
    colour = ""
    for c in COLOURS:
        if re.search(rf"\b{c}\b", rest, re.I):
            colour = "gray" if c == "grey" else c
            rest = re.sub(rf"\b{c}\b", " ", rest, flags=re.I)
            break
    subject = " ".join(_FILLER.sub(" ", rest).split())
    subject = re.sub(r"[^\w\s'-]", "", subject).strip()
    if not subject or len(subject.split()) > 5:
        return None
    return subject, colour


def _article(word: str) -> str:
    return "an" if word[:1].lower() in "aeiou" else "a"


class Fallback(Exception):
    """Hand the task to the model, with this note of what happened."""


def run(agent, subject: str, colour: str, wait_ready=None):
    """Draw `subject` in Paint through the agent's gate. Returns a Result, or raises Fallback."""
    from .agent import Result

    ex, env, ui = agent.ex, agent.env, agent.ui
    history: list[str] = []
    actions: list[str] = []
    agent._arm()

    def stopped() -> bool:
        return agent.stop_event.is_set()

    def line(text: str, frame=None):
        if stopped():
            return "stop"
        f = frame or env.grab()
        before = len(history)
        r = agent.run_line(text, f, "drive", history, actions)
        new = history[before:]
        if any(("-> failed" in h or "-> refused" in h or "-> rejected" in h) for h in new):
            raise Fallback(new[-1])
        return r

    def is_paint() -> bool:
        try:
            _, title, proc = env.foreground()
        except Exception:  # noqa: BLE001
            return False
        return "mspaint" in (proc or "").lower() or bool(re.search(r"\bpaint$", title or "", re.I))

    name = sketches.canonical(subject)
    ui.status("working", "Opening Paint…")
    if not is_paint():
        if line('open "Paint"') == "declined":
            return Result(False, "You declined", 0, actions)
        t0 = time.monotonic()
        while not is_paint() and time.monotonic() - t0 < 10:
            if stopped():
                return Result(False, agent.stop_reason or "Stopped", 0, actions)
            env.settle(0.6, agent.redirect)
        if not is_paint():
            raise Fallback("Paint did not come to the front within 10 seconds")
    if stopped():
        return Result(False, agent.stop_reason or "Stopped", 0, actions)
    line("press win+up")  # maximise: a big canvas
    env.settle(1.5, agent.redirect)

    frame = env.grab()
    if agent.elements is not None:
        try:
            items = agent.elements.snapshot(frame)
            _ = items
            byname = {el.name.strip().lower(): n for n, el in agent.elements.items.items()}
            pen = byname.get("pencil")
            if pen:
                line(f"press #{pen}", frame)
            if colour and byname.get(colour):
                line(f"press #{byname[colour]}", frame)
            env.settle(0.6, agent.redirect)
            frame = env.grab()
        except Fallback:
            pass  # Paint starts with the Pencil anyway
        except Exception:  # noqa: BLE001
            pass

    rect = canvas.find_in_frame(frame)
    if not rect:
        raise Fallback("Paint is open but I couldn't find its white canvas on the screen")
    box = canvas.drawing_box(rect, 0.08)

    ui.status("working", f"Drawing {_article(name)} {name}…")
    strokes = ex.sketch_strokes(subject, box)
    if not strokes:
        raise Fallback(f"I have no ready drawing of {subject!r}")
    total = len(strokes)
    for n, s in enumerate(strokes, 1):
        if stopped():
            return Result(False, agent.stop_reason or "Stopped", 0, actions)
        pts = s[:400]
        line("draw " + " ".join(f"{x} {y}" for x, y in pts), frame)
        if n % 6 == 0 or n == total:
            ui.status("working", f"Drawing {_article(name)} {name}… {round(100 * n / total)}%")
    if stopped():
        return Result(False, agent.stop_reason or "Stopped", 0, actions)
    what = f"{colour} {name}" if colour else name
    return Result(True, f"I drew {_article(what)} {what} in Paint.", 1, actions)
