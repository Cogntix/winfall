"""The WinFall logo and the small line icons the UI uses, drawn with Pillow at
4x and scaled down, so they stay crisp at any size and need no image files."""

from __future__ import annotations

import math
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter

SS = 4  # supersampling

INDIGO_TOP = (99, 102, 241)  # #6366F1
INDIGO_BOTTOM = (124, 58, 237)  # #7C3AED


def _gradient(size: int) -> Image.Image:
    """Diagonal indigo -> violet gradient."""
    g = Image.new("RGB", (size, size))
    px = g.load()
    for y in range(size):
        for x in range(size):
            t = (x * 0.35 + y * 0.65) / size
            px[x, y] = tuple(round(a + (b - a) * t) for a, b in zip(INDIGO_TOP, INDIGO_BOTTOM))
    return g


def _pointer(scale: float, ox: float, oy: float) -> list[tuple[float, float]]:
    """A classic mouse pointer, tip at (ox, oy), in a 100-unit box."""
    pts = [(0, 0), (0, 72), (18, 56), (31, 84), (45, 78), (32, 51), (56, 51)]
    return [(ox + x * scale, oy + y * scale) for x, y in pts]


@lru_cache(maxsize=16)
def logo(size: int = 256) -> Image.Image:
    """Rounded-square app icon: indigo gradient, white pointer, voice arcs."""
    S = size * SS
    base = _gradient(64).resize((S, S), Image.BICUBIC).convert("RGBA")
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, S - 1, S - 1), radius=int(S * 0.23), fill=255)
    icon = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    icon.paste(base, (0, 0), mask)

    # soft shadow under the pointer
    k = S / 100
    shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).polygon(_pointer(0.62 * k, 22 * k, 22 * k + S * 0.02), fill=(30, 20, 90, 110))
    shadow = shadow.filter(ImageFilter.GaussianBlur(S * 0.025))
    icon = Image.alpha_composite(icon, shadow)
    d = ImageDraw.Draw(icon)
    pts = _pointer(0.62 * k, 22 * k, 20 * k)
    d.polygon(pts, fill=(255, 255, 255, 255))
    d.line(pts + [pts[0]], fill=(255, 255, 255, 255), width=int(3 * k), joint="curve")
    # voice arcs to the right of the pointer
    cx, cy = 62 * k, 40 * k
    for i, r in enumerate((10 * k, 18 * k)):
        d.arc((cx - r, cy - r, cx + r, cy + r), start=-50, end=50, fill=(255, 255, 255, 235 - i * 70),
              width=int(4.2 * k))
    return icon.resize((size, size), Image.LANCZOS)


def save_ico(path: str) -> None:
    logo(256).save(path, sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64), (128, 128),
                                (256, 256)])


# ---- line icons ---------------------------------------------------------------------
def _canvas(size: int):
    S = size * SS
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im), S


def _done(im: Image.Image, size: int) -> Image.Image:
    return im.resize((size, size), Image.LANCZOS)


@lru_cache(maxsize=128)
def icon(name: str, size: int = 18, color: str = "#0F172A") -> Image.Image:
    im, d, S = _canvas(size)
    c = color
    w = max(SS, round(S * 0.09))
    u = S / 24  # 24-unit grid, like common icon sets

    def P(x, y):
        return (x * u, y * u)

    if name == "mic":
        d.rounded_rectangle((*P(9, 3), *P(15, 14)), radius=3 * u, outline=c, width=w)
        d.arc((*P(5.5, 6), *P(18.5, 17.5)), start=10, end=170, fill=c, width=w)
        d.line((*P(12, 17.5), *P(12, 21)), fill=c, width=w)
        d.line((*P(8.5, 21), *P(15.5, 21)), fill=c, width=w)
    elif name == "send":
        d.line((*P(12, 19), *P(12, 6)), fill=c, width=w)
        d.line((*P(6.5, 11), *P(12, 5.5), *P(17.5, 11)), fill=c, width=w, joint="curve")
    elif name == "settings":
        for y, kx in ((6, 15), (12, 8), (18, 13)):
            d.line((*P(3.5, y), *P(20.5, y)), fill=c, width=w)
            r = 2.4 * u
            x, yy = P(kx, y)
            d.ellipse((x - r, yy - r, x + r, yy + r), fill="white", outline=c, width=w)
    elif name == "check":
        d.line((*P(5, 12.5), *P(10, 17), *P(19, 7.5)), fill=c, width=w, joint="curve")
    elif name == "x":
        d.line((*P(6.5, 6.5), *P(17.5, 17.5)), fill=c, width=w)
        d.line((*P(17.5, 6.5), *P(6.5, 17.5)), fill=c, width=w)
    elif name == "arrow":
        d.line((*P(5, 12), *P(18, 12)), fill=c, width=w)
        d.line((*P(13, 7), *P(18.5, 12), *P(13, 17)), fill=c, width=w, joint="curve")
    elif name == "dot":
        r = 3 * u
        d.ellipse((12 * u - r, 12 * u - r, 12 * u + r, 12 * u + r), fill=c)
    elif name == "chat":
        d.rounded_rectangle((*P(3.5, 4.5), *P(20.5, 16.5)), radius=4 * u, outline=c, width=w)
        d.line((*P(8, 16.5), *P(7, 20.5), *P(12.5, 16.5)), fill=c, width=w, joint="curve")
    elif name == "stop":
        d.rounded_rectangle((*P(7, 7), *P(17, 17)), radius=2 * u, fill=c)
    elif name == "eye":
        d.arc((*P(2.5, 4), *P(21.5, 24)), start=200, end=340, fill=c, width=w)
        d.arc((*P(2.5, 0), *P(21.5, 20)), start=20, end=160, fill=c, width=w)
        r = 3 * u
        d.ellipse((12 * u - r, 12 * u - r, 12 * u + r, 12 * u + r), outline=c, width=w)
    elif name == "screen":
        d.rounded_rectangle((*P(3, 4.5), *P(21, 16.5)), radius=2 * u, outline=c, width=w)
        d.line((*P(9, 20), *P(15, 20)), fill=c, width=w)
        d.line((*P(12, 16.5), *P(12, 20)), fill=c, width=w)
    elif name == "key":
        r = 4 * u
        d.ellipse((7.5 * u - r, 12 * u - r, 7.5 * u + r, 12 * u + r), outline=c, width=w)
        d.line((*P(11.5, 12), *P(21, 12)), fill=c, width=w)
        d.line((*P(17, 12), *P(17, 15.5)), fill=c, width=w)
        d.line((*P(20.5, 12), *P(20.5, 15)), fill=c, width=w)
    elif name == "shield":
        d.line((*P(12, 3), *P(19.5, 6), *P(19.5, 11.5)), fill=c, width=w, joint="curve")
        d.line((*P(12, 3), *P(4.5, 6), *P(4.5, 11.5)), fill=c, width=w, joint="curve")
        d.arc((*P(4.5, 1), *P(19.5, 21.5)), start=0, end=180, fill=c, width=w)
        d.line((*P(8.5, 12), *P(11, 14.5), *P(15.5, 9.5)), fill=c, width=w, joint="curve")
    elif name == "bolt":
        d.polygon([P(13, 2.5), P(5, 13.5), P(11, 13.5), P(10, 21.5), P(19, 10), P(13, 10)], fill=c)
    elif name == "hand":
        d.rounded_rectangle((*P(6, 9), *P(18, 21)), radius=4 * u, outline=c, width=w)
        for x in (8, 11, 14):
            d.line((*P(x + 1, 9.5), *P(x + 1, 4.5)), fill=c, width=w)
    elif name == "spark":
        cx, cy = 12 * u, 12 * u
        pts = []
        for i in range(8):
            a = math.pi / 4 * i - math.pi / 2
            r = (9 if i % 2 == 0 else 2.6) * u
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        d.polygon(pts, fill=c)
    elif name == "external":
        d.line((*P(10, 5), *P(19, 5), *P(19, 14)), fill=c, width=w, joint="curve")
        d.line((*P(19, 5), *P(9, 15)), fill=c, width=w)
        d.line((*P(15, 19), *P(5, 19), *P(5, 9)), fill=c, width=w, joint="curve")
    elif name == "folder":
        d.line((*P(3, 18.5), *P(3, 5.5), *P(9.5, 5.5), *P(11.5, 8), *P(21, 8), *P(21, 18.5), *P(3, 18.5)),
               fill=c, width=w, joint="curve")
    else:
        raise KeyError(name)
    return _done(im, size)


# ---- the WinFall character: one face per state ---------------------------------------------
STATES = ("ready", "listening", "thinking", "working", "confirm", "guiding", "done", "stopped")
# "blink" is the ready face with its eyes closed, for the idle blink animation.
INK = (30, 27, 75, 255)  # pupils
BADGE = {
    "listening": (11, 165, 236), "thinking": (255, 255, 255), "working": (255, 255, 255),
    "confirm": (247, 144, 9), "guiding": (255, 255, 255), "done": (18, 183, 106), "stopped": (240, 68, 56),
}


@lru_cache(maxsize=512)
def emoji(state: str = "ready", size: int = 64) -> Image.Image:
    S = size * SS
    u = S / 100
    W = (255, 255, 255, 255)

    def P(x, y):
        return (x * u, y * u)

    def box(x1, y1, x2, y2):
        return (x1 * u, y1 * u, x2 * u, y2 * u)

    body = _gradient(64).resize((S, S), Image.BICUBIC).convert("RGBA")
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle(box(4, 8, 88, 92), radius=int(34 * u), fill=255)
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    im.paste(body, (0, 0), mask)
    shine = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(shine).ellipse(box(14, 12, 50, 34), fill=(255, 255, 255, 46))
    shine = shine.filter(ImageFilter.GaussianBlur(3 * u))
    im = Image.alpha_composite(im, Image.composite(shine, Image.new("RGBA", (S, S)), mask))
    d = ImageDraw.Draw(im)
    lw = int(4.2 * u)

    def eye(cx, cy, rx=9, ry=11, px=0, py=1, pr=5):
        d.ellipse(box(cx - rx, cy - ry, cx + rx, cy + ry), fill=W)
        d.ellipse(box(cx + px - pr, cy + py - pr, cx + px + pr, cy + py + pr), fill=INK)
        d.ellipse(box(cx + px - pr * 0.25 + 1.6, cy + py - pr * 0.25 - 1.8, cx + px + pr * 0.25 + 1.6,
                      cy + py + pr * 0.25 - 1.8), fill=W)

    def happy_eye(cx, cy):
        d.arc(box(cx - 9, cy - 6, cx + 9, cy + 10), start=200, end=340, fill=W, width=lw)

    def closed_eye(cx, cy):
        d.line((*P(cx - 8, cy + 2), *P(cx + 8, cy + 2)), fill=W, width=lw)

    L, R, EY = 33, 59, 46
    if state == "ready":
        eye(L, EY), eye(R, EY)
        d.arc(box(36, 56, 56, 72), start=20, end=160, fill=W, width=lw)
    elif state == "listening":
        eye(L, EY - 1, ry=12, py=-2), eye(R, EY - 1, ry=12, py=-2)
        d.ellipse(box(42, 63, 50, 72), fill=INK, outline=W, width=int(2.4 * u))
    elif state == "thinking":
        eye(L, EY, px=3, py=-4), eye(R, EY, px=3, py=-4)
        d.line((*P(39, 67), *P(47, 65), *P(53, 67)), fill=W, width=lw, joint="curve")
    elif state == "working":
        eye(L, EY + 1, ry=9), eye(R, EY + 1, ry=9)
        for cx in (L, R):  # focused lids
            d.rectangle(box(cx - 11, EY - 12, cx + 11, EY - 2), fill=(0, 0, 0, 0))
        body_lid = _gradient(64).resize((S, S), Image.BICUBIC).convert("RGBA")
        lid_mask = Image.new("L", (S, S), 0)
        ld = ImageDraw.Draw(lid_mask)
        for cx in (L, R):
            ld.rectangle(box(cx - 11, EY - 13, cx + 11, EY - 2), fill=255)
        im.paste(body_lid, (0, 0), lid_mask)
        d = ImageDraw.Draw(im)
        for cx in (L, R):
            d.line((*P(cx - 9, EY - 2), *P(cx + 9, EY - 2)), fill=W, width=int(3 * u))
        d.line((*P(38, 67), *P(54, 67)), fill=W, width=lw)
    elif state == "confirm":
        eye(L, EY + 1, py=0), eye(R, EY + 1, py=0)
        d.line((*P(L - 8, EY - 17), *P(L + 6, EY - 19)), fill=W, width=int(3.4 * u))
        d.line((*P(R - 6, EY - 19), *P(R + 8, EY - 17)), fill=W, width=int(3.4 * u))
        d.ellipse(box(43, 63, 49, 70), fill=W)
    elif state == "guiding":
        happy_eye(L, EY)
        eye(R, EY, px=2)
        d.arc(box(34, 54, 58, 72), start=15, end=165, fill=W, width=lw)
    elif state == "done":
        happy_eye(L, EY), happy_eye(R, EY)
        d.chord(box(35, 56, 57, 74), start=0, end=180, fill=W)
    elif state == "blink":
        closed_eye(L, EY), closed_eye(R, EY)
        d.arc(box(36, 56, 56, 72), start=20, end=160, fill=W, width=lw)
    elif state == "stopped":
        closed_eye(L, EY), closed_eye(R, EY)
        d.line((*P(40, 67), *P(52, 67)), fill=W, width=lw)
    else:
        raise KeyError(state)

    # state badge, bottom right
    if state in BADGE:
        col = BADGE[state]
        bx, by, br = 80, 80, 15
        d.ellipse(box(bx - br - 3, by - br - 3, bx + br + 3, by + br + 3), fill=W)
        d.ellipse(box(bx - br, by - br, bx + br, by + br), fill=col + (255,))
        ink = W if col != (255, 255, 255) else (91, 76, 240, 255)
        bw = int(3.4 * u)
        if state == "listening":
            for r_ in (4, 9):
                d.arc(box(bx - 6 - r_, by - r_, bx - 6 + r_, by + r_), start=-55, end=55, fill=ink, width=bw)
            d.ellipse(box(bx - 8, by - 2, bx - 4, by + 2), fill=ink)
        elif state == "thinking":
            for dx in (-7, 0, 7):
                d.ellipse(box(bx + dx - 2.6, by - 2.6, bx + dx + 2.6, by + 2.6), fill=ink)
        elif state == "working":
            pts = _pointer(0.2 * u, bx * u - 5 * u, by * u - 8 * u)
            d.polygon(pts, fill=ink)
        elif state == "confirm":
            d.line((*P(bx, by - 8), *P(bx, by + 2)), fill=ink, width=bw)
            d.ellipse(box(bx - 2.2, by + 5, bx + 2.2, by + 9.4), fill=ink)
        elif state == "guiding":
            d.line((*P(bx - 6, by + 6), *P(bx + 6, by - 6)), fill=ink, width=bw)
            d.line((*P(bx - 1, by - 7), *P(bx + 7, by - 7), *P(bx + 7, by + 1)), fill=ink, width=bw, joint="curve")
        elif state == "done":
            d.line((*P(bx - 7, by + 1), *P(bx - 2, by + 6), *P(bx + 8, by - 5)), fill=ink, width=bw, joint="curve")
        elif state == "stopped":
            d.rounded_rectangle(box(bx - 6, by - 6, bx + 6, by + 6), radius=int(2 * u), fill=ink)
    return im.resize((size, size), Image.LANCZOS)
