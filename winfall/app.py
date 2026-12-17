"""The WinFall desktop app.

- Listens hands-free (say "WinFall, ...") and shows your words live.
- A pill with the WinFall character sits at the top of every screen.
- Two modes: Drive (does it) and Guide (shows you).
- One task at a time on a worker thread; Esc twice or "stop" ends it.
"""

from __future__ import annotations

import queue
import sys
import threading
import time
from pathlib import Path

from . import drawjob, net, sketches, uia
from .addressing import is_stop, quick_intent, split_wake, yes_no
from .agent import Agent, Env, Result
from .capture import Capturer
from .config import Settings
from .executor import Executor, make_live_input
from .instant import Instant
from .listen import Engine, VoiceError
from .opener import Opener
from .pill import PillBar
from .providers import OPENAI_COMPATIBLE, ProviderError, fast_spec, is_for_assistant, make_provider
from .ui import ConfirmCard, Onboarding, Overlay, Panel, SettingsWindow, setup_theme

WIN = sys.platform == "win32"
FOLLOW_UP_S = 8.0  # after "WinFall?" the next sentence is taken as a request


class TkUI:
    """The agent's view of the UI. Called from the worker thread; every call is
    posted to the Tk thread. confirm() blocks the worker until the user answers
    (by click or by saying yes / no)."""

    def __init__(self, app: "App") -> None:
        self.app = app

    def status(self, state, text=""):
        self.app.post(lambda: self.app.set_state(state, text))

    def fly(self, sx, sy, label=""):
        self.app.post(lambda: self.app.overlay.fly(sx, sy, label))

    def bubble(self, text):
        def go():
            self.app.overlay._label = text
            self.app.overlay._redraw()
            self.app.panel.add_step(text, "say")
            self.app.pill_step(text)

        self.app.post(go)

    def draw(self, kind, **coords):
        self.app.post(lambda: self.app.overlay.draw(kind, **coords))

    def clear(self):
        self.app.post(self.app.overlay.clear)

    def step(self, text, kind="ok"):
        def go():
            self.app.panel.add_step(text, kind)
            if kind in ("ok", "plan"):
                self.app.pill_step(text)

        self.app.post(go)

    def confirm(self, text, sx, sy, timeout):
        done = threading.Event()
        answer = {"ok": False}

        def finish(ok):
            answer["ok"] = ok
            self.app.card = None
            done.set()

        def show():
            self.app.card = ConfirmCard(self.app.root, text, (sx, sy) if sx is not None else None, timeout, finish)
            what = text.split(" \u2014 ")[0]
            self.app.pills.set("paused", what + "?  Say yes or no")

        self.app.post(show)
        while not done.wait(0.1):
            if self.app.agent and self.app.agent.stop_event.is_set():
                self.app.post(lambda: self.app.card and self.app.card.cancel())
                done.wait(1)
                return False
        return answer["ok"]


class App:
    def __init__(self) -> None:
        if WIN:
            from . import win32

            win32.ensure_dpi_aware()
            self.w32 = win32
        else:
            self.w32 = None
        self.s = Settings.load()
        import customtkinter as ctk

        setup_theme()
        self.root = ctk.CTk()
        self.root.withdraw()
        self.root.title("WinFall")
        self.q: queue.SimpleQueue = queue.SimpleQueue()
        self.overlay = Overlay(self.root)
        self.panel = Panel(self.root, self.s, self.ask, self.stop_task, self.set_mode, self.open_settings,
                           self.toggle_listening)
        self.panel.hide()
        self.ui = TkUI(self)
        self.opener = Opener()
        self.instant = Instant()
        self.engine: Engine | None = None
        self.agent: Agent | None = None
        self.executor: Executor | None = None
        self.busy = False
        self.mode_now = self.s.mode
        self.listening_on = self.s.hands_free
        self.hearing = False
        self.follow_until = 0.0
        self.ptt_until = 0.0
        self.ptt_down = False
        self.card: ConfirmCard | None = None
        self._early: list[str] = []
        self.prev_fg = 0
        self.hooks = None
        self.tray = None
        self.settings_win = None
        self.started = False
        self.pills = PillBar(self.root, self.toggle_panel, level=lambda: self.engine.level if self.engine else 0.0,
                             pos=self.s.pill_pos, on_moved=self._pill_moved, on_stop=self.pill_stop,
                             menu=self._orb_menu)
        self.root.after(16, self._pump)
        if self.s.model_ready():
            self._start(first=False)
        else:
            self.pills.set("idle", "Set up WinFall")
            self.root.after(100, self._onboard)

    # ---- plumbing ---------------------------------------------------------------
    def post(self, fn) -> None:
        self.q.put(fn)

    def _pump(self) -> None:
        try:
            while True:
                fn = self.q.get_nowait()
                try:
                    fn()
                except Exception as e:  # keep the UI alive
                    print("ui error:", e, file=sys.stderr)
        except queue.Empty:
            pass
        self.root.after(16, self._pump)

    def _onboard(self) -> None:
        Onboarding(self.root, self.s, self._onboarded, self.quit)

    def _onboarded(self) -> None:
        self.s.save()
        self.panel.refresh()
        self._start(first=True)

    def _start(self, first: bool) -> None:
        if self.started:
            return
        self.started = True
        threading.Thread(target=self.opener._load, daemon=True).start()  # warm the app list
        threading.Thread(target=self._warm, daemon=True).start()
        self._apply_autostart()
        self._start_hooks()
        self._start_tray()
        self._start_voice()
        self.panel.refresh()
        self.panel.set_mic(self.listening_on)
        if first:
            self.panel.show()
        self._idle(hello=True)
        from .config import vendor_of
        from .ui import HEARS

        if vendor_of(self.s.provider) not in HEARS and self.s.stt in ("", "auto"):
            # Your model can't hear (e.g. Claude): ask once for an accurate voice service.
            self.panel.add_step("Your model can't hear audio. Pick a voice service in Settings > Voice for "
                                "accurate listening.", "fail")
            self.root.after(800, lambda: (self.open_settings(), self.settings_win and self.settings_win.show("voice")))

    def pill_stop(self) -> None:
        """The orb's stop badge: stop the current action now."""
        if self.busy:
            self.stop_task("Stopped")
            self.overlay.hide_now()

    def stop_everything(self) -> None:
        """Right-click > Stop: stop the action and stop listening."""
        self.pill_stop()
        self.set_listening(False)
        self.panel.add_step("Stopped. Listening is off: right-click the orb to listen again.", "info")

    def _orb_menu(self) -> list:
        """Everything the orb can do (one click on it opens this)."""
        items = []
        if self.busy:
            items.append(("\u25a0  Stop now", self.pill_stop))
        if self.listening_on:
            items.append(("Stop listening", self.stop_everything))
        else:
            items.append(("Start listening", lambda: self.set_listening(True)))
        items.append(("Drive mode \u2713" if self.s.mode == "drive" else "Drive mode",
                      lambda: self.set_mode("drive")))
        items.append(("Guide mode \u2713" if self.s.mode == "guide" else "Guide mode",
                      lambda: self.set_mode("guide")))
        items += [("-", None), ("Open WinFall", self.show_panel), ("Settings", self.open_settings),
                  ("Move to the top centre", self.pills.reset_position),
                  ("Hide the orb (show it again from the tray icon)", lambda: self.pills.show(False)),
                  ("-", None), ("Quit WinFall", self.quit)]
        return items

    def _pill_moved(self, xy: list) -> None:
        self.s.pill_pos = xy
        self.s.save()

    def _warm(self) -> None:
        """Open the connection to the model's provider now, so the first request is fast."""
        from .config import vendor_of

        base = OPENAI_COMPATIBLE.get(vendor_of(self.s.provider)) or {
            "anthropic": "https://api.anthropic.com", "gemini": "https://generativelanguage.googleapis.com"
        }.get(vendor_of(self.s.provider), "")
        if base.startswith("https://"):
            net.warm(base)

    # ---- start-up pieces -------------------------------------------------------------
    def _apply_autostart(self) -> None:
        if not WIN:
            return
        try:
            import winreg

            exe = Path(sys.executable).resolve().parent.parent / "WinFall.exe"
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                                 winreg.KEY_SET_VALUE)
            if self.s.start_with_windows and exe.exists():
                winreg.SetValueEx(key, "WinFall", 0, winreg.REG_SZ, f'"{exe}"')
            else:
                try:
                    winreg.DeleteValue(key, "WinFall")
                except FileNotFoundError:
                    pass
            winreg.CloseKey(key)
        except Exception:
            pass

    def _start_hooks(self) -> None:
        if not WIN:
            return
        from .hooks import Hooks

        if self.hooks:
            self.hooks.stop()
        try:
            self.hooks = Hooks(
                on_stop=self.esc_stop,
                on_talk=self._talk_key,
                on_panel=lambda: self.post(self.toggle_panel),
                on_user_input=self._takeover,
                talk_hotkey=self.s.talk_hotkey,
                panel_hotkey=self.s.panel_hotkey,
                pointer_tolerance=self.s.pointer_tolerance_px,
            )
            self.hooks.ignore = self.pills.contains
        except Exception as e:
            self.panel.add_step(f"Shortcut problem: {e}. Fix it in Settings.", "fail")
            self.hooks = None
            return
        if not self.hooks.start():
            self.panel.add_step(f"Esc twice and the talk shortcut are off: {self.hooks.error}", "fail")

    def _start_tray(self) -> None:
        try:
            import pystray

            from .art import logo
        except Exception:
            return

        def mode_item(m, label):
            return pystray.MenuItem(label, lambda: self.post(lambda: self.set_mode(m)),
                                    checked=lambda item: self.s.mode == m, radio=True)

        menu = pystray.Menu(
            pystray.MenuItem("Show WinFall", lambda: self.post(self.show_panel), default=True),
            pystray.MenuItem("Listening", lambda: self.post(self.toggle_listening),
                             checked=lambda item: self.listening_on),
            pystray.Menu.SEPARATOR,
            mode_item("drive", "Drive"), mode_item("guide", "Guide"),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Show the orb", lambda: self.post(lambda: self.pills.show(True))),
            pystray.MenuItem("Move the orb to the top centre",
                             lambda: self.post(lambda: (self.pills.show(True), self.pills.reset_position()))),
            pystray.MenuItem("Settings", lambda: self.post(self.open_settings)),
            pystray.MenuItem("Quit WinFall", lambda: self.post(self.quit)),
        )
        self.tray = pystray.Icon("WinFall", logo(64), "WinFall by Cogntix LLC", menu)
        self.tray.run_detached()

    def _start_voice(self) -> None:
        """Open the microphone on a helper thread, so the app appears at once."""
        if self.engine:
            self.engine.stop()
            self.engine = None
        threading.Thread(target=self._open_voice, daemon=True).start()

    def _open_voice(self) -> None:
        eng = Engine(
            self.s,
            on_start=lambda: self.post(self._v_start),
            on_partial=lambda t: self.post(lambda: self._v_partial(t)),
            on_final=lambda t, for_me=None: self.post(lambda: self._v_final(t, for_me)),
            on_error=lambda m: self.post(lambda: self._v_error(m)),
        )
        try:
            eng.start()
        except VoiceError as e:
            msg = str(e)
            self.post(lambda: (self.panel.add_step(msg, "fail"),
                               self.pills.set("error", "Microphone unavailable", hold=6, fallback="muted")))
            return

        def ready():
            self.engine = eng
            if not self.listening_on:
                eng.pause()
            self.panel.add_step(f"Voice: {eng.src.label}", "info")

        self.post(ready)

    # ---- state shown everywhere ---------------------------------------------------------
    def _idle(self, hello: bool = False) -> None:
        if self.listening_on:
            self.pills.set("idle", "Ready \u00b7 just talk" if hello else "",
                           hold=5 if hello else 0, fallback="idle")
        else:
            self.pills.set("muted", "")

    def set_state(self, state: str, text: str = "") -> None:
        self.overlay.set_state(state, text)
        self.panel.set_state(state, text)
        if state == "working" and self.mode_now == "guide":
            self.pills.set("guiding", self.pills.text if self.pills.state in ("working", "guiding") else "")
        elif state in ("thinking", "working", "paused"):
            keep = self.pills.text if self.pills.state == state else ""
            self.pills.set(state, text or keep)
        if state in ("idle", "done", "error"):
            self.overlay.hide_soon(4000 if state != "idle" else 300)

    def pill_step(self, text: str) -> None:
        if self.busy:
            self.pills.set("guiding" if self.mode_now == "guide" else "working", text)

    def toggle_panel(self) -> None:
        if self.panel.visible():
            self.panel.hide()
        else:
            self.show_panel()

    def show_panel(self) -> None:
        if self.w32:
            hwnd, _, _ = self.w32.foreground()
            if hwnd and hwnd != self.w32.top_hwnd(self.panel.winfo_id()):
                self.prev_fg = hwnd
        self.panel.show()

    def set_mode(self, mode: str) -> None:
        if mode not in ("drive", "guide"):
            return
        if self.busy:
            self.panel.add_step("Stop the current task to change modes.", "skip")
            self.panel.seg.set(self.s.mode)
            return
        self.s.mode = mode
        self.s.save()
        self.panel.refresh()

    def open_settings(self) -> None:
        if self.busy:
            self.panel.add_step("Stop the current task to open Settings.", "skip")
            return
        if self.settings_win is not None and self.settings_win.winfo_exists():
            self.settings_win.lift()
            self.settings_win.focus_force()
            return
        self.settings_win = SettingsWindow(self.root, self.s, self._save_settings)

    def _save_settings(self, new: Settings) -> None:
        old = dict(self.s.__dict__)
        self.s.__dict__.update(new.__dict__)
        self.s.save()
        self.panel.refresh()
        if new.talk_hotkey != old["talk_hotkey"]:
            self._start_hooks()
        if any(new.__dict__[k] != old[k] for k in ("provider", "stt", "stt_language")):
            self._start_voice()
            threading.Thread(target=self._warm, daemon=True).start()
        if new.hands_free != old["hands_free"]:
            self.set_listening(new.hands_free)
        if new.start_with_windows != old["start_with_windows"]:
            self._apply_autostart()
        self.panel.add_step("Settings saved", "info")

    # ---- listening ---------------------------------------------------------------------
    def toggle_listening(self) -> None:
        self.set_listening(not self.listening_on)

    def set_listening(self, on: bool) -> None:
        self.listening_on = on
        if self.engine:
            (self.engine.resume if on else self.engine.pause)()
        self.panel.set_mic(on)
        if not self.busy:
            if on:
                self.pills.set("idle", "Listening \u00b7 just talk", hold=3)
            else:
                self.pills.set("muted")

    def _talk_key(self, down: bool) -> None:
        """Talk shortcut (hook thread): talk without saying the name."""
        def go():
            self.ptt_down = down
            if down:
                if self.engine:
                    self.engine.resume()
                self.ptt_until = time.monotonic() + 60
                if not self.busy:
                    self.hearing = True
                    self.pills.set("listening", "")
            else:
                self.ptt_until = time.monotonic() + 4
                if self.engine:
                    self.engine.force_end()
                    if not self.listening_on:
                        self.root.after(1500, lambda: self.engine and not self.ptt_down and self.engine.pause())
        self.post(go)

    def _v_start(self) -> None:
        if self.busy or self.card:
            return
        self.hearing = True
        self.pills.set("listening", "")
        self.panel.set_state("listening")

    def _v_partial(self, text: str) -> None:
        if self.busy and not self.card:
            if is_stop(text):
                self.stop_task("Stopped by voice")
            else:
                self.pills.set(self.pills.state if self.pills.state in ("working", "guiding", "thinking") else "working",
                               f"Hearing: {text}")
            return
        if self.card:
            return
        addressed, rest = split_wake(text, self.s.wake_word)
        self.pills.set("listening", rest if addressed and rest else text)

    def _v_final(self, text: str, for_me: bool | None = None) -> None:
        self.hearing = False
        text = (text or "").strip()
        now = time.monotonic()
        # 1. waiting for approval: yes / no
        if self.card is not None:
            ans = yes_no(split_wake(text, self.s.wake_word)[1] or text)
            if ans is not None:
                self.panel.add_step(f"You said \u201c{text}\u201d", "info")
                self.card._finish(ans)
            return
        # 2. working: "stop" stops; anything else meant for WinFall changes the task right away
        if self.busy:
            if is_stop(text):
                self.stop_task("Stopped by voice")
                return
            if not text:
                return
            addressed, rest = split_wake(text, self.s.wake_word)
            req = rest if addressed else text
            guess = quick_intent(req)
            if req and (addressed or guess is True or for_me is True or (guess is None and for_me is not False)):
                self._instruct(req)
            else:
                self.panel.add_step(f"Heard \u201c{text}\u201d (not for WinFall, ignored)", "info")
            return
        if not text:
            self.panel.set_state("idle")
            self._idle()
            return
        addressed, rest = split_wake(text, self.s.wake_word)
        if addressed and not rest:
            self.follow_until = now + FOLLOW_UP_S
            self.pills.set("listening", "Yes? I'm listening", hold=FOLLOW_UP_S, fallback="idle")
            return
        request = rest if addressed else text
        if addressed or now < self.follow_until or now < self.ptt_until:
            self._accept(request, "you spoke to WinFall")
            return
        if self.s.wake_word_required:
            self._ignore(text)
            return
        # No name needed: decide whether this was meant for WinFall.
        guess = quick_intent(request)
        if guess is True or (guess is None and for_me is True):
            self._accept(request, "a request")
            return
        if guess is False or for_me is False:
            self._ignore(text)
            return
        self.pills.set("thinking", f"\u201c{request}\u201d")
        box: list = []

        def ask_model():
            try:
                box.append(is_for_assistant(request, self.s.provider, self.s.base_url))
            except Exception:  # noqa: BLE001
                box.append(False)

        def poll():
            if not box:
                self.root.after(60, poll)
                return
            if box[0] and not self.busy:
                self._accept(request, "a request")
            else:
                self._ignore(text)

        threading.Thread(target=ask_model, daemon=True).start()
        self.root.after(60, poll)

    def _instruct(self, text: str) -> None:
        """You said (or typed) something while WinFall works: it follows it at once."""
        if self.agent is None:
            self._early.append(text)  # the task is still starting: hand it over the moment it's ready
        else:
            self.agent.add_instruction(text)
        self.panel.add_step(f"New instruction: {text}", "task")
        self.pills.set("guiding" if self.mode_now == "guide" else "working", f"Got it: {text}")

    def _accept(self, request: str, why: str) -> None:
        self.ptt_until = 0.0
        self.follow_until = 0.0
        if is_stop(request):
            self._idle()
            return
        self.ask(request, from_voice=True)

    def _ignore(self, text: str) -> None:
        """Speech that wasn't for WinFall: show what was heard, briefly, and do nothing."""
        self.panel.set_state("idle")
        self.panel.add_step(f"Heard \u201c{text}\u201d (not for WinFall, ignored)", "info")
        if self.listening_on:
            self.pills.set("idle", f"Heard \u201c{text[:40]}\u201d", hold=2.5, fallback="idle")
        else:
            self.pills.set("muted")

    def _v_error(self, msg: str) -> None:
        self.panel.add_step(msg, "fail")
        if not self.busy:
            self.pills.set("error", "Voice problem · see WinFall", hold=6,
                           fallback="idle" if self.listening_on else "muted")

    # ---- stopping -----------------------------------------------------------------
    def esc_stop(self) -> None:
        """Esc twice (hook thread): stop everything now."""
        if self.agent:
            self.agent.stop("Stopped: Esc twice")
        if self.executor:
            self.executor.release_all()
        self.post(lambda: self.card and self.card.cancel())
        self.post(self.overlay.hide_now)

    def _takeover(self, kind: str) -> None:
        if self.agent and self.busy:
            self.agent.stop("Paused: you took over" + (" the mouse" if kind != "key" else " the keyboard"))
            if self.executor:
                self.executor.release_all()
            self.post(self.overlay.hide_now)  # your pointer only: remove WinFall's

    def stop_task(self, reason: str = "Stopped") -> None:
        if not self.busy:
            return
        if self.agent:
            self.agent.stop(reason)
        else:
            self._stop_early = reason  # the task is still starting: it stops the moment it's ready
            if self.executor:
                self.executor.abort(True)
        if self.executor:
            self.executor.release_all()
        if self.card:
            self.card.cancel()
        self.pills.set("error", reason, hold=3.0, fallback="idle" if self.listening_on else "muted")

    # ---- tasks --------------------------------------------------------------------
    def ask(self, text: str, cursor: tuple[int, int] | None = None, from_voice: bool = False) -> None:
        if self.busy:
            self._instruct(text)
            return
        if not self.s.model_ready():
            self.panel.add_step("Connect a model first: click the model button below.", "fail")
            self.open_settings()
            return
        mode = self.s.mode
        self.mode_now = mode
        self.panel.add_step(text, "task")
        self.overlay.clear()
        self.pills.set("thinking", text)
        if cursor is None:
            cursor = self.w32.cursor_pos() if self.w32 else (0, 0)
        if self.panel.visible() and not from_voice:
            # Give the keyboard back to the app the user was in.
            self.panel.hide()
            if self.w32 and self.prev_fg:
                try:
                    self.w32.user32.SetForegroundWindow(self.prev_fg)
                except Exception:
                    pass
        self.busy = True
        self._early: list[str] = []
        self._stop_early = ""
        threading.Thread(target=self._work, args=(text, cursor, mode), daemon=True, name="winfall-task").start()

    def _work(self, text: str, cursor: tuple[int, int], mode: str) -> None:
        result = Result(False, "Stopped")
        try:
            with uia.thread_init():
                cap = Capturer(self.s.monitor, self.s.max_frame_width)
                use_uia = self.s.use_ui_automation and uia.available() and WIN
                elements = uia.Elements() if use_uia else None
                live = make_live_input() if mode == "drive" else None
                self.executor = ex = Executor(live, self.opener, elements)
                env = Env(grab=cap.grab, settle=lambda max_s, cancel: cap.settle(max_s, cancel))
                self.opener.chrome_profile = self.s.chrome_profile
                if self.w32:
                    env.foreground = self.w32.foreground
                    env.pointer = self.w32.cursor_pos
                    env.windows = lambda: self.w32.list_windows(15)
                    env.screens = cap.screen_count
                if elements is not None:
                    env.at_point = uia.Elements.at_point
                    env.focused_is_password = uia.Elements.focused_is_password
                frame = cap.grab()
                lines = self.instant.match(text, frame.to_frame(*cursor), (frame.width // 2, frame.height // 2))
                provider = None if lines else make_provider(self.s.provider, self.s.base_url)
                fast = None
                if provider and self.s.fast_steps and mode == "drive":
                    spec = fast_spec(self.s.provider)
                    try:
                        fast = make_provider(spec, self.s.base_url) if spec else None
                    except Exception:  # noqa: BLE001
                        fast = None
                agent = Agent(self.s, provider or _NoModel(), ex, env, self.ui, elements=elements, fast=fast)
                self.agent = agent
                while self._early:
                    agent.add_instruction(self._early.pop(0))
                if getattr(self, "_stop_early", ""):
                    raise _StoppedEarly(self._stop_early)
                if self.hooks and mode == "drive":
                    agent.on_confirm_wait = lambda waiting: self.hooks.disarm() if waiting else self.hooks.arm()
                    self.hooks.arm()
                if provider is not None:
                    ex.sketcher = self._sketcher(provider, agent)
                job = drawjob.match(text) if (not lines and mode == "drive" and live is not None) else None
                if lines:
                    result = agent.run_lines(lines, mode)
                elif job:
                    try:
                        result = drawjob.run(agent, *job)
                    except drawjob.Fallback as f:
                        agent._log(kind="drawjob_fallback", why=str(f))
                        result = agent.run(text, mode, hint=f"The quick Paint drawing didn't finish ({f}). "
                                                             "Continue from what is on the screen.")
                else:
                    result = agent.run(text, mode)
        except _StoppedEarly as e:
            result = Result(False, str(e) or "Stopped")
        except ProviderError as e:
            result = Result(False, str(e))
        except Exception as e:  # noqa: BLE001
            result = Result(False, f"{type(e).__name__}: {e}"[:300])
        finally:
            if self.hooks:
                self.hooks.disarm()
            if self.executor:
                self.executor.release_all()
            self.post(lambda: self._finished(result))

    def _sketcher(self, provider, agent):
        """subject -> line sketch on the 100-grid, from your model; kept on disk for next time."""
        import json
        import re

        from .config import data_dir

        def sketch(subject: str):
            name = sketches.canonical(subject) or subject.lower()
            slug = re.sub(r"[^a-z0-9]+", "-", name)[:40].strip("-") or "sketch"
            path = data_dir() / "sketches" / f"{slug}.json"
            try:
                return [tuple(x) for x in json.loads(path.read_text(encoding="utf-8"))]
            except Exception:  # noqa: BLE001
                pass
            self.ui.status("thinking", f"Planning the drawing of {name}\u2026")
            out = ""
            for piece in provider.stream(sketches.SKETCH_PROMPT, f"Draw: {name}", None, agent.redirect,
                                         max_tokens=3000):
                out += piece
            grid = sketches.parse_grid(out)
            if len(grid) < 3:
                return None
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(grid), encoding="utf-8")
            except OSError:
                pass
            self.ui.status("working")
            return grid

        return sketch

    def _finished(self, result: Result) -> None:
        leftover = self.agent.pending() if self.agent else []
        self.busy = False
        self.agent = None
        fallback = "idle" if self.listening_on else "muted"
        if result.ok:
            self.set_state("done", result.summary)
            self.panel.add_step(result.summary, "sum")
            self.pills.set("done", result.summary, hold=min(14.0, 4 + len(result.summary) / 12), fallback=fallback)
            if self.s.celebrate:  # confetti around the orb: the task is done
                self.pills.celebrate()
        else:
            paused = result.summary.startswith(("Paused", "Stopped"))
            self.set_state("paused" if paused else "error", result.summary[:80])
            if paused:
                self.overlay.hide_now()  # you have the mouse: no WinFall pointer
            self.panel.add_step(result.summary, "skip" if paused else "fail")
            self.pills.set("error", result.summary, hold=min(14.0, 4 + len(result.summary) / 12), fallback=fallback)
            if not paused:
                self.overlay.hide_soon(5000)
        self.panel.set_state("idle")
        if leftover and not result.summary.startswith("Stopped"):
            self.root.after(300, lambda: self.ask(" ".join(leftover), from_voice=True))

    # ---- quit -----------------------------------------------------------------------
    def quit(self) -> None:
        self.esc_stop()
        if self.engine:
            self.engine.stop()
        if self.hooks:
            self.hooks.stop()
        if self.tray:
            try:
                self.tray.stop()
            except Exception:
                pass
        self.pills.destroy()
        self.root.after(50, self.root.destroy)

    def run(self) -> None:
        self.root.mainloop()


class _StoppedEarly(Exception):
    pass


class _NoModel:
    name = "instant"

    def stream(self, *a, **k):
        return iter(())


def single_instance() -> bool:
    if not WIN:
        return True
    import ctypes

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = ctypes.c_void_p
    handle = k.CreateMutexW(None, False, "Local\\WinFall.SingleInstance")
    single_instance._handle = handle  # keep it alive
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


def main() -> None:
    if not single_instance():
        if WIN:
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, "WinFall is already running. Click the round WinFall button at "
                                                   "the top of your screen, or press Ctrl+Alt+W.", "WinFall", 0x40)
        return
    # Switch threads often: the mouse and keyboard hooks, the voice, the orb and the agent
    # each get the interpreter within ~1 ms, so nothing waits behind anything else.
    sys.setswitchinterval(0.001)
    App().run()
