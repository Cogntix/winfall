"""Turns a checked Command into input on this PC (or into a description in
into a description when no live input is attached, as in tests), mapping
screenshot pixels to screen pixels."""

from __future__ import annotations

import sys
import time
from typing import Protocol

from .capture import Frame
from .commands import Command


class Input(Protocol):
    def move(self, x: int, y: int) -> None: ...
    def click(self, x: int, y: int, button: str, count: int) -> None: ...
    def drag(self, x1: int, y1: int, x2: int, y2: int) -> None: ...
    def stroke(self, points: list[tuple[int, int]]) -> None: ...
    def scroll(self, x: int, y: int, dx: int, dy: int) -> None: ...
    def type(self, text: str) -> None: ...
    def press(self, keys: list[str]) -> None: ...
    def key(self, key: str, down: bool) -> None: ...
    def mouse_button(self, button: str, down: bool) -> None: ...
    def release_all(self) -> None: ...


class WinInput:
    """Real input through SendInput."""

    def __init__(self) -> None:
        from . import win32

        self.w = win32

    def move(self, x, y):
        self.w.glide_to(x, y)

    def move_fast(self, x, y):
        """While drawing: short, smooth moves so a stroke follows the path quickly."""
        self.w.glide_to(x, y, duration=0.025, steps=3)

    def click(self, x, y, button, count):
        self.w.click(x, y, button, count)

    def drag(self, x1, y1, x2, y2):
        self.w.drag(x1, y1, x2, y2)

    def stroke(self, points):
        self.w.stroke(points)

    def scroll(self, x, y, dx, dy):
        self.w.scroll(x, y, dx, dy)

    def type(self, text):
        self.w.type_text(text)

    def press(self, keys):
        self.w.press_combo(keys)

    def key(self, key, down):
        self.w.key(key, down)

    def mouse_button(self, button, down):
        self.w.mouse_button(button, down)

    def release_all(self):
        self.w.release_all()

    def abort(self, on: bool) -> None:
        (self.w.ABORT.set if on else self.w.ABORT.clear)()


class RecordingInput:
    """Records what would be sent. Used in tests."""

    def __init__(self) -> None:
        self.events: list[tuple] = []
        self.aborted = False

    def abort(self, on: bool) -> None:  # not an input event: kept out of the record
        self.aborted = on

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)

        def rec(*args):
            self.events.append((name, *args))

        return rec


class Executor:
    def __init__(self, live_input: Input | None, opener, elements=None) -> None:
        self.live = live_input
        self.opener = opener
        self.elements = elements
        self.held_keys: set[str] = set()
        self.mouse_held: str | None = None
        self.stopped = False
        self.sketcher = None  # subject -> strokes; set by the app (library first, then the model)

    def run(self, cmd: Command, frame: Frame, mode: str) -> str:
        """Run one command. Returns a short result line for the model's history."""
        v, a = cmd.verb, cmd.args
        dry = self.live is None
        inp: Input = RecordingInput() if dry else self.live  # type: ignore[assignment]
        pre = "would " if dry else ""

        def sp(x, y):
            return frame.to_screen(x, y)

        if v == "move":
            if self.mouse_held and hasattr(inp, "move_fast"):
                inp.move_fast(*sp(a["x"], a["y"]))
            else:
                inp.move(*sp(a["x"], a["y"]))
            return f"{pre}move to {a['x']},{a['y']}"
        if v == "click":
            if not frame.contains(a["x"], a["y"]):
                raise ValueError("that point is outside the screenshot")
            inp.click(*sp(a["x"], a["y"]), a["button"], a["count"])
            what = {1: "click", 2: "double-click"}.get(a["count"], f"click x{a['count']}")
            return f"{pre}{what} {a['button'] if a['button'] != 'left' else ''} at {a['x']},{a['y']}".replace("  ", " ")
        if v == "drag":
            inp.drag(*sp(a["x1"], a["y1"]), *sp(a["x2"], a["y2"]))
            return f"{pre}drag {a['x1']},{a['y1']} -> {a['x2']},{a['y2']}"
        if v == "draw":
            pts = [sp(x, y) for x, y in a["points"]]  # clamped to the screen
            inp.stroke(pts)
            return f"{pre}drew a stroke through {len(pts)} points"
        if v == "sketch":
            return self._sketch(a, frame, inp, pre)
        if v == "scroll":
            s = frame.scale()
            inp.scroll(*sp(a["x"], a["y"]), round(a["dx"] * s), round(a["dy"] * s))
            return f"{pre}scroll {a['dx']},{a['dy']}"
        if v == "type":
            inp.type(a["text"])
            return f"{pre}type {len(a['text'])} characters"
        if v == "press":
            inp.press(a["keys"])
            return f"{pre}press {'+'.join(a['keys'])}"
        if v == "hold":
            inp.key(a["key"], True)
            if not dry:
                self.held_keys.add(a["key"])
            return f"{pre}hold {a['key']}"
        if v == "release":
            inp.key(a["key"], False)
            self.held_keys.discard(a["key"])
            return f"{pre}release {a['key']}"
        if v == "hold_mouse":
            inp.mouse_button(a["button"], True)
            if not dry:
                self.mouse_held = a["button"]
            return f"{pre}hold the {a['button']} button"
        if v == "release_mouse":
            inp.mouse_button(a["button"], False)
            self.mouse_held = None
            return f"{pre}release the mouse"
        if v == "wait":
            time.sleep(a["ms"] / 1000)
            return f"waited {a['ms']} ms"
        if v == "open":
            return self.opener.open(a["target"], dry_run=dry)
        if v in ("el_press", "el_type", "el_focus"):
            if self.elements is None:
                raise RuntimeError("UI elements are not available; use pixels")
            el = self.elements.get(a["el"])
            if dry:
                return f"would {v[3:]} #{a['el']} {el.kind} “{el.name}”"
            if v == "el_press":
                return self.elements.press(a["el"])
            if v == "el_type":
                try:
                    return self.elements.type(a["el"], a["text"])
                except RuntimeError:
                    if mode != "drive":
                        raise
                    self.elements.focus(a["el"])
                    inp.press(["ctrl", "a"])
                    inp.type(a["text"])
                    return f"focused #{a['el']} and typed {len(a['text'])} characters"
            return self.elements.focus(a["el"])
        raise ValueError(f"cannot run {v}")

    def sketch_strokes(self, subject: str, box: tuple[int, int, int, int]) -> list[list[tuple[int, int]]] | None:
        """Pen strokes (screenshot pixels) for a picture of `subject` in `box`: the built-in
        drawing when there is one, else a sketch from the model (when the app set one up)."""
        from . import sketches

        pts = sketches.strokes(subject, *box)
        if pts is None and self.sketcher is not None:
            try:
                grid = self.sketcher(subject)
            except Exception:  # noqa: BLE001 - no sketch: the caller falls back to drawing by hand
                grid = None
            if grid:
                pts = sketches.fit(sketches.expand(grid), *box)
        return pts

    def _sketch(self, a: dict, frame: Frame, inp, pre: str) -> str:
        box = (a["x"], a["y"], a["w"], a["h"])
        strokes = self.sketch_strokes(a["subject"], box)
        if not strokes:
            raise ValueError(f"no drawing of {a['subject']!r} is available; draw it with draw lines instead")
        for n, s in enumerate(strokes, 1):
            if self.stopped:
                return f"stopped after {n - 1} of {len(strokes)} strokes"
            inp.stroke([frame.to_screen(x, y) for x, y in s])
        return f"{pre}drew {a['subject']} with {len(strokes)} strokes"

    def abort(self, on: bool = True) -> None:
        """Stop (or re-arm) live input immediately, even in the middle of a stroke."""
        self.stopped = on
        if self.live is not None and hasattr(self.live, "abort"):
            try:
                self.live.abort(on)
            except Exception:  # noqa: BLE001
                pass

    def release_all(self) -> None:
        if self.live is not None:
            try:
                self.live.release_all()
            except Exception:
                pass
        self.held_keys.clear()
        self.mouse_held = None


def make_live_input() -> Input | None:
    if sys.platform != "win32":
        return None
    return WinInput()
