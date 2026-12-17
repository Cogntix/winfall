"""Hands-free listening hears everything, so WinFall only acts on speech
addressed to it: "WinFall, open Notepad". While it works it also understands
"stop", and "yes" / "no" when it asks for approval."""

from __future__ import annotations

import difflib
import re

FILLERS = {"hey", "ok", "okay", "hi", "hello", "yo", "so", "um", "uh", "oh", "and", "please", "hai", "a"}
# How speech-to-text tends to spell the name.
WAKE_FORMS = {"winfall", "windfall", "whenfall", "winfal", "wynfall", "winfull", "windful", "wingfall", "winfold",
              "winfor", "wenfall", "vinfall", "infall", "winefall"}

_TOKEN = re.compile(r"[A-Za-zÀ-ɏ']+")

STOP = re.compile(r"^\W*(?:(?:hey\s+)?win\s*-?\s*fall\W*)?(stop|cancel|abort|halt|wait|pause|hold on|enough|"
                  r"never ?mind|quit it|stop it|stop that)\b", re.I)
YES = re.compile(r"^\W*(yes|yeah|yep|yup|sure|okay|ok|allow|allow it|go ahead|do it|confirm|send it|proceed|"
                 r"of course|please do|right|correct|approved?)\b", re.I)
NO = re.compile(r"^\W*(no|nope|nah|don'?t|do not|cancel|stop|wait|deny|never ?mind|not now)\b", re.I)


def _forms(wake: str) -> set[str]:
    base = re.sub(r"[^a-z]", "", wake.lower())
    return WAKE_FORMS | {base} if base == "winfall" else {base}


def split_wake(text: str, wake: str = "WinFall") -> tuple[bool, str]:
    """(addressed, request without the wake word). Looks at the first few words only."""
    forms = _forms(wake)
    toks = list(_TOKEN.finditer(text))
    i = 0
    while i < len(toks) and toks[i].group(0).lower() in FILLERS and i < 3:
        i += 1
    for k in (1, 2, 3):
        if i + k > len(toks):
            break
        joined = "".join(t.group(0).lower().replace("'", "") for t in toks[i : i + k])
        hit = joined in forms or any(difflib.SequenceMatcher(None, joined, f).ratio() >= 0.86 for f in forms)
        if hit:
            rest = text[toks[i + k - 1].end():]
            rest = re.sub(r"^[\s,.:;!?\-]+", "", rest).strip()
            return True, rest
    return False, text.strip()


_STOP_ANY = re.compile(r"\b(stop|stopp?ed|cancel|abort|halt|enough|never ?mind|freeze)\b", re.I)
_NOT_STOP = re.compile(r"\b(don'?t|do not|never|bus|stops|stopwatch|non-?stop|without)\b", re.I)


def is_stop(text: str) -> bool:
    """"stop", "please stop", "okay stop it", "WinFall stop now", "cancel that", "that's enough"...
    A short sentence with a stop word stops WinFall; "don't stop" and longer sentences
    that merely mention stopping do not."""
    t = text.strip()
    if STOP.search(t):
        return True
    words = _TOKEN.findall(t)
    if not words or len(words) > 6:
        return False
    return bool(_STOP_ANY.search(t)) and not _NOT_STOP.search(t)


def yes_no(text: str) -> bool | None:
    t = text.strip()
    if NO.search(t):
        return False
    if YES.search(t):
        return True
    return None


# ---- is this speech for WinFall? (no wake word needed) ----------------------------------
COMMAND_VERBS = (
    "open|close|click|double|right|type|write|search|find|look|scroll|go|show|play|pause|stop|send|reply|"
    "create|make|delete|remove|save|copy|paste|cut|select|undo|redo|zoom|switch|start|launch|run|turn|"
    "set|change|move|drag|minimize|maximize|refresh|reload|print|download|upload|install|check|read|tell|"
    "explain|help|draft|compose|fill|add|book|call|navigate|visit|browse|translate|summarize|mute|unmute|"
    "increase|decrease|lower|raise|put|press|hit|enter|log|sign|take|share|rename|sort|open up|pull up|bring up|"
    "draw|sketch|paint|doodle|colou?r|design"
)
_COMMAND = re.compile(rf"^\W*(?:(?:please|can you|could you|would you|will you|i want you to|i need you to|"
                      rf"let's|now|ok|okay|hey)\s+)*(?:{COMMAND_VERBS})\b", re.I)
_QUESTION = re.compile(r"^\W*(?:how (?:do|can) i|where (?:is|are|do)|what(?:'s| is) on (?:my|the) screen|"
                       r"what(?:'s| is) the (?:weather|time)|show me how)\b", re.I)
_CHATTER = re.compile(r"^\W*(?:yeah|yes|no|okay|ok|hmm+|uh+|um+|ah+|oh+|lol|haha|right|thanks|thank you|bye|"
                      r"hello|hi|mm+)\W*$", re.I)


def quick_intent(text: str) -> bool | None:
    """Fast local guess: True (a command for WinFall), False (not for it), None (ask the model)."""
    t = text.strip()
    if not t:
        return False
    if _CHATTER.match(t):
        return False
    if _COMMAND.search(t) or _QUESTION.search(t):
        return True
    if len(t.split()) < 2:
        return False
    return None
