"""Built-in line drawings, so "draw an elephant in Paint" needs no model at all.

Each drawing lives on a 100 x H grid (H is its own height) as a list of strokes:

    ("s", [x, y, x, y, ...])    a smooth curve through the points (Catmull-Rom)
    ("p", [x, y, x, y, ...])    straight segments (corners stay sharp)
    ("c", [cx, cy, r])          a circle
    ("e", [cx, cy, rx, ry])     an ellipse
    ("a", [cx, cy, r, a0, a1])  an arc, degrees, clockwise from 3 o'clock

`strokes(subject, x, y, w, h)` fits the drawing into a box (keeping its shape) and
returns pen strokes in that box's pixels. Unknown subjects return None; the app
then asks the model for a compact sketch on the same 100-grid (see `parse_grid`).
"""

from __future__ import annotations

import math
import re

Stroke = tuple[str, list[float]]

def _petal(cx: float, cy: float, r0: float, r1: float, deg: float) -> list[float]:
    """A teardrop petal from the flower's centre ring outwards."""
    pts: list[float] = []
    for t, r in ((-17, r0), (-12, (r0 + r1) / 2), (0, r1), (12, (r0 + r1) / 2), (17, r0)):
        a = math.radians(deg + t)
        pts += [cx + r * math.cos(a), cy + r * math.sin(a)]
    return pts


def _star(cx: float, cy: float, r_out: float, r_in: float) -> list[float]:
    pts: list[float] = []
    for i in range(11):
        r = r_out if i % 2 == 0 else r_in
        a = math.radians(-90 + 36 * i)
        pts += [cx + r * math.cos(a), cy + r * math.sin(a)]
    return pts


LIBRARY: dict[str, tuple[float, list[Stroke]]] = {
    "elephant": (80, [
        # back, over the head to the rump
        ("s", [30, 17, 40, 13, 55, 11, 70, 13, 82, 19, 88, 29, 89, 41, 86, 52]),
        # forehead and the outside of the trunk, curling at the tip
        ("s", [30, 17, 22, 12, 14, 14, 9, 21, 8, 30, 9, 40, 10, 50, 9, 60, 6, 68, 3, 73, 6, 77, 10, 74]),
        # inside of the trunk, up to the chin
        ("s", [10, 74, 12, 66, 15, 56, 17, 47, 21, 42, 25, 44, 28, 48]),
        # legs and belly
        ("p", [28, 48, 28, 73, 37, 73, 37, 57]),
        ("s", [37, 57, 39, 58, 40, 58]),
        ("p", [40, 58, 40, 74, 48, 74, 48, 59]),
        ("s", [48, 59, 57, 61, 66, 59]),
        ("p", [66, 59, 66, 74, 74, 74, 74, 59]),
        ("s", [74, 59, 76, 58, 77, 57]),
        ("p", [77, 57, 77, 73, 85, 73, 86, 52]),
        # toenails
        ("a", [30.5, 73, 1.6, 180, 360]), ("a", [34.5, 73, 1.6, 180, 360]),
        ("a", [42.5, 74, 1.6, 180, 360]), ("a", [46, 74, 1.4, 180, 360]),
        ("a", [68.5, 74, 1.6, 180, 360]), ("a", [72, 74, 1.4, 180, 360]),
        ("a", [79.5, 73, 1.6, 180, 360]), ("a", [83, 73, 1.4, 180, 360]),
        # the big ear
        ("s", [33, 17, 42, 15, 49, 22, 50, 34, 45, 44, 37, 47, 31, 42, 29, 31, 31, 22]),
        ("s", [35, 24, 41, 25, 44, 33, 41, 40]),
        # eye, tusk, mouth
        ("c", [19, 25, 1.6]),
        ("s", [17, 23, 19, 21.5, 22, 22]),
        ("s", [19, 45, 22, 51, 27, 54, 24, 49, 21, 45]),
        # tail with a tuft
        ("s", [88, 33, 92, 40, 94, 48]),
        ("p", [94, 48, 92, 54]), ("p", [94, 48, 94.5, 55]), ("p", [94, 48, 97, 53]),
        # a few skin wrinkles on the trunk and knees
        ("s", [10.5, 52, 14.5, 53]), ("s", [10, 58, 13.5, 59]), ("s", [8.5, 64, 12, 65]),
        ("s", [29, 62, 32, 63]), ("s", [67, 64, 70, 65]),
    ]),
    "house": (90, [
        ("p", [15, 40, 15, 85, 85, 85, 85, 40]),
        ("p", [8, 44, 50, 10, 92, 44]),
        ("p", [65, 26, 65, 12, 74, 12, 74, 33]),
        ("p", [42, 85, 42, 60, 58, 60, 58, 85]),
        ("c", [54, 73, 1.3]),
        ("p", [22, 50, 36, 50, 36, 64, 22, 64, 22, 50]), ("p", [29, 50, 29, 64]), ("p", [22, 57, 36, 57]),
        ("p", [64, 50, 78, 50, 78, 64, 64, 64, 64, 50]), ("p", [71, 50, 71, 64]), ("p", [64, 57, 78, 57]),
        ("s", [67, 9, 64, 5, 68, 2, 72, 4]),
    ]),
    "sun": (100, [
        ("c", [50, 50, 22]),
        *[("p", [50 + 28 * math.cos(math.radians(a)), 50 + 28 * math.sin(math.radians(a)),
                 50 + 44 * math.cos(math.radians(a)), 50 + 44 * math.sin(math.radians(a))]) for a in range(0, 360, 30)],
        ("c", [42, 45, 2.2]), ("c", [58, 45, 2.2]),
        ("a", [50, 52, 11, 25, 155]),
    ]),
    "tree": (110, [
        ("p", [44, 108, 44, 70, 56, 70, 56, 108]),
        ("s", [44, 72, 30, 74, 16, 66, 12, 52, 18, 40, 16, 28, 26, 16, 40, 12, 50, 5, 62, 10, 76, 14, 86, 26, 84, 40,
               90, 52, 84, 66, 70, 74, 56, 72]),
        ("s", [50, 90, 52, 82, 56, 78]),
        ("p", [8, 108, 92, 108]),
    ]),
    "flower": (110, [
        ("c", [50, 35, 9]),
        *[("s", _petal(50, 35, 9, 30, a)) for a in range(0, 360, 45)],
        ("s", [50, 66, 51, 78, 49, 92, 50, 108]),
        ("s", [50, 82, 38, 74, 28, 76, 36, 86, 50, 86]),
        ("s", [50, 92, 62, 82, 72, 84, 64, 94, 50, 95]),
    ]),
    "heart": (90, [
        ("s", [50, 25, 42, 12, 28, 8, 14, 14, 8, 28, 12, 44, 26, 60, 50, 84]),
        ("s", [50, 25, 58, 12, 72, 8, 86, 14, 92, 28, 88, 44, 74, 60, 50, 84]),
    ]),
    "cat": (100, [
        ("c", [40, 32, 18]),
        ("p", [26, 22, 25, 6, 36, 15]), ("p", [44, 15, 55, 6, 54, 22]),
        ("c", [34, 30, 2]), ("c", [46, 30, 2]),
        ("p", [38, 36, 42, 36, 40, 38, 38, 36]),
        ("s", [40, 38, 37, 42, 34, 41]), ("s", [40, 38, 43, 42, 46, 41]),
        ("p", [30, 37, 16, 34]), ("p", [30, 39, 16, 41]), ("p", [50, 37, 64, 34]), ("p", [50, 39, 64, 41]),
        ("s", [30, 48, 24, 62, 22, 80, 28, 94, 52, 94, 60, 82, 58, 62, 50, 48]),
        ("p", [32, 94, 32, 84]), ("p", [46, 94, 46, 84]),
        ("s", [58, 88, 74, 90, 84, 78, 80, 62, 88, 54]),
    ]),
    "fish": (60, [
        ("s", [12, 30, 25, 14, 45, 8, 62, 14, 74, 30, 62, 46, 45, 52, 25, 46, 12, 30]),
        ("p", [74, 30, 92, 14, 88, 30, 92, 46, 74, 30]),
        ("c", [25, 26, 2.5]),
        ("s", [36, 16, 40, 30, 36, 44]),
        ("s", [46, 8, 54, 2, 60, 12]),
        ("a", [50, 30, 5, 120, 240]), ("a", [58, 24, 4, 120, 240]), ("a", [58, 36, 4, 120, 240]),
        ("c", [8, 18, 2]), ("c", [4, 9, 1.5]),
    ]),
    "car": (55, [
        ("p", [6, 40, 6, 28, 22, 26, 32, 12, 66, 12, 78, 26, 94, 28, 94, 40, 84, 40]),
        ("p", [68, 40, 32, 40]), ("p", [16, 40, 6, 40]),
        ("c", [24, 41, 8]), ("c", [24, 41, 3]), ("c", [76, 41, 8]), ("c", [76, 41, 3]),
        ("p", [35, 15, 48, 15, 48, 26, 28, 26, 35, 15]), ("p", [52, 15, 64, 15, 73, 26, 52, 26, 52, 15]),
        ("p", [50, 26, 50, 40]), ("p", [42, 30, 46, 30]), ("p", [56, 30, 60, 30]),
        ("p", [90, 31, 94, 31]),
    ]),
    "boat": (85, [
        ("p", [8, 55, 92, 55, 78, 72, 22, 72, 8, 55]),
        ("p", [50, 55, 50, 6]),
        ("p", [50, 10, 50, 50, 84, 50, 50, 10]),
        ("p", [48, 16, 20, 50, 48, 50]),
        ("s", [2, 80, 14, 76, 26, 80, 38, 76, 50, 80, 62, 76, 74, 80, 86, 76, 98, 80]),
    ]),
    "smiley": (100, [
        ("c", [50, 50, 44]), ("e", [36, 38, 4, 7]), ("e", [64, 38, 4, 7]),
        ("a", [50, 52, 24, 20, 160]),
    ]),
    "butterfly": (80, [
        ("e", [50, 42, 3.5, 22]),
        ("s", [50, 14, 46, 6, 40, 2]), ("s", [50, 14, 54, 6, 60, 2]),
        ("s", [48, 30, 36, 12, 18, 6, 8, 16, 12, 32, 30, 40, 48, 42]),
        ("s", [48, 44, 30, 46, 16, 58, 20, 72, 36, 70, 48, 54]),
        ("s", [52, 30, 64, 12, 82, 6, 92, 16, 88, 32, 70, 40, 52, 42]),
        ("s", [52, 44, 70, 46, 84, 58, 80, 72, 64, 70, 52, 54]),
        ("c", [26, 22, 5]), ("c", [74, 22, 5]), ("c", [32, 58, 4]), ("c", [68, 58, 4]),
    ]),
    "bird": (70, [
        ("s", [20, 36, 28, 24, 42, 20, 58, 24, 70, 34, 64, 46, 46, 52, 30, 48, 20, 36]),
        ("c", [82, 24, 10]),
        ("p", [91, 21, 99, 25, 91, 28]),
        ("c", [84, 22, 1.5]),
        ("s", [36, 32, 46, 18, 60, 12, 54, 30, 44, 38]),
        ("p", [20, 36, 4, 28, 8, 38, 4, 46, 20, 40]),
        ("p", [44, 52, 42, 64]), ("p", [52, 51, 52, 64]), ("p", [38, 64, 46, 64]), ("p", [48, 64, 56, 64]),
    ]),
    "cloud": (55, [
        ("s", [14, 44, 6, 38, 8, 28, 18, 24, 22, 14, 34, 8, 46, 12, 54, 6, 68, 8, 76, 18, 88, 20, 94, 32, 88, 42,
               78, 46, 14, 44]),
    ]),
    "mountain": (70, [
        ("p", [2, 66, 34, 14, 52, 42, 66, 22, 98, 66, 2, 66]),
        ("p", [24, 30, 30, 34, 34, 28, 38, 34, 44, 30]),
        ("p", [60, 31, 64, 34, 68, 30, 72, 33]),
        ("c", [84, 12, 7]),
    ]),
    "rainbow": (55, [*[("a", [50, 52, r, 180, 360]) for r in (46, 40, 34, 28, 22)]]),
    "rocket": (110, [
        ("s", [50, 4, 40, 18, 36, 40, 36, 80]), ("s", [50, 4, 60, 18, 64, 40, 64, 80]),
        ("p", [36, 80, 64, 80]),
        ("c", [50, 40, 7]),
        ("p", [36, 62, 22, 84, 36, 80]), ("p", [64, 62, 78, 84, 64, 80]),
        ("s", [42, 80, 44, 94, 50, 106, 56, 94, 58, 80]),
    ]),
}


LIBRARY["star"] = (95, [("p", _star(50, 50, 46, 19))])

ALIASES = {
    "elephants": "elephant", "baby elephant": "elephant", "jumbo": "elephant",
    "home": "house", "hut": "house", "cottage": "house",
    "sunshine": "sun", "trees": "tree", "rose": "flower", "daisy": "flower", "flowers": "flower",
    "kitten": "cat", "kitty": "cat", "cats": "cat",
    "goldfish": "fish", "fishes": "fish", "automobile": "car", "cars": "car",
    "sailboat": "boat", "ship": "boat", "smiley face": "smiley", "smile": "smiley", "happy face": "smiley",
    "face": "smiley", "emoji": "smiley", "birds": "bird", "clouds": "cloud", "mountains": "mountain",
    "hill": "mountain", "hills": "mountain", "spaceship": "rocket", "stars": "star", "love": "heart",
    "hearts": "heart",
}


def canonical(subject: str) -> str:
    s = re.sub(r"[^a-z ]", " ", subject.lower())
    s = re.sub(r"\b(a|an|the|nice|big|small|little|cute|simple|beautiful|picture of|drawing of|of)\b", " ", s)
    s = " ".join(s.split())
    return ALIASES.get(s, s)


def known(subject: str) -> bool:
    return canonical(subject) in LIBRARY


# ---- geometry ------------------------------------------------------------------------
def _pairs(v: list[float]) -> list[tuple[float, float]]:
    return [(v[i], v[i + 1]) for i in range(0, len(v) - 1, 2)]


def smooth(pts: list[tuple[float, float]], per: int = 8) -> list[tuple[float, float]]:
    """Catmull-Rom curve through the points."""
    if len(pts) < 3:
        return pts
    closed = math.dist(pts[0], pts[-1]) < 1e-6
    ext = ([pts[-2]] + pts + [pts[1]]) if closed else ([pts[0]] + pts + [pts[-1]])
    out = [pts[0]]
    for i in range(1, len(ext) - 2):
        p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
        for k in range(1, per + 1):
            t = k / per
            t2, t3 = t * t, t * t * t
            out.append(tuple(0.5 * (2 * p1[j] + (-p0[j] + p2[j]) * t + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t2
                                    + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t3) for j in (0, 1)))
    return out


def _ring(cx, cy, rx, ry, a0=0.0, a1=360.0) -> list[tuple[float, float]]:
    n = max(12, min(96, round(abs(a1 - a0) / 360 * max(rx, ry) * 1.2 + 16)))
    return [(cx + rx * math.cos(math.radians(a0 + (a1 - a0) * k / n)),
             cy + ry * math.sin(math.radians(a0 + (a1 - a0) * k / n))) for k in range(n + 1)]


def expand(drawing: list[Stroke]) -> list[list[tuple[float, float]]]:
    """Grid strokes -> point lists on the grid."""
    out = []
    for kind, v in drawing:
        if kind == "s":
            out.append(smooth(_pairs(v)))
        elif kind == "p":
            out.append(_pairs(v))
        elif kind == "c":
            out.append(_ring(v[0], v[1], v[2], v[2]))
        elif kind == "e":
            out.append(_ring(v[0], v[1], v[2], v[3]))
        elif kind == "a":
            out.append(_ring(v[0], v[1], v[2], v[2], v[3], v[4]))
    return [s for s in out if len(s) >= 2]


def bounds(strokes: list[list[tuple[float, float]]]) -> tuple[float, float, float, float]:
    xs = [p[0] for s in strokes for p in s]
    ys = [p[1] for s in strokes for p in s]
    return min(xs), min(ys), max(xs), max(ys)


def fit(strokes: list[list[tuple[float, float]]], x: float, y: float, w: float, h: float,
        min_step: float = 3.0) -> list[list[tuple[int, int]]]:
    """Scale grid strokes into the box (keeping their shape, centred) as whole pixels.
    Points closer than min_step pixels are merged so each stroke stays light."""
    x0, y0, x1, y1 = bounds(strokes)
    bw, bh = max(1e-6, x1 - x0), max(1e-6, y1 - y0)
    k = min(w / bw, h / bh)
    ox = x + (w - bw * k) / 2 - x0 * k
    oy = y + (h - bh * k) / 2 - y0 * k
    out = []
    for s in strokes:
        pts: list[tuple[int, int]] = []
        for px, py in s:
            q = (round(ox + px * k), round(oy + py * k))
            if not pts or math.dist(q, pts[-1]) >= min_step:
                pts.append(q)
        last = (round(ox + s[-1][0] * k), round(oy + s[-1][1] * k))
        if pts[-1] != last:
            pts.append(last)
        if len(pts) == 1:
            pts.append((pts[0][0] + 1, pts[0][1]))
        out.append(pts)
    return out


def strokes(subject: str, x: float, y: float, w: float, h: float) -> list[list[tuple[int, int]]] | None:
    name = canonical(subject)
    if name not in LIBRARY:
        return None
    return fit(expand(LIBRARY[name][1]), x, y, w, h)


# ---- sketches from the model ---------------------------------------------------------
SKETCH_PROMPT = (
    "You draw simple, recognisable line drawings, like a children's colouring book, side view where it helps.\n"
    "Coordinates are on a 100 x 100 grid, origin top-left, y down.\n"
    "Reply ONLY with stroke lines, one pen stroke per line, no prose, no numbering:\n"
    "s X Y X Y X Y ...   smooth curve through the points (outlines, bodies, leaves)\n"
    "p X Y X Y ...       straight segments (legs, roofs, edges)\n"
    "c CX CY R           circle (eyes, wheels)\n"
    "Use 8 to 40 strokes and whole numbers. Draw the big outline first, then the parts, then small details. "
    "Make it clearly recognisable from its outline alone."
)


def parse_grid(text: str) -> list[Stroke]:
    """The model's stroke lines -> strokes. Bad lines are skipped."""
    out: list[Stroke] = []
    for raw in text.splitlines():
        t = raw.strip().strip("`").strip()
        m = re.match(r"^([spcea])\s+(.*)$", t, re.I)
        if not m:
            continue
        kind = m.group(1).lower()
        try:
            nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", m.group(2))]
        except ValueError:
            continue
        nums = [max(-5.0, min(105.0, n)) for n in nums]
        need = {"c": 3, "e": 4, "a": 5}.get(kind)
        if need:
            if len(nums) >= need:
                out.append((kind, nums[:need]))
        else:
            if len(nums) % 2:
                nums = nums[:-1]
            if len(nums) >= 4:
                out.append((kind, nums[:160]))
    return out[:80]
