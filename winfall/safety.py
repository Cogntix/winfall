"""The safety gate: every command passes here before it runs.

allow   runs at once
confirm asks the user first (sending, deleting, paying, passwords, closing apps)
deny    never runs (destructive shell text, acting in Guide mode, ...)

The gate is offline and rule based. It sees the command, the mode, the
foreground window's title and process, and (when UI Automation is available)
the name and type of the control under a click or of element #N.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .commands import ACTING_VERBS, Command

MODES = ("drive", "guide")


@dataclass
class Decision:
    action: str  # allow | confirm | deny
    reason: str = ""

    @property
    def allowed(self) -> bool:
        return self.action == "allow"


@dataclass
class Context:
    mode: str = "drive"
    window_title: str = ""
    process: str = ""  # e.g. "outlook.exe"
    target_name: str = ""  # UIA name of the control the command hits
    target_type: str = ""  # UIA control type, e.g. "Button", "Edit"
    target_is_password: bool = False
    held_keys: set = field(default_factory=set)
    task: str = ""  # the user's own request (and what they said since)


# ---- text the agent must never type (it could run in a terminal or Run box) ----
_DENY_TEXT = re.compile(
    r"""
    \bformat(?:\.com)?\s+[a-z]:                  # format c:
  | \b(?:rd|rmdir)\s+/s\b                        # rd /s
  | \bdel\s+(?:/[a-z]\s+)*/[sq]\b                # del /s /q
  | \berase\s+/[sq]\b
  | \bremove-item\b[^\n]*-recurse                # Remove-Item -Recurse
  | \b(?:ri|rm|rmdir)\s+[^\n]*-r(?:ecurse)?\b[^\n]*-force
  | \brm\s+-[a-z]*r[a-z]*f|\brm\s+-[a-z]*f[a-z]*r # rm -rf
  | \bdiskpart\b | \bbcdedit\b | \bvssadmin\s+delete\b | \bwbadmin\s+delete\b
  | \bcipher\s+/w\b
  | \breg(?:\.exe)?\s+delete\b
  | \bshutdown(?:\.exe)?\s+/[srpf]\b | \bstop-computer\b | \brestart-computer\b
  | \bset-executionpolicy\b[^\n]*\b(?:unrestricted|bypass)\b
  | -e(?:nc(?:odedcommand)?)?\s+[A-Za-z0-9+/=]{20,}   # powershell -enc <base64>
  | \b(?:iwr|irm|invoke-webrequest|invoke-restmethod|curl|wget)\b[^\n|]*\|\s*(?:iex|invoke-expression|sh|bash|cmd)\b
  | \biex\s*\(\s*(?:new-object|iwr|irm)
  | \bcertutil\b[^\n]*-urlcache
  | \bmshta\s+https?:
  | \bnet\s+user\s+\S+\s+\S+\s+/add\b
  | \bclear-disk\b | \bformat-volume\b | \bremove-partition\b
  """,
    re.I | re.X,
)

# Words on a button or element that mean "this cannot be undone".
_RISKY_WORDS = re.compile(
    r"""\b(?:
        send|reply\s+all|post|publish|tweet|share|submit|
        delete|remove|erase|discard|empty\s+(?:trash|recycle)|uninstall|wipe|reset|
        pay|buy|purchase|checkout|check\s+out|order|place\s+order|subscribe|donate|transfer|withdraw|
        confirm|accept|agree|sign|authorize|approve|
        sign\s+out|log\s*out
    )\b""",
    re.I | re.X,
)
# Windows where Enter (or a typed newline) sends a message.
_CHAT_APPS = re.compile(
    r"outlook|thunderbird|teams|slack|discord|whatsapp|telegram|signal|messenger|skype|zoom|"
    r"gmail|mail|chatgpt|claude|messages|x\.com|twitter|linkedin|instagram|facebook|wechat|line",
    re.I,
)
_FILE_MANAGERS = re.compile(r"^explorer\.exe$", re.I)
_SENSITIVE_FIELD = re.compile(r"pass(?:word|code|phrase)?|pin\b|otp|one[-\s]?time|2fa|cvv|cvc|card\s*number|ssn", re.I)

# Key combos, as sets of normalized key names.
SEND_COMBOS = [{"ctrl", "enter"}, {"alt", "s"}]
DELETE_COMBOS = [{"shift", "delete"}, {"ctrl", "d"}]
CLOSE_COMBOS = [{"alt", "f4"}, {"ctrl", "w"}, {"ctrl", "q"}, {"ctrl", "shift", "w"}]
SYSTEM_COMBOS = [{"ctrl", "alt", "delete"}, {"win", "l"}, {"win", "r"}, {"win", "x"}]


def deny_text(text: str) -> str | None:
    norm = " ".join(text.replace(" ", " ").split())
    m = _DENY_TEXT.search(norm)
    return f"refused: looks like a destructive command ({m.group(0).strip()[:40]})" if m else None


_ASKED_TO_CLOSE = re.compile(r"\b(close|closing|quit|exit|shut)\b", re.I)


class Gate:
    def __init__(self, confirmations: bool = True) -> None:
        self.confirmations = confirmations

    def check(self, cmd: Command, ctx: Context) -> Decision:
        v = cmd.verb
        if ctx.mode not in MODES:
            return Decision("deny", f"unknown mode {ctx.mode!r}")

        if ctx.mode == "guide" and v in ACTING_VERBS:
            return Decision("deny", "Guide mode never acts: point, circle, arrow or highlight instead")

        # Hard denies: these hold even with confirmations off.
        if v in ("type", "el_type"):
            r = deny_text(cmd.args["text"])
            if r:
                return Decision("deny", r)
        if v == "open":
            t = cmd.args["target"].strip().lower()
            if re.match(r"^(?:javascript|vbscript|file|data|ms-[a-z-]+|search-ms):", t):
                return Decision("deny", "refused: only http, https and mailto links can be opened")
            if re.search(r"\.(?:exe|bat|cmd|ps1|vbs|js|msi|scr|lnk|reg)\b", t) and ("\\" in t or "/" in t):
                return Decision("deny", "refused: open apps by name, not by path to a program")
        if v == "press":
            keys = set(cmd.args["keys"]) | (ctx.held_keys & {"ctrl", "alt", "shift", "win"})
            if any(c <= keys for c in SYSTEM_COMBOS):
                return Decision("deny", "refused: system shortcut")

        if not self.confirmations:
            return Decision("allow")
        return self._confirm_rules(cmd, ctx)

    def _confirm_rules(self, cmd: Command, ctx: Context) -> Decision:
        v = cmd.verb
        if v not in ACTING_VERBS:
            return Decision("allow")
        chat = bool(_CHAT_APPS.search(ctx.window_title) or _CHAT_APPS.search(ctx.process))
        name = ctx.target_name.strip()

        # Passwords: never typed without the user saying yes.
        if v in ("type", "el_type"):
            if ctx.target_is_password or _SENSITIVE_FIELD.search(name):
                return Decision("confirm", "enters a password or secret")
            if chat and "\n" in cmd.args["text"]:
                return Decision("confirm", "may send a message (typed text ends a line in a chat or mail app)")
            return Decision("allow")

        if v == "press":
            keys = set(cmd.args["keys"]) | (ctx.held_keys & {"ctrl", "alt", "shift", "win"})
            if any(c <= keys for c in SEND_COMBOS):
                return Decision("confirm", "sends")
            if any(c <= keys for c in DELETE_COMBOS) or (keys == {"delete"} and _FILE_MANAGERS.match(ctx.process)):
                return Decision("confirm", "deletes")
            if any(c <= keys for c in CLOSE_COMBOS):
                if _ASKED_TO_CLOSE.search(ctx.task):
                    return Decision("allow")  # you asked for windows to be closed: don't ask each time
                return Decision("confirm", "closes a window or app")
            if keys == {"enter"} and chat:
                return Decision("confirm", "may send a message")
            if keys == {"enter"} and name and _RISKY_WORDS.search(name):
                return Decision("confirm", f"presses “{name[:40]}”")
            return Decision("allow")

        if v in ("click", "el_press", "double"):
            if name and _RISKY_WORDS.search(name):
                return Decision("confirm", f"presses “{name[:40]}”")
            return Decision("allow")

        if v == "open":
            t = cmd.args["target"].lower()
            if t.startswith("mailto:"):
                return Decision("allow")  # drafts only, never sends
            return Decision("allow")
        return Decision("allow")
