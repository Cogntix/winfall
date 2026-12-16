"""Google Chrome with your own profile.

Chrome keeps its profiles in "Local State" (a JSON file in its User Data
folder). WinFall reads it to list your profiles and to find the one you used
last, then starts Chrome with --profile-directory so you land in your own
profile (signed in, with your bookmarks) instead of the "Who's using Chrome?"
picker or a blank guest window.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

CREATE_NO_WINDOW = 0x08000000


@dataclass
class Profile:
    folder: str  # "Default", "Profile 1", ...
    name: str  # the name shown in Chrome
    email: str = ""

    @property
    def label(self) -> str:
        return f"{self.name} ({self.email})" if self.email and self.email != self.name else self.name


def user_data() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "Google" / "Chrome" / "User Data"


def _local_state(base: Path | None = None) -> dict:
    try:
        return json.loads(((base or user_data()) / "Local State").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def profiles(base: Path | None = None) -> list[Profile]:
    """Your Chrome profiles, most recently used first."""
    st = _local_state(base).get("profile", {})
    cache = st.get("info_cache", {}) or {}
    order = list(st.get("last_active_profiles", []) or [])
    last = st.get("last_used")
    if last and last in cache:
        order = [last] + [o for o in order if o != last]
    out: list[Profile] = []
    for folder in order + [f for f in cache if f not in order]:
        info = cache.get(folder)
        if not isinstance(info, dict) or any(p.folder == folder for p in out):
            continue
        out.append(Profile(folder, info.get("name") or info.get("gaia_name") or folder,
                           info.get("user_name") or ""))
    return out


def pick(choice: str = "", base: Path | None = None) -> Profile | None:
    """The profile to use: your choice (folder, name or email, any case), else the one you used last."""
    all_ = profiles(base)
    if not all_:
        return None
    c = (choice or "").strip().lower()
    if c and c != "auto":
        for p in all_:
            if c in (p.folder.lower(), p.name.lower(), p.email.lower()):
                return p
        for p in all_:
            if c in p.name.lower() or (p.email and c in p.email.lower()):
                return p
    return all_[0]


def exe() -> str | None:
    """Path of chrome.exe, or None when Chrome isn't installed."""
    if sys.platform != "win32":
        return None
    try:
        import winreg

        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe") as k:
                    path = winreg.QueryValueEx(k, "")[0]
                    if path and Path(path).exists():
                        return path
            except OSError:
                continue
    except ImportError:
        pass
    for root in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", ""),
                 os.environ.get("LOCALAPPDATA", "")):
        p = Path(root) / "Google" / "Chrome" / "Application" / "chrome.exe"
        if root and p.exists():
            return str(p)
    return None


def is_default_browser() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice") as k:
            return str(winreg.QueryValueEx(k, "ProgId")[0]).lower().startswith("chrome")
    except OSError:
        return False


def launch(url: str = "", choice: str = "") -> str:
    """Start Chrome in your profile (a new window, or a new tab of that profile's window for a URL)."""
    path = exe()
    if not path:
        raise FileNotFoundError("Google Chrome is not installed")
    prof = pick(choice)
    args = [path]
    if prof:
        args.append(f"--profile-directory={prof.folder}")
    if url:
        args.append(url)
    subprocess.Popen(args, creationflags=CREATE_NO_WINDOW)
    who = f" in your profile \u201c{prof.label}\u201d" if prof else ""
    return (f"opened {url} in Chrome" if url else "opened Chrome") + who


def split_profile(target: str) -> tuple[str, str] | None:
    """'Chrome (Work)' / 'Chrome profile Work' / 'Chrome as Naresh' -> ('chrome', 'Work')."""
    import re

    m = re.match(r"^\s*(?:google\s+)?chrome\s*(?:\((.+)\)|(?:profile|as|with)\s+(?:profile\s+)?(.+))\s*$",
                 target, re.I)
    if not m:
        return None
    name = (m.group(1) or m.group(2) or "").strip().strip('"')
    if name.lower() in ("my profile", "my", "mine", "default profile"):
        name = ""
    return "chrome", name
