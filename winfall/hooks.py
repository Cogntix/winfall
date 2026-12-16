"""Low-level keyboard and mouse hooks on their own thread.

- Esc twice within one second: stop everything.
- Push to talk: hold the talk hotkey (Ctrl+Space by default), let go when done.
- Panel hotkey (Ctrl+Alt+W): show or hide the command bar.
- Takeover: while armed, real mouse movement, clicks or keys from the user
  (not our own tagged input) call on_user_input, so the agent stops.

Callbacks run on the hook thread and must return quickly.
"""

from __future__ import annotations

import ctypes
import math
import sys
import threading
import time
from collections.abc import Callable
from ctypes import wintypes

if sys.platform != "win32":  # pragma: no cover
    raise ImportError("winfall.hooks is Windows-only")

from . import win32
from .commands import MODIFIERS, parse_combo

user32 = win32.user32
kernel32 = win32.kernel32

WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x100, 0x101, 0x104, 0x105
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN, WM_MOUSEWHEEL = 0x200, 0x201, 0x204, 0x207, 0x20A
WM_QUIT = 0x12
LRESULT = ctypes.c_ssize_t


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", win32.ULONG_PTR)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", win32.ULONG_PTR)]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD)
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = (wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = (wintypes.HHOOK,)
user32.PostThreadMessageW.argtypes = (wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

# Left/right variants of modifiers, folded to one name.
_MOD_VKS = {
    0x11: "ctrl", 0xA2: "ctrl", 0xA3: "ctrl",
    0x12: "alt", 0xA4: "alt", 0xA5: "alt",
    0x10: "shift", 0xA0: "shift", 0xA1: "shift",
    0x5B: "win", 0x5C: "win",
}
VK_ESCAPE = 0x1B


def _hotkey(spec: str) -> tuple[frozenset[str], int]:
    keys = parse_combo(spec)
    mods = frozenset(k for k in keys if k in MODIFIERS)
    rest = [k for k in keys if k not in MODIFIERS]
    if not rest:
        raise ValueError(f"hotkey {spec!r} needs a non-modifier key")
    vk, _ = win32.vk_for(rest[0])
    return mods, vk


class Hooks:
    def __init__(
        self,
        on_stop: Callable[[], None],
        on_talk: Callable[[bool], None] | None = None,
        on_panel: Callable[[], None] | None = None,
        on_user_input: Callable[[str], None] | None = None,
        talk_hotkey: str = "ctrl+space",
        panel_hotkey: str = "ctrl+alt+w",
        pointer_tolerance: int = 6,
    ) -> None:
        self.on_stop, self.on_talk, self.on_panel, self.on_user_input = on_stop, on_talk, on_panel, on_user_input
        self.talk = _hotkey(talk_hotkey) if talk_hotkey else None
        self.panel = _hotkey(panel_hotkey) if panel_hotkey else None
        self.tolerance = pointer_tolerance
        self._mods: set[str] = set()
        self._talking = False
        self._esc_times: list[float] = []
        self._armed = False
        self._anchor: tuple[int, int] | None = None
        self._thread: threading.Thread | None = None
        self._tid = 0
        self._ready = threading.Event()
        self._kproc = HOOKPROC(self._keyboard)
        self._mproc = HOOKPROC(self._mouse)
        self._hooks: list = []
        self.error: str = ""

    # ---- takeover watch -------------------------------------------------
    def arm(self) -> None:
        """Start treating real user input as 'take over'."""
        self._anchor = None
        self._armed = True

    def disarm(self) -> None:
        self._armed = False

    def _user(self, kind: str) -> None:
        if self._armed and self.on_user_input:
            self._armed = False  # report once
            try:
                self.on_user_input(kind)
            except Exception:
                pass

    # ---- hook procs --------------------------------------------------------
    def _keyboard(self, code, wparam, lparam):
        if code == 0:
            k = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            ours = k.dwExtraInfo == win32.OUR_TAG
            if not ours:
                down = wparam in (WM_KEYDOWN, WM_SYSKEYDOWN)
                vk = k.vkCode
                mod = _MOD_VKS.get(vk)
                if mod:
                    (self._mods.add if down else self._mods.discard)(mod)
                    if not down and self._talking and self.talk and mod in self.talk[0]:
                        self._end_talk()
                elif vk == VK_ESCAPE and down:
                    now = time.monotonic()
                    self._esc_times = [t for t in self._esc_times if now - t < 1.0] + [now]
                    if len(self._esc_times) >= 2:
                        self._esc_times = []
                        self._safe(self.on_stop)
                    if self._talking:
                        self._end_talk()
                elif self.talk and vk == self.talk[1] and (self._talking or (down and self.talk[0] <= self._mods)):
                    if down:
                        if not self._talking:
                            self._talking = True
                            self._safe(lambda: self.on_talk and self.on_talk(True))
                        return 1  # swallow the key (and its auto-repeat)
                    self._end_talk()
                    return 1
                elif self.panel and vk == self.panel[1] and down and self.panel[0] <= self._mods:
                    self._safe(lambda: self.on_panel and self.on_panel())
                    return 1
                else:
                    if down:
                        self._user("key")
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def _end_talk(self) -> None:
        self._talking = False
        self._safe(lambda: self.on_talk and self.on_talk(False))

    def _mouse(self, code, wparam, lparam):
        if code == 0 and self._armed:
            m = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            if m.dwExtraInfo != win32.OUR_TAG and not self._on_orb(m.pt.x, m.pt.y):
                if wparam == WM_MOUSEMOVE:
                    p = (m.pt.x, m.pt.y)
                    if self._anchor is None:
                        self._anchor = p
                    elif math.dist(p, self._anchor) > self.tolerance:
                        self._user("mouse")
                elif wparam in (WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN, WM_MOUSEWHEEL):
                    self._user("click")
        return user32.CallNextHookEx(None, code, wparam, lparam)

    ignore = None  # callable(x, y) -> True over the WinFall orb: using the orb is not "taking over"

    def _on_orb(self, x: int, y: int) -> bool:
        try:
            return bool(self.ignore and self.ignore(x, y))
        except Exception:
            return False

    @staticmethod
    def _safe(fn) -> None:
        try:
            fn()
        except Exception:
            pass

    # ---- thread ---------------------------------------------------------
    def start(self) -> bool:
        self._thread = threading.Thread(target=self._run, name="winfall-hooks", daemon=True)
        self._thread.start()
        self._ready.wait(3)
        return not self.error

    def _run(self) -> None:
        self._tid = kernel32.GetCurrentThreadId()
        hmod = kernel32.GetModuleHandleW(None)
        kh = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kproc, hmod, 0)
        mh = user32.SetWindowsHookExW(WH_MOUSE_LL, self._mproc, hmod, 0)
        if not kh:
            self.error = f"could not listen to the keyboard (error {ctypes.get_last_error()})"
        self._hooks = [h for h in (kh, mh) if h]
        self._ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        for h in self._hooks:
            user32.UnhookWindowsHookEx(h)

    def stop(self) -> None:
        if self._tid:
            user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
