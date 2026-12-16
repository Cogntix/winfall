"""Instant commands: common requests that skip the model entirely.

"scroll down", "next tab", "zoom in", "press ctrl+t", "click", "type hello",
"open Notepad", "again", "a little more" run in about a millisecond, with no
key and no network, through the same safety gate and mode as model output.
"""

from __future__ import annotations

import re
import time

from .commands import CommandError, parse_combo

SCROLL_STEP = 600  # pixels for a plain "scroll down"
REPEAT_WINDOW_S = 15.0

_NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "a": 1, "an": 1}


def _clean(text: str) -> str:
    t = text.strip()
    t = re.sub(r"^(?:please|hey|ok|okay|now|can you|could you)[,\s]+", "", t, flags=re.I)
    t = re.sub(r"[\s,]*(?:please|thanks|thank you)?[.!?]*$", "", t, flags=re.I)
    return t.strip()


class Instant:
    """Matches a request to command lines, or returns None to send it to the model."""

    def __init__(self) -> None:
        self._last_scroll: tuple[float, int, int] | None = None  # (time, dx, dy)

    def match(self, text: str, pointer: tuple[int, int], center: tuple[int, int]) -> list[str] | None:
        """pointer and center are screenshot coordinates."""
        raw = _clean(text)
        t = raw.lower()
        if not t:
            return None
        px, py = pointer
        cx, cy = center

        # again / a little more: repeat the last scroll
        if re.fullmatch(r"(?:again|once more|more|keep going|(?:a )?(?:little|bit) more|a little bit more)", t):
            if not self._last_scroll or time.monotonic() - self._last_scroll[0] > REPEAT_WINDOW_S:
                return None
            _, dx, dy = self._last_scroll
            if "little" in t or "bit" in t:
                dx, dy = dx // 2, dy // 2
            return [self._scroll(cx, cy, dx, dy)]

        m = re.fullmatch(r"scroll (up|down|left|right)(?: (?:by )?(\d+|one|two|three|four|five)(?: times| pages?)?)?( a (?:little|bit))?", t)
        if m:
            direction, n, little = m.groups()
            mult = int(n) if n and n.isdigit() else _NUM_WORDS.get(n or "", 1)
            step = SCROLL_STEP * max(1, min(mult, 10))
            if little:
                step //= 3
            dx = {"left": -step, "right": step}.get(direction, 0)
            dy = {"up": -step, "down": step}.get(direction, 0)
            return [self._scroll(cx, cy, dx, dy)]

        if t in ("scroll to top", "go to top", "top of the page"):
            return ["press ctrl+home"]
        if t in ("scroll to bottom", "go to bottom", "bottom of the page"):
            return ["press ctrl+end"]
        if t in ("next tab", "switch to next tab"):
            return ["press ctrl+tab"]
        if t in ("previous tab", "prev tab", "last tab", "switch to previous tab"):
            return ["press ctrl+shift+tab"]
        if t in ("new tab", "open a new tab", "open new tab"):
            return ["press ctrl+t"]
        if t in ("close tab", "close this tab"):
            return ["press ctrl+w"]
        if t in ("zoom in",):
            return ["press ctrl+="]
        if t in ("zoom out",):
            return ["press ctrl+-"]
        if t in ("reset zoom", "actual size"):
            return ["press ctrl+0"]
        if t in ("go back", "back"):
            return ["press alt+left"]
        if t in ("go forward", "forward"):
            return ["press alt+right"]
        if t in ("refresh", "reload", "refresh the page", "reload the page"):
            return ["press f5"]
        if t in ("copy", "copy that"):
            return ["press ctrl+c"]
        if t in ("paste", "paste it"):
            return ["press ctrl+v"]
        if t in ("undo", "undo that"):
            return ["press ctrl+z"]
        if t in ("select all",):
            return ["press ctrl+a"]
        if t in ("show desktop", "minimize everything"):
            return ["press win+d"]
        if t in ("switch app", "switch apps", "switch window"):
            return ["press alt+tab"]

        m = re.fullmatch(r"press (.+)", t)
        if m:
            spec = m.group(1).replace(" plus ", "+").replace(" and ", "+").replace(" ", "+")
            try:
                parse_combo(spec)
            except CommandError:
                return None
            return [f"press {spec}"]

        if t in ("click", "click here", "click there", "left click"):
            return [f"click {px} {py}"]
        if t in ("double click", "double-click", "double click here"):
            return [f"double {px} {py}"]
        if t in ("right click", "right-click", "right click here"):
            return [f"click {px} {py} right"]

        m = re.fullmatch(r"type (.+)", raw, flags=re.I)
        if m:
            body = m.group(1).strip()
            q = re.fullmatch(r"[\"\u201c](.*)[\"\u201d]", body, flags=re.S)
            if q:
                body = q.group(1)
            elif re.search(r"\b(?:in|into|on|then|and)\b", body, flags=re.I) or len(body.split()) > 6:
                return None  # reads like a task; let the model handle it
            if not body:
                return None
            esc = body.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
            return [f'type "{esc}"']

        m = re.fullmatch(r"(?:open|launch|start|run) (?:the )?(.+?)(?: app| application| folder)?", raw, flags=re.I)
        if m:
            name = m.group(1).strip().strip('"')
            if not name or len(name.split()) > 4 or re.search(r"\b(?:and|then|in|to|with)\b", name, flags=re.I):
                return None
            return [f'open "{name}"']
        return None

    def _scroll(self, x: int, y: int, dx: int, dy: int) -> str:
        self._last_scroll = (time.monotonic(), dx, dy)
        return f"scroll {x} {y} {dx} {dy}"
