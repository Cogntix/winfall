"""`open "..."`: apps by name (Start menu shortcuts and Store apps), known
folders, and http/https/mailto links."""

from __future__ import annotations

import difflib
import os
import re
import subprocess
import sys
from pathlib import Path

CREATE_NO_WINDOW = 0x08000000

FOLDERS = {
    "downloads": "Downloads", "documents": "Documents", "desktop": "Desktop", "pictures": "Pictures",
    "music": "Music", "videos": "Videos", "home": "", "user folder": "",
}
ALIASES = {
    "calculator": "Calculator", "calc": "Calculator", "settings": "Settings", "notepad": "Notepad",
    "paint": "Paint", "file explorer": "File Explorer", "explorer": "File Explorer", "files": "File Explorer",
    "edge": "Microsoft Edge", "chrome": "Google Chrome", "browser": "Microsoft Edge",
    "word": "Word", "excel": "Excel", "powerpoint": "PowerPoint", "outlook": "Outlook",
    "terminal": "Terminal", "task manager": "Task Manager", "store": "Microsoft Store",
}
_BUILTIN_EXE = {"notepad": "notepad.exe", "paint": "mspaint.exe", "task manager": "taskmgr.exe",
                "file explorer": "explorer.exe", "calculator": "calc.exe"}

_URL = re.compile(r"^(?:https?://|mailto:)", re.I)
_BARE_DOMAIN = re.compile(r"^[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/\S*)?$", re.I)


def classify(target: str) -> tuple[str, str]:
    """('url'|'folder'|'app', normalized target)."""
    t = target.strip().strip('"').strip()
    low = t.lower()
    if _URL.match(t):
        return "url", t
    if _BARE_DOMAIN.match(t) and " " not in t:
        return "url", "https://" + t
    folder = re.sub(r"\s*folder$", "", low).strip()
    folder = re.sub(r"^(?:the|my)\s+", "", folder)
    if folder in FOLDERS:
        return "folder", folder
    return "app", t


# Program files of common apps, to find a window that is already open.
EXE_HINTS = {
    "chrome": "chrome.exe", "google chrome": "chrome.exe", "edge": "msedge.exe", "microsoft edge": "msedge.exe",
    "browser": "", "firefox": "firefox.exe", "brave": "brave.exe", "opera": "opera.exe", "notepad": "notepad.exe",
    "file explorer": "explorer.exe", "explorer": "explorer.exe", "files": "explorer.exe", "excel": "excel.exe",
    "word": "winword.exe", "powerpoint": "powerpnt.exe", "outlook": "outlook.exe", "teams": "ms-teams.exe",
    "whatsapp": "whatsapp.exe", "spotify": "spotify.exe", "vs code": "code.exe", "visual studio code": "code.exe",
    "code": "code.exe", "paint": "mspaint.exe", "calculator": "calculatorapp.exe", "slack": "slack.exe",
    "discord": "discord.exe", "zoom": "zoom.exe", "terminal": "windowsterminal.exe", "settings": "systemsettings.exe",
}
BROWSERS = ("chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe")


_TITLE_TAIL = re.compile(r"\s+[-\u2013\u2014|]\s+(google chrome|microsoft\u200b? edge|mozilla firefox|brave|opera)$", re.I)


def _title_key(title: str) -> str:
    """A window title without the browser's name or changing counters, for matching:
    'Inbox (25,538) - me@x.com - Mail - Google Chrome' -> 'inbox me x com mail'."""
    t = _TITLE_TAIL.sub("", title.strip()).lower()
    t = re.sub(r"\(\s*[\d,.\s]+\)", " ", t)  # unread counts
    return " ".join(re.findall(r"[a-z]+", t))


def match_title(name: str, windows: list[dict]) -> dict | None:
    """The window whose title best matches `name` (the model often copies a title that has
    since changed, like an unread count)."""
    import difflib

    want = _title_key(name)
    if len(want) < 3:
        return None
    best, score = None, 0.0
    for w in windows:
        have = _title_key(w.get("title", ""))
        if not have:
            continue
        if want == have or (len(want) >= 6 and (want in have or have in want)):
            return w
        r = difflib.SequenceMatcher(None, want, have).ratio()
        if r > score:
            best, score = w, r
    return best if score >= 0.72 else None


def find_window(name: str, windows: list[dict]) -> dict | None:
    """An open window that belongs to the app called `name`, front-most first."""
    n = name.lower().strip()
    exe = EXE_HINTS.get(n)
    for w in windows:
        if exe and w["exe"] == exe:
            return w
        if exe == "" and w["exe"] in BROWSERS:  # "browser": any browser window
            return w
    if exe != "":
        stem = re.sub(r"[^a-z0-9]", "", n)
        for w in windows:
            if stem and (stem in re.sub(r"[^a-z0-9]", "", w["exe"]) or n in w["title"].lower()):
                return w
        return match_title(name, windows)
    return None


class Opener:
    def __init__(self) -> None:
        self._apps: dict[str, str] | None = None  # display name -> AppID or .lnk path
        self.chrome_profile = ""  # "" = the Chrome profile you used last
        self.windows_by_ref: dict[str, int] = {}  # "w3" -> window handle, from the agent's window list

    def _chrome_ready(self) -> bool:
        from . import chrome

        return sys.platform == "win32" and chrome.exe() is not None

    def _load(self) -> dict[str, str]:
        if self._apps is not None:
            return self._apps
        apps: dict[str, str] = {}
        if sys.platform == "win32":
            # Store and desktop apps, as Start shows them.
            try:
                p = subprocess.run(
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                     "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ForEach-Object { $_.Name + \"`t\" + $_.AppID }"],
                    capture_output=True, timeout=20, creationflags=CREATE_NO_WINDOW,
                )
                for line in p.stdout.decode("utf-8", "replace").splitlines():
                    if "\t" in line:
                        name, appid = line.split("\t", 1)
                        apps.setdefault(name.strip(), "appid:" + appid.strip())
            except Exception:
                pass
            for root in (os.environ.get("ProgramData", ""), os.environ.get("APPDATA", "")):
                base = Path(root) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
                if base.is_dir():
                    for lnk in base.rglob("*.lnk"):
                        apps.setdefault(lnk.stem, "lnk:" + str(lnk))
        self._apps = apps
        return apps

    def resolve_app(self, name: str) -> tuple[str, str] | None:
        """(display name, launch id) for an app name, or None."""
        apps = self._load()
        want = ALIASES.get(name.lower(), name)
        low = {k.lower(): k for k in apps}
        for cand in (want.lower(), name.lower()):
            if cand in low:
                k = low[cand]
                return k, apps[k]
        starts = [k for k in apps if k.lower().startswith(want.lower())]
        if len(starts) == 1:
            return starts[0], apps[starts[0]]
        if len(starts) > 1:
            best = min(starts, key=len)
            return best, apps[best]
        close = difflib.get_close_matches(want.lower(), list(low), n=1, cutoff=0.8)
        if close:
            k = low[close[0]]
            return k, apps[k]
        exe = _BUILTIN_EXE.get(name.lower())
        if exe:
            return name, "exe:" + exe
        return None

    def open(self, target: str, dry_run: bool = False) -> str:
        from . import chrome

        ref = target.strip().strip('"').lower()
        if re.fullmatch(r"w\d{1,2}", ref):  # a window from the list: open w3
            hwnd = self.windows_by_ref.get(ref)
            if not hwnd:
                raise LookupError(f"there is no window {ref} in the current list")
            if dry_run:
                return f"would switch to window {ref}"
            from . import win32

            win32.activate(hwnd)
            return f"switched to window {ref}"
        prof = chrome.split_profile(target)
        if prof:
            if dry_run:
                return f"would open Chrome in the profile {prof[1] or 'you used last'}"
            return chrome.launch("", prof[1] or self.chrome_profile)
        kind, t = classify(target)
        if kind == "url":
            if dry_run:
                return f"would open {t}"
            if not t.lower().startswith("mailto:") and self._chrome_ready() and chrome.is_default_browser():
                return chrome.launch(t, self.chrome_profile)  # a new tab in your own profile
            os.startfile(t)  # type: ignore[attr-defined]
            return f"opened {t}" + (" (a draft; nothing is sent)" if t.lower().startswith("mailto:") else "")
        if kind == "folder":
            sub = FOLDERS[t]
            path = Path.home() / sub if sub else Path.home()
            if not path.exists():
                raise FileNotFoundError(f"no {t} folder")
            if dry_run:
                return f"would open the {t} folder"
            os.startfile(str(path))  # type: ignore[attr-defined]
            return f"opened the {t} folder"
        if sys.platform == "win32":  # already open? switch to it instead of starting another copy
            from . import win32

            try:
                w = find_window(t, win32.list_windows(40))
            except Exception:
                w = None
            if w:
                if dry_run:
                    return f"would switch to {w['title']}"
                win32.activate(w["hwnd"])
                return f"switched to the open window \u201c{w['title'][:60]}\u201d (it was already open)"
        if t.lower() in ("chrome", "google chrome") and self._chrome_ready():
            if dry_run:
                return "would open Chrome in your profile"
            return chrome.launch("", self.chrome_profile)  # skips "Who's using Chrome?"
        hit = self.resolve_app(t)
        if not hit and t.lower() in ("paint", "ms paint", "mspaint", "microsoft paint"):
            if dry_run:
                return "would open Paint"
            subprocess.Popen(["cmd", "/c", "start", "", "mspaint"], creationflags=CREATE_NO_WINDOW)
            return "opened Paint"
        if not hit:
            raise FileNotFoundError(f"no app called {t!r}; try its name as shown in the Start menu")
        name, how = hit
        if dry_run:
            return f"would open {name}"
        kind2, val = how.split(":", 1)
        if kind2 == "appid":
            subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{val}"], creationflags=CREATE_NO_WINDOW)
        elif kind2 == "lnk":
            os.startfile(val)  # type: ignore[attr-defined]
        else:
            subprocess.Popen([val], creationflags=CREATE_NO_WINDOW)
        return f"opened {name}"
