"""The WinFall orb: a small glass button with the WinFall character, always on top.

A coloured ring around the glass shows what WinFall is doing:

  ready      a soft grey ring; the face breathes and blinks
  listening  a blue ring that swells with your voice, plus ripples
  thinking   a glowing purple arc spinning around the glass
  working    a faster arc; a red stop badge appears (click it to stop)
  guiding    the same, with the pointing face
  paused     a soft amber pulse while it waits for your OK
  done       a green ring and a sparkle pop
  stopped    a red ring and a short shake
  muted      a dashed grey ring (listening is off)

A light sweep crosses the glass every few seconds.

Click the orb for every action (Stop, Listening on/off, Open WinFall,
Settings, Move, Quit). Click the red badge to stop at once. Drag it anywhere.
Hover to see what it's doing; answers and problems show for a moment under it.

On Windows the orb is its own layered window with its own thread and message
loop: real per-pixel transparency (soft glass edges, see-through where there is
nothing), clicks pass through everything but the glass, and it stays responsive
however busy the rest of WinFall is. Elsewhere (tests, previews) it falls back
to a Tk window.
"""

from __future__ import annotations

import math
import queue
import sys
import threading
import time
import tkinter as tk
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from . import art
from .celebrate import DURATION as CELEBRATE_S
from .celebrate import Celebration

WIN = sys.platform == "win32"
KEY_RGB = (233, 235, 240)  # Tk fallback: transparent colour of the window
KEY_HEX = "#E9EBF0"

# app state -> (character, ring colour, words for the hover caption)
LOOK = {
    "idle": ("ready", (152, 162, 179), "Listening \u00b7 just talk"),
    "muted": ("stopped", (152, 162, 179), "Listening is off \u00b7 click to turn on"),
    "listening": ("listening", (11, 165, 236), "Listening\u2026"),
    "thinking": ("thinking", (108, 84, 245), "Thinking\u2026"),
    "working": ("working", (108, 84, 245), "Working"),
    "guiding": ("guiding", (108, 84, 245), "Showing you"),
    "paused": ("confirm", (247, 144, 9), "Waiting for your OK"),
    "done": ("done", (18, 183, 106), "Done"),
    "error": ("stopped", (240, 68, 56), "Stopped"),
}
BUSY = ("thinking", "working", "guiding", "paused")
SPIN = ("thinking", "working", "guiding")
TEXT = (16, 24, 40)


@lru_cache(maxsize=8)
def _font(px: int, bold: bool) -> ImageFont.FreeTypeFont:
    names = (["seguisb.ttf", "segoeuib.ttf"] if bold else ["segoeui.ttf"]) + (
        ["Inter-SemiBold.ttf"] if bold else ["Inter-Regular.ttf"]) + ["DejaVuSans.ttf", "arial.ttf"]
    for n in names:
        for path in (f"C:/Windows/Fonts/{n}", n, f"/root/.fonts/{n}", f"/usr/share/fonts/truetype/dejavu/{n}"):
            try:
                return ImageFont.truetype(path, px)
            except OSError:
                continue
    return ImageFont.load_default()


def _ease_out_back(x: float) -> float:
    c1, c3 = 1.70158, 2.70158
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


def _mix(a, b, k):
    return tuple(round(a[i] + (b[i] - a[i]) * k) for i in range(3))


# ======================================================================================
# drawing
# ======================================================================================
class GlassOrb:
    """Draws the orb as RGBA frames with real transparency. Everything that does not
    move is drawn once (supersampled) and cached; a frame is a few small composites."""

    SS = 3  # supersampling for the cached layers

    def __init__(self, scale: float = 1.0) -> None:
        self.s = s = max(0.75, scale)
        self.D = round(60 * s)  # the glass disc
        self.A = round(112 * s)  # square window: disc + ring + ripples + shadow
        self.c = self.A / 2
        self.changed_at = 0.0
        self._layers: dict = {}

    # ---- geometry ---------------------------------------------------------------------
    @property
    def R(self) -> float:
        return self.D / 2

    def ring_r(self) -> float:
        return self.R + 4.2 * self.s

    def stop_box(self) -> tuple[int, int, int, int]:
        r = round(10 * self.s)
        bx = round(self.c + self.R * 0.74)
        by = round(self.c - self.R * 0.74)
        return bx - r, by - r, bx + r, by + r

    def on_glass(self, x: float, y: float) -> bool:
        return math.dist((x, y), (self.c, self.c)) <= self.R + 7 * self.s

    def on_stop(self, x: float, y: float) -> bool:
        x1, y1, x2, y2 = self.stop_box()
        return x1 - 4 <= x <= x2 + 4 and y1 - 4 <= y <= y2 + 4

    # ---- cached layers ----------------------------------------------------------------
    def _big(self) -> tuple[Image.Image, ImageDraw.ImageDraw, float]:
        n = self.A * self.SS
        im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
        return im, ImageDraw.Draw(im), self.SS

    def _small(self, im: Image.Image) -> Image.Image:
        return im.resize((self.A, self.A), Image.LANCZOS)

    def _disc_mask(self, inset: float = 0.0) -> Image.Image:
        key = ("mask", inset)
        if key not in self._layers:
            n, k = self.A * self.SS, self.SS
            m = Image.new("L", (n, n), 0)
            r = (self.R - inset) * k
            c = self.c * k
            ImageDraw.Draw(m).ellipse((c - r, c - r, c + r, c + r), fill=255)
            self._layers[key] = m.resize((self.A, self.A), Image.LANCZOS)
        return self._layers[key]

    def base(self, state: str) -> Image.Image:
        """Shadow + frosted glass + rim + highlight, tinted for the state."""
        key = ("base", state)
        if key in self._layers:
            return self._layers[key]
        _, ring, _ = LOOK.get(state, LOOK["idle"])
        s, A, c, R = self.s, self.A, self.c, self.R
        out = Image.new("RGBA", (A, A), (0, 0, 0, 0))
        # soft shadow under the glass
        sh = Image.new("L", (A, A), 0)
        ImageDraw.Draw(sh).ellipse((c - R, c - R + 3 * s, c + R, c + R + 3 * s), fill=70)
        sh = sh.filter(ImageFilter.GaussianBlur(5 * s))
        out.paste((10, 16, 40, 255), (0, 0), sh)
        out.putalpha(sh)
        # frosted glass body: brighter at the top, a breath of the state colour at the bottom
        grad = Image.new("RGBA", (1, A))
        top = _mix((255, 255, 255), ring, 0.04)
        bot = _mix((246, 247, 252), ring, 0.16)
        for y in range(A):
            k = min(1.0, max(0.0, (y - (c - R)) / (2 * R)))
            col = _mix(top, bot, k)
            grad.putpixel((0, y), col + (round(236 - 34 * k),))
        body = grad.resize((A, A))
        clear = Image.new("RGBA", (A, A), (0, 0, 0, 0))
        out.alpha_composite(Image.composite(body, clear, self._disc_mask()))
        # coloured inner glow at the bottom edge (light passing through tinted glass)
        glow = Image.new("L", (A, A), 0)
        ImageDraw.Draw(glow).ellipse((c - R * 0.9, c + R * 0.25, c + R * 0.9, c + R * 1.25), fill=110)
        glow = ImageChops.multiply(glow.filter(ImageFilter.GaussianBlur(6 * s)), self._disc_mask(1 * s))
        layer = Image.new("RGBA", (A, A), ring + (255,))
        layer.putalpha(glow)
        out.alpha_composite(layer)
        # rims: a crisp dark edge outside, a bright edge inside (strong at the top)
        big, d, k = self._big()
        d.ellipse(((c - R) * k, (c - R) * k, (c + R) * k, (c + R) * k), outline=(20, 30, 60, 46),
                  width=max(1, round(1.1 * s * k)))
        rim = self._small(big)
        out.alpha_composite(rim)
        big, d, k = self._big()
        ri = R - 1.3 * s
        d.ellipse(((c - ri) * k, (c - ri) * k, (c + ri) * k, (c + ri) * k), outline=(255, 255, 255, 255),
                  width=max(1, round(1.4 * s * k)))
        hl = self._small(big)
        fade = Image.linear_gradient("L").resize((A, A)).transpose(Image.FLIP_TOP_BOTTOM)
        fade = fade.point(lambda v: round(60 + v * 0.75))
        hl.putalpha(ImageChops.multiply(hl.getchannel("A"), fade))
        out.alpha_composite(hl)
        # specular highlight across the top of the glass
        spec = Image.new("L", (A, A), 0)
        ImageDraw.Draw(spec).ellipse((c - R * 0.72, c - R * 0.94, c + R * 0.72, c - R * 0.02), fill=255)
        vfade = Image.new("L", (1, A))
        for y in range(A):
            t = (y - (c - R * 0.94)) / (R * 0.92)
            vfade.putpixel((0, y), round(max(0.0, min(1.0, 1 - t)) ** 1.6 * 120))
        spec = ImageChops.multiply(spec.filter(ImageFilter.GaussianBlur(1.2 * s)), vfade.resize((A, A)))
        layer = Image.new("RGBA", (A, A), (255, 255, 255, 255))
        layer.putalpha(spec)
        out.alpha_composite(layer)
        # static rings
        if state == "idle":
            out.alpha_composite(self._ring((196, 203, 214), 1.8, 0, 360, glow=False))
        elif state == "muted":
            for a in range(0, 360, 30):
                out.alpha_composite(self._ring(ring, 2.2, a, a + 16, glow=False))
        elif state in ("done", "error"):
            out.alpha_composite(self._ring(ring, 3.0, 0, 360, glow=True))
        self._layers[key] = out
        return out

    def _ring(self, col, width: float, a0: float, a1: float, glow: bool = True, r: float | None = None) -> Image.Image:
        key = ("ring", col, round(width, 1), a0, a1, glow, r)
        if key in self._layers:
            return self._layers[key]
        big, d, k = self._big()
        rr = (r or self.ring_r()) * k
        c = self.c * k
        d.arc((c - rr, c - rr, c + rr, c + rr), a0, a1, fill=col + (255,), width=max(1, round(width * self.s * k)))
        im = self._small(big)
        if glow:
            g = im.filter(ImageFilter.GaussianBlur(3.2 * self.s))
            a = g.getchannel("A").point(lambda v: round(v * 0.9))
            g.putalpha(a)
            g.alpha_composite(im)
            im = g
        self._layers[key] = im
        return im

    def spinner(self, col, angle: int, fast: bool) -> Image.Image:
        """A glowing arc at `angle` (cached in 6-degree steps)."""
        q = (angle // 6) * 6
        key = ("spin", col, q, fast)
        if key not in self._layers:
            track = self._ring(_mix(col, (255, 255, 255), 0.82), 2.4, 0, 360, glow=False)
            im = track.copy()
            im.alpha_composite(self._ring(col, 3.4, q, q + (120 if fast else 100), glow=True))
            self._layers[key] = im
        return self._layers[key]

    def sweep(self, phase: float) -> Image.Image | None:
        """A diagonal band of light crossing the glass; phase 0..1 (None when off the glass)."""
        q = round(phase * 40)
        if q > 40:
            return None
        key = ("sweep", q)
        if key not in self._layers:
            A, c, R, s = self.A, self.c, self.R, self.s
            band = Image.new("L", (A, A), 0)
            x = c - R * 1.6 + (q / 40) * R * 3.2
            w = R * 0.34
            ImageDraw.Draw(band).polygon([(x - w, c + R * 1.2), (x + w * 0.2, c + R * 1.2),
                                          (x + w + R * 0.7, c - R * 1.2), (x - w * 0.2 + R * 0.7, c - R * 1.2)],
                                         fill=120)
            band = ImageChops.multiply(band.filter(ImageFilter.GaussianBlur(3 * s)), self._disc_mask(1.5 * s))
            im = Image.new("RGBA", (A, A), (255, 255, 255, 255))
            im.putalpha(band)
            self._layers[key] = im
        return self._layers[key]

    def badge(self) -> Image.Image:
        if "badge" not in self._layers:
            big, d, k = self._big()
            x1, y1, x2, y2 = self.stop_box()
            s = self.s
            d.ellipse((x1 * k, (y1 + 1.2 * s) * k, x2 * k, (y2 + 1.2 * s) * k), fill=(10, 16, 40, 60))
            d.ellipse((x1 * k, y1 * k, x2 * k, y2 * k), fill=(240, 68, 56, 255), outline=(255, 255, 255, 255),
                      width=max(1, round(1.6 * s * k)))
            q = 3.4 * s
            bx, by = (x1 + x2) / 2, (y1 + y2) / 2
            d.rounded_rectangle(((bx - q) * k, (by - q) * k, (bx + q) * k, (by + q) * k), radius=1.2 * s * k,
                                fill=(255, 255, 255, 255))
            self._layers["badge"] = self._small(big)
        return self._layers["badge"]

    # ---- one frame --------------------------------------------------------------------
    def render(self, state: str, level: float, t: float, hover: bool = False) -> Image.Image:
        face, ring, _ = LOOK.get(state, LOOK["idle"])
        s, A, c, R = self.s, self.A, self.c, self.R
        since = max(0.0, t - self.changed_at)
        out = Image.new("RGBA", (A, A), (0, 0, 0, 0))
        dx = 0
        if state == "error" and since < 0.6:
            dx = round(math.sin(since * 40) * 5 * s * (1 - since / 0.6))

        if state == "listening":  # ripples
            big = Image.new("RGBA", (A * 2, A * 2), (0, 0, 0, 0))
            d = ImageDraw.Draw(big)
            for j in range(2):
                ph = (t * 0.9 + j * 0.5) % 1.0
                rr = (self.ring_r() + 2 * s + ph * 14 * s * (0.6 + level)) * 2
                w = (1 - ph) * 2.4 * s * 2
                if w > 0.8:
                    d.ellipse((c * 2 - rr, c * 2 - rr, c * 2 + rr, c * 2 + rr),
                              outline=ring + (round(200 * (1 - ph)),), width=round(w))
            out.alpha_composite(big.resize((A, A), Image.BILINEAR))

        out.alpha_composite(self.base(state))

        # moving rings
        if state == "listening":
            out.alpha_composite(self._ring(ring, 2.4 + round(level * 8) / 8 * 3.2, 0, 360))
        elif state in SPIN:
            speed = 300 if state == "thinking" else 420
            out.alpha_composite(self.spinner(ring, int(t * speed) % 360, state != "thinking"))
        elif state == "paused":
            w = 2.4 + 1.6 * round((0.5 + 0.5 * math.sin(t * 5)) * 8) / 8
            out.alpha_composite(self._ring(ring, w, 0, 360))
        if hover:
            out.alpha_composite(self._ring((255, 255, 255), 1.4, 0, 360, glow=False, r=R + 0.6 * s))

        # the face: pops in on a change, breathes when ready, bounces with your voice
        base = round(self.D * 0.74)
        k = 1.0
        if since < 0.45:
            k = 0.55 + 0.45 * _ease_out_back(min(1.0, since / 0.45))
        bob = 0.0
        if state == "idle":
            bob = math.sin(t * 2.2) * 0.8 * s
        elif state == "listening":
            bob = math.sin(t * 9) * (0.6 + 2.4 * level) * s
            k *= 1 + 0.06 * round(level * 4) / 4
        elif state in SPIN:
            bob = math.sin(t * 5) * 1.0 * s
        fs = max(8, round(base * k))
        name = "blink" if state == "idle" and (t % 4.2) < 0.14 else face
        em = art.emoji(name, fs)
        out.alpha_composite(em, (round(c - fs / 2), round(c - fs / 2 + bob)))

        # the glass sweep, over the face like a reflection
        period = 5.0 if state in ("idle", "muted") else 2.6
        sw = self.sweep(((t % period) / period) * 1.6)
        if sw is not None:
            out.alpha_composite(sw)

        if state == "done" and since < 1.0:  # sparkles
            d2 = ImageDraw.Draw(out)
            for j in range(8):
                ang = j * 0.785 + 0.3
                rad = R + 4 * s + since * 18 * s
                sx, sy = c + math.cos(ang) * rad, c + math.sin(ang) * rad
                r = max(1.0, 2.8 * s * (1 - since))
                d2.ellipse((sx - r, sy - r, sx + r, sy + r), fill=(255, 196, 0) if j % 2 else ring)

        if state in BUSY:
            out.alpha_composite(self.badge())
        if dx:
            out = _shift(out, dx)
        return out


_logged: dict[str, int] = {}


def _log(text: str) -> None:
    """Orb problems go to orb.log in WinFall's data folder (each one a few times at most)."""
    n = _logged.get(text, 0)
    if n >= 3:
        return
    _logged[text] = n + 1
    try:
        from .config import data_dir

        with open(data_dir() / "orb.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")
    except Exception:  # noqa: BLE001
        print("orb:", text, file=sys.stderr)


def _shift(im: Image.Image, dx: int) -> Image.Image:
    out = Image.new("RGBA", im.size, (0, 0, 0, 0))
    out.alpha_composite(im, (max(0, dx), 0), (max(0, -dx), 0))
    return out


def render_caption(text: str, scale: float, max_w: int) -> Image.Image:
    """A small glass chip with the caption text."""
    s = scale
    f = _font(round(12.5 * s), True)
    t = text
    while t and f.getlength(t) > max_w - 34 * s:
        t = t[:-1]
    if t != text:
        t = t.rstrip() + "\u2026"
    tw = f.getlength(t)
    w, h = round(tw + 26 * s), round(28 * s)
    pad = round(8 * s)
    im = Image.new("RGBA", (w + pad * 2, h + pad * 2), (0, 0, 0, 0))
    sh = Image.new("L", im.size, 0)
    ImageDraw.Draw(sh).rounded_rectangle((pad, pad + 2 * s, pad + w, pad + h + 2 * s), radius=h / 2, fill=60)
    sh = sh.filter(ImageFilter.GaussianBlur(4 * s))
    im.paste((10, 16, 40, 255), (0, 0), sh)
    im.putalpha(sh)
    k = 3
    chip = Image.new("RGBA", (w * k, h * k), (0, 0, 0, 0))
    ImageDraw.Draw(chip).rounded_rectangle((0, 0, w * k - 1, h * k - 1), radius=h * k / 2,
                                           fill=(255, 255, 255, 242), outline=(20, 30, 60, 40), width=k)
    chip = chip.resize((w, h), Image.LANCZOS)
    im.alpha_composite(chip, (pad, pad))
    ImageDraw.Draw(im).text((pad + w / 2, pad + h / 2), t, font=f, fill=TEXT, anchor="mm")
    return im


# kept for older code and tests
class OrbView(GlassOrb):
    def frame(self, state, caption, level, t) -> Image.Image:
        fg = self.render(state, level, t)
        bg = Image.new("RGBA", fg.size, KEY_RGB + (255,))
        bg.alpha_composite(fg)
        return bg.convert("RGB")


# ======================================================================================
# the window (Windows): layered, own thread, own message loop
# ======================================================================================
class _NativeOrb(threading.Thread):
    def __init__(self, bar: "PillBar", x: int, y: int, scale: float) -> None:
        super().__init__(daemon=True, name="winfall-orb")
        self.bar = bar
        self.x, self.y = x, y
        self.view = GlassOrb(scale)
        self.hwnd = 0
        self.cap_hwnd = 0
        self.ready = threading.Event()
        self._cap_key = None
        self.fx_hwnd = 0
        self._fx: Celebration | None = None
        self._fx_shown = False
        self._drag = None
        self._tracking = False
        self.visible = True

    # ---- Win32 plumbing -------------------------------------------------------------
    def _setup(self) -> None:
        import ctypes as C
        from ctypes import wintypes as W

        self.C, self.W = C, W
        u = C.WinDLL("user32", use_last_error=True)
        g = C.WinDLL("gdi32", use_last_error=True)
        k = C.WinDLL("kernel32", use_last_error=True)
        self.u, self.g = u, g
        LRESULT = C.c_ssize_t
        self.WNDPROC = C.WINFUNCTYPE(LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)

        class WNDCLASSEXW(C.Structure):
            _fields_ = [("cbSize", W.UINT), ("style", W.UINT), ("lpfnWndProc", self.WNDPROC),
                        ("cbClsExtra", C.c_int), ("cbWndExtra", C.c_int), ("hInstance", W.HINSTANCE),
                        ("hIcon", W.HICON), ("hCursor", W.HANDLE), ("hbrBackground", W.HBRUSH),
                        ("lpszMenuName", W.LPCWSTR), ("lpszClassName", W.LPCWSTR), ("hIconSm", W.HICON)]

        class BITMAPINFOHEADER(C.Structure):
            _fields_ = [("biSize", W.DWORD), ("biWidth", W.LONG), ("biHeight", W.LONG), ("biPlanes", W.WORD),
                        ("biBitCount", W.WORD), ("biCompression", W.DWORD), ("biSizeImage", W.DWORD),
                        ("biXPelsPerMeter", W.LONG), ("biYPelsPerMeter", W.LONG), ("biClrUsed", W.DWORD),
                        ("biClrImportant", W.DWORD)]

        class BLENDFUNCTION(C.Structure):
            _fields_ = [("BlendOp", C.c_ubyte), ("BlendFlags", C.c_ubyte), ("SourceConstantAlpha", C.c_ubyte),
                        ("AlphaFormat", C.c_ubyte)]

        class TRACKMOUSEEVENT(C.Structure):
            _fields_ = [("cbSize", W.DWORD), ("dwFlags", W.DWORD), ("hwndTrack", W.HWND), ("dwHoverTime", W.DWORD)]

        self.BITMAPINFOHEADER, self.BLENDFUNCTION, self.TRACKMOUSEEVENT = BITMAPINFOHEADER, BLENDFUNCTION, TRACKMOUSEEVENT
        u.DefWindowProcW.argtypes = (W.HWND, W.UINT, W.WPARAM, W.LPARAM)
        u.DefWindowProcW.restype = LRESULT
        u.RegisterClassExW.argtypes = (C.POINTER(WNDCLASSEXW),)
        u.RegisterClassExW.restype = W.ATOM
        u.CreateWindowExW.argtypes = (W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, C.c_int, C.c_int, C.c_int, C.c_int,
                                      W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID)
        u.CreateWindowExW.restype = W.HWND
        u.LoadCursorW.argtypes = (W.HINSTANCE, C.c_void_p)
        u.LoadCursorW.restype = W.HANDLE
        u.SetCursor.argtypes = (W.HANDLE,)
        u.GetDC.argtypes = (W.HWND,)
        u.GetDC.restype = W.HDC
        u.ReleaseDC.argtypes = (W.HWND, W.HDC)
        u.UpdateLayeredWindow.argtypes = (W.HWND, W.HDC, C.POINTER(W.POINT), C.POINTER(W.SIZE), W.HDC,
                                          C.POINTER(W.POINT), W.COLORREF, C.POINTER(BLENDFUNCTION), W.DWORD)
        u.UpdateLayeredWindow.restype = W.BOOL
        u.SetWindowPos.argtypes = (W.HWND, W.HWND, C.c_int, C.c_int, C.c_int, C.c_int, W.UINT)
        u.ShowWindow.argtypes = (W.HWND, C.c_int)
        u.SetTimer.argtypes = (W.HWND, C.c_size_t, W.UINT, C.c_void_p)
        u.SetTimer.restype = C.c_size_t
        u.PostMessageW.argtypes = (W.HWND, W.UINT, W.WPARAM, W.LPARAM)
        u.GetMessageW.argtypes = (C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT)
        u.TranslateMessage.argtypes = (C.POINTER(W.MSG),)
        u.DispatchMessageW.argtypes = (C.POINTER(W.MSG),)
        u.DispatchMessageW.restype = LRESULT
        u.SetCapture.argtypes = (W.HWND,)
        u.SetCapture.restype = W.HWND
        u.GetCursorPos.argtypes = (C.POINTER(W.POINT),)
        u.TrackMouseEvent.argtypes = (C.POINTER(TRACKMOUSEEVENT),)
        u.CreatePopupMenu.restype = W.HMENU
        u.AppendMenuW.argtypes = (W.HMENU, W.UINT, C.c_size_t, W.LPCWSTR)
        u.TrackPopupMenuEx.argtypes = (W.HMENU, W.UINT, C.c_int, C.c_int, W.HWND, C.c_void_p)
        u.TrackPopupMenuEx.restype = W.BOOL
        u.DestroyMenu.argtypes = (W.HMENU,)
        u.SetForegroundWindow.argtypes = (W.HWND,)
        u.GetForegroundWindow.restype = W.HWND
        u.DestroyWindow.argtypes = (W.HWND,)
        u.SetWindowDisplayAffinity.argtypes = (W.HWND, W.DWORD)
        g.CreateCompatibleDC.argtypes = (W.HDC,)
        g.CreateCompatibleDC.restype = W.HDC
        g.CreateDIBSection.argtypes = (W.HDC, C.c_void_p, W.UINT, C.POINTER(C.c_void_p), W.HANDLE, W.DWORD)
        g.CreateDIBSection.restype = W.HBITMAP
        g.SelectObject.argtypes = (W.HDC, W.HGDIOBJ)
        g.SelectObject.restype = W.HGDIOBJ
        g.DeleteObject.argtypes = (W.HGDIOBJ,)
        g.DeleteDC.argtypes = (W.HDC,)
        k.GetModuleHandleW.argtypes = (W.LPCWSTR,)
        k.GetModuleHandleW.restype = W.HMODULE

        self._proc = self.WNDPROC(self._wndproc)  # keep a reference
        hinst = k.GetModuleHandleW(None)
        self.cls = "WinFallOrb%d" % id(self)
        wc = WNDCLASSEXW()
        wc.cbSize = C.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._proc
        wc.hInstance = hinst
        wc.hCursor = u.LoadCursorW(None, C.c_void_p(32649))  # hand
        wc.lpszClassName = self.cls
        if not u.RegisterClassExW(C.byref(wc)):
            raise OSError("RegisterClassExW failed")
        ex = 0x00080000 | 0x00000008 | 0x00000080 | 0x08000000  # LAYERED | TOPMOST | TOOLWINDOW | NOACTIVATE
        A = self.view.A
        # the celebration window: click-through, made first so the orb stays above it
        self.fx_hwnd = u.CreateWindowExW(ex | 0x20, self.cls, "WinFall celebration", 0x80000000, self.x, self.y,
                                         10, 10, None, None, hinst, None)
        self.hwnd = u.CreateWindowExW(ex, self.cls, "WinFall", 0x80000000, self.x, self.y, A, A,
                                      None, None, hinst, None)
        self.cap_hwnd = u.CreateWindowExW(ex | 0x20, self.cls, "WinFall caption", 0x80000000, self.x, self.y, 10, 10,
                                          None, None, hinst, None)  # caption: click-through (TRANSPARENT)
        if not self.hwnd:
            raise OSError("CreateWindowExW failed")
        for h in (self.hwnd, self.cap_hwnd, self.fx_hwnd):
            if h:
                u.SetWindowDisplayAffinity(h, 0x11)  # not in screenshots (the model never sees the orb)
        self.hand = wc.hCursor
        self.screen_dc = u.GetDC(None)
        self.mem_dc = g.CreateCompatibleDC(self.screen_dc)
        self._dib = {}

    def _blit(self, hwnd, im: Image.Image, x: int, y: int) -> None:
        """Show an RGBA image in a layered window (premultiplied BGRA)."""
        C, W, u, g = self.C, self.W, self.u, self.g
        w, h = im.size
        key = (hwnd, w, h)
        if key not in self._dib:
            for kk in [kk for kk in self._dib if kk[0] == hwnd]:
                g.DeleteObject(self._dib.pop(kk)[0])
            bi = self.BITMAPINFOHEADER()
            bi.biSize = C.sizeof(bi)
            bi.biWidth, bi.biHeight, bi.biPlanes, bi.biBitCount = w, -h, 1, 32
            bits = C.c_void_p()
            hbmp = g.CreateDIBSection(self.screen_dc, C.byref(bi), 0, C.byref(bits), None, 0)
            self._dib[key] = (hbmp, bits)
        hbmp, bits = self._dib[key]
        a = im.getchannel("A")
        r, gg, b = (ImageChops.multiply(ch, a) for ch in im.convert("RGB").split())
        data = Image.merge("RGBA", (b, gg, r, a)).tobytes()  # premultiplied, BGRA byte order
        C.memmove(bits, data, len(data))
        old = g.SelectObject(self.mem_dc, hbmp)
        blend = self.BLENDFUNCTION(0, 0, 255, 1)
        ok = u.UpdateLayeredWindow(hwnd, self.screen_dc, C.byref(W.POINT(x, y)), C.byref(W.SIZE(w, h)),
                                   self.mem_dc, C.byref(W.POINT(0, 0)), 0, C.byref(blend), 2)
        g.SelectObject(self.mem_dc, old)
        return bool(ok)

    # ---- loop -------------------------------------------------------------------------
    def run(self) -> None:
        try:
            self._setup()
            first = self.view.render(self.bar.state, 0.0, time.monotonic())
            if not self._blit(self.hwnd, first, self.x, self.y):
                raise OSError(f"UpdateLayeredWindow failed ({self.C.get_last_error()})")
        except Exception as e:  # noqa: BLE001
            _log(f"native orb failed, using the simple one: {e}")
            try:
                if self.hwnd:
                    self.u.DestroyWindow(self.hwnd)
            except Exception:  # noqa: BLE001
                pass
            self.hwnd = 0
            self.ready.set()
            return
        u, C, W = self.u, self.C, self.W
        u.ShowWindow(self.hwnd, 4)  # SW_SHOWNOACTIVATE
        u.SetTimer(self.hwnd, 1, 33, None)
        self.ready.set()
        msg = W.MSG()
        while u.GetMessageW(C.byref(msg), None, 0, 0) > 0:
            u.TranslateMessage(C.byref(msg))
            u.DispatchMessageW(C.byref(msg))

    def post(self, code: int) -> None:
        if self.hwnd:
            self.u.PostMessageW(self.hwnd, 0x8000 + code, 0, 0)

    _last_draw = 0.0
    _last_top = 0.0

    def _draw(self, force: bool = False) -> None:
        bar, now = self.bar, time.monotonic()
        bar._expire(now)
        celebrating = bar.celebrate_at and now - bar.celebrate_at < CELEBRATE_S
        active = bar.state not in ("idle", "muted") or now - self.view.changed_at < 1.1 or bar.hover or celebrating
        interval = 1 / 30 if active else 1 / 15
        if not force and now - self._last_draw < interval:
            return
        self._last_draw = now
        if not self.visible:
            return
        lvl = bar.level() if bar.state == "listening" else 0.0
        try:
            self._celebrate(now)
            im = self.view.render(bar.state, lvl, now, bar.hover)
            self._blit(self.hwnd, im, self.x, self.y)
            self._caption(bar.caption(now))
        except Exception as e:  # noqa: BLE001
            _log(f"draw: {e}")
        if now - self._last_top > 2.0:
            self._last_top = now
            for h in (self.hwnd, self.cap_hwnd if self._cap_key else 0):
                if h:
                    self.u.SetWindowPos(h, self.W.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)  # TOPMOST

    def _celebrate(self, now: float) -> None:
        """Confetti around the orb when a task is done (its own click-through window)."""
        bar = self.bar
        if not self.fx_hwnd:
            return
        t = now - bar.celebrate_at if bar.celebrate_at else -1.0
        if t < 0 or t >= CELEBRATE_S:
            if self._fx_shown:
                self.u.ShowWindow(self.fx_hwnd, 0)
                self._fx_shown = False
            self._fx = None
            return
        if self._fx is None or self._fx_started != bar.celebrate_at:
            self._fx = Celebration(self.view.s, self.view.R)
            self._fx_started = bar.celebrate_at
        fx = self._fx
        im = fx.frame(t)
        if im is None:
            return
        x = round(self.x + self.view.c - fx.cx)
        y = round(self.y + self.view.c - fx.cy)
        self._blit(self.fx_hwnd, im, x, y)
        if not self._fx_shown:
            self.u.ShowWindow(self.fx_hwnd, 4)  # SW_SHOWNOACTIVATE
            flags = 0x0001 | 0x0002 | 0x0010
            self.u.SetWindowPos(self.fx_hwnd, self.W.HWND(-1), 0, 0, 0, 0, flags)
            self.u.SetWindowPos(self.hwnd, self.W.HWND(-1), 0, 0, 0, 0, flags)  # the orb on top of it
            self._fx_shown = True

    _fx_started = 0.0

    def _caption(self, text: str) -> None:
        u = self.u
        if not text:
            if self._cap_key is not None:
                u.ShowWindow(self.cap_hwnd, 0)
                self._cap_key = None
            return
        mon = self.bar._monitor_at(self.x + self.view.A // 2, self.y + self.view.A // 2)
        below = self.y + self.view.A / 2 < mon["top"] + mon["height"] / 2
        key = (text, self.x, self.y)
        if key == self._cap_key:
            return
        im = render_caption(text, self.view.s, round(320 * self.view.s))
        cx = self.x + self.view.A // 2 - im.width // 2
        gap = round(self.view.c + self.view.R + 2 * self.view.s)
        cy = self.y + gap - round(4 * self.view.s) if below else self.y + self.view.A - gap - im.height + round(4 * self.view.s)
        cx = max(mon["left"], min(cx, mon["left"] + mon["width"] - im.width))
        self._blit(self.cap_hwnd, im, cx, cy)
        if self._cap_key is None:
            u.ShowWindow(self.cap_hwnd, 4)
        self._cap_key = key

    def _move(self, x: int, y: int) -> None:
        self.x, self.y = x, y
        self.u.SetWindowPos(self.hwnd, self.W.HWND(-1), x, y, 0, 0, 0x0001 | 0x0010)
        self._cap_key = None if self._cap_key is None else ("", 0, 0)

    def _cursor(self) -> tuple[int, int]:
        p = self.W.POINT()
        self.u.GetCursorPos(self.C.byref(p))
        return p.x, p.y

    def _wndproc(self, hwnd, msg, wp, lp):
        try:
            r = self._handle(hwnd, msg, wp, lp)
            if r is not None:
                return r
        except Exception as e:  # noqa: BLE001
            _log(f"message {msg:#x}: {e}")
        return self.u.DefWindowProcW(hwnd, msg, wp, lp)

    def _handle(self, hwnd, msg, wp, lp):
        u, C = self.u, self.C
        if msg == 0x0021:  # WM_MOUSEACTIVATE: clicks never take the focus from your app
            return 3
        if not self.hwnd or hwnd != self.hwnd:
            return None  # still being created, or the caption window: Windows' defaults
        if msg == 0x0113:  # WM_TIMER
            self._draw()
            return 0
        if msg == 0x0020:  # WM_SETCURSOR
            u.SetCursor(self.hand)
            return 1
        if msg >= 0x8000:  # our own: 1 redraw, 2 move, 3 show, 4 hide, 5 rescale, 9 quit
            code = msg - 0x8000
            if code == 1:
                self._draw(force=True)
            elif code == 2:
                self._move(*self.bar._target)
                self._draw(force=True)
            elif code == 3:
                self.visible = True
                u.ShowWindow(self.hwnd, 4)
                self._draw(force=True)
            elif code == 4:
                self.visible = False
                u.ShowWindow(self.hwnd, 0)
                u.ShowWindow(self.cap_hwnd, 0)
                if self.fx_hwnd:
                    u.ShowWindow(self.fx_hwnd, 0)
                    self._fx_shown = False
                self._cap_key = None
            elif code == 9:
                if self.fx_hwnd:
                    u.DestroyWindow(self.fx_hwnd)
                u.DestroyWindow(self.cap_hwnd)
                u.DestroyWindow(self.hwnd)
            return 0
        if msg == 0x0002:  # WM_DESTROY
            u.PostQuitMessage(0)
            return 0
        x = C.c_short(lp & 0xFFFF).value
        y = C.c_short((lp >> 16) & 0xFFFF).value
        v = self.view
        if msg == 0x0200:  # WM_MOUSEMOVE
            if not self._tracking:
                tme = self.TRACKMOUSEEVENT(C.sizeof(self.TRACKMOUSEEVENT), 0x2, hwnd, 0)
                u.TrackMouseEvent(C.byref(tme))
                self._tracking = True
            on = v.on_glass(x, y)
            if on != self.bar.hover:
                self.bar.hover = on
                self._draw(force=True)
            if self._drag:
                sx, sy, wx, wy, moved = self._drag
                cx, cy = self._cursor()
                dx, dy = cx - sx, cy - sy
                if moved or abs(dx) + abs(dy) > 5:
                    self._drag = (sx, sy, wx, wy, True)
                    self._move(wx + dx, wy + dy)
                    self._draw(force=True)
            return 0
        if msg == 0x02A3:  # WM_MOUSELEAVE
            self._tracking = False
            if self.bar.hover:
                self.bar.hover = False
                self._draw(force=True)
            return 0
        if msg == 0x0201:  # WM_LBUTTONDOWN
            if not (v.on_glass(x, y) or (self.bar.state in BUSY and v.on_stop(x, y))):
                return 0
            u.SetCapture(hwnd)
            cx, cy = self._cursor()
            self._drag = (cx, cy, self.x, self.y, False)
            return 0
        if msg == 0x0202:  # WM_LBUTTONUP
            drag, self._drag = self._drag, None
            u.ReleaseCapture()
            if not drag:
                return 0
            if drag[4]:
                nx, ny = self.bar._snap(self.x, self.y)
                if (nx, ny) != (self.x, self.y):
                    self._move(nx, ny)
                self.bar._moved(self.x, self.y)
                self._rescale_if_needed()
                return 0
            if self.bar.state in BUSY and v.on_stop(x, y):
                self.bar._call(self.bar.on_stop)
            else:
                self._menu()
            return 0
        if msg == 0x0205:  # WM_RBUTTONUP
            if v.on_glass(x, y):
                self._menu()
            return 0
        return None

    def _rescale_if_needed(self) -> None:
        mon = self.bar._monitor_at(self.x + self.view.A // 2, self.y + self.view.A // 2)
        sc = mon.get("scale", 1.0)
        if abs(sc - self.view.s) > 0.01:
            old = self.view.A
            self.view = GlassOrb(sc)
            self.view.changed_at = time.monotonic()
            d = (old - self.view.A) // 2
            self.u.SetWindowPos(self.hwnd, self.W.HWND(-1), self.x + d, self.y + d, self.view.A, self.view.A, 0x0010)
            self.x, self.y = self.x + d, self.y + d
            self._draw(force=True)

    def _menu(self) -> None:
        """Every action, as a native Windows menu next to the orb."""
        u = self.u
        items = list(self.bar.menu_items())
        if not items:
            return
        h = u.CreatePopupMenu()
        acts = {}
        for i, (label, fn) in enumerate(items, 1):
            if label == "-":
                u.AppendMenuW(h, 0x0800, 0, None)
            else:
                u.AppendMenuW(h, 0, i, label)
                acts[i] = fn
        prev = u.GetForegroundWindow()
        u.SetForegroundWindow(self.hwnd)  # needed for the menu to close when you click elsewhere
        cx, cy = self._cursor()
        mon = self.bar._monitor_at(cx, cy)
        flags = 0x0100 | 0x0080 | 0x0002  # RETURNCMD | NONOTIFY | RIGHTBUTTON
        if cy > mon["top"] + mon["height"] / 2:
            flags |= 0x0020  # open upwards near the bottom
        px = self.x + self.view.A // 2
        py = self.y + round(self.view.c + self.view.R + 6 * self.view.s) if not flags & 0x0020 else \
            self.y + round(self.view.c - self.view.R - 6 * self.view.s)
        choice = u.TrackPopupMenuEx(h, flags | 0x0004, px, py, self.hwnd, None)  # centred under the orb
        u.PostMessageW(self.hwnd, 0, 0, 0)
        u.DestroyMenu(h)
        fn = acts.get(int(choice))
        label = next((lb for i, (lb, _) in enumerate(items, 1) if i == int(choice)), "")
        keeps_focus = fn is not None and ("Open" in label or "Settings" in label)
        if prev and not keeps_focus:
            u.SetForegroundWindow(prev)  # give the keyboard back to your app
        if fn:
            self.bar._call(fn)


# ======================================================================================
# the orb as the app sees it
# ======================================================================================
class PillBar:
    """The WinFall orb. (Named PillBar for the rest of the app.)

    on_click: open WinFall (also the first menu item); on_stop: the red badge;
    menu: a callable returning [(label, fn) | ("-", None)] for the action menu.
    """

    def __init__(self, root: tk.Misc, on_click, level=lambda: 0.0, pos=None, on_moved=None, on_stop=None,
                 menu=None) -> None:
        self.root = root
        self.on_click = on_click
        self.on_stop = on_stop or (lambda: None)
        self.on_moved = on_moved or (lambda xy: None)
        self.menu_items = menu or (lambda: [])
        self.level = level
        self.state = "idle"
        self.text = ""
        self.until = 0.0
        self.fallback = "idle"
        self.visible = True
        self.hover = False
        self.show_caption_until = 0.0
        self.celebrate_at = 0.0
        self._q: queue.SimpleQueue = queue.SimpleQueue()
        self._lock = threading.Lock()
        mon = self._main_monitor()
        scale = mon.get("scale", 1.0)
        probe = GlassOrb(scale)
        x, y = self._place(mon, pos, probe)
        self._target = (x, y)
        self.native = None
        self.tkwin = None
        if WIN:
            n = _NativeOrb(self, x, y, scale)
            n.start()
            n.ready.wait(5)
            if n.hwnd:
                self.native = n
        if self.native is None:
            self._tk_fallback(probe, x, y)
        self._pump()

    @property
    def view(self) -> GlassOrb:
        return self.native.view if self.native else self._tkview

    # ---- callbacks run on the Tk thread ------------------------------------------------
    def _call(self, fn) -> None:
        self._q.put(fn)

    def _pump(self) -> None:
        try:
            while True:
                fn = self._q.get_nowait()
                try:
                    fn()
                except Exception as e:  # noqa: BLE001
                    _log(f"action: {e}")
        except queue.Empty:
            pass
        try:
            self.root.after(30, self._pump)
        except tk.TclError:
            pass

    # ---- where ------------------------------------------------------------------------
    def _monitors(self) -> list[dict]:
        if WIN:
            from . import win32

            try:
                m = win32.monitors()
                if m:
                    return m
            except Exception:
                pass
        try:
            w, h = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        except Exception:
            w, h = 1920, 1080
        return [{"left": 0, "top": 0, "width": w, "height": h, "work_top": 0, "scale": 1.0, "primary": True}]

    def _main_monitor(self) -> dict:
        mons = self._monitors()
        return next((m for m in mons if m.get("primary")), mons[0])

    def _monitor_at(self, x: int, y: int) -> dict:
        mons = self._monitors()
        for m in mons:
            if m["left"] <= x < m["left"] + m["width"] and m["top"] <= y < m["top"] + m["height"]:
                return m
        return min(mons, key=lambda m: math.dist((x, y), (m["left"] + m["width"] / 2, m["top"] + m["height"] / 2)))

    def _place(self, mon: dict, pos, v: GlassOrb) -> tuple[int, int]:
        if pos and len(pos) == 2:
            x, y = int(pos[0]), int(pos[1])
            for m in self._monitors():
                if m["left"] <= x + v.c < m["left"] + m["width"] and m["top"] <= y + v.c < m["top"] + m["height"]:
                    return x, y
        top = mon.get("work_top", mon["top"])
        return mon["left"] + (mon["width"] - v.A) // 2, round(top + 6 * v.s - (v.c - v.R))

    def _snap(self, x: int, y: int) -> tuple[int, int]:
        """Dropped near the top or bottom edge: snap to it."""
        v = self.view
        m = self._monitor_at(round(x + v.c), round(y + v.c))
        top = m.get("work_top", m["top"])
        cy = y + v.c
        if cy - top < 80 * v.s:
            y = round(top + 6 * v.s - (v.c - v.R))
        elif m["top"] + m["height"] - cy < 120 * v.s:
            y = round(m["top"] + m["height"] - 56 * v.s - v.c - v.R)
        x = max(m["left"] - round(v.c - v.R), min(x, m["left"] + m["width"] - round(v.c + v.R)))
        return x, y

    def _moved(self, x: int, y: int) -> None:
        self._target = (x, y)
        self._call(lambda: self.on_moved([x, y]))

    def reset_position(self) -> None:
        x, y = self._place(self._main_monitor(), None, self.view)
        self._target = (x, y)
        if self.native:
            self.native.post(2)
        elif self.tkwin:
            self.tkwin.geometry(f"+{x}+{y}")
        self.on_moved([])

    # ---- state ---------------------------------------------------------------------------
    def set(self, state: str, text: str = "", hold: float = 0.0, fallback: str = "idle") -> None:
        """Show a state; with hold > 0, return to `fallback` after that many seconds."""
        with self._lock:
            if state != self.state:
                self.view.changed_at = time.monotonic()
            self.state, self.text = state, text
            self.until = time.monotonic() + hold if hold else 0.0
            self.fallback = fallback
            if state in ("done", "error") and text:
                self.show_caption_until = time.monotonic() + max(4.0, hold)
        if self.native:
            self.native.post(1)

    def celebrate(self) -> None:
        """Confetti, rings and stars around the orb for a few seconds: the task is done."""
        self.celebrate_at = time.monotonic()
        if self.native:
            self.native.post(1)

    def _expire(self, now: float) -> None:
        with self._lock:
            if self.until and now >= self.until:
                self.until = 0.0
                if self.fallback != self.state:
                    self.view.changed_at = now
                self.state, self.text = self.fallback, ""

    def caption(self, now: float) -> str:
        words = self.text or LOOK.get(self.state, LOOK["idle"])[2]
        if self.hover or now < self.show_caption_until:
            return words
        return ""

    def show(self, on: bool) -> None:
        self.visible = on
        if self.native:
            self.native.post(3 if on else 4)
        elif self.tkwin:
            (self.tkwin.deiconify if on else self.tkwin.withdraw)()

    def contains(self, x: int, y: int) -> bool:
        """Is this screen point on the orb's glass?"""
        n = self.native
        if not n or not n.visible:
            return False
        v = n.view
        return math.dist((x, y), (n.x + v.c, n.y + v.c)) <= v.R + 16 * v.s

    def reset_position_menu(self):
        return ("Move to the top centre", self.reset_position)

    def destroy(self) -> None:
        if self.native:
            self.native.post(9)
        if self.tkwin:
            try:
                self.tkwin.destroy()
            except tk.TclError:
                pass

    # ---- Tk fallback (not Windows) --------------------------------------------------------
    def _tk_fallback(self, view: GlassOrb, x: int, y: int) -> None:
        from PIL import ImageTk

        self._ImageTk = ImageTk
        self._tkview = view
        cw = max(view.A, round(330 * view.s))
        self._cw = cw
        self.tkwin = w = tk.Toplevel(self.root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=KEY_HEX)
        if WIN:
            w.attributes("-transparentcolor", KEY_HEX)
        w.geometry(f"{cw}x{view.A + round(46 * view.s)}+{x - (cw - view.A) // 2}+{y}")
        self.label = tk.Label(w, bd=0, bg=KEY_HEX, cursor="hand2")
        self.label.pack()
        self.label.bind("<ButtonRelease-1>", self._tk_release)
        self.label.bind("<ButtonRelease-3>", lambda e: self._tk_menu(e))
        self.label.bind("<Enter>", lambda e: setattr(self, "hover", True))
        self.label.bind("<Leave>", lambda e: setattr(self, "hover", False))
        self._tk_tick()

    def tk_frame(self, now: float) -> Image.Image:
        v = self._tkview
        cw = self._cw
        im = Image.new("RGBA", (cw, v.A + round(46 * v.s)), KEY_RGB + (255,))
        lvl = self.level() if self.state == "listening" else 0.0
        im.alpha_composite(v.render(self.state, lvl, now, self.hover), ((cw - v.A) // 2, 0))
        cap = self.caption(now)
        if cap:
            c = render_caption(cap, v.s, cw)
            im.alpha_composite(c, ((cw - c.width) // 2, round(v.c + v.R - 2 * v.s)))
        return im.convert("RGB")

    def _tk_tick(self) -> None:
        now = time.monotonic()
        self._expire(now)
        try:
            self.photo = self._ImageTk.PhotoImage(self.tk_frame(now))
            self.label.configure(image=self.photo)
            self.root.after(66, self._tk_tick)
        except tk.TclError:
            pass

    def _tk_release(self, e) -> None:
        v = self._tkview
        x = e.x - (self._cw - v.A) // 2
        if self.state in BUSY and v.on_stop(x, e.y):
            self.on_stop()
        elif v.on_glass(x, e.y):
            self._tk_menu(e)

    def _tk_menu(self, e) -> None:
        items = self.menu_items()
        if not items:
            return
        m = tk.Menu(self.tkwin, tearoff=0)
        for label, fn in items:
            if label == "-":
                m.add_separator()
            else:
                m.add_command(label=label, command=fn)
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()
