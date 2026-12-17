"""Settings and API keys.

Settings live in %APPDATA%\\WinFall\\config.json. API keys are read from the
environment first, then from Windows Credential Manager (via `keyring`), and
are never written to the config file or logs.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

APP = "WinFall"
KEYRING_SERVICE = "WinFall"

# provider vendor -> environment variable that holds its key
KEY_ENV = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "groq": "GROQ_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "openai-compatible": "WINFALL_API_KEY",
}


def config_dir() -> Path:
    base = os.environ.get("APPDATA") if sys.platform == "win32" else None
    root = Path(base) if base else Path.home() / ".config"
    d = root / APP
    d.mkdir(parents=True, exist_ok=True)
    return d


def data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") if sys.platform == "win32" else None
    root = Path(base) if base else Path.home() / ".local" / "share"
    d = root / APP
    d.mkdir(parents=True, exist_ok=True)
    return d


@dataclass
class Settings:
    def model_ready(self) -> bool:
        """True when the chosen model passed the connection test."""
        return bool(self.onboarded and self.model_verified and self.model_verified == self.provider
                    and not self.provider.startswith("fake:"))

    provider: str = "openrouter:google/gemini-3.1-flash-lite"  # vendor:model
    stt: str = "auto"  # auto = your model's provider; or windows, openai:<m>, groq:<m>, gemini:<m>, openrouter:<m>, local:<url>
    hands_free: bool = True  # always listening; say the wake word first
    wake_word: str = "WinFall"
    wake_word_required: bool = False  # False: WinFall works out which speech is meant for it
    pill_pos: list = field(default_factory=list)  # [x, y] of the pill after you drag it; empty = top centre
    start_with_windows: bool = True
    stt_language: str = ""  # ISO 639-1, empty = auto
    mode: str = "drive"  # drive | guide
    talk_hotkey: str = "ctrl+space"
    panel_hotkey: str = "ctrl+alt+w"
    speak_replies: bool = False  # unused: WinFall answers in text only
    confirmations: bool = True
    confirm_timeout_s: int = 30
    max_turns: int = 300  # model round-trips per task
    max_lines_per_turn: int = 60  # drawing needs many short strokes
    celebrate: bool = True  # confetti around the orb when a task is done
    use_ui_automation: bool = True
    max_frame_width: int = 1024  # smaller screenshots = faster steps
    fast_steps: bool = True  # a quick model of your provider for routine steps
    chrome_profile: str = ""  # Chrome profile folder or name; "" = the one you used last
    monitor: int = 1  # 1 = primary; mss numbering
    base_url: str = ""  # for openai-compatible / ollama / lmstudio overrides
    disclosure_accepted: bool = False
    onboarded: bool = False  # finished the first-run setup
    model_verified: str = ""  # the provider spec that passed the connection test
    pointer_tolerance_px: int = 40  # Drive: how far a real mouse move must go to count as taking over
    extra: dict = field(default_factory=dict)

    @classmethod
    def load(cls) -> "Settings":
        p = config_dir() / "config.json"
        if not p.exists():
            return cls()
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        known = {f.name for f in fields(cls)}
        s = cls(**{k: v for k, v in data.items() if k in known})
        if s.mode not in ("drive", "guide"):
            s.mode = "drive"  # Dry-run and Background were removed in 0.3
        if s.max_turns < 300:
            s.max_turns = 300
        if s.max_lines_per_turn < 60:
            s.max_lines_per_turn = 60
        if s.pointer_tolerance_px < 40:  # a nudge of the mouse is not "taking over"
            s.pointer_tolerance_px = 40
        if s.max_frame_width == 1280:  # 0.6 default: smaller is faster and still sharp
            s.max_frame_width = 1024
        return s

    def save(self) -> None:
        p = config_dir() / "config.json"
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        tmp.replace(p)


VENDOR_NAMES = {
    "openai": "OpenAI", "anthropic": "Anthropic", "gemini": "Google Gemini", "openrouter": "OpenRouter",
    "groq": "Groq", "deepseek": "DeepSeek", "ollama": "Ollama", "lmstudio": "LM Studio",
    "openai-compatible": "your server", "fake": "Demo",
}


def vendor_name(vendor: str) -> str:
    return VENDOR_NAMES.get(vendor, vendor)


def vendor_of(spec: str) -> str:
    return spec.split(":", 1)[0].strip().lower()


# Keys typed in Setup or Settings, used for the connection test before they are saved.
KEY_OVERRIDES: dict[str, str] = {}


def get_key(vendor: str) -> str | None:
    env = KEY_ENV.get(vendor)
    if not env:
        return None
    if KEY_OVERRIDES.get(vendor):
        return KEY_OVERRIDES[vendor]
    val = os.environ.get(env)
    if not val and vendor == "gemini":
        val = os.environ.get("GOOGLE_API_KEY")
    if val:
        return val.strip()
    try:
        import keyring  # Windows Credential Manager

        val = keyring.get_password(KEYRING_SERVICE, env)
    except Exception:
        val = None
    return val.strip() if val else None


def set_key(vendor: str, value: str) -> None:
    env = KEY_ENV[vendor]
    import keyring

    if value:
        keyring.set_password(KEYRING_SERVICE, env, value.strip())
    else:
        try:
            keyring.delete_password(KEYRING_SERVICE, env)
        except Exception:
            pass


def key_source(vendor: str) -> str:
    """'env', 'saved' or '' (names only, never values)."""
    env = KEY_ENV.get(vendor)
    if not env:
        return ""
    if os.environ.get(env) or (vendor == "gemini" and os.environ.get("GOOGLE_API_KEY")):
        return "env"
    try:
        import keyring

        return "saved" if keyring.get_password(KEYRING_SERVICE, env) else ""
    except Exception:
        return ""
