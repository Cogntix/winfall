"""The celebration when a task is done: a burst around the glass orb.

A green-and-gold shock ring, light rays, twinkling stars, and confetti that flies
out of the orb and tumbles down, about three seconds in all. Drawn as RGBA frames
(real transparency) for its own click-through window around the orb, so it never
catches a click and never appears in screenshots.
"""

from __future__ import annotations

import math
import random

from PIL import Image, ImageDraw

DURATION = 3.0
PALETTE = [(108, 84, 245), (139, 92, 246), (18, 183, 106), (255, 196, 0), (236, 72, 153), (11, 165, 236),
           (247, 144, 9), (99, 102, 241)]
GREEN, GOLD = (18, 183, 106), (255, 196, 0)


def _ease_out(x: float) -> float:
    return 1 - (1 - min(1.0, max(0.0, x))) ** 3


class Celebration:
    """Frames of one celebration. `frame(t)` for t seconds after it started; None when over."""

    SS = 2  # draw at 2x and reduce: smooth edges at little cost

    def __init__(self, scale: float = 1.0, orb_radius: float = 30.0, seed: int | None = None) -> None:
        s = self.s = max(0.75, scale)
        self.W = round(460 * s)
        self.H = round(420 * s)
        self.cx = self.W / 2
        self.cy = round(150 * s)  # the orb's centre inside this window (more room below, for falling)
        self.r0 = orb_radius  # in window pixels (GlassOrb.R)
        rnd = random.Random(seed)
        self.confetti = []
        for _ in range(110):
            ang = rnd.uniform(0, 2 * math.pi)
            up = -abs(math.sin(ang)) if rnd.random() < 0.65 else math.sin(ang)  # mostly up and out
            speed = rnd.uniform(240, 520) * s
            self.confetti.append({
                "x": self.cx + math.cos(ang) * self.r0, "y": self.cy + up * self.r0,
                "vx": math.cos(ang) * speed, "vy": up * speed - rnd.uniform(40, 160) * s,
                "w": rnd.uniform(6, 11) * s, "h": rnd.uniform(3.5, 6) * s,
                "spin": rnd.uniform(-14, 14), "flip": rnd.uniform(6, 16), "a0": rnd.uniform(0, 6.3),
                "col": rnd.choice(PALETTE), "round": rnd.random() < 0.25, "delay": rnd.uniform(0, 0.12),
            })
        self.stars = [{"ang": rnd.uniform(0, 2 * math.pi), "dist": rnd.uniform(1.4, 3.6) * self.r0,
                       "t0": rnd.uniform(0.05, 1.5), "size": rnd.uniform(4, 8) * s,
                       "col": rnd.choice([GOLD, (255, 255, 255), (139, 92, 246), GREEN])} for _ in range(12)]

    # ---- physics ---------------------------------------------------------------------
    def _piece(self, p: dict, t: float) -> tuple[float, float]:
        t = max(0.0, t - p["delay"])
        drag = 1.6
        g = 620 * self.s
        k = (1 - math.exp(-drag * t)) / drag  # velocity decays with air drag
        x = p["x"] + p["vx"] * k
        y = p["y"] + p["vy"] * k + g * (t / drag - k / drag)
        return x, y

    # ---- drawing ---------------------------------------------------------------------
    def frame(self, t: float) -> Image.Image | None:
        if t < 0 or t >= DURATION:
            return None
        S = self.SS
        im = Image.new("RGBA", (self.W * S, self.H * S), (0, 0, 0, 0))
        d = ImageDraw.Draw(im, "RGBA")
        cx, cy, s = self.cx * S, self.cy * S, self.s * S
        fade_all = 1.0 if t < DURATION - 0.7 else max(0.0, (DURATION - t) / 0.7)

        # glow halo, then shock rings
        if t < 0.7:
            k = t / 0.7
            r = (self.r0 + 6 * self.s) * S * (1 + 0.5 * k)
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=GREEN + (round(70 * (1 - k)),))
        for delay, col, width in ((0.0, GREEN, 5.0), (0.16, GOLD, 3.5), (0.32, (139, 92, 246), 2.5)):
            k = (t - delay) / 0.9
            if 0 <= k <= 1:
                r = (self.r0 + 4 * self.s + _ease_out(k) * 150 * self.s) * S
                w = max(1, round(width * s * (1 - k)))
                d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=col + (round(230 * (1 - k)),), width=w)

        # light rays
        if t < 1.1:
            k = t / 1.1
            for i in range(12):
                a = i * math.pi / 6 + t * 0.8
                r1 = (self.r0 + 10 * self.s + _ease_out(k) * 40 * self.s) * S
                r2 = r1 + (26 * (1 - k) + 6) * s
                col = GOLD if i % 2 else (255, 255, 255)
                d.line((cx + math.cos(a) * r1, cy + math.sin(a) * r1, cx + math.cos(a) * r2, cy + math.sin(a) * r2),
                       fill=col + (round(235 * (1 - k)),), width=max(2, round(3 * s)))

        # twinkling four-point stars
        for st in self.stars:
            k = (t - st["t0"]) / 0.9
            if 0 <= k <= 1:
                size = st["size"] * S * math.sin(math.pi * k)
                x = cx + math.cos(st["ang"]) * st["dist"] * S
                y = cy + math.sin(st["ang"]) * st["dist"] * S
                a = round(255 * math.sin(math.pi * k) * fade_all)
                pts = []
                for j in range(8):
                    rr = size if j % 2 == 0 else size * 0.28
                    aa = j * math.pi / 4 + k * 1.5
                    pts.append((x + math.cos(aa) * rr, y + math.sin(aa) * rr))
                d.polygon(pts, fill=st["col"] + (a,))

        # confetti
        for p in self.confetti:
            if t < p["delay"]:
                continue
            x, y = self._piece(p, t)
            x, y = x * S, y * S
            if y > self.H * S + 20 or x < -20 or x > self.W * S + 20:
                continue
            a = round(255 * fade_all)
            if p["round"]:
                r = p["h"] * S * 0.7
                d.ellipse((x - r, y - r, x + r, y + r), fill=p["col"] + (a,))
                continue
            ang = p["a0"] + p["spin"] * t
            hw = p["w"] * S / 2
            hh = p["h"] * S / 2 * max(0.15, abs(math.cos(p["a0"] + p["flip"] * t)))  # tumbling
            ca, sa = math.cos(ang), math.sin(ang)
            pts = [(x + ca * dx - sa * dy, y + sa * dx + ca * dy) for dx, dy in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh))]
            shade = 0.75 + 0.25 * abs(math.cos(p["a0"] + p["flip"] * t))
            col = tuple(round(c * shade) for c in p["col"])
            d.polygon(pts, fill=col + (a,))
        return im.reduce(S)
