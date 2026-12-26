#computer_control.py
import io
import json
import platform
import re
import string
import subprocess
import sys

if platform.system() == "Windows":
    _WIN_HIDE: dict = {"creationflags": subprocess.CREATE_NO_WINDOW}
else:
    _WIN_HIDE: dict = {}
import time
import random
from pathlib import Path

from core import appidentity, outcome
from core.lazyimport import LazyModule, installed

# pyautogui and pyperclip are imported on first USE, not at launch — see
# core/lazyimport.py for why and for what stays the same. The flags still mean
# "is it installed?" and still answer without importing anything.
_PYAUTOGUI = installed("pyautogui")
_PYPERCLIP = installed("pyperclip")


def _configure_pyautogui(module) -> None:
    """Settings that used to sit beside the import, run once when it happens."""
    module.FAILSAFE = True
    module.PAUSE    = 0.05


pyautogui = LazyModule("pyautogui", _configure_pyautogui)
pyperclip = LazyModule("pyperclip")

def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


_BASE         = _base_dir()
_CONFIG_PATH  = _BASE / "config" / "api_keys.json"
_MEMORY_PATH  = _BASE / "memory" / "long_term.json"

def _load_config() -> dict:
    try:
        return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}

def _platform_os() -> str:
    return {"Windows": "windows", "Darwin": "mac", "Linux": "linux"}.get(
        platform.system(), "linux"
    )

def _get_os() -> str:
    return _load_config().get("os_system", _platform_os()).lower()


def _get_api_key() -> str:
    return _load_config().get("gemini_api_key", "")

_SAFE_SCREENSHOT_ROOTS = (
    Path.home(),
)

def _safe_screenshot_path(requested: str | None) -> Path:
    fallback = Path.home() / "Desktop" / "jarvis_screenshot.png"
    if not requested:
        return fallback
    try:
        p = Path(requested).expanduser().resolve()
        for root in _SAFE_SCREENSHOT_ROOTS:
            if p.is_relative_to(root.resolve()):
                p.parent.mkdir(parents=True, exist_ok=True)
                return p
    except Exception:
        pass
    return fallback

def _require_pyautogui():
    """Refuse early, with the sentence that says what to install.

    The import itself is the module `__getattr__`'s job; this stays exactly
    what it was — the check that turns a missing optional dependency into an
    instruction rather than a traceback.
    """
    if not _PYAUTOGUI:
        raise RuntimeError("PyAutoGUI not installed. Run: pip install pyautogui")


def _require_pyperclip() -> bool:
    """Is the clipboard usable? Returns a bool rather than raising, because
    every caller already has a hotkey fallback written for the case where it
    is not — turning that into an exception would break the path built to
    survive it."""
    return _PYPERCLIP

_FIRST_NAMES = [
    "Alex", "Jordan", "Taylor", "Morgan", "Casey", "Riley", "Drew", "Quinn",
    "Avery", "Blake", "Cameron", "Dakota", "Emerson", "Finley", "Harper",
]
_LAST_NAMES = [
    "Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller",
    "Davis", "Wilson", "Moore", "Taylor", "Anderson", "Thomas", "Jackson",
]
_DOMAINS = ["gmail.com", "yahoo.com", "outlook.com", "proton.me", "mail.com"]


def _random_data(data_type: str) -> str:
    dt = data_type.lower().strip()

    if dt == "first_name":
        return random.choice(_FIRST_NAMES)

    if dt == "last_name":
        return random.choice(_LAST_NAMES)

    if dt == "name":
        return f"{random.choice(_FIRST_NAMES)} {random.choice(_LAST_NAMES)}"

    if dt == "email":
        first = random.choice(_FIRST_NAMES).lower()
        last  = random.choice(_LAST_NAMES).lower()
        num   = random.randint(10, 999)
        return f"{first}.{last}{num}@{random.choice(_DOMAINS)}"

    if dt == "username":
        return f"{random.choice(_FIRST_NAMES).lower()}{random.randint(100, 9999)}"

    if dt == "password":
        chars = string.ascii_letters + string.digits + "!@#$%"
        raw   = (
            random.choice(string.ascii_uppercase)
            + random.choice(string.digits)
            + random.choice("!@#$%")
            + "".join(random.choices(chars, k=9))
        )
        return "".join(random.sample(raw, len(raw)))

    if dt == "phone":
        return f"+1{random.randint(200,999)}{random.randint(1_000_000, 9_999_999)}"

    if dt == "birthday":
        y = random.randint(1980, 2000)
        m = random.randint(1, 12)
        d = random.randint(1, 28)
        return f"{m:02d}/{d:02d}/{y}"

    if dt == "address":
        num    = random.randint(100, 9999)
        street = random.choice(["Main St", "Oak Ave", "Park Blvd", "Elm St", "Cedar Ln"])
        return f"{num} {street}"

    if dt == "zip_code":
        return str(random.randint(10000, 99999))

    if dt == "city":
        return random.choice(["New York", "Los Angeles", "Chicago", "Houston", "Phoenix"])

    return f"random_{data_type}_{random.randint(1000, 9999)}"

def _user_profile() -> dict:
    """Read identity fields from long-term memory."""
    try:
        if _MEMORY_PATH.exists():
            data     = json.loads(_MEMORY_PATH.read_text(encoding="utf-8"))
            identity = data.get("identity", {})
            return {k: v.get("value", "") for k, v in identity.items()}
    except Exception:
        pass
    return {}

def _is_browser_window(proc: str, title: str) -> bool:
    p = (proc or "").lower()
    t = (title or "").lower()
    return any(
        tok in p or tok in t
        for tok in ("egolite", "ego lite", "eco lite", "chrome", "msedge", "edge", "firefox", "brave", "opera", "vivaldi")
    )


def _is_browser_chrome_input(el, win_rect: tuple[int, int, int, int], wants_url_bar: bool) -> bool:
    """True for browser URL/address/search bars that code writes must never hit."""
    if wants_url_bar:
        return False
    nm = (getattr(el, "name", "") or "").lower()
    if any(k in nm for k in ("address", "url", "omnibox", "search or enter", "search with")):
        return True
    _, wy, _, _ = win_rect
    ey, eh = el.rect[1], el.rect[3]
    if getattr(el, "role", "") == "searchbox" and (wy == 0 or ey < wy + 150):
        return True
    if eh < 65 and (wy == 0 or ey < wy + 145):
        return True
    return False


def _verify_write_focus(proc: str = "", title: str = "", *, wants_url_bar: bool = False) -> tuple[bool, str]:
    """Confirm keyboard focus is NOT on JARVIS's own window or a browser URL/search bar."""
    try:
        from core import screenview
        fg_proc, fg_title, fg_pid, _ = screenview._foreground()
        if fg_pid and screenview.is_own_pid(fg_pid):
            return False, "Keyboard focus is still on JARVIS's own window; refusing to send text."
        if _is_browser_window(fg_proc or proc, fg_title or title) and not wants_url_bar:
            view = screenview.look(budget_s=0.25, allow_ocr=False)
            win_rect = getattr(view, "window_rect", (0, 0, 0, 0))
            for el in getattr(view, "elements", []):
                if getattr(el, "focused", False) and _is_browser_chrome_input(el, win_rect, False):
                    return False, "Keyboard focus landed in the browser address/search bar instead of the page editor."
        return True, fg_title or title
    except Exception:
        return True, title


def _select_write_target(
    x=None,
    y=None,
    description: str = "",
    app: str = "",
    player=None,
) -> tuple[int, str, str] | None:
    """Use the black agent mouse pointer to select the exact place to write."""
    _require_pyautogui()
    if x is not None and y is not None:
        ix, iy = int(x), int(y)
        _click(ix, iy, "left", 1, player=player, label=description[:22] if description else "Select write spot")
        time.sleep(0.08)
        try:
            from core import screenview
            fronts = screenview.front_windows(limit=1)
            return fronts[0] if fronts else None
        except Exception:
            return None

    try:
        from core import screenact, screenview
    except Exception:
        return None

    fronts = screenview.front_windows(limit=12)
    if not fronts:
        return None

    hint_lc = (app or "").strip().lower()
    desc = (description or "").strip()
    chosen = None
    switched_tab = False
    if hint_lc:
        # Check currently active window FIRST before inspecting any other window or tab.
        if hint_lc in fronts[0][1].lower() or hint_lc in fronts[0][2].lower():
            chosen = fronts[0]
        else:
            chosen = next(
                (w for w in fronts if hint_lc in w[1].lower() or hint_lc in w[2].lower()),
                None,
            )
            if chosen is None:
                # Explicitly requested app/tab isn't frontmost: inspect open browser/editor tabs.
                for w in fronts[:4]:
                    screenact.focus_window(w[0], w[1], w[2])
                    time.sleep(0.10)
                    try:
                        v_tabs = screenview.look(budget_s=0.65, allow_ocr=False)
                        tab_hit = next(
                            (
                                el for el in getattr(v_tabs, "elements", [])
                                if el.role == screenview.ROLE_TAB
                                and el.rect[2] > 0
                                and hint_lc in (el.name or "").lower()
                            ),
                            None,
                        )
                        if tab_hit is not None:
                            if not getattr(tab_hit, "selected", False):
                                tx, ty = tab_hit.center
                                _click(tx, ty, "left", 1, player=player, label=f"Tab: {(tab_hit.name or hint_lc)[:18]}")
                                time.sleep(0.16)
                            chosen = w
                            switched_tab = True
                            break
                    except Exception:
                        continue
    if chosen is None:
        chosen = fronts[0]

    pid, proc, title = chosen
    target_pt: tuple[int, int] | None = None
    own_front = False
    try:
        _, _, fg_pid, _ = screenview._foreground()
        own_front = bool(fg_pid and screenview.is_own_pid(fg_pid))
    except Exception:
        own_front = False

    # When JARVIS's own Orb/HUD has focus and `desc` describes a visible field (possibly inside
    # an open popup, palette, dropdown, or modal dialog), locate and click it directly BEFORE
    # calling focus_window(), which could dismiss transient popups.
    if not switched_tab and own_front and desc and not hint_lc:
        pt = _screen_find(desc, window_hint=title, timeout_ms=4_500)
        if pt:
            try:
                at_pid = screenview.window_pid_at(pt[0], pt[1])
                if not at_pid or not screenview.is_own_pid(at_pid):
                    target_pt = pt
            except Exception:
                target_pt = pt

    if not switched_tab and target_pt is None:
        try:
            _, _, fg_pid, _ = screenview._foreground()
            if fg_pid != pid:
                screenact.focus_window(pid, proc, title)
                time.sleep(0.15)
        except Exception:
            pass
    is_browser = _is_browser_window(proc, title)
    dl = desc.lower()
    wants_url_bar = any(k in dl for k in ("address", "url", "omnibox", "search bar", "search box"))

    # 1. Try UIA accessible controls (never fall back to browser address/search bar!)
    if target_pt is None:
        try:
            view = screenview.look(budget_s=0.50, allow_ocr=False)
            win_rect = getattr(view, "window_rect", (0, 0, 0, 0))
            edit_roles = ("edit", "textbox", "searchbox", "document")
            elements = [
                el for el in getattr(view, "elements", [])
                if el.interactable and not el.protected and el.rect[2] >= 40 and el.rect[3] >= 14
                and not (is_browser and _is_browser_chrome_input(el, win_rect, wants_url_bar))
            ]
            if desc:
                exact = next(
                    (el for el in elements if dl in (el.name or "").lower() and el.role in edit_roles),
                    None,
                ) or next((el for el in elements if dl in (el.name or "").lower()), None)
                if exact is not None:
                    target_pt = exact.center
            else:
                editable = [el for el in elements if el.role in edit_roles]
                if editable:
                    focused = next((el for el in editable if getattr(el, "focused", False)), None)
                    pick = focused or max(editable, key=lambda el: el.rect[2] * el.rect[3])
                    target_pt = pick.center
        except Exception:
            pass

    # 2. Visual fallback when UIA lacks edit control geometry (skip slow Vision on known editors)
    if target_pt is None:
        is_known_editor = any(
            tok in proc.lower() or tok in title.lower()
            for tok in ("code.exe", "visual studio code", "cursor", "notepad", "sublime", "pycharm")
        )
        if desc or not is_known_editor:
            query = (
                desc
                or "Active code editor text area, document body, or focused text input field where writing should go"
            )
            pt = _screen_find(query, window_hint=title, timeout_ms=4_500)
            if pt:
                try:
                    at_pid = screenview.window_pid_at(pt[0], pt[1])
                    if not at_pid or not screenview.is_own_pid(at_pid):
                        target_pt = pt
                except Exception:
                    target_pt = pt

    # 3. Safe editor-pane fallback inside the focused window rect
    if target_pt is None:
        try:
            view = screenview.look(budget_s=0.35, allow_ocr=False)
            wx, wy, ww, wh = view.window_rect if view.window_rect[2] > 0 else (0, 0, *pyautogui.size())
            target_pt = (int(wx + ww * 0.56), int(wy + wh * 0.45))
        except Exception:
            sw, sh = pyautogui.size()
            target_pt = (int(sw * 0.56), int(sh * 0.45))

    _click(
        target_pt[0],
        target_pt[1],
        "left",
        1,
        player=player,
        label=f"Select: {desc[:18]}" if desc else "Select write spot",
    )
    time.sleep(0.04)
    return chosen


def _type(
    text: str,
    interval: float = 0.02,
    x=None,
    y=None,
    description: str = "",
    app: str = "",
    select: bool = True,
    player=None,
) -> str:
    _require_pyautogui()
    chosen = None
    if select:
        chosen = _select_write_target(x=x, y=y, description=description, app=app, player=player)
    wants_url = any(k in (description or "").lower() for k in ("address", "url", "omnibox", "search bar", "search box"))
    ok, info = _verify_write_focus(chosen[1] if chosen else "", chosen[2] if chosen else "", wants_url_bar=wants_url)
    if not ok:
        return outcome.failed("computer_control", info)
    has_code_chars = ("\n" in text) or any(c in text for c in "()[]{}\"'`:;<>\\/")
    if (len(text) > 12 or has_code_chars) and _paste_preserve_clipboard(text):
        return f"Typed (clipboard): {text[:60]}{'…' if len(text) > 60 else ''}"
    pyautogui.typewrite(text, interval=interval)
    return f"Typed: {text[:60]}{'…' if len(text) > 60 else ''}"


def _paste_preserve_clipboard(text: str) -> bool:
    """Paste exact text cleanly via clipboard (preserving indentation & brackets)."""
    if not _require_pyperclip():
        return False
    _require_pyautogui()
    prev = None
    try:
        prev = pyperclip.paste()
    except Exception:
        prev = None
    try:
        pyperclip.copy(text)
        time.sleep(0.08)
        paste_key = "command" if _get_os() == "mac" else "ctrl"
        pyautogui.hotkey(paste_key, "v")
        time.sleep(0.10)
        return True
    finally:
        if prev is not None:
            try:
                pyperclip.copy(prev)
            except Exception:
                pass


def _smart_type(
    text: str,
    clear_first: bool = True,
    x=None,
    y=None,
    description: str = "",
    app: str = "",
    select: bool = True,
    player=None,
) -> str:
    _require_pyautogui()
    chosen = None
    if select:
        chosen = _select_write_target(x=x, y=y, description=description, app=app, player=player)
    wants_url = any(k in (description or "").lower() for k in ("address", "url", "omnibox", "search bar", "search box"))
    ok, info = _verify_write_focus(chosen[1] if chosen else "", chosen[2] if chosen else "", wants_url_bar=wants_url)
    if not ok:
        return outcome.failed("computer_control", info)
    if player and hasattr(player, "show_agent_pointer"):
        try:
            cx, cy = pyautogui.position()
            player.show_agent_pointer(int(cx), int(cy), "Writing…")
        except Exception:
            pass
    if clear_first:
        res_clear = _clear_field(select=False)
        if str(res_clear).startswith("status=failed"):
            return res_clear
        time.sleep(0.1)

    has_code_chars = ("\n" in text) or any(c in text for c in "()[]{}\"'`:;<>\\/")
    if (len(text) > 12 or has_code_chars) and _paste_preserve_clipboard(text):
        return f"Smart-typed (clipboard): {text[:60]}{'…' if len(text) > 60 else ''}"

    pyautogui.typewrite(text, interval=0.03)
    return f"Smart-typed: {text[:60]}{'…' if len(text) > 60 else ''}"


def _click(x=None, y=None, button: str = "left", clicks: int = 1, player=None, label: str = "") -> str:
    _require_pyautogui()
    try:
        from core import screenview
        screenview.ensure_per_monitor_dpi()
    except Exception:
        screenview = None
    click_n = max(1, int(clicks or 1))
    gap = 0.06 if click_n > 1 else 0.0
    if x is not None and y is not None:
        ix, iy = int(x), int(y)
        if screenview is not None:
            try:
                pid_at = screenview.window_pid_at(ix, iy)
                if pid_at and screenview.is_own_pid(pid_at):
                    return outcome.failed("computer_control", "Target coordinates fall on JARVIS's own window; move it aside first.", x=ix, y=iy)
            except Exception:
                pass
        if player and hasattr(player, "show_action_spot"):
            player.show_action_spot(ix, iy, label or ("Double-click" if click_n == 2 else "Click"))
        pyautogui.moveTo(ix, iy, duration=0.05)
        pyautogui.click(ix, iy, button=button, clicks=click_n, interval=gap)
        return f"{'Double-c' if click_n == 2 else 'C'}licked ({ix}, {iy}) [{button}]"
    _focus_front_if_own()
    if player and hasattr(player, "show_action_spot"):
        try:
            cx, cy = pyautogui.position()
            if screenview is not None:
                pid_at = screenview.window_pid_at(int(cx), int(cy))
                if pid_at and screenview.is_own_pid(pid_at):
                    return outcome.failed("computer_control", "Cursor is over JARVIS's own window; pass x/y or description.")
            player.show_action_spot(int(cx), int(cy), label or ("Double-click" if click_n == 2 else "Click"))
        except Exception:
            pass
    pyautogui.click(button=button, clicks=click_n, interval=gap)
    return f"{'Double-c' if click_n == 2 else 'C'}licked at current position [{button}]"


def _hotkey(*keys) -> str:
    _require_pyautogui()
    pyautogui.hotkey(*keys)
    return f"Hotkey: {'+'.join(keys)}"


def _press(key: str) -> str:
    _require_pyautogui()
    pyautogui.press(key)
    return f"Pressed: {key}"


def _scroll(direction: str = "down", amount: int = 3) -> str:
    _require_pyautogui()
    vertical   = direction in ("up", "down")
    amount     = max(1, min(60, abs(int(amount))))
    # `amount` is wheel notches. pyautogui counts 1/120 of a notch on Windows and
    # whole notches elsewhere, so "scroll 3" moved the page by nothing on Windows.
    units      = amount * 120 if sys.platform == "win32" else amount
    clicks     = units if direction in ("up", "right") else -units
    pyautogui.scroll(clicks) if vertical else pyautogui.hscroll(clicks)
    return f"Scrolled {direction} ×{amount}"


def _move(x: int, y: int, duration: float = 0.16, player=None, label: str = "") -> str:
    _require_pyautogui()
    ix, iy = int(x), int(y)
    if player and hasattr(player, "show_agent_pointer"):
        player.show_agent_pointer(ix, iy, label or "Point")
    pyautogui.moveTo(ix, iy, duration=duration)
    return f"Mouse → ({ix}, {iy})"


def _drag(x1: int, y1: int, x2: int, y2: int, duration: float = 0.4, player=None) -> str:
    _require_pyautogui()
    if player and hasattr(player, "show_agent_pointer"):
        player.show_agent_pointer(int(x1), int(y1), "Drag")
    pyautogui.moveTo(x1, y1, duration=0.14)
    if player and hasattr(player, "show_agent_pointer"):
        player.show_agent_pointer(int(x2), int(y2), "Drop")
    pyautogui.dragTo(x2, y2, duration=duration, button="left")
    return f"Dragged ({x1},{y1}) → ({x2},{y2})"


def _clipboard_get() -> str:
    if _require_pyperclip():
        return pyperclip.paste()
    _hotkey("ctrl", "c")
    time.sleep(0.2)
    return "(copied — pyperclip unavailable for read)"


def _clipboard_paste(text: str) -> str:
    if _require_pyperclip():
        pyperclip.copy(text)
        time.sleep(0.1)
        _require_pyautogui()
        paste_key = "command" if _get_os() == "mac" else "ctrl"
        pyautogui.hotkey(paste_key, "v")
        return f"Pasted: {text[:60]}{'…' if len(text) > 60 else ''}"
    return "pyperclip not available"


def _screenshot(save_path: str | None = None) -> str:
    _require_pyautogui()
    path = _safe_screenshot_path(save_path)
    img  = pyautogui.screenshot()
    img.save(str(path))
    return f"Screenshot saved: {path}"


def _clear_field(
    x=None,
    y=None,
    description: str = "",
    app: str = "",
    select: bool = True,
    player=None,
) -> str:
    _require_pyautogui()
    chosen = None
    if select:
        chosen = _select_write_target(x=x, y=y, description=description, app=app, player=player)
    wants_url = any(k in (description or "").lower() for k in ("address", "url", "omnibox", "search bar", "search box"))
    ok, info = _verify_write_focus(chosen[1] if chosen else "", chosen[2] if chosen else "", wants_url_bar=wants_url)
    if not ok:
        return outcome.failed("computer_control", info)
    select_key = "command" if _get_os() == "mac" else "ctrl"
    pyautogui.hotkey(select_key, "a")
    time.sleep(0.08)
    pyautogui.press("backspace")
    time.sleep(0.05)
    target_desc = description or info or (chosen[2] if chosen else "active field")
    return outcome.done("computer_control", action="clear_field", target=target_desc, verified=True)

def _focus_window(title: str) -> str:
    os_name = _get_os()

    if os_name == "windows":
        try:
            script = f'(New-Object -ComObject WScript.Shell).AppActivate("{title}")'
            subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True, timeout=5, **_WIN_HIDE,
            )
            time.sleep(0.3)
            return f"Focused window: {title}"
        except Exception as e:
            return f"focus_window (Windows) failed: {e}"

    if os_name == "mac":
        script = (
            f'tell application "System Events" to '
            f'set frontmost of (first process whose name contains "{title}") to true'
        )
        try:
            subprocess.run(
                ["osascript", "-e", script],
                capture_output=True, timeout=5,
            )
            time.sleep(0.3)
            return f"Focused window: {title}"
        except Exception as e:
            return f"focus_window (macOS) failed: {e}"

    if os_name == "linux":
        try:
            result = subprocess.run(
                ["wmctrl", "-a", title],
                capture_output=True, timeout=5,
            )
            if result.returncode == 0:
                time.sleep(0.3)
                return f"Focused window: {title}"
        except FileNotFoundError:
            pass
        try:
            result = subprocess.run(
                ["xdotool", "search", "--name", title, "windowactivate"],
                capture_output=True, timeout=5,
            )
            time.sleep(0.3)
            return f"Focused window: {title}"
        except FileNotFoundError:
            return "focus_window (Linux) requires wmctrl or xdotool"
        except Exception as e:
            return f"focus_window (Linux) failed: {e}"

    return f"focus_window: unknown OS '{os_name}'"

def _close_app(app_name: str, confirmed_index: int | None = None) -> str:
    """Close the application the user named — that one, and never this one.

    THE BUG THIS REPLACES
        `computer_settings.close_app` was two lines:

            if _OS == "Darwin": pyautogui.hotkey("command", "q")
            else:               pyautogui.hotkey("alt", "f4")

        No target. It sent Alt+F4 to whatever window had focus, and while
        somebody is talking to the assistant the window with focus is very
        often the assistant — which is why people reported that asking it to
        close an app closed JARVIS itself. It also returned nothing at all, so
        the model announced a success it had no information about.

        The keystroke is not fixable by aiming it better. "The focused window"
        is the wrong idea: the user named an application, so the application is
        what should be found and asked to close.

    HOW THIS ONE BEHAVES
        * The name is matched against what is actually RUNNING — no list of
          applications, so anything on any machine in any country works.
        * The assistant's own process tree is never a candidate. When the only
          thing matching is the assistant, that is said out loud rather than
          obeyed.
        * Two equally good matches is a question, not a coin toss. Closing the
          wrong window loses somebody's unsaved work.
        * It asks politely — WM_CLOSE on Windows, SIGTERM elsewhere — so an
          application with unsaved changes gets to say so, and it NEVER
          escalates to a kill.
        * It then checks whether the process is gone, and answers `done` only
          if it is.
    """
    app_name = (app_name or "").strip()
    if not app_name:
        return outcome.failed("close_app", "no application name was given")

    if not appidentity._PSUTIL:
        return outcome.failed(
            "close_app",
            "psutil is not installed, so running applications cannot be found "
            "- run: pip install psutil",
            app=app_name,
        )

    matches = appidentity.running(app_name)
    browsers = {"ego", "chrome", "msedge", "firefox", "brave", "opera", "vivaldi"}
    expected = appidentity.launcher_name(app_name).lower().removesuffix(".exe")
    if platform.system() == "Windows" and expected in browsers:
        # An unrelated window can have a title containing the browser name.
        matches = [m for m in matches if m.label.lower() == expected]

    if not matches:
        # Nothing, or nothing that is not us. Telling those two apart matters:
        # "it is not running" and "the only thing by that name is me" need
        # completely different sentences.
        including_self = appidentity.running(app_name, include_self=True)
        if any(m.is_self for m in including_self):
            return outcome.failed(
                "close_app",
                "the only thing matching that name is the assistant itself, "
                "and it will not close itself - if the user really wants the "
                "assistant closed they should close its window themselves",
                app=app_name,
            )
        return outcome.failed(
            "close_app",
            "no running application matches that name - it may already be "
            "closed, or be running under a different name",
            app=app_name,
        )

    # Group by process NAME, because twenty `opera.exe` are one application
    # with nineteen helpers, not twenty applications — and closing "Opera"
    # means all of them. `matches` is already best-first, so insertion order
    # here ranks the groups.
    by_name: dict[str, list] = {}
    for match in matches:
        by_name.setdefault(match.label, []).append(match)

    ranked = list(by_name.items())          # [(name, [matches...]), ...]
    target_name, group = ranked[0]

    # Two DIFFERENT applications that answer equally well is a question, not a
    # coin toss. Only when they tie: "discord" beating "discordcanary" on an
    # exact match is a clear winner and interrupting the user to confirm it
    # would be the assistant refusing to do an unambiguous thing.
    if len(ranked) > 1 and not confirmed_index:
        best_score = group[0].score
        tied = [name for name, ms in ranked if ms[0].score == best_score]
        if len(tied) > 1:
            return outcome.ask(
                "close_app",
                f"more than one application matches '{app_name}' equally well: "
                f"{', '.join(tied[:4])} - which one should be closed?",
                app=app_name, candidates=len(tied),
            )
        print(f"[ComputerControl] close_app: '{app_name}' -> {target_name} "
              f"(also matched: {', '.join(n for n, _ in ranked[1:5])})")

    # A browser launched by JARVIS can be its child. Ask only its visible
    # windows to close. Never terminate browser processes or their helpers.
    if platform.system() == "Windows" and target_name.lower() in browsers:
        protected = appidentity._ancestor_pids()
        targets = [m.pid for m in group if not m.is_self and m.pid not in protected
                   and m.name.lower() == target_name.lower() + ".exe"
                   and appidentity._hwnds_for(m.pid)]
        if not targets:
            return outcome.failed("close_app", "no matching browser windows", app=app_name)
        for pid in targets:
            appidentity._post_close_windows(pid)
        for _ in range(20):
            if not any(appidentity._hwnds_for(pid) for pid in targets):
                return outcome.done("close_app", app=app_name, verified=True)
            time.sleep(0.05)
        return outcome.failed("close_app", "window still open, check for a prompt", app=app_name)

    closed, still_open, reason = 0, 0, ""
    for match in group:
        gone, detail = appidentity.request_close(match)
        if gone:
            closed += 1
        else:
            still_open += 1
            reason = reason or detail

    if closed and not still_open:
        return outcome.done(
            "close_app", app=app_name, closed=target_name,
            processes=closed, verified=True,
        )

    if closed and still_open:
        # Partly gone. Common and benign for multi-process applications: the
        # window is shut and a background helper is taking its time. Said as
        # `unverified` because that is exactly what it is.
        return outcome.unverified(
            "close_app",
            f"{closed} of {closed + still_open} processes closed; the rest are "
            f"still running - {reason}",
            app=app_name, closed=target_name,
        )

    return outcome.failed(
        "close_app", reason or "the application did not close",
        app=app_name, matched=target_name,
    )


def _screen_find(description: str, window_hint: str = "", timeout_ms: int = 10_000) -> tuple[int, int] | None:
    if not (description or "").strip():
        return None
    try:
        from google.genai import types as gtypes

        _require_pyautogui()
        w, h = pyautogui.size()
        img = pyautogui.screenshot()
        buf = io.BytesIO()
        mime_type = "image/jpeg"
        try:
            small = img.convert("RGB")
            small.thumbnail((1280, 720))
            small.save(buf, format="JPEG", quality=78, optimize=False)
        except Exception:
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            mime_type = "image/png"
        image_bytes = buf.getvalue()

        hint = f" Active window: {window_hint[:120]}." if window_hint else ""
        guard = (
            " Ignore the browser top URL/address/search bar unless explicitly asked for it; "
            "if searching for a web code editor (e.g. LeetCode right pane) or text area, point inside the page editor body; "
            "for a file or folder item in File Explorer, point directly on its filename text or icon."
        )
        prompt = (
            f"Locate the UI element described as: {description!r}.{hint}{guard} "
            "Reply with ONLY valid JSON {\"point\": [y, x]} using 0 to 1000 normalized "
            "coordinates (where [0, 0] is top-left and [1000, 1000] is bottom-right), "
            "or reply NOT_FOUND if not clearly visible."
        )

        from core import gemini
        response = gemini.call(
            [gtypes.Part.from_bytes(data=image_bytes, mime_type=mime_type), prompt],
            tier=gemini.FAST, timeout_ms=timeout_ms, vision=True, distributed=True,
        )
        if response is None:
            return None

        text = (response.text or "").strip()
        if "NOT_FOUND" in text.upper():
            return None

        pt_match = re.search(
            r'"point"\s*:\s*\[\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\]',
            text,
        )
        if pt_match:
            ny = float(pt_match.group(1))
            nx = float(pt_match.group(2))
            if 0.0 <= ny <= 1000.0 and 0.0 <= nx <= 1000.0:
                px = max(0, min(w - 1, round(nx / 1000.0 * w)))
                py = max(0, min(h - 1, round(ny / 1000.0 * h)))
                return px, py

        match = re.search(r"(\d+)\s*,\s*(\d+)", text)
        if match:
            px = max(0, min(w - 1, int(match.group(1))))
            py = max(0, min(h - 1, int(match.group(2))))
            return px, py

    except Exception as e:
        print(f"[ComputerControl] ⚠️ screen_find failed: {e}")

    return None


def _screen_record(seconds: float = 3.0, save_path: str | None = None) -> str:
    """Record the primary display for `seconds` (1-15s) to an MP4 clip."""
    try:
        import cv2
        import mss
        import numpy as np
    except Exception as exc:
        return outcome.failed("computer_control", f"Screen recording dependencies missing: {exc}")

    dur = max(1.0, min(15.0, float(seconds or 3.0)))
    fps = 12.0
    stamp = time.strftime("%Y%m%d_%H%M%S")
    default_out = str(Path.home() / "Desktop" / f"jarvis_clip_{stamp}.mp4")
    out_path = _safe_screenshot_path(save_path or default_out)
    if out_path.suffix.lower() not in (".mp4", ".avi"):
        out_path = out_path.with_suffix(".mp4")

    writer = None
    frames_written = 0
    try:
        with mss.mss() as sct:
            mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            end_at = time.monotonic() + dur
            interval = 1.0 / fps
            while time.monotonic() < end_at:
                t0 = time.monotonic()
                shot = sct.grab(mon)
                bgr = np.asarray(shot)[:, :, :3]
                if writer is None:
                    h, w = bgr.shape[:2]
                    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                    writer = cv2.VideoWriter(str(out_path), fourcc, fps, (w, h))
                    if not writer.isOpened():
                        return outcome.failed("computer_control", "Could not initialize MP4 video writer.")
                writer.write(bgr)
                frames_written += 1
                rem = interval - (time.monotonic() - t0)
                if rem > 0:
                    time.sleep(rem)
    finally:
        if writer is not None:
            writer.release()

    if not out_path.is_file() or frames_written == 0:
        return outcome.failed("computer_control", "Screen recording produced no frames.")
    return outcome.done(
        "computer_control",
        action="screen_record",
        path=str(out_path),
        seconds=round(dur, 1),
        frames=frames_written,
    )


def _vision_click(
    description: str,
    window_hint: str = "",
    player=None,
    button: str = "left",
    clicks: int = 1,
    before_view=None,
) -> str:
    """Locate a visual UI target via Gemini Vision and click/double-click/right-click its coordinates."""
    desc = (description or "").strip()
    if not desc:
        return outcome.failed("computer_control", "Specify a visual target description to click.")
    coords = _screen_find(desc, window_hint=window_hint)
    if not coords:
        return outcome.failed("computer_control", f"Could not visually locate {desc!r} on screen.")
    x, y = coords
    before_pid, before_title, before_proc = 0, "", ""
    screenview = None
    try:
        from core import screenview as _sv
        screenview = _sv
        pid = screenview.window_pid_at(x, y)
        if pid and screenview.is_own_pid(pid):
            return outcome.failed(
                "computer_control",
                "Target coordinates fall on JARVIS's own window; move it aside first.",
                x=x, y=y,
            )
        before_proc, before_title, before_pid, _ = screenview._foreground()
        if before_view is None and not screenview.is_own_pid(before_pid):
            before_view = screenview.look(budget_s=0.30, allow_ocr=False)
    except Exception:
        pass
    click_n = max(1, int(clicks or 1))
    btn = (button or "left").strip().lower()
    if btn not in ("left", "right", "middle"):
        btn = "left"
    act_name = "screen_double_click" if click_n == 2 else ("screen_right_click" if btn == "right" else "screen_click")
    if player and hasattr(player, "show_action_spot"):
        player.show_action_spot(x, y, f"{'Double-click: ' if click_n == 2 else ''}{desc}")
    _click(x, y, btn, click_n, player=player, label=desc)

    time.sleep(0.28 if click_n > 1 else 0.08)
    win_changed = False
    ui_changed = None
    if screenview is not None:
        try:
            after_proc, after_title, after_pid, _ = screenview._foreground()
            win_changed = (after_pid != before_pid) or (after_title != before_title)
            if not win_changed and before_view is not None and getattr(before_view, "digest", ""):
                after_view = screenview.look(budget_s=0.30, allow_ocr=False)
                if getattr(after_view, "digest", ""):
                    ui_changed = bool(screenview.changed(before_view, after_view))
            if (
                click_n > 1
                and "explorer" in (before_proc or "").lower()
                and not win_changed
                and not ui_changed
            ):
                return outcome.unverified(
                    "computer_control",
                    f"Double-clicked {desc!r} at ({x}, {y}), but the File Explorer window did not open or change yet.",
                    action=act_name, clicked=desc, x=x, y=y, method="vision",
                )
        except Exception:
            pass

    if click_n == 1 and not win_changed and ui_changed is False:
        return outcome.unverified(
            "computer_control",
            f"Clicked {desc!r} at ({x}, {y}), but no UI change was observed.",
            action=act_name, clicked=desc, x=x, y=y, screen_changed=False, method="vision",
        )
    return outcome.done(
        "computer_control",
        action=act_name,
        clicked=desc,
        x=x,
        y=y,
        clicks=click_n,
        button=btn,
        screen_changed=True if (win_changed or ui_changed) else "unknown",
        method="vision",
    )


def _dispatch_target_click(
    params: dict,
    player=None,
    *,
    default_button: str = "left",
    default_clicks: int = 1,
) -> str:
    """Resolve explicit (x, y) or described UI target (UIA -> Vision) with single/double/right click."""
    btn = str(params.get("button") or default_button).strip().lower()
    if btn not in ("left", "right", "middle"):
        btn = default_button
    clicks = max(1, int(params.get("clicks") or default_clicks or 1))
    desc = (params.get("description") or params.get("label") or params.get("text") or "").strip()
    x, y = params.get("x"), params.get("y")
    if x is not None and y is not None and not desc:
        lbl = "Double-click" if clicks == 2 else ("Right-click" if btn == "right" else "Click")
        return _click(x, y, btn, clicks, player=player, label=lbl)
    if not desc:
        if x is not None and y is not None:
            return _click(x, y, btn, clicks, player=player, label="Click")
        lbl = "Double-click" if clicks == 2 else ("Right-click" if btn == "right" else "Click")
        return _click(None, None, btn, clicks, player=player, label=lbl)

    from actions.screen_agent import screen_agent
    from core import screenview, screenact
    agent_action = "double_click" if clicks == 2 else ("right_click" if btn == "right" else "click")
    window_hint = (params.get("app_name") or params.get("title") or "").strip()
    own_in_front = False
    fronts = []
    try:
        fronts = screenview.front_windows(limit=1)
        if fronts and not window_hint:
            window_hint = fronts[0][2]
        _, fg_title, fg_pid, _ = screenview._foreground()
        if fg_title and not (fg_pid and screenview.is_own_pid(fg_pid)):
            window_hint = fg_title
        own_in_front = bool(fg_pid and screenview.is_own_pid(fg_pid))
    except Exception:
        pass
    if own_in_front:
        if clicks == 1 and btn == "left":
            # Try clicking visible elements (including open Bookmark popups/menus) directly
            # BEFORE changing focus, since raising a parent window dismisses popups.
            vis_res = _vision_click(desc, window_hint=window_hint, player=player, button=btn, clicks=clicks)
            if vis_res.startswith(("status=done ", "status=unverified ")):
                return vis_res
        if fronts:
            try:
                screenact.focus_window(fronts[0][0], fronts[0][1], fronts[0][2])
                time.sleep(0.08)
            except Exception:
                pass
        return screen_agent({"action": agent_action, "label": desc}, player)
    return screen_agent({"action": agent_action, "label": desc}, player)


def _editor_write(
    text: str,
    filename: str = "",
    app: str = "",
    save: bool = True,
    replace_all: bool = False,
    x=None,
    y=None,
    description: str = "",
    player=None,
) -> str:
    """Create and/or write exact multi-line content directly inside VS Code or another editor."""
    if text is None:
        text = ""
    try:
        from core import screenview
        _require_pyautogui()
    except Exception as exc:
        return outcome.failed("computer_control", f"Cannot drive editor GUI: {exc}")

    app_hint = (app or "").strip() or "Visual Studio Code"
    # Only fall back to non-VS Code windows if VS Code isn't open (handled in _select_write_target).
    fronts = screenview.front_windows(limit=15)
    if not fronts:
        return outcome.failed("computer_control", "No target editor window found on screen; open it first.")
    editor_tokens = (
        (app.strip().lower(),)
        if (app or "").strip()
        else ("code.exe", "visual studio code", "cursor", "notepad", "sublime", "pycharm")
    )
    has_editor = any(
        any(tok in w[1].lower() or tok in w[2].lower() for tok in editor_tokens)
        for w in fronts
    )
    target_app = app_hint if has_editor else ""

    fname = (filename or "").strip()
    chosen = _select_write_target(
        x=x,
        y=y,
        description=description or (f"editor pane for {Path(fname).name}" if fname else "code editor pane"),
        app=target_app,
        player=player,
    )
    if chosen is None:
        return outcome.failed("computer_control", "No target editor window found on screen; open it first.")

    pid, proc, before_title = chosen
    in_browser = _is_browser_window(proc, before_title)

    mod = "command" if _get_os() == "mac" else "ctrl"

    already_open_tab = False
    if fname and not in_browser:
        try:
            tab_view = screenview.look(budget_s=0.65, allow_ocr=False)
            base_lc = Path(fname).name.lower()
            existing_tab = next(
                (
                    el for el in tab_view.elements
                    if el.role == screenview.ROLE_TAB
                    and el.rect[2] > 0
                    and base_lc in (el.name or "").lower()
                ),
                None,
            )
            if existing_tab is not None:
                if not existing_tab.selected:
                    tx, ty = existing_tab.center
                    _click(tx, ty, "left", 1, player=player, label=f"Tab: {Path(fname).name[:18]}")
                    time.sleep(0.16)
                already_open_tab = True
        except Exception:
            pass

    if fname and not already_open_tab and not in_browser:
        pyautogui.hotkey(mod, "n")
        time.sleep(0.30)

    if replace_all or already_open_tab or in_browser:
        pyautogui.hotkey(mod, "a")
        time.sleep(0.08)

    ok_focus, focus_msg = _verify_write_focus(proc, before_title, wants_url_bar=False)
    if not ok_focus:
        return outcome.failed("computer_control", focus_msg)

    if text:
        if not _paste_preserve_clipboard(text):
            pyautogui.typewrite(text, interval=0.01)
        time.sleep(0.12)

    saved_verified = False
    do_save = save and not in_browser
    if do_save:
        pyautogui.hotkey(mod, "s")
        time.sleep(0.55)
        if fname and not already_open_tab:
            # New file triggers OS Save As dialog (or filename prompt); type/paste target name + Enter.
            if not _paste_preserve_clipboard(fname):
                pyautogui.typewrite(fname, interval=0.02)
            time.sleep(0.12)
            pyautogui.press("enter")
            time.sleep(0.45)
        after_fronts = screenview.front_windows(limit=10)
        after_same = next((w for w in after_fronts if w[0] == pid), None)
        after_title = after_same[2] if after_same else before_title
        if fname and Path(fname).name.lower() in after_title.lower():
            saved_verified = True
        elif not fname:
            saved_verified = True
    else:
        after_title = before_title

    if do_save and fname and not saved_verified:
        return outcome.unverified(
            "computer_control",
            f"Wrote text for {Path(fname).name}, but could not confirm save in window title ({after_title!r}).",
            action="editor_write",
            file=fname,
            window=after_title,
            lines=len(text.splitlines()) if text else 0,
            saved=False,
        )

    return outcome.done(
        "computer_control",
        action="editor_write",
        file=fname or "(active tab)",
        window=after_title,
        lines=len(text.splitlines()) if text else 0,
        saved=saved_verified if do_save else False,
        verified=True,
    )

def _focus_front_if_own() -> None:
    """Ensure keystrokes hit the desktop target instead of JARVIS's own Orb/HUD."""
    try:
        from core import screenact, screenview
        _, _, fg_pid, _ = screenview._foreground()
        if fg_pid and screenview.is_own_pid(fg_pid):
            fronts = screenview.front_windows(limit=1)
            if fronts:
                screenact.focus_window(fronts[0][0], fronts[0][1], fronts[0][2])
                time.sleep(0.10)
    except Exception:
        pass


def computer_control(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """
    Dispatch table for all computer control actions.

    parameters keys (all optional unless noted):
      action        : (required) one of the actions listed below
      text          : text to type or paste
      x, y          : screen coordinates
      button        : 'left' | 'right' (default: left)
      keys          : hotkey string, e.g. 'ctrl+c'
      key           : single key name, e.g. 'enter'
      direction     : 'up' | 'down' | 'left' | 'right'
      amount        : scroll amount (default: 3)
      seconds       : wait duration
      title         : window title fragment for focus_window
      description   : natural-language element description for screen_find/click
      type          : data type for random_data
      field         : memory field name for user_data
      clear_first   : bool, clear field before typing (default: true)
      path          : save path for screenshot (must be inside home dir)

    Actions:
      type          — type text at cursor
      smart_type    — clear field + type (clipboard-backed)
      click         — left click
      double_click  — double left click
      right_click   — right click
      move          — move mouse
      drag          — click-drag between two points
      hotkey        — key combination
      press         — single key
      scroll        — scroll the wheel
      copy          — read clipboard
      paste         — write + paste clipboard
      screenshot    — capture screen (safe path only)
      wait          — sleep N seconds
      clear_field   — select-all + delete
      focus_window  — bring window to foreground
      screen_find   — AI element finder (returns x,y)
      screen_click  — AI element finder + click
      random_data   — generate fake form data
      user_data     — pull real data from memory
    """
    params = parameters or {}
    action = params.get("action", "").lower().strip()

    if not action:
        return "No action specified for computer_control."

    if player:
        # Terminal, not the HUD: the activity log is for the conversation and
        # for problems, not a receipt for every keystroke. See
        # core/outcome.is_problem().
        print(f"[ComputerControl] {action}")

    print(f"[ComputerControl] ▶ {action}  {params}")

    if player and hasattr(player, "show_agent_border"):
        player.show_agent_border(True)
    try:

        if action == "type":
            return _type(
                params.get("text", ""),
                x=params.get("x"),
                y=params.get("y"),
                description=params.get("description") or "",
                app=params.get("app_name") or params.get("title") or "",
                select=bool(params.get("select", True)),
                player=player,
            )

        if action == "smart_type":
            return _smart_type(
                params.get("text", ""),
                clear_first=params.get("clear_first", True),
                x=params.get("x"),
                y=params.get("y"),
                description=params.get("description") or "",
                app=params.get("app_name") or params.get("title") or "",
                select=bool(params.get("select", True)),
                player=player,
            )

        if action in ("click", "left_click"):
            return _dispatch_target_click(params, player=player, default_button="left", default_clicks=1)

        if action in ("double_click", "screen_double_click"):
            return _dispatch_target_click(params, player=player, default_button="left", default_clicks=2)

        if action in ("right_click", "screen_right_click"):
            return _dispatch_target_click(params, player=player, default_button="right", default_clicks=1)

        if action == "move":
            return _move(int(params.get("x", 0)), int(params.get("y", 0)), player=player, label="Move")

        if action == "drag":
            return _drag(
                int(params.get("x1", 0)), int(params.get("y1", 0)),
                int(params.get("x2", 0)), int(params.get("y2", 0)),
                player=player,
            )

        if action == "hotkey":
            _focus_front_if_own()
            raw  = params.get("keys", "")
            keys = [k.strip() for k in raw.split("+")] if isinstance(raw, str) else raw
            return _hotkey(*keys)

        if action == "press":
            _focus_front_if_own()
            return _press(params.get("key", "enter"))

        if action == "scroll":
            try:
                from core import screenview
                _require_pyautogui()
                cx, cy = pyautogui.position()
                at_pid = screenview.window_pid_at(int(cx), int(cy))
                if at_pid and screenview.is_own_pid(at_pid):
                    sw, sh = pyautogui.size()
                    _move(sw // 2, sh // 2, duration=0.10, player=player, label="Scroll")
            except Exception:
                pass
            return _scroll(
                direction=params.get("direction", "down"),
                amount=int(params.get("amount", 3)),
            )

        if action == "copy":
            return _clipboard_get()

        if action == "paste":
            text = params.get("text", "")
            if bool(params.get("select", True)):
                _select_write_target(
                    x=params.get("x"),
                    y=params.get("y"),
                    description=params.get("description") or "",
                    app=params.get("app_name") or params.get("title") or "",
                    player=player,
                )
            return _clipboard_paste(text)

        if action == "screenshot":
            return _screenshot(params.get("path"))

        if action == "screen_record":
            return _screen_record(
                seconds=float(params.get("seconds", 3.0) or 3.0),
                save_path=params.get("path"),
            )

        if action == "editor_write":
            return _editor_write(
                text=params.get("text", ""),
                filename=params.get("filename") or params.get("path") or "",
                app=params.get("app_name") or params.get("title") or "",
                save=params.get("save", True),
                replace_all=bool(params.get("replace_all", False)),
                x=params.get("x"),
                y=params.get("y"),
                description=params.get("description") or "",
                player=player,
            )

        if action == "screen_find":
            coords = _screen_find(params.get("description", ""))
            return f"{coords[0]},{coords[1]}" if coords else "NOT_FOUND"

        if action == "screen_click":
            desc = (params.get("description") or params.get("label") or params.get("text") or "").strip()
            if not desc:
                return outcome.failed("computer_control", "Specify 'description' for screen_click.")
            return _dispatch_target_click(params, player=player, default_button="left", default_clicks=1)

        if action == "wait":
            secs = float(params.get("seconds", 1.0))
            secs = min(secs, 30.0)
            time.sleep(secs)
            return f"Waited {secs}s"

        if action == "clear_field":
            return _clear_field(
                x=params.get("x"),
                y=params.get("y"),
                description=params.get("description") or "",
                app=params.get("app_name") or params.get("title") or "",
                select=bool(params.get("select", True)),
                player=player,
            )

        if action == "focus_window":
            return _focus_window(params.get("title", ""))

        if action in ("close_app", "close_application", "quit_app"):
            return _close_app(
                params.get("app_name") or params.get("text") or "",
                confirmed_index=params.get("confirmed"),
            )

        if action == "random_data":
            dt     = params.get("type", "name")
            result = _random_data(dt)
            print(f"[ComputerControl] 🎲 random {dt} → {result}")
            return result

        if action == "user_data":
            field   = params.get("field", "name")
            profile = _user_profile()
            value   = profile.get(field, "")
            if not value:
                value = _random_data(field)
                print(f"[ComputerControl] ⚠️ No '{field}' in memory, using random: {value}")
            return value

        return f"Unknown action: '{action}'"

    except Exception as e:
        print(f"[ComputerControl] ❌ {action}: {e}")
        return f"computer_control '{action}' failed: {e}"
    finally:
        if player and hasattr(player, "show_agent_border"):
            player.show_agent_border(False)


# ── Tool declaration (auto-discovered by core/action_loader.py) ──────────────
TOOL = {
    "name": "computer_control",
    "description": (
        "Direct computer control: type, click, hotkeys, scroll, move mouse, "
        "screenshots, find elements on screen, and CLOSE an application. "
        "Use action='close_app' with 'app_name' whenever the user asks to "
        "close, quit or exit a program - 'close Spotify', 'quit Chrome', "
        "'Ferme Steam', 'Schließ Word', 'Discord'u kapat' - in any language. "
        "Closing a program is ALWAYS this tool, even when a plugin deals with "
        "that program (a game updater for Steam, a music plugin for Spotify): "
        "those plugins do their own jobs, they do not close the program. "
        "Always name the application in 'app_name'; there is no action that "
        "closes 'whatever is in front', because that is usually the assistant. "
        "To OPEN an application use the open_app tool instead. "
        "Read the status the tool returns: 'done' means it was confirmed, "
        "'unverified' means it was requested and could NOT be confirmed - say "
        "so rather than claiming success - and 'ask' means nothing was done "
        "and the question must go to the user first."
    ),
    # Used in place of `description` only when a small model is on a tool
    # budget - Gemini still gets the full text. See providers/schema.py.
    "brief": (
        "Controls the computer: type, click, hotkeys, scroll, screenshots, and close_app to close a named application (put its name in 'app_name'). Use open_app to open one."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "type | smart_type | editor_write | click | double_click | right_click | hotkey | press | scroll | move | copy | paste | screenshot | screen_record | wait | clear_field | focus_window | close_app | screen_find | screen_click | screen_double_click | screen_right_click | random_data | user_data"
            },
            "clicks": {
                "type": "INTEGER",
                "description": "For click/screen_click: 1=single click, 2=double click (e.g. to open a file/folder)."
            },
            "button": {
                "type": "STRING",
                "description": "Mouse button for click/screen_click: left | right (default: left)."
            },
            "filename": {
                "type": "STRING",
                "description": "For editor_write: filename (e.g. 'app.py') or path to create and save inside VS Code / active editor."
            },
            "save": {
                "type": "BOOLEAN",
                "description": "For editor_write: save file after pasting code (default: true)."
            },
            "replace_all": {
                "type": "BOOLEAN",
                "description": "For editor_write without filename: replace entire active file contents (default: false)."
            },
            "app_name": {
                "type": "STRING",
                "description": (
                    "For close_app: the application to close, named as the "
                    "user said it. Any application running on the machine "
                    "works - there is no fixed list. Never leave this empty."
                )
            },
            "confirmed": {
                "type": "BOOLEAN",
                "description": (
                    "For close_app: set true only after the tool asked which "
                    "application was meant AND the user answered. Pass their "
                    "answer in 'app_name'."
                )
            },
            "text": {
                "type": "STRING",
                "description": "Text to type or paste"
            },
            "x": {
                "type": "INTEGER",
                "description": "X coordinate"
            },
            "y": {
                "type": "INTEGER",
                "description": "Y coordinate"
            },
            "keys": {
                "type": "STRING",
                "description": "Key combination e.g. 'ctrl+c'"
            },
            "key": {
                "type": "STRING",
                "description": "Single key e.g. 'enter'"
            },
            "direction": {
                "type": "STRING",
                "description": "up | down | left | right"
            },
            "amount": {
                "type": "INTEGER",
                "description": "Scroll amount (default: 3)"
            },
            "seconds": {
                "type": "NUMBER",
                "description": "Seconds to wait or record (for screen_record, 1-15s, default 3)"
            },
            "title": {
                "type": "STRING",
                "description": "Window title for focus_window"
            },
            "description": {
                "type": "STRING",
                "description": "Element description for screen_find/screen_click"
            },
            "type": {
                "type": "STRING",
                "description": "Data type for random_data"
            },
            "field": {
                "type": "STRING",
                "description": "Field for user_data: name|email|city"
            },
            "clear_first": {
                "type": "BOOLEAN",
                "description": "Clear field before typing (default: true)"
            },
            "path": {
                "type": "STRING",
                "description": "Save path for screenshot"
            }
        },
        "required": [
            "action"
        ]
    },
    "handler": computer_control,
}
