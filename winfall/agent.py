"""The agent loop: screenshot -> planner streams command lines -> each line is
parsed, checked by the safety gate and run the moment it is complete ->
fresh screenshot -> ... until `done`, Esc twice, or the turn limit."""

from __future__ import annotations

import json
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from . import prompt
from .capture import Frame
from .commands import CommandError, LineSplitter, parse_line
from .config import Settings, data_dir
from .executor import Executor
from .providers import Provider, ProviderError
from .safety import Context, Gate


class UI(Protocol):
    def status(self, state: str, text: str = "") -> None: ...
    def fly(self, sx: int, sy: int, label: str = "") -> None: ...
    def bubble(self, text: str) -> None: ...
    def draw(self, kind: str, **coords) -> None: ...
    def clear(self) -> None: ...
    def confirm(self, text: str, sx: int | None, sy: int | None, timeout: int) -> bool: ...
    def step(self, text: str, kind: str = "ok") -> None: ...


class PrintUI:
    """Terminal UI for the command line."""

    def __init__(self, ask: Callable[[str], bool] | None = None) -> None:
        self.ask = ask

    def status(self, state, text=""):
        print(f"[{state}] {text}".rstrip())

    def fly(self, sx, sy, label=""):
        pass

    def bubble(self, text):
        print(f"  » {text}")

    def draw(self, kind, **coords):
        print(f"  (draw {kind} {coords})")

    def clear(self):
        pass

    def confirm(self, text, sx, sy, timeout):
        if self.ask:
            return self.ask(text)
        return False

    def step(self, text, kind="ok"):
        mark = {"ok": "✓", "skip": "·", "fail": "✗", "plan": "→"}.get(kind, "-")
        print(f"  {mark} {text}")


@dataclass
class Env:
    """The parts of the PC the agent reads; replaceable in tests."""

    grab: Callable[[], Frame]
    foreground: Callable[[], tuple[int, str, str]] = lambda: (0, "", "")
    at_point: Callable[[int, int], tuple[str, str, bool]] = lambda x, y: ("", "", False)
    focused_is_password: Callable[[], bool] = lambda: False
    pointer: Callable[[], tuple[int, int]] = lambda: (0, 0)
    windows: Callable[[], list[dict]] = lambda: []  # open app windows, front first
    screens: Callable[[], int] = lambda: 1
    # wait until the screen stops changing (at most max_s; ends early when cancel is set)
    # (without a screen to watch, e.g. in tests: a short pause)
    settle: Callable[[float, threading.Event], float] = lambda max_s, cancel: (cancel.wait(min(max_s, 0.05)),
                                                                               min(max_s, 0.05))[1]


@dataclass
class Result:
    ok: bool
    summary: str
    turns: int = 0
    actions: list[str] = field(default_factory=list)


class Agent:
    def __init__(self, settings: Settings, provider: Provider, executor: Executor, env: Env, ui: UI,
                 elements=None, speak: Callable[[str], None] | None = None, fast: Provider | None = None) -> None:
        self.s = settings
        self.provider = provider
        self.fast = fast  # a quick model for routine steps; the main model plans and recovers
        self._task = ""
        self.ex = executor
        self.env = env
        self.ui = ui
        self.elements = elements
        self.speak = speak
        self.gate = Gate(confirmations=settings.confirmations)
        self.stop_event = threading.Event()
        self.stop_reason = ""
        self.inbox: queue.SimpleQueue[str] = queue.SimpleQueue()  # what you say while it works
        self.redirect = threading.Event()  # set when a new instruction arrives: cut the current step short
        self.updates: list[str] = []
        self._opened: set[str] = set()
        self.on_confirm_wait: Callable[[bool], None] | None = None  # pause takeover watch while asking
        self._log_path = data_dir() / "runs" / time.strftime("%Y%m%d.jsonl")
        self._log_path.parent.mkdir(parents=True, exist_ok=True)

    # ---- control --------------------------------------------------------------
    def stop(self, reason: str = "stopped") -> None:
        if not self.stop_event.is_set():
            self.stop_reason = reason
            self.stop_event.set()
            self.redirect.set()
        abort = getattr(self.ex, "abort", None)
        if abort:
            abort(True)  # the mouse and keyboard stop mid-stroke, right now

    def add_instruction(self, text: str) -> None:
        """A new instruction while working (from voice or the WinFall window). The current
        model reply is cut short and the next step follows it."""
        self.inbox.put(text)
        self.redirect.set()

    def pending(self) -> list[str]:
        out = []
        while True:
            try:
                out.append(self.inbox.get_nowait())
            except queue.Empty:
                return out

    def _take_updates(self, history: list[str]) -> bool:
        new = self.pending()
        for u in new:
            self.updates.append(u)
            history.append(f"NEW INSTRUCTION FROM THE USER (just now): {u}")
        self.redirect.clear()
        return bool(new)

    def _log(self, **rec) -> None:
        rec["t"] = round(time.time(), 3)
        try:
            with open(self._log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError:
            pass

    # ---- one command ------------------------------------------------------------
    def _context(self, mode: str) -> Context:
        _, title, proc = self.env.foreground()
        return Context(mode=mode, window_title=title, process=proc, held_keys=set(self.ex.held_keys),
                       task=" ".join([self._task, *self.updates]))

    def run_line(self, line: str, frame: Frame, mode: str, history: list[str], actions: list[str]) -> str | None:
        """Parse, check and run one line. Returns 'done:<summary>' when finished,
        'declined' when the user said no, else None."""
        try:
            cmd = parse_line(line)
        except CommandError as e:
            history.append(f"{line}  -> rejected: {e}")
            self.ui.step(f"Skipped “{line[:60]}”: {e}", "skip")
            return None
        if cmd is None:
            return None
        v, a = cmd.verb, cmd.args

        if v == "done":
            return "done:" + (a.get("text") or "Done")
        if v == "say":
            self.ui.bubble(a["text"])
            if self.speak:
                self.speak(a["text"])
            history.append(f'{line}  -> shown to the user')
            return None
        if v == "note":
            history.append(f"note: {a['text']}")
            return None

        # Where on screen this command acts, for the companion and the gate.
        target: tuple[int, int] | None = None
        label = ""
        ctx = self._context(mode)
        el = None
        if "el" in a and self.elements is not None:
            try:
                el = self.elements.get(a["el"])
            except LookupError as e:
                history.append(f"{line}  -> failed: {e}")
                self.ui.step(str(e), "fail")
                return None
            target = el.center
            label = el.name
            ctx.target_name, ctx.target_type, ctx.target_is_password = el.name, el.kind, el.password
        elif cmd.point is not None:
            px, py = cmd.point
            if not frame.contains(px, py):
                history.append(f"{line}  -> rejected: point is outside the {frame.width}x{frame.height} screenshot")
                self.ui.step(f"Skipped “{line[:60]}”: outside the screen", "skip")
                return None
            target = frame.to_screen(px, py)
            if v in ("click", "drag") and mode != "guide":
                ctx.target_name, ctx.target_type, ctx.target_is_password = self.env.at_point(*target)
                label = ctx.target_name
        if v == "type" and not ctx.target_is_password:
            ctx.target_is_password = self.env.focused_is_password()

        # Guide mode drawings.
        if v in ("point", "el_point"):
            if target:
                self.ui.fly(*target, a.get("label") or label)
            history.append(f"{line}  -> shown")
            return None
        if v in ("circle", "arrow", "highlight", "clear"):
            if v == "clear":
                self.ui.clear()
            elif v == "circle":
                sx, sy = frame.to_screen(a["x"], a["y"])
                self.ui.draw("circle", x=sx, y=sy, r=round(a["r"] * frame.scale()), label=a.get("label", ""))
            elif v == "arrow":
                x1, y1 = frame.to_screen(a["x1"], a["y1"])
                x2, y2 = frame.to_screen(a["x2"], a["y2"])
                self.ui.draw("arrow", x1=x1, y1=y1, x2=x2, y2=y2, label=a.get("label", ""))
            else:
                x1, y1 = frame.to_screen(a["x"], a["y"])
                x2, y2 = frame.to_screen(a["x"] + a["w"], a["y"] + a["h"])
                self.ui.draw("highlight", x1=x1, y1=y1, x2=x2, y2=y2, label=a.get("label", ""))
            history.append(f"{line}  -> shown")
            return None

        if v == "open":
            key = a["target"].strip().lower().rstrip("/")
            if key.startswith(("http", "www.")) or "." in key.split("/")[0]:
                if key in self._opened:
                    history.append(f"{line}  -> refused: you already opened this page in this task; it is in the "
                                   "browser. Look at the screenshot and the window list instead of opening it again.")
                    self.ui.step("Skipped opening the same page twice", "skip")
                    return None
                self._opened.add(key)
        decision = self.gate.check(cmd, ctx)
        self._log(kind="gate", line=line, action=decision.action, reason=decision.reason)
        if decision.action == "deny":
            history.append(f"{line}  -> refused: {decision.reason}")
            self.ui.step(f"Refused “{line[:50]}”: {decision.reason}", "fail")
            return None
        if target:
            self.ui.fly(*target, label or "")
        if decision.action == "confirm":
            self.ui.status("paused", f"Waiting for you: {decision.reason}")
            if self.on_confirm_wait:
                self.on_confirm_wait(True)
            try:
                what = f"{_describe(cmd)} — {decision.reason}"
                ok = self.ui.confirm(what, *(target or (None, None)), self.s.confirm_timeout_s)
            finally:
                if self.on_confirm_wait:
                    self.on_confirm_wait(False)
            if self.stop_event.is_set():
                return None
            if not ok:
                history.append(f"{line}  -> the user declined ({decision.reason})")
                self.ui.step(f"You declined: {_describe(cmd)}", "skip")
                return "declined"
            self.ui.status("working")

        if v == "wait":  # ends as soon as the screen is calm, or when you say something
            waited = self.env.settle(a["ms"] / 1000, self.redirect)
            history.append(f"{line}  -> waited {round(waited * 1000)} ms (the screen had settled)")
            return None
        t0 = time.perf_counter()
        try:
            result = self.ex.run(cmd, frame, mode)
        except Exception as e:  # noqa: BLE001 - every failure goes back to the model
            if self.stop_event.is_set():
                return None  # "stop" cut this action short on purpose
            msg = str(e) or type(e).__name__
            history.append(f"{line}  -> failed: {msg}")
            self.ui.step(f"{_describe(cmd)} failed: {msg}", "fail")
            self._log(kind="act", line=line, error=msg)
            return None
        ms = round((time.perf_counter() - t0) * 1000)
        self._log(kind="act", line=line, result=result, dispatch_ms=ms)
        history.append(f"{line}  -> {result}")
        actions.append(line)
        self.ui.step(result[0].upper() + result[1:] if result else _describe(cmd), "ok")
        return None

    # ---- a whole task -------------------------------------------------------------------
    def _arm(self) -> None:
        self.stop_event.clear()
        self.stop_reason = ""
        abort = getattr(self.ex, "abort", None)
        if abort:
            abort(False)

    def run_lines(self, lines: list[str], mode: str, done: str = "Done") -> Result:
        """Run fixed lines (instant commands, built-in drawings) through the same gate and mode."""
        self._arm()
        frame = self.env.grab()
        history: list[str] = []
        actions: list[str] = []
        for ln in lines:
            if self.stop_event.is_set():
                return Result(False, self.stop_reason or "Stopped", 0, actions)
            r = self.run_line(ln, frame, mode, history, actions)
            if r == "declined":
                return Result(False, "You declined", 0, actions)
        if self.stop_event.is_set():
            return Result(False, self.stop_reason or "Stopped", 0, actions)
        failed = [h for h in history if "-> refused" in h or "-> failed" in h or "-> rejected" in h]
        if failed:
            return Result(False, failed[-1].split("-> ", 1)[1], 0, actions)
        return Result(True, done, 0, actions)

    def run(self, task: str, mode: str, hint: str = "") -> Result:
        self._arm()
        history: list[str] = []
        notes: list[str] = []
        actions: list[str] = []
        recent: list[tuple[str, ...]] = []
        empty_turns = 0
        self._opened = set()
        self.updates = []
        self.redirect.clear()
        still = 0  # turns in a row where the screen did not change after acting
        last_digest = ""
        max_turns = 6 if mode == "guide" else self.s.max_turns
        self._task = task
        switch_only = 0  # turns in a row that only switched windows
        trouble = True  # use the main model for the first look and after any problem
        draw_task = bool(_DRAW_WORDS.search(task))
        chrome_label = ""
        try:
            from . import chrome

            if __import__("sys").platform == "win32" and chrome.exe():
                prof = chrome.pick(getattr(self.ex.opener, "chrome_profile", ""))
                chrome_label = prof.label if prof else ""
        except Exception:  # noqa: BLE001
            pass
        if hint:
            history.append(f"note: {hint}")
        self._log(kind="task", task=task, mode=mode, provider=self.provider.name,
                  fast=self.fast.name if self.fast else "")

        for turn in range(1, max_turns + 1):
            if self.stop_event.is_set():
                return Result(False, self.stop_reason or "Stopped", turn - 1, actions)
            self.ui.status("thinking", "Looking at the screen…" if turn == 1 else "Checking the result…")
            t_obs = time.perf_counter()
            frame = self.env.grab()
            if last_digest and frame.digest == last_digest and turn > 1:
                still += 1
            else:
                still = 0
            last_digest = frame.digest
            if still >= 3:
                return Result(False, "I couldn't finish: nothing changed on the screen after 3 tries. Over to you.",
                              turn - 1, actions)
            _, title, proc = self.env.foreground()
            elem_lines: list[str] = []
            if self.elements is not None:
                elem_lines = self.elements.snapshot(frame)
            obs_ms = round((time.perf_counter() - t_obs) * 1000)
            notes = [h[6:] for h in history if h.startswith("note: ")]
            system = prompt.system_prompt(mode, bool(elem_lines), self.s.stt_language and _lang_name(self.s.stt_language))
            try:
                wins = self.env.windows()
            except Exception:  # noqa: BLE001
                wins = []
            try:
                self.ex.opener.windows_by_ref = {f"w{i}": w["hwnd"] for i, w in enumerate(wins[:15], 1) if w.get("hwnd")}
            except AttributeError:
                pass
            if self._take_updates(history):
                still = 0
                trouble = True
            user = prompt.turn_message(task, (frame.width, frame.height), [h for h in history if not h.startswith("note: ")],
                                       notes, elem_lines, f"{title} ({proc})" if title else "", turn,
                                       windows=wins, screens=self.env.screens(), still=still, updates=self.updates,
                                       chrome_profile=chrome_label)
            use_fast = bool(self.fast) and not trouble and not draw_task and still == 0
            hist_before = len(history)
            while True:
                model = self.fast if use_fast else self.provider
                split = LineSplitter()
                turn_lines: list[str] = []
                first_token_ms = None
                outcome: str | None = None
                t_ask = time.perf_counter()
                try:
                    for piece in model.stream(system, user, frame.jpeg_b64, self.redirect):
                        if first_token_ms is None:
                            first_token_ms = round((time.perf_counter() - t_ask) * 1000)
                            self.ui.status("working")
                        for ln in split.feed(piece):
                            outcome = self._handle(ln, frame, mode, history, actions, turn_lines)
                            if outcome:
                                break
                        if outcome or self.redirect.is_set():
                            break
                    else:
                        for ln in split.flush():
                            outcome = self._handle(ln, frame, mode, history, actions, turn_lines)
                            if outcome:
                                break
                except Exception as e:  # noqa: BLE001
                    msg = str(e) if isinstance(e, ProviderError) else f"{type(e).__name__}: {e}"[:300]
                    self._log(kind="error", error=msg, model=model.name)
                    if use_fast and not turn_lines:
                        self.fast = None  # the quick model isn't available here: use yours from now on
                        use_fast = False
                        continue
                    if isinstance(e, ProviderError):
                        return Result(False, msg, turn, actions)
                    return Result(False, f"The model request failed ({msg})", turn, actions)
                break
            self._log(kind="turn", turn=turn, model=model.name, obs_ms=obs_ms, first_token_ms=first_token_ms,
                      total_ms=round((time.perf_counter() - t_obs) * 1000), lines=len(turn_lines))
            new = history[hist_before:]
            trouble = any(("-> failed" in h or "-> refused" in h or "-> rejected" in h or "declined" in h)
                          for h in new)

            if self.stop_event.is_set():
                return Result(False, self.stop_reason or "Stopped", turn, actions)
            if self.redirect.is_set() or (outcome and outcome.startswith("done:") and not self.inbox.empty()):
                # You said something new: look again and follow it (a "done" now would ignore you).
                self.ui.status("thinking", "Following your new instruction\u2026")
                continue
            if outcome and outcome.startswith("done:"):
                summary = outcome[5:]
                if self.speak and summary:
                    self.speak(summary)
                return Result(True, summary, turn, actions)
            if outcome == "declined":
                return Result(False, "Stopped: you declined a step", turn, actions)
            if not turn_lines:
                empty_turns += 1
                self._log(kind="empty", turn=turn, model=model.name)
                if empty_turns == 1:
                    history.append("(your last reply was empty. Reply now with command lines only, starting with "
                                   "the single next command.)")
                else:
                    history.append("(your reply was empty again. Write ONE command line now, or done \"I couldn't "
                                   "...\" if you can't continue.)")
                    trouble = True
                if empty_turns >= 3:
                    return Result(False, "The model sent back empty replies 3 times. Try again, or pick another "
                                         "model in Settings > Model (a vision model such as Claude Sonnet or "
                                         "Gemini Flash).", turn, actions)
                self.ui.status("thinking", "The model was quiet, asking again\u2026")
                continue
            empty_turns = 0
            # A turn that only talks (say / note) is the model asking you something or
            # unsure what you meant: hand it back instead of looping.
            talk = [ln for ln in turn_lines if ln.split(" ", 1)[0].lower() in ("say", "note")]
            if len(talk) == len(turn_lines):
                said = [h.split("  -> ")[0][4:].strip().strip('"') for h in history if h.startswith("say ")]
                return Result(True, said[-1] if said else "I need more details", turn, actions)
            sig = tuple(turn_lines)
            recent.append(sig)
            if len(recent) >= 3 and recent[-1] == recent[-2] == recent[-3]:
                return Result(False, "I couldn't finish: I kept repeating the same steps. Over to you.", turn, actions)
            verbs = {ln.split(" ", 1)[0].lower() for ln in turn_lines}
            switch_only = switch_only + 1 if verbs <= {"open", "wait", "note", "say"} and \
                any("switched to" in h for h in new) else 0
            if switch_only >= 4:
                return Result(False, "I couldn't finish: I kept switching between windows without finding what "
                                     "you asked for. Over to you.", turn, actions)
            if switch_only >= 2:
                trouble = True
            if not turn_lines[-1].lower().startswith("wait"):
                self.env.settle(0.8, self.redirect)  # let the screen settle before the next look
        return Result(False, f"I couldn't finish in {max_turns} steps. Over to you.", max_turns, actions)

    def _handle(self, ln, frame, mode, history, actions, turn_lines) -> str | None:
        if self.stop_event.is_set():
            return "stop"
        if self.redirect.is_set():
            return "redirect"
        if not ln.strip() or ln.strip().startswith("```"):
            return None
        if len(turn_lines) >= self.s.max_lines_per_turn:
            return None  # skip the rest of this turn; a fresh look comes next
        turn_lines.append(ln.strip())
        return self.run_line(ln, frame, mode, history, actions)


_DRAW_WORDS = __import__("re").compile(r"\b(draw|drawing|sketch|paint|doodle|scribble)\b", __import__("re").I)


def _describe(cmd) -> str:
    v, a = cmd.verb, cmd.args
    if v == "click":
        return {1: "Click", 2: "Double-click"}.get(a["count"], "Click") + (f" ({a['button']})" if a["button"] != "left" else "")
    if v == "type":
        t = a["text"].replace("\n", "⏎")
        more = "…" if len(t) > 40 else ""
        return f"Type “{t[:40]}{more}”"
    if v == "press":
        return "Press " + "+".join(k.capitalize() if len(k) > 1 else k.upper() for k in a["keys"])
    if v == "el_press":
        return f"Press #{a['el']}"
    if v == "el_type":
        return f"Type into #{a['el']}"
    if v == "open":
        return f"Open {a['target']}"
    return v.replace("_", " ").capitalize()


_LANGS = {"en": "English", "fr": "French", "de": "German", "es": "Spanish", "pt": "Portuguese", "it": "Italian",
          "nl": "Dutch", "ar": "Arabic", "hi": "Hindi", "zh": "Chinese", "ja": "Japanese", "ko": "Korean",
          "ru": "Russian", "ta": "Tamil", "si": "Sinhala", "tr": "Turkish", "pl": "Polish"}


def _lang_name(code: str) -> str:
    return _LANGS.get(code.split("-")[0].lower(), code)
