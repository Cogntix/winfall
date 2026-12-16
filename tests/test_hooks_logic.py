"""The hook state machine (Esc twice, push to talk, takeover), tested off
Windows by stubbing the Win32 layer."""

import ctypes
import importlib
import sys
import types
from unittest import mock

import pytest


@pytest.fixture
def hooks_mod(monkeypatch):
    fake = types.ModuleType("winfall.win32")
    fake.user32 = mock.MagicMock()
    fake.user32.CallNextHookEx.return_value = 0
    fake.kernel32 = mock.MagicMock()
    fake.OUR_TAG = 0x0F4F1A11
    fake.ULONG_PTR = ctypes.c_size_t
    fake.vk_for = lambda k: ({"space": 0x20, "w": 0x57, "f8": 0x77}[k], False)
    monkeypatch.setitem(sys.modules, "winfall.win32", fake)
    monkeypatch.setattr(sys, "platform", "win32")
    if not hasattr(ctypes, "WINFUNCTYPE"):
        monkeypatch.setattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, raising=False)
    sys.modules.pop("winfall.hooks", None)
    mod = importlib.import_module("winfall.hooks")
    yield mod
    sys.modules.pop("winfall.hooks", None)


def key(h, mod, vk, down, ours=False):
    s = mod.KBDLLHOOKSTRUCT(vkCode=vk, scanCode=0, flags=0, time=0, dwExtraInfo=0x0F4F1A11 if ours else 0)
    return h._keyboard(0, mod.WM_KEYDOWN if down else mod.WM_KEYUP, ctypes.addressof(s))


def mouse(h, mod, x, y, msg=None, ours=False):
    s = mod.MSLLHOOKSTRUCT(pt=mod.wintypes.POINT(x, y), mouseData=0, flags=0, time=0,
                           dwExtraInfo=0x0F4F1A11 if ours else 0)
    return h._mouse(0, msg or mod.WM_MOUSEMOVE, ctypes.addressof(s))


def make(mod, **kw):
    ev = {"stop": 0, "talk": [], "panel": 0, "user": []}
    h = mod.Hooks(
        on_stop=lambda: ev.__setitem__("stop", ev["stop"] + 1),
        on_talk=lambda d: ev["talk"].append(d),
        on_panel=lambda: ev.__setitem__("panel", ev["panel"] + 1),
        on_user_input=lambda k: ev["user"].append(k),
        **kw,
    )
    return h, ev


def test_esc_twice(hooks_mod):
    h, ev = make(hooks_mod)
    key(h, hooks_mod, 0x1B, True)
    key(h, hooks_mod, 0x1B, False)
    assert ev["stop"] == 0
    key(h, hooks_mod, 0x1B, True)
    assert ev["stop"] == 1
    # our own injected Esc never counts
    key(h, hooks_mod, 0x1B, True, ours=True)
    key(h, hooks_mod, 0x1B, True, ours=True)
    assert ev["stop"] == 1


def test_push_to_talk(hooks_mod):
    h, ev = make(hooks_mod)
    assert key(h, hooks_mod, 0x20, True) == 0  # plain space passes through
    assert ev["talk"] == []
    key(h, hooks_mod, 0xA2, True)  # left ctrl
    assert key(h, hooks_mod, 0x20, True) == 1  # swallowed
    assert key(h, hooks_mod, 0x20, True) == 1  # auto-repeat swallowed
    assert ev["talk"] == [True]
    assert key(h, hooks_mod, 0x20, False) == 1
    assert ev["talk"] == [True, False]
    # releasing ctrl first also ends talking
    key(h, hooks_mod, 0x20, True)
    key(h, hooks_mod, 0xA2, False)
    assert ev["talk"] == [True, False, True, False]


def test_talk_without_modifiers(hooks_mod):
    h, ev = make(hooks_mod, talk_hotkey="f8")
    assert key(h, hooks_mod, 0x77, True) == 1
    key(h, hooks_mod, 0x77, False)
    assert ev["talk"] == [True, False]


def test_panel_hotkey(hooks_mod):
    h, ev = make(hooks_mod)
    key(h, hooks_mod, 0x11, True)
    key(h, hooks_mod, 0x12, True)
    assert key(h, hooks_mod, 0x57, True) == 1
    assert ev["panel"] == 1


def test_takeover(hooks_mod):
    h, ev = make(hooks_mod, pointer_tolerance=6)
    key(h, hooks_mod, 0x41, True)
    assert ev["user"] == []  # not armed
    h.arm()
    mouse(h, hooks_mod, 100, 100)
    mouse(h, hooks_mod, 103, 102)  # jitter
    mouse(h, hooks_mod, 500, 500, ours=True)  # our own move
    assert ev["user"] == []
    mouse(h, hooks_mod, 120, 100)
    assert ev["user"] == ["mouse"]
    h.arm()
    key(h, hooks_mod, 0x41, True, ours=True)
    assert ev["user"] == ["mouse"]
    key(h, hooks_mod, 0x41, True)
    assert ev["user"] == ["mouse", "key"]
    h.arm()
    mouse(h, hooks_mod, 0, 0, msg=hooks_mod.WM_LBUTTONDOWN)
    assert ev["user"][-1] == "click"
    # modifiers alone and the talk shortcut are not a takeover
    h.arm()
    key(h, hooks_mod, 0xA2, True)
    key(h, hooks_mod, 0x20, True)
    assert ev["user"][-1] == "click" and len(ev["user"]) == 3
