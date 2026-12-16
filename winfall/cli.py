"""Command line.

    winfall                       start the app (tray + command bar)
    winfall run --text "..."      one task from the terminal (--mode drive or guide)
    winfall doctor                what is missing, in plain words
    winfall key set openrouter    save a key in Windows Credential Manager
"""

from __future__ import annotations

import argparse
import getpass
import importlib
import sys

from . import __version__
from .config import KEY_ENV, Settings, config_dir, data_dir, key_source, set_key, vendor_of


def cmd_run(args) -> int:
    from . import uia
    from .agent import Agent, Env, PrintUI
    from .capture import Capturer
    from .executor import Executor, make_live_input
    from .instant import Instant
    from .opener import Opener
    from .providers import ProviderError, make_provider

    s = Settings.load()
    if args.provider:
        s.provider = args.provider
    mode = args.mode or s.mode
    win = sys.platform == "win32"
    if mode == "drive":
        if not win:
            print("Drive mode only works on Windows. Use --mode guide to see the plan.")
            return 2
        if not args.yes:
            ans = input(f"WinFall will use your mouse and keyboard to: {args.text!r}\n"
                        "Esc twice stops it. Continue? [y/N] ")
            if ans.strip().lower() not in ("y", "yes"):
                return 1

    hooks = None
    if win:
        from . import win32

        win32.ensure_dpi_aware()

    def ask(text: str) -> bool:
        if hooks:
            hooks.disarm()
        try:
            return input(f"  ? {text}. Allow? [y/N] ").strip().lower() in ("y", "yes")
        finally:
            if hooks and mode == "drive":
                hooks.arm()

    with uia.thread_init():
        cap = Capturer(s.monitor, s.max_frame_width)
        elements = uia.Elements() if (win and s.use_ui_automation and uia.available()) else None
        ex = Executor(make_live_input() if mode == "drive" else None, Opener(), elements)
        env = Env(grab=cap.grab, settle=lambda max_s, cancel: cap.settle(max_s, cancel))
        if win:
            env.foreground = win32.foreground
            env.pointer = win32.cursor_pos
            env.windows = lambda: win32.list_windows(15)
            env.screens = cap.screen_count
        if elements is not None:
            env.at_point = uia.Elements.at_point
            env.focused_is_password = uia.Elements.focused_is_password
        frame = cap.grab()
        pointer = frame.to_frame(*env.pointer())
        lines = Instant().match(args.text, pointer, (frame.width // 2, frame.height // 2))
        try:
            provider = make_provider(s.provider, s.base_url) if not lines else None
        except ProviderError as e:
            print(f"Model: {e}")
            return 2
        agent = Agent(s, provider or _Null(), ex, env, PrintUI(ask), elements=elements)
        if win and mode != "guide":
            from .hooks import Hooks

            hooks = Hooks(on_stop=lambda: agent.stop("Stopped: Esc twice"),
                          on_user_input=lambda k: agent.stop("Paused: you took over"), talk_hotkey="", panel_hotkey="")
            if not hooks.start() and mode == "drive":
                print(f"Refusing to run live: cannot listen for Esc twice ({hooks.error})")
                return 2
            if mode == "drive":
                hooks.arm()
        print(f"Mode: {mode}  Model: {'instant command' if lines else s.provider}")
        try:
            r = agent.run_lines(lines, mode) if lines else agent.run(args.text, mode)
        finally:
            ex.release_all()
            if hooks:
                hooks.stop()
    print(("✓ " if r.ok else "✗ ") + r.summary)
    return 0 if r.ok else 3


class _Null:
    name = "instant"

    def stream(self, *a, **k):
        return iter(())


def cmd_doctor(args) -> int:
    s = Settings.load()
    problems: list[str] = []
    print(f"WinFall {__version__}  Python {sys.version.split()[0]}  {sys.platform}")
    if sys.version_info < (3, 11):
        problems.append("Python 3.11 or newer is needed.")
    if sys.platform != "win32":
        problems.append("WinFall acts on Windows only. On this OS only Guide mode and tests work.")
    for mod, why in (("httpx", "model calls"), ("mss", "screen capture"), ("PIL", "screen capture"),
                     ("sounddevice", "push to talk"), ("keyring", "saving keys"), ("pystray", "tray icon"),
                     ("uiautomation", "pressing app buttons reliably (optional)"), ("tkinter", "the app window")):
        try:
            importlib.import_module(mod)
            print(f"  ok      {mod:<13} {why}")
        except Exception:
            print(f"  missing {mod:<13} {why}")
            if mod != "uiautomation":
                problems.append(f"Install {mod} ({why}): run install.ps1 again, or pip install -e .")
    print(f"\nSettings: {config_dir() / 'config.json'}")
    print(f"Logs:     {data_dir() / 'runs'}")
    print(f"Model:    {s.provider}   Mode: {s.mode}   Speech: {s.stt}")
    v = vendor_of(s.provider)
    print("\nKeys (names only, never values):")
    for vendor, env in KEY_ENV.items():
        src = key_source(vendor)
        print(f"  {env:<20} {({'env': 'from environment', 'saved': 'saved in Credential Manager'}.get(src, '-'))}")
    if v in KEY_ENV and not key_source(v):
        problems.append(f"No key for your model ({v}). Open Settings, or run: winfall key set {v}")
    stt_v = vendor_of(s.stt)
    if stt_v in ("openai", "groq", "gemini") and not key_source(stt_v):
        problems.append(f"Push to talk uses {stt_v} speech-to-text but there is no {stt_v} key. "
                        "Pick 'windows' or a local server in Settings > Voice, or add the key.")
    try:
        import sounddevice as sd

        dev = sd.query_devices(kind="input")
        print(f"\nMicrophone: {dev['name']}")
    except Exception:
        problems.append("No microphone found (push to talk will not work; typing still does).")
    if args.ping:
        from .providers import make_provider
        import threading

        try:
            p = make_provider(s.provider, s.base_url)
            out = "".join(p.stream("Reply with: ready", "ready?", None, threading.Event()))[:40]
            print(f"\nPing {s.provider}: {out.strip() or '(empty)'}")
        except Exception as e:
            problems.append(f"The model did not answer: {e}")
    print()
    if problems:
        print("To fix:")
        for p in problems:
            print("  - " + p)
        return 1
    print("All good.")
    return 0


def cmd_key(args) -> int:
    if args.vendor not in KEY_ENV:
        print(f"Unknown vendor. Use one of: {', '.join(KEY_ENV)}")
        return 2
    if args.action == "set":
        val = getpass.getpass(f"Paste your {args.vendor} key (hidden): ")
        set_key(args.vendor, val)
        print("Saved in Windows Credential Manager.")
    else:
        set_key(args.vendor, "")
        print("Removed.")
    return 0


def cmd_set(args) -> int:
    s = Settings.load()
    if not hasattr(s, args.name) or args.name in ("extra",):
        print(f"Unknown setting {args.name!r}")
        return 2
    cur = getattr(s, args.name)
    val: object = args.value
    if isinstance(cur, bool):
        val = args.value.lower() in ("1", "true", "yes", "on")
    elif isinstance(cur, int):
        val = int(args.value)
    setattr(s, args.name, val)
    s.save()
    print(f"{args.name} = {val!r}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="winfall", description="Talk, it clicks. A voice and screen agent for Windows.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd")
    r = sub.add_parser("run", help="run one task from the terminal")
    r.add_argument("--text", required=True)
    r.add_argument("--mode", choices=["drive", "guide"], help="drive acts; guide only shows")
    r.add_argument("--yes", action="store_true", help="skip the start confirmation in drive mode")
    r.add_argument("--provider", help="vendor:model, e.g. openrouter:anthropic/claude-haiku-4.5")
    d = sub.add_parser("doctor", help="check the setup")
    d.add_argument("--ping", action="store_true", help="send a tiny request to your model (may cost a little)")
    k = sub.add_parser("key", help="save or remove an API key")
    k.add_argument("action", choices=["set", "remove"])
    k.add_argument("vendor")
    st = sub.add_parser("set", help="change a setting, e.g. winfall set provider gemini:gemini-2.5-flash")
    st.add_argument("name")
    st.add_argument("value")
    args = ap.parse_args(argv)

    if args.cmd == "run":
        return cmd_run(args)
    if args.cmd == "doctor":
        return cmd_doctor(args)
    if args.cmd == "key":
        return cmd_key(args)
    if args.cmd == "set":
        return cmd_set(args)
    from .app import main as app_main

    app_main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
