"""Find the drawing area on screen: the largest plain white rectangle (Paint's
canvas, a whiteboard, a blank drawing). Works from the screenshot alone."""

from __future__ import annotations

import base64
import io

GRID_W = 240  # analyse a small copy: fast, and plenty for finding a canvas


def largest_rect(mask: list[list[bool]]) -> tuple[int, int, int, int]:
    """(x, y, w, h) of the largest all-True rectangle (histogram method, O(rows*cols))."""
    if not mask:
        return 0, 0, 0, 0
    cols = len(mask[0])
    heights = [0] * cols
    best = (0, 0, 0, 0, 0)  # area, x, y, w, h
    for y, row in enumerate(mask):
        for x in range(cols):
            heights[x] = heights[x] + 1 if row[x] else 0
        stack: list[int] = []
        for x in range(cols + 1):
            hgt = heights[x] if x < cols else 0
            start = x
            while stack and heights[stack[-1]] >= hgt:
                top = stack.pop()
                hh = heights[top]
                left = stack[-1] + 1 if stack else 0
                area = hh * (x - left)
                if area > best[0]:
                    best = (area, left, y - hh + 1, x - left, hh)
                start = left
            stack.append(x)
            _ = start
    return best[1], best[2], best[3], best[4]


def find(image, min_share: float = 0.12, level: int = 251) -> tuple[int, int, int, int] | None:
    """The canvas in `image` (a PIL image) as (x, y, w, h) in its pixels, or None when there is
    no white area covering at least `min_share` of the picture."""
    W, H = image.size
    gw = min(GRID_W, W)
    gh = max(1, round(H * gw / W))
    small = image.convert("L").resize((gw, gh))
    px = small.load()
    mask = [[px[x, y] >= level for x in range(gw)] for y in range(gh)]
    x, y, w, h = largest_rect(mask)
    if w * h < min_share * gw * gh or w < 8 or h < 8:
        return None
    k = W / gw
    # one grid cell in from each edge: stay clear of the canvas border and its handles
    return round((x + 1) * k), round((y + 1) * k), round((w - 2) * k), round((h - 2) * k)


def find_in_frame(frame, min_share: float = 0.12) -> tuple[int, int, int, int] | None:
    from PIL import Image

    img = Image.open(io.BytesIO(base64.b64decode(frame.jpeg_b64)))
    return find(img, min_share)


def drawing_box(rect: tuple[int, int, int, int], margin: float = 0.1) -> tuple[int, int, int, int]:
    """Where to put the picture inside the canvas: centred, with a margin all round."""
    x, y, w, h = rect
    mx, my = round(w * margin), round(h * margin)
    return x + mx, y + my, w - 2 * mx, h - 2 * my
