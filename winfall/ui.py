"""WinFall's windows, in a clean light style (CustomTkinter):

- Onboarding: welcome, privacy, connect a model (must pass a live test), voice, ready.
- Panel: the command bar with ask field, mic, modes and activity.
- SettingsWindow: model, voice, safety, about.
- ConfirmCard: "Allow this step?" before anything hard to undo.
- Overlay: the click-through companion and Guide drawings (plain Tk canvas).

Everything here runs on the Tk main thread.
"""

from __future__ import annotations

import functools
import math
import os
import sys
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import font as tkfont

import customtkinter as ctk

from . import art
from .config import KEY_ENV, KEY_OVERRIDES, Settings, data_dir, key_source, set_key, vendor_name, vendor_of

WIN = sys.platform == "win32"

# ---- design tokens ---------------------------------------------------------------------
BG = "#FFFFFF"
SURFACE = "#F6F7F9"
SURFACE_2 = "#EEF0F4"
BORDER = "#E4E7EC"
BORDER_STRONG = "#D0D5DD"
TEXT = "#101828"
TEXT_2 = "#475467"
MUTED = "#98A2B3"
ACCENT = "#5B4CF0"
ACCENT_HOVER = "#4A3BD9"
ACCENT_SOFT = "#F1EFFE"
ACCENT_TEXT = "#4335C9"
SUCCESS = "#12B76A"
SUCCESS_SOFT = "#ECFDF3"
SUCCESS_TEXT = "#027A48"
WARN = "#F79009"
WARN_SOFT = "#FFFAEB"
WARN_TEXT = "#B54708"
DANGER = "#F04438"
DANGER_SOFT = "#FEF3F2"
DANGER_TEXT = "#B42318"
KEY = "#010203"  # the overlay's transparent colour

STATE = {
    # state: (dot colour, soft background, text colour, words)
    "idle": ("#98A2B3", SURFACE, TEXT_2, "Ready"),
    "listening": ("#0BA5EC", "#F0F9FF", "#026AA2", "Listening"),
    "thinking": (ACCENT, ACCENT_SOFT, ACCENT_TEXT, "Thinking"),
    "working": (ACCENT, ACCENT_SOFT, ACCENT_TEXT, "Working"),
    "paused": (WARN, WARN_SOFT, WARN_TEXT, "Paused"),
    "error": (DANGER, DANGER_SOFT, DANGER_TEXT, "Needs attention"),
    "done": (SUCCESS, SUCCESS_SOFT, SUCCESS_TEXT, "Done"),
}
MODES = {
    "drive": ("Drive", "Does it for you with the mouse and keyboard. Touch either to take over."),
    "guide": ("Guide", "Points and explains so you can do it yourself. Never acts."),
}

PROVIDERS = [
    # vendor, title, subtitle, default model, suggestions, key url
    ("openrouter", "OpenRouter", "Recommended", "google/gemini-3.1-flash-lite",
     ["google/gemini-3.1-flash-lite", "anthropic/claude-haiku-5.5", "qwen/qwen2.5-vl-72b-instruct"],
     "https://openrouter.ai/keys"),
    ("openai", "OpenAI", "GPT models", "gpt-6-luna", ["gpt-6-luna", "gpt-6.1-terra"],
     "https://platform.openai.com/api-keys"),
    ("anthropic", "Anthropic", "Claude models", "claude-haiku-5-5", ["claude-haiku-5-5", "claude-sonnet-5-5"],
     "https://console.anthropic.com/settings/keys"),
    ("gemini", "Google Gemini", "Free tier available", "gemini-3.1-flash-lite",
     ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite"], "https://aistudio.google.com/apikey"),
    ("groq", "Groq", "Very fast", "meta-llama/llama-4-scout-17b-16e-instruct",
     ["meta-llama/llama-4-scout-17b-16e-instruct"], "https://console.groq.com/keys"),
    ("ollama", "Ollama", "Runs on this PC", "qwen2.5vl:7b", ["qwen2.5vl:7b", "qwen2.5vl:3b", "llava:7b"],
     "https://ollama.com/download"),
    ("lmstudio", "LM Studio", "Runs on this PC", "", [], "https://lmstudio.ai"),
    ("openai-compatible", "Custom server", "Any compatible API", "", [], ""),
]
PROVIDER = {p[0]: p for p in PROVIDERS}
LOCAL_URLS = {"ollama": "http://127.0.0.1:11434/v1", "lmstudio": "http://127.0.0.1:1234/v1", "openai-compatible": ""}

_FAMILY = None


def family() -> str:
    global _FAMILY
    if _FAMILY is None:
        try:
            have = set(tkfont.families())
        except tk.TclError:
            have = set()
        for f in ("Segoe UI Variable Text", "Segoe UI", "Inter", "Helvetica Neue", "Arial"):
            if f in have:
                _FAMILY = f
                break
        else:
            _FAMILY = "TkDefaultFont"
    return _FAMILY


def F(size: int = 13, weight: str = "normal") -> ctk.CTkFont:
    return ctk.CTkFont(family=family(), size=size, weight=weight)


@functools.lru_cache(maxsize=512)
def img(name: str, size: int = 18, color: str = TEXT) -> ctk.CTkImage:
    """Icons are cached and kept alive: Tk forgets an image once Python drops it."""
    if name == "blank":
        from PIL import Image

        im = Image.new("RGBA", (size * 2, size * 2), (0, 0, 0, 0))
        return ctk.CTkImage(light_image=im, dark_image=im, size=(size, size))
    im = art.icon(name, size * 2, color)
    return ctk.CTkImage(light_image=im, dark_image=im, size=(size, size))


@functools.lru_cache(maxsize=16)
def logo_img(size: int) -> ctk.CTkImage:
    im = art.logo(size * 2)
    return ctk.CTkImage(light_image=im, dark_image=im, size=(size, size))


def ico_path() -> str:
    p = data_dir() / "winfall.ico"
    if not p.exists():
        try:
            art.save_ico(str(p))
        except Exception:
            pass
    return str(p)


def setup_theme() -> None:
    ctk.set_appearance_mode("light")
    ctk.set_default_color_theme("blue")


# ---- window helpers -----------------------------------------------------------------------
def _hwnd(win: tk.Misc) -> int:
    from . import win32

    win.update_idletasks()
    return win32.top_hwnd(win.winfo_id())


def win_style(win: tk.Misc, click_through: bool = False, rounded: bool = False) -> None:
    """Keep WinFall's own windows out of screenshots; optional click-through and Windows 11 round corners."""
    if not WIN:
        return
    from . import win32

    hwnd = _hwnd(win)
    if click_through:
        win32.make_click_through(hwnd)
    win32.exclude_from_capture(hwnd)
    if rounded:
        win32.round_corners(hwnd)


def set_icon(win: tk.Misc) -> None:
    if not WIN:
        return
    path = ico_path()

    def apply():
        try:
            win.iconbitmap(path)
        except tk.TclError:
            pass

    apply()
    win.after(300, apply)  # CTkToplevel sets its own icon after 200 ms


def scaling(win: tk.Misc) -> float:
    try:
        return ctk.ScalingTracker.get_window_scaling(win)
    except Exception:
        return 1.0


def place(win: ctk.CTkToplevel, w: int, h: int, where: str = "center") -> None:
    """Size in logical pixels; position computed from the physical screen."""
    win.update_idletasks()
    sc = scaling(win)
    sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
    pw, ph = w * sc, h * sc
    if where == "bottom-right":
        x, y = sw - pw - 24 * sc, sh - ph - 72 * sc
    else:
        x, y = (sw - pw) / 2, (sh - ph) / 2.4
    win.geometry(f"{w}x{h}+{int(max(0, x) / sc)}+{int(max(0, y) / sc)}")


def virtual_screen(root: tk.Misc) -> tuple[int, int, int, int]:
    if WIN:
        from . import win32

        return win32.virtual_screen()
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


# ---- small components ---------------------------------------------------------------------------
def button(parent, text, command, kind="primary", width=0, height=40, icon=None, **kw):
    styles = {
        "primary": dict(fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#FFFFFF", border_width=0),
        "secondary": dict(fg_color=BG, hover_color=SURFACE, text_color=TEXT, border_width=1, border_color=BORDER_STRONG),
        "ghost": dict(fg_color="transparent", hover_color=SURFACE_2, text_color=TEXT_2, border_width=0),
        "danger": dict(fg_color=DANGER_SOFT, hover_color="#FEE4E2", text_color=DANGER_TEXT, border_width=0),
    }[kind]
    b = ctk.CTkButton(parent, text=text, command=command, height=height, corner_radius=10,
                      font=F(13, "bold" if kind == "primary" else "normal"), image=icon,
                      width=width or 0, **styles, **kw)
    return b


def label(parent, text, size=13, weight="normal", color=TEXT, wrap=0, **kw):
    return ctk.CTkLabel(parent, text=text, font=F(size, weight), text_color=color, justify="left", anchor="w",
                        wraplength=wrap, **kw)


def entry(parent, placeholder="", show="", height=40, **kw):
    return ctk.CTkEntry(parent, placeholder_text=placeholder, show=show, height=height, corner_radius=10,
                        border_width=1, border_color=BORDER_STRONG, fg_color=BG, text_color=TEXT,
                        placeholder_text_color=MUTED, font=F(13), **kw)


def card(parent, fg=SURFACE, border=True, radius=14, **kw):
    return ctk.CTkFrame(parent, fg_color=fg, corner_radius=radius, border_width=1 if border else 0,
                        border_color=BORDER, **kw)


def link(parent, text, url_or_cmd, size=12):
    lb = ctk.CTkLabel(parent, text=text, font=F(size), text_color=ACCENT_TEXT, cursor="hand2")
    lb.bind("<Button-1>", lambda e: url_or_cmd() if callable(url_or_cmd) else webbrowser.open(url_or_cmd))
    return lb


def ctk_children(widget):
    """Child widgets that take CTk colour options (skips CTk's internal canvases)."""
    return [c for c in widget.winfo_children() if isinstance(c, ctk.CTkBaseClass)]


def bind_tree(widget, event, fn):
    widget.bind(event, fn)
    for ch in widget.winfo_children():
        bind_tree(ch, event, fn)


class StatusChip(ctk.CTkFrame):
    def __init__(self, parent):
        super().__init__(parent, fg_color=SURFACE, corner_radius=999, height=26)
        self.dot = ctk.CTkLabel(self, text="", image=img("dot", 12, STATE["idle"][0]), width=12)
        self.dot.pack(side="left", padx=(8, 2))
        self.text = ctk.CTkLabel(self, text="Ready", font=F(12, "bold"), text_color=TEXT_2)
        self.text.pack(side="left", padx=(0, 10))

    def set(self, state: str, words: str = ""):
        dot, soft, col, default = STATE.get(state, STATE["idle"])
        self.configure(fg_color=soft)
        self.dot.configure(image=img("dot", 12, dot))
        w = words or default
        self.text.configure(text=w if len(w) <= 28 else w[:27] + "…", text_color=col)


class Segmented(ctk.CTkFrame):
    """A pill segmented control."""

    def __init__(self, parent, options: dict, value: str, on_change):
        super().__init__(parent, fg_color=SURFACE_2, corner_radius=12)
        self.on_change = on_change
        self.btns = {}
        for i, (k, (name, _)) in enumerate(options.items()):
            b = ctk.CTkButton(self, text=name, height=32, corner_radius=9, font=F(12, "bold"), border_width=0,
                              command=lambda k=k: self.on_change(k))
            b.grid(row=0, column=i, padx=3, pady=3, sticky="ew")
            self.grid_columnconfigure(i, weight=1, uniform="seg")
            self.btns[k] = b
        self.set(value)

    def set(self, value: str):
        for k, b in self.btns.items():
            on = k == value
            b.configure(fg_color=BG if on else SURFACE_2, hover_color=BG if on else "#E4E7EC",
                        text_color=TEXT if on else TEXT_2)


# =====================================================================================
class ConnectModel(ctk.CTkFrame):
    """Pick a provider, enter a key, and connect. Calls on_result(ok, spec, base_url)
    after each test; only a passing test counts as connected."""

    def __init__(self, parent, settings: Settings, on_result, compact=False):
        super().__init__(parent, fg_color="transparent")
        self.s = settings
        self.on_result = on_result
        self.connected_spec = settings.model_verified if settings.model_ready() else ""
        self.vendor = vendor_of(settings.provider) if vendor_of(settings.provider) in PROVIDER else "openrouter"
        self._testing = False

        grid = ctk.CTkFrame(self, fg_color="transparent")
        grid.pack(fill="x")
        self.tiles = {}
        cols = 4
        for i, (v, title, sub, *_rest) in enumerate(PROVIDERS):
            t = ctk.CTkFrame(grid, fg_color=BG, corner_radius=12, border_width=1, border_color=BORDER, height=66)
            t.grid(row=i // cols, column=i % cols, padx=4, pady=4, sticky="nsew")
            t.grid_propagate(False)
            grid.grid_columnconfigure(i % cols, weight=1, uniform="tile")
            label(t, title, 13, "bold").place(x=14, y=12)
            label(t, sub, 12, color=ACCENT_TEXT if v == "openrouter" else TEXT_2).place(x=14, y=35)
            bind_tree(t, "<Button-1>", lambda e, v=v: self.select(v))
            t.configure(cursor="hand2")
            self.tiles[v] = t

        form = card(self, fg=BG)
        form.pack(fill="x", pady=(12, 0), padx=4)
        inner = ctk.CTkFrame(form, fg_color="transparent")
        inner.pack(fill="x", padx=16, pady=14)
        inner.grid_columnconfigure(1, weight=1)

        label(inner, "Model", 12, "bold", TEXT_2).grid(row=0, column=0, sticky="w", padx=(0, 12))
        self.model = ctk.CTkComboBox(inner, values=[""], height=38, corner_radius=10, border_width=1,
                                     border_color=BORDER_STRONG, button_color=SURFACE_2,
                                     button_hover_color=BORDER, fg_color=BG, text_color=TEXT, font=F(13),
                                     dropdown_font=F(13), dropdown_fg_color=BG, dropdown_text_color=TEXT,
                                     dropdown_hover_color=SURFACE)
        modelrow = ctk.CTkFrame(inner, fg_color="transparent")
        modelrow.grid(row=0, column=1, sticky="ew", pady=4)
        modelrow.grid_columnconfigure(0, weight=1)
        self.model.grid(in_=modelrow, row=0, column=0, sticky="ew")
        self.model.lift()
        self.refresh_btn = ctk.CTkButton(modelrow, text="", image=img("spark", 16, ACCENT), width=38, height=38,
                                         corner_radius=10, fg_color=SURFACE, hover_color=SURFACE_2,
                                         command=self.load_models)
        self.refresh_btn.grid(row=0, column=1, padx=(6, 0))
        self.models_note = label(modelrow, "", 11, color=MUTED)
        self.models_note.grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))

        self.key_lbl = label(inner, "API key", 12, "bold", TEXT_2)
        self.key_lbl.grid(row=1, column=0, sticky="w", padx=(0, 12))
        keyrow = ctk.CTkFrame(inner, fg_color="transparent")
        keyrow.grid(row=1, column=1, sticky="ew", pady=4)
        keyrow.grid_columnconfigure(0, weight=1)
        self.key = entry(keyrow, "Paste your API key", show="•", height=38)
        self.key.grid(row=0, column=0, sticky="ew")
        self.eye = ctk.CTkButton(keyrow, text="", image=img("eye", 16, TEXT_2), width=38, height=38,
                                 corner_radius=10, fg_color=SURFACE, hover_color=SURFACE_2, command=self._toggle_key)
        self.eye.grid(row=0, column=1, padx=(6, 0))

        self.url_lbl = label(inner, "Server URL", 12, "bold", TEXT_2)
        self.url = entry(inner, "http://127.0.0.1:1234/v1", height=38)

        self.help = ctk.CTkFrame(inner, fg_color="transparent")
        self.help.grid(row=3, column=1, sticky="w")
        self.help_text = label(self.help, "", 12, color=TEXT_2)
        self.help_text.pack(side="left")
        self.help_link = link(self.help, "", "")
        self.help_link.pack(side="left", padx=(4, 0))

        bottom = ctk.CTkFrame(inner, fg_color="transparent")
        bottom.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        bottom.grid_columnconfigure(1, weight=1)
        self.connect_btn = button(bottom, "Connect", self.connect, "primary", width=130)
        self.connect_btn.grid(row=0, column=0)
        self.status = ctk.CTkLabel(bottom, text="", font=F(12), text_color=TEXT_2, justify="left", anchor="w",
                                   wraplength=360, compound="left", padx=6)
        self.status.grid(row=0, column=1, sticky="w", padx=(12, 0))

        self.select(self.vendor, initial=True)
        if self.connected_spec:
            self._show("ok", f"Connected to {vendor_name(self.vendor)}.")

    # ------------------------------------------------------------------------------------
    def _toggle_key(self):
        self.key.configure(show="" if self.key.cget("show") else "•")

    def select(self, vendor: str, initial: bool = False):
        if self._testing:
            return
        self.vendor = vendor
        for v, t in self.tiles.items():
            on = v == vendor
            t.configure(border_color=ACCENT if on else BORDER, border_width=2 if on else 1,
                        fg_color=ACCENT_SOFT if on else BG)
            for ch in ctk_children(t):
                ch.configure(fg_color=ACCENT_SOFT if on else BG)
        _, title, _, default, suggestions, url = PROVIDER[vendor]
        cur_vendor, _, cur_model = self.s.provider.partition(":")
        model = cur_model if (initial and cur_vendor == vendor) else default
        self.model.configure(values=suggestions or [""])
        self.model.set(model)
        self._models_for = vendor
        if hasattr(self, "models_note"):
            self.models_note.configure(text="")
            if vendor == "openrouter" or key_source(vendor) or vendor in ("ollama", "lmstudio"):
                self.after(50, self.load_models)
        needs_key = vendor in KEY_ENV and vendor not in ("openai-compatible",)
        if needs_key or vendor == "openai-compatible":
            self.key_lbl.grid(row=1, column=0, sticky="w", padx=(0, 12))
            self.key.master.grid(row=1, column=1, sticky="ew", pady=4)
            src = key_source(vendor)
            self.key.delete(0, "end")
            self.key.configure(placeholder_text="A key is saved. Paste a new one to replace it" if src
                               else ("Optional API key" if vendor == "openai-compatible" else "Paste your API key"))
        else:
            self.key_lbl.grid_forget()
            self.key.master.grid_forget()
        if vendor in LOCAL_URLS:
            self.url_lbl.grid(row=2, column=0, sticky="w", padx=(0, 12))
            self.url.grid(row=2, column=1, sticky="ew", pady=4)
            self.url.delete(0, "end")
            base = self.s.base_url if (initial and cur_vendor == vendor and self.s.base_url) else LOCAL_URLS[vendor]
            if base:
                self.url.insert(0, base)
        else:
            self.url_lbl.grid_forget()
            self.url.grid_forget()
        if vendor in ("ollama", "lmstudio"):
            self.help_text.configure(text=f"Start {title} and load a vision model first.")
            self.help_link.configure(text=f"Get {title} ↗")
            url_cmd = url
        elif vendor == "openai-compatible":
            self.help_text.configure(text="Use your server's /v1 address and a vision model.")
            self.help_link.configure(text="")
            url_cmd = ""
        else:
            self.help_text.configure(text="Don't have a key?")
            self.help_link.configure(text=f"Get one from {title} ↗")
            url_cmd = url
        self.help_link.unbind("<Button-1>")
        if url_cmd:
            self.help_link.bind("<Button-1>", lambda e: webbrowser.open(url_cmd))
        if not initial:
            self._show("", "")
            self.connected_spec = ""
            self.on_result(False, "", "")

    def load_models(self):
        """Fetch the provider's current models, newest first."""
        vendor = self.vendor
        base = self.url.get().strip() if vendor in LOCAL_URLS else ""
        typed = self.key.get().strip() if vendor in KEY_ENV else ""
        self.models_note.configure(text="Loading the latest models\u2026", text_color=MUTED)
        box: list = []

        def work():
            from .models import ModelListError, fetch

            if typed:
                KEY_OVERRIDES[vendor] = typed
            try:
                box.append((True, fetch(vendor, base)))
            except ModelListError as e:
                box.append((False, str(e)))
            except Exception:  # noqa: BLE001
                box.append((False, "could not load the list"))
            finally:
                if typed and not self._testing:
                    KEY_OVERRIDES.pop(vendor, None)

        def poll():
            if not self.winfo_exists():
                return
            if not box:
                self.after(120, poll)
                return
            if self.vendor != vendor:
                return
            ok, res = box[0]
            if ok and res:
                cur = self.model.get().strip()
                vals = res if cur in res or not cur else [cur] + res
                self.model.configure(values=vals[:80])
                self.models_note.configure(text=f"{len(res)} models from {vendor_name(vendor)}, newest first. "
                                                f"Type any model name too.", text_color=MUTED)
            elif ok:
                self.models_note.configure(text="No models found. Type a model name.", text_color=MUTED)
            else:
                self.models_note.configure(text=f"Model list: {res}. You can still type a model name.",
                                           text_color=MUTED)

        threading.Thread(target=work, daemon=True).start()
        self.after(120, poll)

    def spec(self) -> tuple[str, str]:
        model = self.model.get().strip()
        base = self.url.get().strip() if self.vendor in LOCAL_URLS else ""
        return f"{self.vendor}:{model}", base

    def _show(self, kind: str, text: str):
        icon = {"ok": img("check", 16, SUCCESS), "err": img("x", 16, DANGER), "wait": img("spark", 16, ACCENT)}.get(
            kind, img("blank", 16))
        color = {"ok": SUCCESS_TEXT, "err": DANGER_TEXT, "wait": ACCENT_TEXT}.get(kind, TEXT_2)
        self.status.configure(text=text, image=icon, text_color=color)

    def connect(self):
        if self._testing:
            return
        spec, base = self.spec()
        if spec.endswith(":"):
            self._show("err", "Enter a model name.")
            return
        typed = self.key.get().strip() if self.vendor in KEY_ENV else ""
        if self.vendor in KEY_ENV and self.vendor != "openai-compatible" and not typed and not key_source(self.vendor):
            self._show("err", "Paste your API key first.")
            return
        if self.vendor in LOCAL_URLS and not base:
            self._show("err", "Enter the server URL.")
            return
        self._testing = True
        self.connect_btn.configure(state="disabled", text="Connecting…")
        self._show("wait", "Sending a test picture to the model…")
        if typed:
            KEY_OVERRIDES[self.vendor] = typed

        vendor = self.vendor
        box: list = []

        def work():
            from .providers import test_connection

            try:
                ok, msg = test_connection(spec, base)
                if ok and typed:
                    try:
                        set_key(vendor, typed)
                    except Exception as e:  # noqa: BLE001
                        ok, msg = False, f"Connected, but the key could not be saved: {e}"
            except Exception as e:  # noqa: BLE001
                ok, msg = False, f"{type(e).__name__}: {e}"[:200]
            finally:
                KEY_OVERRIDES.pop(vendor, None)
            box.append((ok, msg))  # read on the Tk thread by poll()

        def poll():
            if box:
                ok, msg = box[0]
                self._done(ok, msg, spec, base)
            elif self.winfo_exists():
                self.after(100, poll)

        threading.Thread(target=work, daemon=True).start()
        self.after(100, poll)

    def _done(self, ok: bool, msg: str, spec: str, base: str):
        self._testing = False
        self.connect_btn.configure(state="normal", text="Connected" if ok else "Try again")
        self._show("ok" if ok else "err", msg)
        if ok:
            self.key.delete(0, "end")
            self.key.configure(placeholder_text="A key is saved. Paste a new one to replace it")
            self.connected_spec = spec
        else:
            self.connected_spec = ""
        self.on_result(ok, spec if ok else "", base)


# =====================================================================================

VOICES = [
    # spec, title, subtitle, key vendor, key url
    ("groq:whisper-large-v3-turbo", "Groq Whisper", "Fastest, very accurate", "groq", "https://console.groq.com/keys"),
    ("gemini:gemini-3.1-flash-lite", "Google Gemini", "Accurate, free tier", "gemini", "https://aistudio.google.com/apikey"),
    ("openai:gpt-4o-mini-transcribe", "OpenAI", "Very accurate", "openai", "https://platform.openai.com/api-keys"),
    ("openrouter:google/gemini-3.1-flash-lite", "OpenRouter", "Uses an OpenRouter key", "openrouter",
     "https://openrouter.ai/keys"),
    ("windows", "Windows speech", "Offline, less accurate", None, None),
]
HEARS = ("openrouter", "gemini", "openai", "groq")


class VoicePicker(ctk.CTkFrame):
    """Choose who writes down your voice. 'auto' means your model's own provider."""

    def __init__(self, parent, settings: Settings, planner: str):
        super().__init__(parent, fg_color="transparent")
        self.s = settings
        pv = vendor_of(planner)
        self.options = []
        if pv in HEARS:
            self.options.append(("auto", "Same as your model", f"{vendor_name(pv)}, one key", pv, None))
        self.options += [o for o in VOICES if not (pv in HEARS and o[3] == pv)]
        known = [o[0] for o in self.options]
        cur = settings.stt if settings.stt in known else ("auto" if "auto" in known else known[0])
        grid = ctk.CTkFrame(self, fg_color="transparent")
        grid.pack(fill="x")
        self.tiles = {}
        for i, (spec, title, sub, kv, url) in enumerate(self.options):
            tl = ctk.CTkFrame(grid, fg_color=BG, corner_radius=12, border_width=1, border_color=BORDER, height=58)
            tl.grid(row=i // 3, column=i % 3, padx=4, pady=4, sticky="nsew")
            tl.grid_propagate(False)
            grid.grid_columnconfigure(i % 3, weight=1, uniform="v")
            label(tl, title, 13, "bold").place(x=12, y=9)
            label(tl, sub, 11, color=TEXT_2).place(x=12, y=31)
            bind_tree(tl, "<Button-1>", lambda e, sp=spec: self.select(sp))
            tl.configure(cursor="hand2")
            self.tiles[spec] = tl
        self.keyrow = ctk.CTkFrame(self, fg_color="transparent")
        self.key = entry(self.keyrow, "Paste the key for voice", show="\u2022", height=36)
        self.key.pack(side="left", fill="x", expand=True)
        self.keylink = link(self.keyrow, "", "")
        self.keylink.pack(side="left", padx=(10, 0))
        self.value = cur
        self.select(cur)

    def vendor(self) -> str | None:
        for spec, _, _, kv, _ in self.options:
            if spec == self.value:
                return kv
        return None

    def select(self, spec: str):
        self.value = spec
        for sp, tl in self.tiles.items():
            on = sp == spec
            tl.configure(border_color=ACCENT if on else BORDER, border_width=2 if on else 1,
                         fg_color=ACCENT_SOFT if on else BG)
            for ch in ctk_children(tl):
                ch.configure(fg_color=ACCENT_SOFT if on else BG)
        kv = self.vendor()
        url = next((o[4] for o in self.options if o[0] == spec), None)
        if spec != "auto" and kv and not key_source(kv):
            self.keyrow.pack(fill="x", padx=4, pady=(8, 0))
            self.key.configure(placeholder_text=f"Paste your {vendor_name(kv)} key for voice")
            self.keylink.configure(text="Get a key \u2197")
            self.keylink.unbind("<Button-1>")
            if url:
                self.keylink.bind("<Button-1>", lambda e: webbrowser.open(url))
        else:
            self.keyrow.pack_forget()

    def typed_key(self) -> tuple[str | None, str]:
        kv = self.vendor()
        return kv, (self.key.get().strip() if self.keyrow.winfo_ismapped() else "")

    def save_key(self) -> None:
        kv, k = self.typed_key()
        if kv and k:
            try:
                set_key(kv, k)
            except Exception:
                pass


class MicTest(ctk.CTkFrame):
    """'Test my voice': listens for one sentence with the chosen service and shows what it heard."""

    def __init__(self, parent, settings_fn, picker: VoicePicker | None = None):
        super().__init__(parent, fg_color=BG, corner_radius=14, border_width=1, border_color=BORDER)
        self.settings_fn = settings_fn
        self.picker = picker
        self._cancel = None
        tr = ctk.CTkFrame(self, fg_color="transparent")
        tr.pack(fill="x", padx=14, pady=12)
        self.btn = button(tr, "Test my voice", self.run, "secondary", width=150, icon=img("mic", 16, TEXT_2))
        self.btn.pack(side="left")
        right = ctk.CTkFrame(tr, fg_color="transparent")
        right.pack(side="left", fill="x", expand=True, padx=(14, 0))
        self.meter = ctk.CTkProgressBar(right, height=6, corner_radius=3, progress_color=ACCENT, fg_color=SURFACE_2)
        self.meter.pack(fill="x", pady=(4, 6))
        self.meter.set(0)
        self.heard = label(right, "Say something like \u201cOpen Notepad and write hello\u201d.", 12, color=TEXT_2,
                           wrap=430)
        self.heard.pack(anchor="w")
        self.passed = False

    def stop(self):
        if self._cancel:
            self._cancel()
            self._cancel = None

    def run(self):
        from .listen import test_microphone

        if self._cancel:
            return
        s = self.settings_fn()
        kv, typed = self.picker.typed_key() if self.picker else (None, "")
        if kv and typed:
            KEY_OVERRIDES[kv] = typed
        box = {"level": 0.0, "text": "", "done": None}
        self.btn.configure(text="Listening\u2026", state="disabled")
        self.heard.configure(text="Speak now\u2026", text_color=ACCENT_TEXT)
        self._cancel = test_microphone(s, 7.0, lambda lv: box.__setitem__("level", lv),
                                       lambda tx: box.__setitem__("text", tx), lambda ok, tx: box.__setitem__("done", (ok, tx)))

        def poll():
            if not self.winfo_exists():
                self.stop()
                return
            self.meter.set(min(1.0, box["level"] * 2.2))
            if box["text"] and not box["done"]:
                self.heard.configure(text=f"\u201c{box['text']}\u201d", text_color=TEXT)
            if box["done"]:
                ok, text = box["done"]
                self._cancel = None
                if kv:
                    KEY_OVERRIDES.pop(kv, None)
                self.meter.set(0)
                self.btn.configure(text="Test again", state="normal")
                if ok:
                    self.passed = True
                    if self.picker:
                        self.picker.save_key()
                    self.heard.configure(text=f"\u2713  Heard: \u201c{text}\u201d. Is that right? If not, try "
                                              f"another voice service.", text_color=SUCCESS_TEXT)
                else:
                    self.heard.configure(text=text, text_color=DANGER_TEXT)
                return
            self.after(60, poll)

        poll()


def keycap(parent, text):
    f = ctk.CTkFrame(parent, fg_color=BG, corner_radius=7, border_width=1, border_color=BORDER_STRONG)
    ctk.CTkLabel(f, text=text, font=F(12, "bold"), text_color=TEXT).pack(padx=8, pady=2)
    return f


# =====================================================================================
class Onboarding(ctk.CTkToplevel):
    """First run. The user cannot finish without a model that passed the live test."""

    W, H = 760, 680
    STEPS = ("Welcome", "Privacy", "Model", "Voice", "Ready")

    def __init__(self, root, settings: Settings, on_finish, on_quit):
        super().__init__(root, fg_color=BG)
        self.s = settings
        self.on_finish, self.on_quit = on_finish, on_quit
        self.title("Set up WinFall")
        self.resizable(False, False)
        set_icon(self)
        place(self, self.W, self.H)
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.step = 0
        self.model_ok = settings.model_ready()
        self.model_spec, self.model_base = (settings.provider, settings.base_url) if self.model_ok else ("", "")

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=36, pady=(26, 0))
        ctk.CTkLabel(top, text="", image=logo_img(28)).pack(side="left")
        label(top, "WinFall", 15, "bold").pack(side="left", padx=(10, 0))
        label(top, "by Cogntix LLC", 12, color=MUTED).pack(side="left", padx=(8, 0))
        self.dots = ctk.CTkFrame(top, fg_color="transparent")
        self.dots.pack(side="right")

        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=36, pady=(18, 0))

        foot = ctk.CTkFrame(self, fg_color="transparent")
        foot.pack(fill="x", padx=36, pady=(0, 26))
        self.back = button(foot, "Back", self._back, "ghost", width=90)
        self.back.pack(side="left")
        self.next = button(foot, "Continue", self._next, "primary", width=160)
        self.next.pack(side="right")
        self.hint = label(foot, "", 12, color=MUTED)
        self.hint.pack(side="right", padx=14)
        self._render()
        self.after(50, self._front)

    def _front(self):
        self.lift()
        self.attributes("-topmost", True)
        self.after(400, lambda: self.attributes("-topmost", False))
        self.focus_force()

    def _close(self):
        if self.step >= 4 and self.model_ok:
            self._finish()
        else:
            self.on_quit()

    def _dots(self):
        for w in ctk_children(self.dots):
            w.destroy()
        for i, name in enumerate(self.STEPS):
            on, done = i == self.step, i < self.step
            pill = ctk.CTkFrame(self.dots, fg_color=ACCENT if (on or done) else SURFACE_2, corner_radius=999,
                                width=28 if on else 8, height=8)
            pill.pack(side="left", padx=3)

    def _clear(self):
        for w in ctk_children(self.body):
            w.destroy()

    def _render(self):
        self._clear()
        self._dots()
        getattr(self, f"_step_{self.step}")()
        self.back.configure(state="normal" if self.step > 0 else "disabled",
                            text_color=TEXT_2 if self.step > 0 else BG)
        self._update_next()

    def _update_next(self, *_):
        hint = ""
        ok = True
        if self.step == 1:
            ok = bool(self.agree.get())
            hint = "" if ok else "Tick the box to continue"
        elif self.step == 2:
            ok = self.model_ok
            hint = "" if ok else "Connect a model to continue"
        self.next.configure(state="normal" if ok else "disabled",
                            fg_color=ACCENT if ok else "#C7C2F9",
                            text="Start WinFall" if self.step == 4 else "Continue")
        self.hint.configure(text=hint)

    def _back(self):
        if self.step > 0:
            self.step -= 1
            self._render()

    def _next(self):
        if self.step == 3:
            self.mictest.stop()
            self.vpick.save_key()
            self.s.stt = self.vpick.value
            self.s.hands_free = True
            self.s.stt_language = self.lang.get().strip()
        if self.step == 4:
            self._finish()
            return
        self.step += 1
        self._render()

    def _finish(self):
        if hasattr(self, "autostart"):
            try:
                self.s.start_with_windows = bool(self.autostart.get())
            except tk.TclError:
                pass
        self.s.provider = self.model_spec
        self.s.base_url = self.model_base
        self.s.model_verified = self.model_spec
        self.s.onboarded = True
        self.s.disclosure_accepted = True
        self.destroy()
        self.on_finish()

    # ---- steps ----------------------------------------------------------------------
    def _heading(self, title, sub):
        label(self.body, title, 26, "bold").pack(anchor="w")
        label(self.body, sub, 14, color=TEXT_2, wrap=660).pack(anchor="w", pady=(6, 18))

    def _feature(self, parent, icon, title, sub):
        r = ctk.CTkFrame(parent, fg_color="transparent")
        r.pack(fill="x", pady=7)
        b = ctk.CTkFrame(r, fg_color=ACCENT_SOFT, corner_radius=12, width=44, height=44)
        b.pack(side="left")
        b.pack_propagate(False)
        ctk.CTkLabel(b, text="", image=img(icon, 20, ACCENT)).pack(expand=True)
        t = ctk.CTkFrame(r, fg_color="transparent")
        t.pack(side="left", padx=14, fill="x", expand=True)
        label(t, title, 14, "bold").pack(anchor="w")
        label(t, sub, 13, color=TEXT_2, wrap=560).pack(anchor="w")

    def _step_0(self):
        hero = ctk.CTkFrame(self.body, fg_color="transparent")
        hero.pack(fill="x", pady=(8, 0))
        ctk.CTkLabel(hero, text="", image=logo_img(84)).pack(anchor="w")
        label(hero, "Talk, it clicks.", 32, "bold").pack(anchor="w", pady=(18, 0))
        label(hero, "Tell your PC what to do. WinFall looks at your screen and does it with you, step by step.",
              15, color=TEXT_2, wrap=640).pack(anchor="w", pady=(8, 22))
        self._feature(self.body, "mic", "Just say it",
                      "Just talk to your PC. No button, no wake word: your words appear live and it gets to work.")
        self._feature(self.body, "screen", "Watch it work",
                      "A little character at the top of every screen shows what it is doing, step by step.")
        self._feature(self.body, "shield", "You stay in control",
                      "It asks before sending, deleting or paying. Press Esc twice to stop it at any time.")
        self.next.configure(text="Get started")

    def _step_1(self):
        self._heading("Before you start", "WinFall works with an AI model of your choice. Here is what it shares.")
        for icon, title, sub in (
            ("screen", "Your screen, while it works",
             "A screenshot and the names of buttons in the window in front go to the model you pick, only while "
             "it works on your request. Password fields are never read."),
            ("mic", "Your voice, while listening is on",
             "WinFall listens hands-free. Speech it hears goes to your voice service to be written down, and it "
             "acts only on what is meant for it. Turn listening off any time from the tray or the mic button."),
            ("key", "Your keys stay on this PC",
             "API keys are kept in Windows Credential Manager, never in a file. There is no telemetry."),
        ):
            c = card(self.body, fg=SURFACE, border=False)
            c.pack(fill="x", pady=5)
            r = ctk.CTkFrame(c, fg_color="transparent")
            r.pack(fill="x", padx=16, pady=14)
            ctk.CTkLabel(r, text="", image=img(icon, 22, ACCENT)).pack(side="left", anchor="n", padx=(0, 14))
            t = ctk.CTkFrame(r, fg_color="transparent")
            t.pack(side="left", fill="x", expand=True)
            label(t, title, 14, "bold").pack(anchor="w")
            label(t, sub, 13, color=TEXT_2, wrap=580).pack(anchor="w", pady=(2, 0))
        self.agree = ctk.CTkCheckBox(self.body, text="I understand what WinFall shares", font=F(13),
                                     text_color=TEXT, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                     border_color=BORDER_STRONG, corner_radius=6, command=self._update_next)
        self.agree.pack(anchor="w", pady=(16, 0))
        if self.s.disclosure_accepted:
            self.agree.select()

    def _step_2(self):
        self._heading("Connect your AI model",
                      "Pick a provider and paste its key. WinFall tests the connection with a picture, because "
                      "the model needs to see your screen.")

        def result(ok, spec, base):
            self.model_ok = ok
            if ok:
                self.model_spec, self.model_base = spec, base
            self._update_next()

        ConnectModel(self.body, self.s, result).pack(fill="x")

    def _step_3(self):
        planner = self.model_spec or self.s.provider
        pv = vendor_of(planner)
        sub = ("Just talk. No wake word needed: WinFall works out what you say to it. ")
        if pv not in HEARS:
            sub += f"{vendor_name(pv)} can't hear audio, so pick a voice service to write down what you say."
        else:
            sub += "Pick who writes down what you say."
        self._heading("Talk to WinFall", sub)
        self.vpick = VoicePicker(self.body, self.s, planner)
        self.vpick.pack(fill="x")

        def probe():
            return Settings(**{**self.s.__dict__, "provider": planner, "stt": self.vpick.value,
                               "stt_language": self.lang.get().strip()})

        self.mictest = MicTest(self.body, probe, self.vpick)
        self.mictest.pack(fill="x", pady=(12, 0), padx=4)
        row = ctk.CTkFrame(self.body, fg_color="transparent")
        row.pack(fill="x", pady=(12, 0))
        label(row, "Language (optional)", 13, "bold", TEXT_2).pack(side="left")
        self.lang = entry(row, "auto, or a code like en, ta, si, fr", height=36, width=240)
        self.lang.pack(side="left", padx=12)
        if self.s.stt_language:
            self.lang.insert(0, self.s.stt_language)

    def _step_4(self):
        self._heading("You're all set",
                      f"Connected to {vendor_name(vendor_of(self.model_spec))} "
                      f"({self.model_spec.split(':', 1)[1]}). Here's how to use WinFall.")
        for keys, what in ((("Just talk",), "Say what you want; say \u201cstop\u201d to stop. Move the mouse to take over"),
                           (("Ctrl", "Space"), "Hold to talk without saying the name"),
                           (("Ctrl", "Alt", "W"), "Show or hide the WinFall window"),
                           (("Esc", "Esc"), "Stop everything, at any time")):
            r = card(self.body, fg=SURFACE, border=False, radius=12)
            r.pack(fill="x", pady=4)
            inner = ctk.CTkFrame(r, fg_color="transparent")
            inner.pack(fill="x", padx=14, pady=10)
            caps = ctk.CTkFrame(inner, fg_color="transparent", width=170)
            caps.pack(side="left")
            for i, k in enumerate(keys):
                if i:
                    label(caps, "+", 12, color=MUTED).pack(side="left", padx=3)
                keycap(caps, k).pack(side="left")
            label(inner, what, 13, color=TEXT).pack(side="left", padx=16)
        label(self.body, "Start in", 13, "bold", TEXT_2).pack(anchor="w", pady=(18, 6))

        desc = label(self.body, MODES[self.s.mode][1], 12, color=TEXT_2)

        def pick(m):
            self.s.mode = m
            seg.set(m)
            desc.configure(text=MODES[m][1])

        if self.s.mode not in MODES:
            self.s.mode = "drive"
        seg = Segmented(self.body, MODES, self.s.mode, pick)
        seg.pack(fill="x")
        desc.configure(text=MODES[self.s.mode][1])
        desc.pack(anchor="w", pady=(6, 0))
        self.autostart = ctk.CTkSwitch(self.body, text="  Start WinFall when I sign in to Windows", font=F(13),
                                       text_color=TEXT, progress_color=ACCENT, button_color=BG,
                                       button_hover_color=SURFACE, fg_color=BORDER_STRONG, switch_width=42,
                                       switch_height=22)
        self.autostart.pack(anchor="w", pady=(16, 0))
        if self.s.start_with_windows:
            self.autostart.select()


# =====================================================================================
class Panel(ctk.CTkToplevel):
    """The WinFall bar."""

    W, H = 440, 640

    def __init__(self, root, settings: Settings, on_ask, on_stop, on_mode, on_settings, on_mic):
        super().__init__(root, fg_color=BG)
        self.s = settings
        self.on_ask, self.on_stop, self.on_mode, self.on_settings, self.on_mic = (
            on_ask, on_stop, on_mode, on_settings, on_mic)
        self.title("WinFall")
        self.attributes("-topmost", True)
        self.minsize(380, 480)
        set_icon(self)
        place(self, self.W, self.H, "bottom-right")
        self.protocol("WM_DELETE_WINDOW", self.hide)
        self._rows = 0

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", padx=18, pady=(16, 10))
        ctk.CTkLabel(head, text="", image=logo_img(30)).pack(side="left")
        label(head, "WinFall", 16, "bold").pack(side="left", padx=(10, 0))
        self.chip = StatusChip(head)
        self.chip.pack(side="left", padx=12)
        ctk.CTkButton(head, text="", image=img("settings", 18, TEXT_2), width=36, height=36, corner_radius=10,
                      fg_color="transparent", hover_color=SURFACE, command=on_settings).pack(side="right")

        ask = ctk.CTkFrame(self, fg_color=SURFACE, corner_radius=16, border_width=1, border_color=BORDER)
        ask.pack(fill="x", padx=18)
        self.entry = ctk.CTkEntry(ask, placeholder_text="Ask WinFall to do something…", height=46,
                                  border_width=0, fg_color=SURFACE, text_color=TEXT, placeholder_text_color=MUTED,
                                  font=F(14))
        self.entry.pack(side="left", fill="x", expand=True, padx=(12, 4), pady=4)
        self.entry.bind("<Return>", self._submit)
        self.mic = ctk.CTkButton(ask, text="", image=img("mic", 18, ACCENT), width=38, height=38, corner_radius=10,
                                 fg_color=ACCENT_SOFT, hover_color=SURFACE_2, command=on_mic)
        self.mic.pack(side="left", padx=2)
        self.send = ctk.CTkButton(ask, text="", image=img("send", 18, "#FFFFFF"), width=38, height=38,
                                  corner_radius=10, fg_color=ACCENT, hover_color=ACCENT_HOVER, command=self._submit)
        self.send.pack(side="left", padx=(2, 6))
        self.hint = label(self, "", 12, color=MUTED)
        self.hint.pack(anchor="w", padx=22, pady=(6, 0))

        self.seg = Segmented(self, MODES, settings.mode, on_mode)
        self.seg.pack(fill="x", padx=18, pady=(14, 0))
        self.mode_desc = label(self, "", 12, color=TEXT_2, wrap=380)
        self.mode_desc.pack(anchor="w", padx=22, pady=(6, 0))

        ah = ctk.CTkFrame(self, fg_color="transparent")
        ah.pack(fill="x", padx=22, pady=(16, 6))
        label(ah, "Activity", 13, "bold", TEXT_2).pack(side="left")
        link(ah, "Clear", self.clear_steps).pack(side="right")

        self.list = ctk.CTkScrollableFrame(self, fg_color=BG, corner_radius=0, scrollbar_button_color=BORDER,
                                           scrollbar_button_hover_color=MUTED)
        self.list.pack(fill="both", expand=True, padx=12)
        self._empty()

        foot = ctk.CTkFrame(self, fg_color="transparent")
        foot.pack(fill="x", padx=18, pady=(8, 14))
        self.model_chip = ctk.CTkButton(foot, text="", image=img("bolt", 14, ACCENT), compound="left", height=30,
                                        corner_radius=999, fg_color=SURFACE, hover_color=SURFACE_2,
                                        text_color=TEXT_2, font=F(12), command=on_settings, anchor="w")
        self.model_chip.pack(side="left")
        label(foot, "Cogntix LLC", 11, color=MUTED).pack(side="right", padx=(0, 6))
        self.stop_btn = button(foot, "Stop", on_stop, "danger", width=84, height=32,
                               icon=img("stop", 12, DANGER_TEXT))
        self.refresh()
        self.after(10, lambda: win_style(self))

    # ------------------------------------------------------------------------------------
    def _empty(self):
        self._empty_box = ctk.CTkFrame(self.list, fg_color="transparent")
        self._empty_box.pack(fill="x", pady=30)
        ctk.CTkLabel(self._empty_box, text="", image=img("spark", 28, "#C7C2F9")).pack()
        label(self._empty_box, "Try asking", 14, "bold", TEXT).pack(pady=(8, 2))
        for ex in ("Open Notepad and write a shopping list", "Find the weather in Colombo", "Scroll down"):
            b = ctk.CTkButton(self._empty_box, text=f"“{ex}”", font=F(12), fg_color=SURFACE,
                              hover_color=SURFACE_2, text_color=TEXT_2, corner_radius=999, height=30,
                              command=lambda ex=ex: self._prefill(ex))
            b.pack(pady=3)

    def _prefill(self, text):
        self.entry.delete(0, "end")
        self.entry.insert(0, text)
        self.entry.focus_set()

    def _submit(self, _e=None):
        text = self.entry.get().strip()
        if not text:
            return
        self.entry.delete(0, "end")
        self.on_ask(text)

    def refresh(self):
        self.seg.set(self.s.mode)
        self.mode_desc.configure(text=MODES[self.s.mode][1])
        self.hint.configure(text="Just talk  \u00b7  say \u201cstop\u201d or press Esc twice to stop")
        v = vendor_of(self.s.provider)
        model = self.s.provider.split(":", 1)[1] if ":" in self.s.provider else ""
        short = model.split("/")[-1]
        ready = self.s.model_ready()
        self.model_chip.configure(text=f"  {vendor_name(v)} · {short}" if ready else "  Connect a model",
                                  image=img("bolt", 14, ACCENT if ready else DANGER),
                                  text_color=TEXT_2 if ready else DANGER_TEXT)

    def set_state(self, state: str, text: str = ""):
        self.chip.set(state, text if state in ("paused", "error") and len(text) < 28 else "")
        busy = state in ("thinking", "working", "paused", "listening")
        if busy and state != "listening":
            self.stop_btn.pack(side="right")
        elif not busy:
            self.stop_btn.pack_forget()
        self.set_mic(self.listening_on, state == "listening")

    listening_on = True

    def set_mic(self, on: bool, hearing: bool = False):
        self.listening_on = on
        if hearing:
            self.mic.configure(fg_color="#E0F2FE", image=img("mic", 18, "#026AA2"))
        elif on:
            self.mic.configure(fg_color=ACCENT_SOFT, image=img("mic", 18, ACCENT))
        else:
            self.mic.configure(fg_color="transparent", image=img("mic", 18, MUTED))

    def clear_steps(self):
        for w in ctk_children(self.list):
            w.destroy()
        self._rows = 0
        self._empty()

    def add_step(self, text: str, kind: str = "ok"):
        if self._empty_box is not None and self._empty_box.winfo_exists():
            self._empty_box.destroy()
            self._empty_box = None
        if self._rows > 300:
            self.clear_steps()
            self._empty_box.destroy()
            self._empty_box = None
        self._rows += 1
        if kind == "task":
            box = ctk.CTkFrame(self.list, fg_color=SURFACE, corner_radius=12)
            box.pack(fill="x", pady=(10, 4), padx=4)
            label(box, text, 13, "bold", wrap=340).pack(anchor="w", padx=12, pady=(8, 0))
            label(box, time.strftime("%H:%M"), 11, color=MUTED).pack(anchor="w", padx=12, pady=(0, 8))
        else:
            icon = {"ok": ("check", SUCCESS), "fail": ("x", DANGER), "skip": ("dot", MUTED), "plan": ("arrow", ACCENT),
                    "say": ("chat", ACCENT), "sum": ("check", SUCCESS), "info": ("dot", MUTED)}.get(kind, ("dot", MUTED))
            color = {"fail": DANGER_TEXT, "skip": TEXT_2, "info": TEXT_2, "sum": SUCCESS_TEXT, "say": ACCENT_TEXT}.get(kind, TEXT)
            r = ctk.CTkFrame(self.list, fg_color=SUCCESS_SOFT if kind == "sum" else "transparent", corner_radius=10)
            r.pack(fill="x", padx=4, pady=1)
            ctk.CTkLabel(r, text="", image=img(icon[0], 15, icon[1]), width=20).pack(side="left", anchor="n",
                                                                                    padx=(10, 6), pady=6)
            label(r, text, 12, "bold" if kind == "sum" else "normal", color, wrap=330).pack(
                side="left", fill="x", expand=True, pady=5, padx=(0, 8))
        self.after(30, lambda: self.list._parent_canvas.yview_moveto(1.0))

    def show(self):
        self.deiconify()
        self.lift()
        self.attributes("-topmost", True)
        self.entry.focus_force()

    def hide(self):
        self.withdraw()

    def visible(self) -> bool:
        return self.state() == "normal"


# =====================================================================================
class SettingsWindow(ctk.CTkToplevel):
    PAGES = (("model", "Model", "bolt"), ("voice", "Voice", "mic"), ("safety", "Safety", "shield"),
             ("about", "About", "spark"))

    def __init__(self, root, settings: Settings, on_save):
        super().__init__(root, fg_color=BG)
        self.s = Settings(**dict(settings.__dict__))
        self.orig_provider = settings.provider
        self.on_save = on_save
        self.title("WinFall Settings")
        self.resizable(False, False)
        set_icon(self)
        place(self, 860, 640)
        self.model_ok = settings.model_ready()

        side = ctk.CTkFrame(self, fg_color=SURFACE, corner_radius=0, width=200)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        h = ctk.CTkFrame(side, fg_color="transparent")
        h.pack(fill="x", padx=18, pady=(20, 16))
        ctk.CTkLabel(h, text="", image=logo_img(24)).pack(side="left")
        label(h, "Settings", 15, "bold").pack(side="left", padx=8)
        self.nav = {}
        for key, name, icon in self.PAGES:
            b = ctk.CTkButton(side, text=f"  {name}", image=img(icon, 16, TEXT_2), anchor="w", height=38,
                              corner_radius=10, font=F(13), command=lambda k=key: self.show(k))
            b.pack(fill="x", padx=10, pady=2)
            self.nav[key] = b

        main = ctk.CTkFrame(self, fg_color=BG)
        main.pack(side="left", fill="both", expand=True)
        self.page = ctk.CTkScrollableFrame(main, fg_color=BG, scrollbar_button_color=BORDER,
                                           scrollbar_button_hover_color=MUTED)
        self.page.pack(fill="both", expand=True, padx=20, pady=(16, 0))
        foot = ctk.CTkFrame(main, fg_color="transparent")
        foot.pack(fill="x", padx=28, pady=16)
        self.save_btn = button(foot, "Save", self._save, "primary", width=110)
        self.save_btn.pack(side="right")
        button(foot, "Cancel", self.destroy, "secondary", width=100).pack(side="right", padx=8)
        self.foot_hint = label(foot, "", 12, color=DANGER_TEXT)
        self.foot_hint.pack(side="left")
        self.vars: dict = {}
        self.show("model")
        self.after(50, lambda: (self.lift(), self.focus_force()))

    def show(self, key: str):
        self._collect()
        for k, b in self.nav.items():
            on = k == key
            b.configure(fg_color=BG if on else "transparent", hover_color=BG if on else SURFACE_2,
                        text_color=TEXT if on else TEXT_2, font=F(13, "bold" if on else "normal"))
        for w in ctk_children(self.page):
            w.destroy()
        self.current = key
        getattr(self, f"_page_{key}")()
        self._update_save()

    def _h(self, title, sub=""):
        label(self.page, title, 20, "bold").pack(anchor="w", padx=8, pady=(4, 0))
        if sub:
            label(self.page, sub, 13, color=TEXT_2, wrap=560).pack(anchor="w", padx=8, pady=(4, 14))

    def _switch(self, name, text, sub):
        r = ctk.CTkFrame(self.page, fg_color=SURFACE, corner_radius=12)
        r.pack(fill="x", padx=8, pady=5)
        t = ctk.CTkFrame(r, fg_color="transparent")
        t.pack(side="left", fill="x", expand=True, padx=16, pady=12)
        label(t, text, 13, "bold").pack(anchor="w")
        label(t, sub, 12, color=TEXT_2, wrap=440).pack(anchor="w")
        sw = ctk.CTkSwitch(r, text="", progress_color=ACCENT, fg_color=BORDER_STRONG, button_color=BG,
                           button_hover_color=SURFACE, width=46, switch_width=42, switch_height=22)
        sw.pack(side="right", padx=12)
        if getattr(self.s, name):
            sw.select()
        self.vars[name] = sw

    def _page_model(self):
        self._h("AI model", "WinFall sends a test picture when you connect, to check the model can see your screen.")

        def result(ok, spec, base):
            self.model_ok = ok
            if ok:
                self.s.provider, self.s.base_url, self.s.model_verified = spec, base, spec
            self._update_save()

        self.connect = ConnectModel(self.page, self.s, result)
        self.connect.pack(fill="x", padx=4)
        from .providers import fast_spec

        quick = fast_spec(self.s.provider)
        if quick:
            self._switch("fast_steps", "Fast steps",
                         f"Routine steps (clicking through, typing, checking a result) use the quicker "
                         f"{quick.split(':', 1)[1]} from the same provider. Your model still plans every task "
                         f"and takes over when a step goes wrong.")

    def _page_voice(self):
        self._h("Voice", "Just talk: WinFall works out which speech is meant for it. Pick who writes down what you say.")
        self.vpick = VoicePicker(self.page, self.s, self.s.provider)
        self.vpick.pack(fill="x", padx=4)

        def probe():
            return Settings(**{**self.s.__dict__, "stt": self.vpick.value, "stt_language": self.lang.get().strip()})

        self.mictest = MicTest(self.page, probe, self.vpick)
        self.mictest.pack(fill="x", padx=8, pady=(10, 6))
        self._switch("hands_free", "Listen hands-free", "Always listening while WinFall runs. Off: talk only while "
                                                        "holding the shortcut.")
        self._switch("wake_word_required", "Only act when I say \u201cWinFall\u201d",
                     "Safer in a noisy room: everything else you say is ignored.")
        g = ctk.CTkFrame(self.page, fg_color="transparent")
        g.pack(fill="x", padx=8, pady=(8, 0))
        g.grid_columnconfigure(1, weight=1)
        label(g, "Language", 13, "bold", TEXT_2).grid(row=0, column=0, sticky="w", pady=4)
        self.lang = entry(g, "auto, or a code like en, ta, si", height=36)
        self.lang.grid(row=0, column=1, sticky="ew", padx=(16, 0), pady=4)
        if self.s.stt_language:
            self.lang.insert(0, self.s.stt_language)
        label(g, "Talk shortcut", 13, "bold", TEXT_2).grid(row=1, column=0, sticky="w", pady=4)
        self.hotkey = entry(g, "ctrl+space", height=36)
        self.hotkey.grid(row=1, column=1, sticky="ew", padx=(16, 0), pady=4)
        self.hotkey.insert(0, self.s.talk_hotkey)

    def _page_safety(self):
        self._h("Safety", "Saying \"stop\", Esc twice or moving the mouse always stops WinFall, whatever you choose here.")
        self._switch("confirmations", "Ask before risky steps",
                     "Sending, deleting, paying, closing windows and typing passwords wait for your OK.")
        self._switch("start_with_windows", "Start with Windows", "Opens WinFall when you sign in, ready to listen.")
        self._switch("celebrate", "Celebrate finished tasks", "A short confetti burst around the WinFall button.")
        self._switch("use_ui_automation", "Read app controls",
                     "Uses Windows UI Automation to press buttons reliably. Password values are never read.")
        from . import chrome

        profs = chrome.profiles()
        self.chrome_menu = None
        if profs:
            r = ctk.CTkFrame(self.page, fg_color=SURFACE, corner_radius=12)
            r.pack(fill="x", padx=8, pady=5)
            tx = ctk.CTkFrame(r, fg_color="transparent")
            tx.pack(side="left", fill="x", expand=True, padx=16, pady=12)
            label(tx, "Chrome profile", 13, "bold").pack(anchor="w")
            label(tx, "WinFall opens Chrome and web pages in this profile, with your sign-ins and bookmarks.",
                  12, color=TEXT_2, wrap=360).pack(anchor="w")
            self._chrome_choices = {"The one I used last": ""}
            for pr in profs:
                self._chrome_choices[pr.label] = pr.folder
            cur = next((k for k, v in self._chrome_choices.items() if v and v == self.s.chrome_profile),
                       "The one I used last")
            self.chrome_menu = ctk.CTkOptionMenu(r, values=list(self._chrome_choices), width=230, height=34,
                                                 fg_color=BG, button_color=SURFACE_2, button_hover_color=BORDER,
                                                 text_color=TEXT, dropdown_fg_color=BG, dropdown_text_color=TEXT,
                                                 font=F(12), dropdown_font=F(12))
            self.chrome_menu.set(cur)
            self.chrome_menu.pack(side="right", padx=12)

    def _page_about(self):
        from . import __version__

        self._h("About WinFall", f"Version {__version__}. A hands-free voice and screen assistant for Windows.")
        c = card(self.page, fg=SURFACE, border=False)
        c.pack(fill="x", padx=8, pady=(0, 10))
        r = ctk.CTkFrame(c, fg_color="transparent")
        r.pack(fill="x", padx=16, pady=14)
        ctk.CTkLabel(r, text="", image=logo_img(40)).pack(side="left")
        tx = ctk.CTkFrame(r, fg_color="transparent")
        tx.pack(side="left", padx=14)
        label(tx, "WinFall is a product of Cogntix LLC", 14, "bold").pack(anchor="w")
        label(tx, "AI product agency \u00b7 cogntix.com", 12, color=TEXT_2).pack(anchor="w")
        label(self.page, "\u00a9 2026 Cogntix LLC. Released under the MIT License. Built on ideas from the "
                         "open-source Freefall project.", 12, color=MUTED, wrap=540).pack(anchor="w", padx=8,
                                                                                         pady=(0, 10))
        for icon, text, cmd in (
            ("folder", "Open logs folder", lambda: _open_path(data_dir() / "runs")),
            ("folder", "Open settings folder", lambda: _open_path(_cfg_dir())),
            ("external", "Visit cogntix.com", lambda: webbrowser.open("https://cogntix.com")),
            ("external", "Freefall, the project that inspired WinFall",
             lambda: webbrowser.open("https://github.com/walidboulanouar/freefall")),
        ):
            button(self.page, f"  {text}", cmd, "secondary", icon=img(icon, 16, TEXT_2), anchor="w").pack(
                fill="x", padx=8, pady=4)

    def _collect(self):
        if not hasattr(self, "current"):
            return
        for name, sw in self.vars.items():
            try:
                setattr(self.s, name, bool(sw.get()))
            except tk.TclError:
                pass
        self.vars = {}
        if self.current == "safety" and getattr(self, "chrome_menu", None) is not None:
            try:
                self.s.chrome_profile = self._chrome_choices.get(self.chrome_menu.get(), "")
            except tk.TclError:
                pass
            self.chrome_menu = None
        if self.current == "voice":
            self.mictest.stop()
            self.vpick.save_key()
            self.s.stt = self.vpick.value
            self.s.stt_language = self.lang.get().strip()
            self.s.talk_hotkey = self.hotkey.get().strip() or "ctrl+space"

    def _update_save(self):
        ok = self.model_ok
        self.save_btn.configure(state="normal" if ok else "disabled", fg_color=ACCENT if ok else "#C7C2F9")
        self.foot_hint.configure(text="" if ok else "Connect a model to save")

    def _save(self):
        self._collect()
        self.on_save(self.s)
        self.destroy()


def _cfg_dir():
    from .config import config_dir

    return config_dir()


def _open_path(p) -> None:
    try:
        os.makedirs(p, exist_ok=True)
        if WIN:
            os.startfile(str(p))  # type: ignore[attr-defined]
    except Exception:
        pass


# =====================================================================================
class Dialog(ctk.CTkToplevel):
    """A small modal question with two buttons. Result in .ok."""

    def __init__(self, root, title, body, ok_text="Allow", cancel_text="Cancel", icon="shield", danger=False):
        super().__init__(root, fg_color=BG)
        self.ok = False
        self.title(title)
        self.resizable(False, False)
        set_icon(self)
        self.attributes("-topmost", True)
        place(self, 460, 250)
        b = ctk.CTkFrame(self, fg_color="transparent")
        b.pack(fill="both", expand=True, padx=26, pady=22)
        box = ctk.CTkFrame(b, fg_color=WARN_SOFT if danger else ACCENT_SOFT, corner_radius=12, width=44, height=44)
        box.pack(anchor="w")
        box.pack_propagate(False)
        ctk.CTkLabel(box, text="", image=img(icon, 22, WARN if danger else ACCENT)).pack(expand=True)
        label(b, title, 17, "bold").pack(anchor="w", pady=(12, 4))
        label(b, body, 13, color=TEXT_2, wrap=400).pack(anchor="w")
        row = ctk.CTkFrame(b, fg_color="transparent")
        row.pack(fill="x", side="bottom")
        button(row, ok_text, lambda: self._done(True), "primary", width=120).pack(side="right")
        button(row, cancel_text, lambda: self._done(False), "secondary", width=100).pack(side="right", padx=8)
        self.protocol("WM_DELETE_WINDOW", lambda: self._done(False))
        self.after(30, lambda: (self.lift(), self.focus_force(), self.grab_set()))

    def _done(self, ok):
        self.ok = ok
        self.grab_release()
        self.destroy()


def ask(root, title, body, ok_text="Allow", cancel_text="Cancel", danger=False) -> bool:
    d = Dialog(root, title, body, ok_text, cancel_text, danger=danger)
    root.wait_window(d)
    return d.ok


# =====================================================================================
class ConfirmCard(ctk.CTkToplevel):
    """'Allow this step?' near the target. Cancels itself after a timeout."""

    def __init__(self, root, text: str, at: tuple[int, int] | None, timeout: int, done):
        super().__init__(root, fg_color=BG)
        self.done = done
        self.total = max(1, timeout)
        self.t0 = time.monotonic()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        frame = ctk.CTkFrame(self, fg_color=BG, corner_radius=14, border_width=1, border_color=BORDER_STRONG)
        frame.pack(fill="both", expand=True)
        top = ctk.CTkFrame(frame, fg_color="transparent")
        top.pack(fill="x", padx=18, pady=(16, 0))
        box = ctk.CTkFrame(top, fg_color=WARN_SOFT, corner_radius=10, width=36, height=36)
        box.pack(side="left", anchor="n")
        box.pack_propagate(False)
        ctk.CTkLabel(box, text="", image=img("shield", 18, WARN)).pack(expand=True)
        t = ctk.CTkFrame(top, fg_color="transparent")
        t.pack(side="left", padx=12, fill="x", expand=True)
        label(t, "Allow this step?", 14, "bold").pack(anchor="w")
        label(t, text, 13, color=TEXT_2, wrap=300).pack(anchor="w", pady=(2, 0))
        self.bar = ctk.CTkProgressBar(frame, height=4, corner_radius=2, progress_color=WARN, fg_color=SURFACE_2)
        self.bar.pack(fill="x", padx=18, pady=(14, 0))
        self.bar.set(1)
        row = ctk.CTkFrame(frame, fg_color="transparent")
        row.pack(fill="x", padx=18, pady=(12, 16))
        self.count = label(row, "", 12, color=MUTED)
        self.count.pack(side="left")
        button(row, "Allow", lambda: self._finish(True), "primary", width=90, height=34).pack(side="right")
        button(row, "Cancel", lambda: self._finish(False), "secondary", width=84, height=34).pack(side="right", padx=8)
        self.bind("<Escape>", lambda e: self._finish(False))

        self.update_idletasks()
        sc = scaling(self)
        w, h = 400, max(150, int(self.winfo_reqheight() / sc))
        vx, vy, vw, vh = virtual_screen(root)
        if at:
            x, y = at[0] + 28, at[1] + 28
        else:
            x, y = vx + (vw - w * sc) / 2, vy + vh - h * sc - 140
        x = max(vx + 8, min(x, vx + vw - w * sc - 8))
        y = max(vy + 8, min(y, vy + vh - h * sc - 60))
        self.geometry(f"{w}x{h}+{int(x / sc)}+{int(y / sc)}")
        self.after(20, lambda: (win_style(self, rounded=True), self.lift(), self.focus_force()))
        self._tick()

    def _tick(self):
        if self.done is None:
            return
        left = self.total - (time.monotonic() - self.t0)
        if left <= 0:
            self._finish(False)
            return
        self.bar.set(left / self.total)
        self.count.configure(text=f"Cancels in {math.ceil(left)} s")
        self.after(100, self._tick)

    def _finish(self, ok: bool):
        done, self.done = self.done, None
        try:
            self.destroy()
        except tk.TclError:
            pass
        if done:
            done(ok)

    def cancel(self):
        self._finish(False)


# =====================================================================================
class Overlay:
    """Full-screen, click-through canvas: the companion, its label, and Guide drawings."""

    R = 13

    def __init__(self, root) -> None:
        self.root = root
        self.vx, self.vy, self.vw, self.vh = virtual_screen(root)
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        if WIN:
            self.win.attributes("-transparentcolor", KEY)
        else:
            self.win.attributes("-alpha", 0.0)
        self.win.geometry(f"{self.vw}x{self.vh}+{self.vx}+{self.vy}")
        self.cv = tk.Canvas(self.win, bg=KEY, highlightthickness=0, width=self.vw, height=self.vh)
        self.cv.pack(fill="both", expand=True)
        win_style(self.win, click_through=True)
        self.state = "idle"
        self.pos = (self.vw / 2, self.vh / 2)
        self.visible = False
        self._anim = None
        self._label = ""
        self._status = ""
        self._level = 0.0
        self._listen_at = None
        self.font = tkfont.Font(family=family(), size=10, weight="bold")
        self._tick()

    def _c(self, sx, sy):
        return sx - self.vx, sy - self.vy

    def set_state(self, state: str, status: str = "") -> None:
        self.state = state
        self._status = status
        if state in ("paused", "error", "done", "thinking"):
            self._label = ""
        if state in ("listening", "thinking", "working", "paused", "error", "done"):
            self.visible = True
        self._redraw()

    def set_level(self, level: float, at: tuple[int, int] | None) -> None:
        self._level = level
        if at:
            self._listen_at = self._c(*at)

    def hide_now(self) -> None:
        """Remove the companion and drawings at once (you took over)."""
        if self._anim:
            self.root.after_cancel(self._anim)
            self._anim = None
        self.visible = False
        self._label = ""
        self.cv.delete("ink")
        self._redraw()

    def hide_soon(self, ms: int = 2500) -> None:
        stamp = time.monotonic()
        self._hide_stamp = stamp

        def go():
            if getattr(self, "_hide_stamp", None) == stamp and self.state in ("idle", "done", "error"):
                self.visible = False
                self._label = ""
                self._redraw()

        self.root.after(ms, go)

    def fly(self, sx: int, sy: int, label_text: str = "") -> None:
        self.visible = True
        target = self._c(sx, sy)
        start = self.pos
        t0 = time.monotonic()
        dur = 0.3
        self._label = label_text
        trail: list[tuple[float, float]] = []

        def step():
            t = min(1.0, (time.monotonic() - t0) / dur)
            e = 1 - (1 - t) ** 3
            arc = math.sin(math.pi * t) * min(60, math.dist(start, target) * 0.15)
            x = start[0] + (target[0] - start[0]) * e
            y = start[1] + (target[1] - start[1]) * e - arc
            trail.append((x, y))
            self.pos = (x, y)
            self._redraw(trail[-8:])
            if t < 1:
                self._anim = self.root.after(12, step)
            else:
                self._anim = None
                self._redraw()

        if self._anim:
            self.root.after_cancel(self._anim)
        step()

    def _tick(self) -> None:
        if self.state in ("listening", "thinking"):
            self._redraw()
        self.root.after(50, self._tick)

    def _redraw(self, trail=None) -> None:
        cv = self.cv
        cv.delete("buddy")
        if not self.visible:
            return
        col = STATE.get(self.state, STATE["working"])[0]
        x, y = self.pos
        r = self.R
        if self.state == "listening" and self._listen_at:
            x, y = self._listen_at[0] + 24, self._listen_at[1] + 24
            self.pos = (x, y)
            for k in range(3):
                rr = r + 6 + k * 7 + self._level * 16
                cv.create_oval(x - rr, y - rr, x + rr, y + rr, outline=col, width=max(1, 3 - k), tags="buddy")
        for i, (tx, ty) in enumerate(trail or []):
            tr = 2 + i * 0.5
            cv.create_oval(tx - tr, ty - tr, tx + tr, ty + tr, fill=col, outline="", tags="buddy")
        # the companion: a pointer like the logo
        pts = [(0, 0), (0, 72), (18, 56), (31, 84), (45, 78), (32, 51), (56, 51)]
        k = r * 2.1 / 84
        poly = []
        for px, py in pts:
            poly += [x - r * 0.6 + px * k, y - r * 0.9 + py * k]
        cv.create_polygon(poly, fill=col, outline="#FFFFFF", width=2, tags="buddy")
        if self.state == "thinking":
            a = time.monotonic() * 6
            cv.create_arc(x - r - 8, y - r - 8, x + r + 8, y + r + 8, start=math.degrees(a) % 360, extent=90,
                          style="arc", outline=col, width=3, tags="buddy")
        text = self._label or (self._status if self.state in ("paused", "error", "done") else "")
        if text:
            self._bubble(x + r + 8, y + r + 6, text, col)

    def _bubble(self, x, y, text, col) -> None:
        text = text if len(text) <= 80 else text[:79] + "…"
        tid = self.cv.create_text(x + 12, y + 8, text=text, anchor="nw", fill=TEXT, font=self.font, tags="buddy")
        x1, y1, x2, y2 = self.cv.bbox(tid)
        dx = min(0, self.vw - 8 - (x2 + 12))
        dy = min(0, self.vh - 8 - (y2 + 8))
        if dx or dy:
            self.cv.move(tid, dx, dy)
            x1, y1, x2, y2 = x1 + dx, y1 + dy, x2 + dx, y2 + dy
        rect = self.cv.create_rectangle(x1 - 12, y1 - 7, x2 + 12, y2 + 7, fill=BG, outline=col, width=2, tags="buddy")
        self.cv.create_rectangle(x1 - 12, y1 - 7, x1 - 8, y2 + 7, fill=col, outline="", tags="buddy")
        self.cv.tag_raise(tid, rect)

    def draw(self, kind: str, **c) -> None:
        cv = self.cv
        col = ACCENT
        text = c.get("label", "")
        if kind == "circle":
            x, y = self._c(c["x"], c["y"])
            rr = c["r"]
            cv.create_oval(x - rr, y - rr, x + rr, y + rr, outline=col, width=4, tags="ink")
            lx, ly = x + rr * 0.75, y + rr * 0.75
        elif kind == "arrow":
            x1, y1 = self._c(c["x1"], c["y1"])
            x2, y2 = self._c(c["x2"], c["y2"])
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            nx, ny = -(y2 - y1) * 0.18, (x2 - x1) * 0.18
            cv.create_line(x1, y1, mx + nx, my + ny, x2, y2, smooth=True, fill=col, width=4,
                           arrow="last", arrowshape=(16, 20, 7), tags="ink")
            lx, ly = x2 + 6, y2 + 6
        else:
            x1, y1 = self._c(c["x1"], c["y1"])
            x2, y2 = self._c(c["x2"], c["y2"])
            cv.create_rectangle(x1 - 4, y1 - 4, x2 + 4, y2 + 4, outline=col, width=4, tags="ink")
            lx, ly = x2, y2
        if text:
            t = cv.create_text(lx + 14, ly + 9, text=text, anchor="nw", fill="#FFFFFF", font=self.font, tags="ink")
            b = cv.bbox(t)
            rr = cv.create_rectangle(b[0] - 8, b[1] - 5, b[2] + 8, b[3] + 5, fill=col, outline="", tags="ink")
            cv.tag_raise(t, rr)
        cv.tag_raise("buddy")

    def clear(self) -> None:
        self.cv.delete("ink")
