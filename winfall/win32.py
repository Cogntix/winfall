"""Win32 helpers through ctypes: DPI awareness, input injection with SendInput,
the cursor, the foreground window, and overlay window styles.

Every injected event carries OUR_TAG in dwExtraInfo, so the low-level hooks in
hooks.py can tell our input from the user's.
"""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from ctypes import wintypes

if sys.platform != "win32":  # pragma: no cover - imported only on Windows
    raise ImportError("winfall.win32 is Windows-only")

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# Set by "stop" (voice, Esc twice, the orb, taking the mouse): every mouse and keyboard
# loop below checks it, so a long pen stroke or a long text stops mid-way, at once.
ABORT = threading.Event()


class Aborted(RuntimeError):
    pass


def _check() -> None:
    if ABORT.is_set():
        raise Aborted("stopped")


OUR_TAG = 0x0F4F1A11
ULONG_PTR = ctypes.c_size_t

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP = 0x0008, 0x0010
MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP = 0x0020, 0x0040
MOUSEEVENTF_WHEEL, MOUSEEVENTF_HWHEEL = 0x0800, 0x1000
MOUSEEVENTF_VIRTUALDESK, MOUSEEVENTF_ABSOLUTE = 0x4000, 0x8000
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x0001, 0x0002, 0x0004
WHEEL_DELTA = 120
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wintypes.UINT
user32.GetSystemMetrics.argtypes = (ctypes.c_int,)
user32.VkKeyScanW.argtypes = (wintypes.WCHAR,)
user32.VkKeyScanW.restype = ctypes.c_short
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.GetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int)
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
user32.GetAncestor.restype = wintypes.HWND
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))

VK = {
    "ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B,
    "enter": 0x0D, "tab": 0x09, "space": 0x20, "backspace": 0x08, "delete": 0x2E, "escape": 0x1B,
    "insert": 0x2D, "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22, "capslock": 0x14, "printscreen": 0x2C, "menu": 0x5D,
    "volumeup": 0xAF, "volumedown": 0xAE, "volumemute": 0xAD, "playpause": 0xB3, "nexttrack": 0xB0,
    "prevtrack": 0xB1,
    **{f"f{i}": 0x6F + i for i in range(1, 25)},
}
EXTENDED = {0x2E, 0x2D, 0x26, 0x28, 0x25, 0x27, 0x24, 0x23, 0x21, 0x22, 0x2C, 0x5D, 0x5B, 0x5C}

_DPI = False


def ensure_dpi_aware() -> None:
    """Physical pixels everywhere (capture, cursor, injection) at any scaling."""
    global _DPI
    if _DPI:
        return
    try:
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # per-monitor v2
            _DPI = True
            return
    except AttributeError:
        pass
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except OSError:
        user32.SetProcessDPIAware()
    _DPI = True


def _send(inputs: list[INPUT]) -> None:
    if not inputs:
        return
    arr = (INPUT * len(inputs))(*inputs)
    sent = user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))
    if sent != len(inputs):
        raise OSError(f"SendInput was blocked ({ctypes.get_last_error()}). An elevated (admin) window may be in front: "
                      "Windows does not let normal apps send input to it.")


def _key_input(vk: int, up: bool, scan: int = 0, unicode: bool = False) -> INPUT:
    flags = KEYEVENTF_KEYUP if up else 0
    if unicode:
        flags |= KEYEVENTF_UNICODE
    elif vk in EXTENDED:
        flags |= KEYEVENTF_EXTENDEDKEY
    i = INPUT(type=INPUT_KEYBOARD)
    i.ki = KEYBDINPUT(wVk=0 if unicode else vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=OUR_TAG)
    return i


def _mouse_input(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> INPUT:
    i = INPUT(type=INPUT_MOUSE)
    i.mi = MOUSEINPUT(dx=dx, dy=dy, mouseData=ctypes.c_uint32(data).value, dwFlags=flags, time=0, dwExtraInfo=OUR_TAG)
    return i


def virtual_screen() -> tuple[int, int, int, int]:
    g = user32.GetSystemMetrics
    return g(SM_XVIRTUALSCREEN), g(SM_YVIRTUALSCREEN), g(SM_CXVIRTUALSCREEN), g(SM_CYVIRTUALSCREEN)


def cursor_pos() -> tuple[int, int]:
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def move_to(x: int, y: int) -> None:
    vx, vy, vw, vh = virtual_screen()
    nx = round((x - vx) * 65535 / max(1, vw - 1))
    ny = round((y - vy) * 65535 / max(1, vh - 1))
    _send([_mouse_input(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny)])


def glide_to(x: int, y: int, duration: float = 0.12, steps: int = 10) -> None:
    """Move like a hand, so apps see hover states on the way."""
    sx, sy = cursor_pos()
    for k in range(1, steps + 1):
        _check()
        t = k / steps
        e = t * t * (3 - 2 * t)
        move_to(round(sx + (x - sx) * e), round(sy + (y - sy) * e))
        time.sleep(duration / steps)


_BTN = {
    "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
    "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
}


def mouse_button(button: str, down: bool) -> None:
    d, u = _BTN[button]
    _send([_mouse_input(d if down else u)])


def click(x: int, y: int, button: str = "left", count: int = 1) -> None:
    glide_to(x, y)
    d, u = _BTN[button]
    for k in range(count):
        _send([_mouse_input(d), _mouse_input(u)])
        if k + 1 < count:
            time.sleep(0.06)


def drag(x1: int, y1: int, x2: int, y2: int) -> None:
    glide_to(x1, y1)
    mouse_button("left", True)
    try:
        time.sleep(0.05)
        glide_to(x2, y2, duration=0.35, steps=24)
        time.sleep(0.05)
    finally:
        mouse_button("left", False)


def stroke(points: list[tuple[int, int]], button: str = "left") -> None:
    """One pen stroke through the points (screen pixels): press, follow the path in
    small even steps so drawing apps see a smooth line, release."""
    if not points:
        return
    glide_to(*points[0], duration=0.08, steps=6)
    mouse_button(button, True)
    try:
        time.sleep(0.03)
        px, py = points[0]
        for x, y in points[1:]:
            _check()
            n = max(1, int(((x - px) ** 2 + (y - py) ** 2) ** 0.5 // 6))
            for k in range(1, n + 1):
                move_to(round(px + (x - px) * k / n), round(py + (y - py) * k / n))
                time.sleep(0.002)
            px, py = x, y
        time.sleep(0.03)
    finally:
        mouse_button(button, False)


def scroll(x: int, y: int, dx_px: int, dy_px: int) -> None:
    """DY > 0 scrolls down. About 100 px per wheel notch."""
    glide_to(x, y, duration=0.06, steps=4)
    if dy_px:
        notches = max(1, round(abs(dy_px) / 100))
        sign = -1 if dy_px > 0 else 1
        for _ in range(notches):
            _send([_mouse_input(MOUSEEVENTF_WHEEL, data=sign * WHEEL_DELTA)])
            time.sleep(0.015)
    if dx_px:
        notches = max(1, round(abs(dx_px) / 100))
        sign = 1 if dx_px > 0 else -1
        for _ in range(notches):
            _send([_mouse_input(MOUSEEVENTF_HWHEEL, data=sign * WHEEL_DELTA)])
            time.sleep(0.015)


def vk_for(key: str) -> tuple[int, bool]:
    """(virtual key, needs shift) for a normalized key name."""
    if key in VK:
        return VK[key], False
    if len(key) == 1:
        if key.isalpha() and key.isascii():
            return ord(key.upper()), False
        if key.isdigit():
            return ord(key), False
        r = user32.VkKeyScanW(key)
        if r == -1:
            raise ValueError(f"key {key!r} is not on this keyboard layout")
        return r & 0xFF, bool((r >> 8) & 1)
    raise ValueError(f"unknown key {key!r}")


def press_combo(keys: list[str]) -> None:
    vks: list[int] = []
    for k in keys:
        vk, shift = vk_for(k)
        if shift and VK["shift"] not in vks:
            vks.insert(0, VK["shift"])
        vks.append(vk)
    downs = [_key_input(v, False) for v in vks]
    ups = [_key_input(v, True) for v in reversed(vks)]
    _send(downs)
    time.sleep(0.02)
    _send(ups)


def key(key_name: str, down: bool) -> None:
    vk, _ = vk_for(key_name)
    _send([_key_input(vk, not down)])


def type_text(text: str) -> None:
    batch: list[INPUT] = []
    for ch in text:
        if ch == "\n":
            batch += [_key_input(VK["enter"], False), _key_input(VK["enter"], True)]
        elif ch == "\t":
            batch += [_key_input(VK["tab"], False), _key_input(VK["tab"], True)]
        else:
            data = ch.encode("utf-16-le")
            for k in range(0, len(data), 2):
                unit = int.from_bytes(data[k : k + 2], "little")
                batch += [_key_input(0, False, scan=unit, unicode=True), _key_input(0, True, scan=unit, unicode=True)]
        if len(batch) >= 64:
            _check()
            _send(batch)
            batch = []
            time.sleep(0.01)
    _check()
    _send(batch)


def release_all() -> None:
    """Release modifiers and buttons we might be holding."""
    ups = [_key_input(VK[k], True) for k in ("ctrl", "alt", "shift", "win")]
    try:
        _send(ups)
        _send([_mouse_input(u) for _, u in _BTN.values()])
    except OSError:
        pass


def foreground() -> tuple[int, str, str]:
    """(hwnd, title, process exe name) of the window in front."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return 0, "", ""
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    exe = ""
    h = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if h:
        size = wintypes.DWORD(1024)
        pbuf = ctypes.create_unicode_buffer(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, pbuf, ctypes.byref(size)):
            exe = pbuf.value.rsplit("\\", 1)[-1].lower()
        kernel32.CloseHandle(h)
    return int(hwnd), buf.value, exe


GWL_EXSTYLE = -20
WS_EX_TRANSPARENT, WS_EX_LAYERED, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE, WS_EX_TOPMOST = 0x20, 0x80000, 0x80, 0x08000000, 0x8
WDA_EXCLUDEFROMCAPTURE = 0x11


def top_hwnd(tk_winfo_id: int) -> int:
    return int(user32.GetAncestor(wintypes.HWND(tk_winfo_id), 2) or tk_winfo_id)  # GA_ROOT


def make_click_through(hwnd: int) -> None:
    style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE,
                             style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST)


def exclude_from_capture(hwnd: int) -> bool:
    """Keep our own windows out of screenshots (Windows 10 2004+)."""
    try:
        return bool(user32.SetWindowDisplayAffinity(wintypes.HWND(hwnd), WDA_EXCLUDEFROMCAPTURE))
    except Exception:
        return False


def _unused_is_elevated_foreground() -> bool:
    """True when the window in front belongs to an elevated process we can't drive."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return False
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(0x1000, False, pid.value)
    if not h:
        return True  # can't even query it: very likely elevated
    kernel32.CloseHandle(h)
    return False


def round_corners(hwnd: int) -> None:
    """Windows 11 rounded corners for our popups (no effect on Windows 10)."""
    try:
        pref = ctypes.c_int(2)  # DWMWCP_ROUND
        ctypes.WinDLL("dwmapi").DwmSetWindowAttribute(wintypes.HWND(hwnd), 33, ctypes.byref(pref), 4)
    except Exception:
        pass


class RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG), ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", wintypes.DWORD)]


def monitors() -> list[dict]:
    """Every display: its full rect, work area (without the taskbar) and scale (1.0 = 100%)."""
    out: list[dict] = []
    PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(RECT), wintypes.LPARAM)
    try:
        shcore = ctypes.WinDLL("shcore")
    except OSError:
        shcore = None

    def cb(hmon, hdc, rect, lparam):
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        user32.GetMonitorInfoW(hmon, ctypes.byref(mi))
        scale = 1.0
        if shcore is not None:
            x, y = wintypes.UINT(), wintypes.UINT()
            if shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(x), ctypes.byref(y)) == 0:
                scale = x.value / 96
        r, w = mi.rcMonitor, mi.rcWork
        out.append({"left": r.left, "top": r.top, "width": r.right - r.left, "height": r.bottom - r.top,
                    "work_top": w.top, "scale": scale, "primary": bool(mi.dwFlags & 1)})
        return True

    user32.EnumDisplayMonitors(None, None, PROC(cb), 0)
    return out


def keep_on_top(hwnd: int) -> None:
    """Re-assert always-on-top without taking focus (other topmost windows can cover us)."""
    try:
        user32.SetWindowPos(wintypes.HWND(hwnd), wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
    except Exception:
        pass


def make_tool_window(hwnd: int) -> None:
    """No taskbar button, never takes focus, still clickable."""
    style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST)


# ---- windows on screen -------------------------------------------------------------------
user32.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.IsWindowVisible.argtypes = (wintypes.HWND,)
user32.IsIconic.argtypes = (wintypes.HWND,)
user32.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
user32.GetWindow.restype = wintypes.HWND
user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
user32.BringWindowToTop.argtypes = (wintypes.HWND,)


def foreground_monitor() -> tuple[int, int, int, int] | None:
    """(left, top, width, height) of the screen showing the window in front."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    hmon = user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        return None
    r = mi.rcMonitor
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def _exe_of(hwnd) -> str:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(0x1000, False, pid.value)
    exe = ""
    if h:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            exe = buf.value.rsplit("\\", 1)[-1].lower()
        kernel32.CloseHandle(h)
    return exe


def list_windows(limit: int = 20) -> list[dict]:
    """Top-level app windows, front to back: title, exe, minimized, hwnd. Skips WinFall's own."""
    import os

    me = os.getpid()
    out: list[dict] = []
    PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    fg = user32.GetForegroundWindow()

    def cb(hwnd, lparam):
        if len(out) >= limit or not user32.IsWindowVisible(hwnd):
            return True
        if user32.GetWindow(hwnd, 4):  # GW_OWNER: skip owned popups
            return True
        ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        if ex & WS_EX_TOOLWINDOW:
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == me:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        title = buf.value.strip()
        if title in ("Program Manager", "Windows Input Experience", "Settings") and not user32.IsIconic(hwnd):
            if title == "Program Manager":
                return True
        out.append({"hwnd": int(hwnd), "title": title, "exe": _exe_of(hwnd),
                    "minimized": bool(user32.IsIconic(hwnd)), "front": hwnd == fg})
        return True

    user32.EnumWindows(PROC(cb), 0)
    return out


def activate(hwnd: int) -> bool:
    """Bring a window to the front (restoring it if minimized). Windows only lets a
    process take the foreground after input, so a tagged Alt tap is sent first."""
    h = wintypes.HWND(hwnd)
    if user32.IsIconic(h):
        user32.ShowWindow(h, 9)  # SW_RESTORE
    try:
        _send([_key_input(VK["alt"], False), _key_input(VK["alt"], True)])
    except OSError:
        pass
    user32.BringWindowToTop(h)
    ok = bool(user32.SetForegroundWindow(h))
    return ok or user32.GetForegroundWindow() == hwnd
