"""Entry point for pythonw / WinFall.exe: starts the app with no console.
If start-up fails, the error goes to %LOCALAPPDATA%\\WinFall\\crash.log and a
message box, since there is no console to show it."""

import traceback


def main() -> None:
    try:
        from .app import main as app_main

        app_main()
    except SystemExit:
        raise
    except BaseException:
        text = traceback.format_exc()
        path = "crash.log"
        try:
            from .config import data_dir

            p = data_dir() / "crash.log"
            p.write_text(text, encoding="utf-8")
            path = str(p)
        except Exception:
            pass
        try:
            import tkinter as tk
            from tkinter import messagebox

            r = tk.Tk()
            r.withdraw()
            messagebox.showerror("WinFall could not start",
                                 f"{text.strip().splitlines()[-1]}\n\nDetails were saved to:\n{path}")
            r.destroy()
        except Exception:
            pass


if __name__ == "__main__":
    main()
