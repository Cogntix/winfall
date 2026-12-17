"""The command grammar the planner writes, one command per line.

Same grammar as Freefall, with Windows key names:

    move X Y            click X Y [left|right|middle] [xN]     double X Y
    draw X1 Y1 X2 Y2 ... [close]   draw line|rect|circle|ellipse|arc ...   (one pen stroke)
    drag X1 Y1 X2 Y2    scroll X Y DX DY                        type "text"
    press KEY[+KEY]     hold KEY | release KEY                  wait MS
    hold mouse [btn]    release mouse
    say "text"          note "text"                             done "summary"
    open "Notepad" | open "Downloads" | open "https://example.com"
    press #N            type #N "text"     focus #N             (UI Automation element N)
    point X Y ["label"] | point #N ["label"]                     (Guide: show, never act)
    circle X Y R        arrow X1 Y1 X2 Y2 ["label"]   highlight X Y W H ["label"]   clear

Coordinates are pixels of the screenshot the model saw.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

MAX_WAIT_MS = 10_000
MAX_TYPE_CHARS = 2_000
MAX_CLICKS = 3

BUTTONS = ("left", "right", "middle")

# Every key name the executor knows, after alias folding.
MODIFIERS = ("ctrl", "alt", "shift", "win")
NAMED_KEYS = {
    "enter", "tab", "space", "backspace", "delete", "escape", "insert",
    "up", "down", "left", "right", "home", "end", "pageup", "pagedown",
    "capslock", "printscreen", "menu", "volumeup", "volumedown", "volumemute",
    "playpause", "nexttrack", "prevtrack",
    *(f"f{i}" for i in range(1, 25)),
}
PUNCT_KEYS = set("=-+,./;'[]\\`")

KEY_ALIASES = {
    "control": "ctrl", "ctl": "ctrl", "lctrl": "ctrl", "rctrl": "ctrl",
    "cmd": "win", "command": "win", "super": "win", "windows": "win", "meta": "win", "lwin": "win",
    "option": "alt", "opt": "alt", "menu_key": "menu", "altgr": "alt",
    "return": "enter", "ret": "enter",
    "esc": "escape",
    "del": "delete", "forwarddelete": "delete",
    "bksp": "backspace", "back": "backspace",
    "pgup": "pageup", "page_up": "pageup", "pgdn": "pagedown", "pagedn": "pagedown", "page_down": "pagedown",
    "ins": "insert", "prtsc": "printscreen", "print": "printscreen",
    "arrowup": "up", "arrowdown": "down", "arrowleft": "left", "arrowright": "right",
    "plus": "+", "minus": "-", "equal": "=", "equals": "=", "comma": ",", "period": ".", "dot": ".",
    "slash": "/", "semicolon": ";", "quote": "'", "backslash": "\\", "backtick": "`", "grave": "`",
    "spacebar": "space",
}


class CommandError(ValueError):
    """A line that is not a valid command. The message goes back to the model."""


@dataclass
class Command:
    verb: str
    args: dict = field(default_factory=dict)
    line: str = ""

    def __str__(self) -> str:
        return self.line or self.verb

    @property
    def point(self) -> tuple[int, int] | None:
        """The screenshot point this command acts at, if any."""
        a = self.args
        if "x" in a and "y" in a:
            return int(a["x"]), int(a["y"])
        if "x1" in a:
            return int(a["x1"]), int(a["y1"])
        return None


# Verbs that change something on the computer. Guide mode refuses all of these.
ACTING_VERBS = {
    "move", "click", "double", "drag", "scroll", "type", "press", "hold", "release",
    "hold_mouse", "release_mouse", "el_press", "el_type", "el_focus", "open", "draw", "sketch",
}
# Verbs that only draw on the overlay or talk.
SHOW_VERBS = {"point", "el_point", "circle", "arrow", "highlight", "clear", "say", "note", "done", "wait"}


def tokenize(line: str) -> list[str]:
    """Split on spaces, keeping "quoted strings" (with \\" \\n \\t \\\\ escapes) whole."""
    out: list[str] = []
    i, n = 0, len(line)
    while i < n:
        ch = line[i]
        if ch.isspace():
            i += 1
            continue
        if ch in "\"“”":
            i += 1
            buf = []
            closed = False
            while i < n:
                c = line[i]
                if c == "\\" and i + 1 < n:
                    nxt = line[i + 1]
                    buf.append({"n": "\n", "t": "\t", '"': '"', "\\": "\\"}.get(nxt, "\\" + nxt))
                    i += 2
                    continue
                if c in "\"“”":
                    closed = True
                    i += 1
                    break
                buf.append(c)
                i += 1
            if not closed:
                raise CommandError("unclosed quote")
            out.append("\x00" + "".join(buf))  # \x00 marks a quoted token
            continue
        j = i
        while j < n and not line[j].isspace():
            j += 1
        out.append(line[i:j])
        i = j
    return out


def _is_quoted(tok: str) -> bool:
    return tok.startswith("\x00")


def _text(tok: str) -> str:
    return tok[1:] if _is_quoted(tok) else tok


def _int(tok: str, name: str) -> int:
    t = _text(tok).rstrip(",")
    try:
        return int(round(float(t)))
    except ValueError:
        raise CommandError(f"{name} must be a number, got {t!r}") from None


def _elem(tok: str) -> int | None:
    m = re.fullmatch(r"#(\d{1,4})", _text(tok))
    return int(m.group(1)) if m else None


def normalize_key(name: str) -> str:
    k = name.strip().lower()
    k = KEY_ALIASES.get(k, k)
    if k in MODIFIERS or k in NAMED_KEYS or k in PUNCT_KEYS:
        return k
    if len(k) == 1 and (k.isalnum()):
        return k
    raise CommandError(f"unknown key {name!r}")


def parse_combo(spec: str) -> list[str]:
    """'ctrl+shift+t' -> ['ctrl','shift','t']. A lone '+' or 'ctrl++' works too."""
    spec = spec.strip()
    if not spec:
        raise CommandError("press needs a key")
    parts: list[str] = []
    buf = ""
    for i, ch in enumerate(spec):
        if ch == "+" and buf:
            parts.append(buf)
            buf = ""
        else:
            buf += ch
    if buf:
        parts.append(buf)
    keys = [normalize_key(p) for p in parts]
    mods = [k for k in keys if k in MODIFIERS]
    rest = [k for k in keys if k not in MODIFIERS]
    if len(rest) > 1:
        raise CommandError(f"one non-modifier key per press, got {spec!r}")
    # modifiers first, in a stable order, without duplicates
    ordered = [m for m in MODIFIERS if m in mods]
    return ordered + rest


def _label(toks: list[str], i: int) -> str:
    return _text(toks[i]) if len(toks) > i else ""


def _need(toks: list[str], count: int, usage: str) -> None:
    if len(toks) < count:
        raise CommandError(f"usage: {usage}")


def parse_line(line: str) -> Command | None:
    """Parse one line. Blank lines, fences and comments give None."""
    raw = line.strip()
    if not raw or raw.startswith(("```", "#", "//")):
        # '#' alone is a comment, but '#3' style never starts a line
        return None
    raw = re.sub(r"^(?:\d+[.)]|[-*•])\s+", "", raw)  # tolerate "1. click ..." and "- click ..."
    toks = tokenize(raw)
    if not toks:
        return None
    verb = _text(toks[0]).lower()
    a: dict = {}

    def cmd(v: str) -> Command:
        return Command(v, a, raw)

    if verb == "move":
        _need(toks, 3, "move X Y")
        a.update(x=_int(toks[1], "X"), y=_int(toks[2], "Y"))
        return cmd("move")
    if verb in ("click", "rightclick", "right_click"):
        _need(toks, 3, "click X Y [left|right|middle] [xN]")
        a.update(x=_int(toks[1], "X"), y=_int(toks[2], "Y"), button="right" if verb != "click" else "left", count=1)
        for t in toks[3:]:
            t = _text(t).lower()
            if t in BUTTONS:
                a["button"] = t
            elif re.fullmatch(r"x\d", t):
                a["count"] = max(1, min(MAX_CLICKS, int(t[1:])))
            else:
                raise CommandError(f"click: unexpected {t!r}")
        return cmd("click")
    if verb in ("double", "doubleclick", "double_click"):
        _need(toks, 3, "double X Y")
        a.update(x=_int(toks[1], "X"), y=_int(toks[2], "Y"), button="left", count=2)
        return cmd("click")
    if verb == "drag":
        _need(toks, 5, "drag X1 Y1 X2 Y2")
        a.update(x1=_int(toks[1], "X1"), y1=_int(toks[2], "Y1"), x2=_int(toks[3], "X2"), y2=_int(toks[4], "Y2"))
        return cmd("drag")
    if verb == "draw":
        a["points"] = _draw_points(toks[1:])
        a["x1"], a["y1"] = a["points"][0]
        return cmd("draw")
    if verb == "sketch":
        usage = 'sketch "subject" X Y W H'
        _need(toks, 6, usage)
        subject = _text(toks[1]).strip()
        if not subject:
            raise CommandError(usage)
        a.update(subject=subject[:60], x=_int(toks[2], "X"), y=_int(toks[3], "Y"), w=_int(toks[4], "W"),
                 h=_int(toks[5], "H"))
        if a["w"] < 20 or a["h"] < 20:
            raise CommandError("sketch: the box must be at least 20x20")
        return cmd("sketch")
    if verb == "scroll":
        _need(toks, 5, "scroll X Y DX DY")
        a.update(x=_int(toks[1], "X"), y=_int(toks[2], "Y"), dx=_int(toks[3], "DX"), dy=_int(toks[4], "DY"))
        return cmd("scroll")
    if verb == "type":
        _need(toks, 2, 'type "text"')
        n = _elem(toks[1])
        if n is not None:
            _need(toks, 3, 'type #N "text"')
            a.update(el=n, text=_text(toks[2]))
            v = "el_type"
        else:
            a["text"] = _text(toks[1]) if _is_quoted(toks[1]) else " ".join(_text(t) for t in toks[1:])
            v = "type"
        if len(a["text"]) > MAX_TYPE_CHARS:
            raise CommandError(f"type: at most {MAX_TYPE_CHARS} characters")
        if not a["text"]:
            raise CommandError("type: empty text")
        return cmd(v)
    if verb == "press":
        _need(toks, 2, "press KEY[+KEY] | press #N")
        n = _elem(toks[1])
        if n is not None:
            a["el"] = n
            return cmd("el_press")
        a["keys"] = parse_combo("".join(_text(t) for t in toks[1:]))
        return cmd("press")
    if verb == "focus":
        _need(toks, 2, "focus #N")
        n = _elem(toks[1])
        if n is None:
            raise CommandError("usage: focus #N")
        a["el"] = n
        return cmd("el_focus")
    if verb in ("hold", "release"):
        _need(toks, 2, f"{verb} KEY | {verb} mouse [left|right|middle]")
        target = _text(toks[1]).lower()
        if target == "mouse":
            b = _text(toks[2]).lower() if len(toks) > 2 else "left"
            if b not in BUTTONS:
                raise CommandError(f"{verb} mouse: unknown button {b!r}")
            a["button"] = b
            return cmd(f"{verb}_mouse")
        k = normalize_key(target)
        if k not in MODIFIERS:
            raise CommandError(f"{verb}: only modifiers (ctrl, alt, shift, win) can be held")
        a["key"] = k
        return cmd(verb)
    if verb == "wait":
        _need(toks, 2, "wait MS")
        a["ms"] = max(0, min(MAX_WAIT_MS, _int(toks[1], "MS")))
        return cmd("wait")
    if verb in ("say", "note", "done"):
        a["text"] = " ".join(_text(t) for t in toks[1:]).strip()
        if verb != "done" and not a["text"]:
            raise CommandError(f'usage: {verb} "text"')
        return cmd(verb)
    if verb == "open":
        _need(toks, 2, 'open "Name or URL"')
        a["target"] = " ".join(_text(t) for t in toks[1:]).strip()
        return cmd("open")
    if verb == "point":
        _need(toks, 2, 'point X Y ["label"] | point #N ["label"]')
        n = _elem(toks[1])
        if n is not None:
            a.update(el=n, label=_label(toks, 2))
            return cmd("el_point")
        _need(toks, 3, 'point X Y ["label"]')
        a.update(x=_int(toks[1], "X"), y=_int(toks[2], "Y"), label=_label(toks, 3))
        return cmd("point")
    if verb == "circle":
        _need(toks, 4, "circle X Y R")
        a.update(x=_int(toks[1], "X"), y=_int(toks[2], "Y"), r=max(4, _int(toks[3], "R")), label=_label(toks, 4))
        return cmd("circle")
    if verb == "arrow":
        _need(toks, 5, 'arrow X1 Y1 X2 Y2 ["label"]')
        a.update(x1=_int(toks[1], "X1"), y1=_int(toks[2], "Y1"), x2=_int(toks[3], "X2"), y2=_int(toks[4], "Y2"),
                 label=_label(toks, 5))
        if (a["x1"], a["y1"]) == (a["x2"], a["y2"]):
            raise CommandError("arrow: both ends are the same point")
        return cmd("arrow")
    if verb in ("highlight", "box"):
        _need(toks, 5, 'highlight X Y W H ["label"]')
        a.update(x=_int(toks[1], "X"), y=_int(toks[2], "Y"), w=max(1, _int(toks[3], "W")), h=max(1, _int(toks[4], "H")),
                 label=_label(toks, 5))
        return cmd("highlight")
    if verb == "clear":
        return cmd("clear")
    raise CommandError(f"unknown command {verb!r}")


class LineSplitter:
    """Feed streamed text; get complete lines back as soon as each newline arrives."""

    def __init__(self) -> None:
        self._buf = ""

    def feed(self, chunk: str) -> list[str]:
        self._buf += chunk
        *lines, self._buf = self._buf.split("\n")
        return [ln.rstrip("\r") for ln in lines]

    def flush(self) -> list[str]:
        rest, self._buf = self._buf, ""
        return [rest] if rest.strip() else []


MAX_DRAW_POINTS = 400


def _draw_points(toks: list[str]) -> list[tuple[int, int]]:
    """The points of one pen stroke, in screenshot pixels."""
    import math

    usage = ("usage: draw X1 Y1 X2 Y2 ... [close] | draw line X1 Y1 X2 Y2 | draw rect X Y W H | "
             "draw circle CX CY R | draw ellipse X Y W H | draw arc CX CY R START END")
    if not toks:
        raise CommandError(usage)
    shape = _text(toks[0]).lower()
    if shape.isalpha() and shape != "close":
        nums = [_num(x) for x in toks[1:]]

        def ring(cx, cy, rx, ry, a0=0.0, a1=360.0):
            span = a1 - a0
            n = max(8, min(120, round(abs(span) / 360 * max(rx, ry) * 2 * math.pi / 8)))
            return [(round(cx + rx * math.cos(math.radians(a0 + span * k / n))),
                     round(cy + ry * math.sin(math.radians(a0 + span * k / n)))) for k in range(n + 1)]

        if shape == "line" and len(nums) == 4:
            pts = [(nums[0], nums[1]), (nums[2], nums[3])]
        elif shape in ("rect", "rectangle", "box") and len(nums) == 4:
            x, y, w, h = nums
            pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)]
        elif shape == "circle" and len(nums) == 3:
            pts = ring(nums[0], nums[1], nums[2], nums[2])
        elif shape in ("ellipse", "oval") and len(nums) == 4:
            x, y, w, h = nums
            pts = ring(x + w / 2, y + h / 2, w / 2, h / 2)
        elif shape == "arc" and len(nums) == 5:
            pts = ring(nums[0], nums[1], nums[2], nums[2], nums[3], nums[4])
        else:
            raise CommandError(usage)
        return [(round(x), round(y)) for x, y in pts]
    close = _text(toks[-1]).lower() == "close"
    if close:
        toks = toks[:-1]
    nums = [_num(x) for x in toks]
    if len(nums) % 2 and len(nums) >= 5:
        nums = nums[:-1]  # a reply cut off mid-number: draw what is complete
    if len(nums) < 4 or len(nums) % 2:
        raise CommandError(usage)
    pts = [(round(nums[i]), round(nums[i + 1])) for i in range(0, len(nums), 2)]
    if close:
        pts.append(pts[0])
    if len(pts) > MAX_DRAW_POINTS:
        raise CommandError(f"draw: at most {MAX_DRAW_POINTS} points per stroke")
    return pts


def _num(tok: str) -> float:
    try:
        return float(_text(tok).rstrip(","))
    except ValueError:
        raise CommandError(f"expected a number, got {tok!r}") from None
