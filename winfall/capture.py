"""Screen capture with mss, downscaled to a model-friendly size, plus the
mapping between screenshot pixels and real screen pixels."""

from __future__ import annotations

import base64
import hashlib
import io
import time
from dataclasses import dataclass


@dataclass
class Frame:
    jpeg_b64: str
    width: int  # screenshot pixels the model sees
    height: int
    left: int  # monitor rect in physical screen pixels
    top: int
    screen_w: int
    screen_h: int
    taken_at: float
    digest: str = ""

    def to_screen(self, x: float, y: float) -> tuple[int, int]:
        """Screenshot pixel -> physical screen pixel (clamped to the monitor)."""
        x = min(max(x, 0), self.width - 1)
        y = min(max(y, 0), self.height - 1)
        sx = self.left + round(x * self.screen_w / self.width)
        sy = self.top + round(y * self.screen_h / self.height)
        return sx, sy

    def to_frame(self, sx: float, sy: float) -> tuple[int, int]:
        """Physical screen pixel -> screenshot pixel."""
        return (round((sx - self.left) * self.width / self.screen_w),
                round((sy - self.top) * self.height / self.screen_h))

    def scale(self) -> float:
        return self.screen_w / self.width

    def contains(self, x: int, y: int) -> bool:
        return 0 <= x < self.width and 0 <= y < self.height


def fit(w: int, h: int, max_w: int) -> tuple[int, int]:
    if w <= max_w:
        return w, h
    return max_w, max(1, round(h * max_w / w))


class Capturer:
    def __init__(self, monitor: int = 1, max_width: int = 1440, quality: int = 70) -> None:
        self.monitor = monitor
        self.max_width = max_width
        self.quality = quality
        self._sct = None

    def _mss(self):
        if self._sct is None:
            import mss

            self._sct = mss.mss()
        return self._sct

    follow_active = True  # capture the screen that shows the window in front

    def monitor_rect(self) -> tuple[int, int, int, int]:
        mons = self._mss().monitors
        if self.follow_active:
            try:
                from . import win32

                r = win32.foreground_monitor()
            except Exception:
                r = None
            if r:
                # match it to the capture library's list (same physical pixels when DPI aware)
                for m in mons[1:]:
                    if (m["left"], m["top"], m["width"], m["height"]) == r:
                        return r
                for m in mons[1:]:
                    if m["left"] <= r[0] + r[2] // 2 < m["left"] + m["width"] and \
                            m["top"] <= r[1] + r[3] // 2 < m["top"] + m["height"]:
                        return m["left"], m["top"], m["width"], m["height"]
        m = mons[self.monitor] if 0 < self.monitor < len(mons) else mons[1]
        return m["left"], m["top"], m["width"], m["height"]

    def screen_count(self) -> int:
        return max(1, len(self._mss().monitors) - 1)

    def grab(self) -> Frame:
        from PIL import Image

        left, top, w, h = self.monitor_rect()
        shot = self._mss().grab({"left": left, "top": top, "width": w, "height": h})
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        fw, fh = fit(w, h, self.max_width)
        if (fw, fh) != (w, h):
            img = img.resize((fw, fh), Image.BOX, reducing_gap=2.0)  # fast and sharp for text
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=self.quality)
        data = buf.getvalue()
        small = img.resize((32, 18)).tobytes()
        return Frame(
            jpeg_b64=base64.b64encode(data).decode("ascii"),
            width=fw, height=fh, left=left, top=top, screen_w=w, screen_h=h,
            taken_at=time.time(), digest=hashlib.blake2s(small, digest_size=8).hexdigest(),
        )

    def quick_digest(self) -> str:
        """A cheap fingerprint of the screen, to tell when it has stopped changing."""
        from PIL import Image

        left, top, w, h = self.monitor_rect()
        shot = self._mss().grab({"left": left, "top": top, "width": w, "height": h})
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX").reduce(16)
        return hashlib.blake2s(img.tobytes(), digest_size=8).hexdigest()

    def settle(self, max_s: float, cancel=None, min_s: float = 0.15) -> float:
        """Wait until the screen stops changing (or max_s). Returns the seconds waited.
        Replaces fixed waits: a dialog that opens in 200 ms costs 200 ms, not a second."""
        t0 = time.monotonic()
        if max_s <= 0:
            return 0.0
        prev, same, changed = None, 0, False
        while True:
            el = time.monotonic() - t0
            if el >= max_s or (cancel is not None and cancel.is_set()):
                return el
            try:
                d = self.quick_digest()
            except Exception:
                time.sleep(min(0.1, max_s - el))
                continue
            if d == prev:
                same += 1
            else:
                if prev is not None:
                    changed = True
                same = 0
            prev = d
            el = time.monotonic() - t0
            # calm for ~0.2 s after a change, or no change at all for 0.6 s
            if el >= min_s and ((changed and same >= 2) or (not changed and same >= 5)):
                return el
            if cancel is not None:
                cancel.wait(0.08)
            else:
                time.sleep(0.08)
