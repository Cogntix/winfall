"""UI Automation: list the controls of the window in front as #N, act on them
without the mouse, and tell the safety gate what a click would hit.

Optional: needs the `uiautomation` package. Every call is defensive; when
UI Automation is missing or slow, the agent falls back to pixels.
Password field values are never read.
"""

from __future__ import annotations

import contextlib
import time
from dataclasses import dataclass

INTERESTING = {
    "ButtonControl", "EditControl", "HyperlinkControl", "MenuItemControl", "ListItemControl", "TabItemControl",
    "CheckBoxControl", "RadioButtonControl", "ComboBoxControl", "TreeItemControl", "SplitButtonControl",
    "DocumentControl", "MenuBarControl", "SliderControl", "DataItemControl",
}
MAX_ELEMENTS = 80
BUDGET_S = 0.5  # keep each look quick


def available() -> bool:
    try:
        import uiautomation as auto
    except Exception:
        return False
    try:  # keep its log out of the working folder
        from .config import data_dir

        auto.Logger.SetLogFile(str(data_dir() / "uia.log"))
    except Exception:
        pass
    return True


@contextlib.contextmanager
def thread_init():
    """COM must be initialized on every thread that uses UI Automation."""
    try:
        import uiautomation as auto

        ctx = auto.UIAutomationInitializerInThread()
    except Exception:
        yield
        return
    with ctx:
        yield


@dataclass
class Element:
    n: int
    kind: str
    name: str
    left: int
    top: int
    right: int
    bottom: int
    password: bool
    control: object = None

    @property
    def center(self) -> tuple[int, int]:
        return (self.left + self.right) // 2, (self.top + self.bottom) // 2


def _short(text: str, n: int = 60) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[: n - 1] + "…"


class Elements:
    def __init__(self) -> None:
        self.items: dict[int, Element] = {}

    def snapshot(self, frame) -> list[str]:
        """Elements of the foreground window that are visible in `frame`, as prompt lines."""
        self.items = {}
        try:
            import uiautomation as auto
        except Exception:
            return []
        lines: list[str] = []
        try:
            win = auto.GetForegroundControl()
            if not win:
                return []
            start = time.monotonic()
            n = 0
            for ctl, _depth in auto.WalkControl(win, includeTop=False, maxDepth=14):
                if time.monotonic() - start > BUDGET_S or n >= MAX_ELEMENTS:
                    break
                try:
                    kind = ctl.ControlTypeName
                    if kind not in INTERESTING or ctl.IsOffscreen or not ctl.IsEnabled:
                        continue
                    r = ctl.BoundingRectangle
                    if r.width() < 4 or r.height() < 4:
                        continue
                    fx1, fy1 = frame.to_frame(r.left, r.top)
                    fx2, fy2 = frame.to_frame(r.right, r.bottom)
                    if fx2 <= 0 or fy2 <= 0 or fx1 >= frame.width or fy1 >= frame.height:
                        continue
                    password = bool(getattr(ctl, "IsPassword", False))
                    name = _short(ctl.Name)
                    if not name and kind not in ("EditControl", "ComboBoxControl", "DocumentControl"):
                        continue
                except Exception:
                    continue
                n += 1
                self.items[n] = Element(n, kind.replace("Control", ""), name, r.left, r.top, r.right, r.bottom,
                                        password, ctl)
                cx, cy = (fx1 + fx2) // 2, (fy1 + fy2) // 2
                extra = " password" if password else ""
                lines.append(f'#{n} {kind.replace("Control", "")}{extra} "{name}" at {cx},{cy} size {fx2 - fx1}x{fy2 - fy1}')
        except Exception:
            return lines
        return lines

    def get(self, n: int) -> Element:
        el = self.items.get(n)
        if el is None:
            raise LookupError(f"#{n} is not in this turn's element list")
        # Check again right before acting: refuse if it moved or was renamed.
        try:
            ctl = el.control
            r = ctl.BoundingRectangle
            if _short(ctl.Name) != el.name or abs(r.left - el.left) > 8 or abs(r.top - el.top) > 8:
                raise LookupError(f"#{n} changed since the screenshot; look again")
        except LookupError:
            raise
        except Exception:
            raise LookupError(f"#{n} is gone") from None
        return el

    # ---- actions ----------------------------------------------------------
    @staticmethod
    def _pattern(ctl, name: str):
        """A UIA pattern by name ('InvokePattern', ...), or None."""
        try:
            import uiautomation as auto

            return ctl.GetPattern(getattr(auto.PatternId, name))
        except Exception:
            return None

    def press(self, n: int) -> str:
        el = self.get(n)
        ctl = el.control
        for pattern, method in (
            ("InvokePattern", "Invoke"),
            ("TogglePattern", "Toggle"),
            ("SelectionItemPattern", "Select"),
            ("ExpandCollapsePattern", "Expand"),
            ("LegacyIAccessiblePattern", "DoDefaultAction"),
        ):
            pat = self._pattern(ctl, pattern)
            if pat is None:
                continue
            try:
                getattr(pat, method)()
                return f"pressed #{n} ({method.lower()})"
            except Exception:
                continue
        raise RuntimeError(f"#{n} cannot be pressed without the mouse")

    def type(self, n: int, text: str) -> str:
        el = self.get(n)
        pat = self._pattern(el.control, "ValuePattern")
        try:
            if pat is not None and not pat.IsReadOnly:
                pat.SetValue(text)
                return f"set the text of #{n}"
        except Exception:
            pass
        raise RuntimeError(f"#{n} does not accept text directly; focus it and type instead")

    def focus(self, n: int) -> str:
        el = self.get(n)
        try:
            el.control.SetFocus()
            return f"focused #{n}"
        except Exception as e:
            raise RuntimeError(f"could not focus #{n}: {e}") from None

    @staticmethod
    def at_point(sx: int, sy: int) -> tuple[str, str, bool]:
        """(name, type, is_password) of the control at a screen point, for the safety gate."""
        try:
            import uiautomation as auto

            ctl = auto.ControlFromPoint(sx, sy)
            if not ctl:
                return "", "", False
            name = _short(ctl.Name)
            # A label inside a button: use the button's name if the hit has none.
            if not name:
                parent = ctl.GetParentControl()
                name = _short(parent.Name) if parent else ""
            return name, ctl.ControlTypeName.replace("Control", ""), bool(getattr(ctl, "IsPassword", False))
        except Exception:
            return "", "", False

    @staticmethod
    def focused_is_password() -> bool:
        try:
            import uiautomation as auto

            ctl = auto.GetFocusedControl()
            return bool(ctl and getattr(ctl, "IsPassword", False))
        except Exception:
            return False
