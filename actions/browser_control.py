
from __future__ import annotations

import asyncio
import concurrent.futures
import importlib.util
import os
import platform
import shutil
import subprocess
import threading
import time
import webbrowser
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from core import appidentity, outcome

# Importing playwright cost 198 ms at every launch, paid by action discovery
# whether or not a browser was ever opened. It is the second-largest import in
# the project after pyautogui, and together the two were 78% of all module
# import time on the boot path.
#
# WHY THIS STILL RAISES WHEN PLAYWRIGHT IS MISSING
#     The eager import had a second job nobody wrote down: when playwright was
#     absent this module failed to load, action_loader dropped it, and the model
#     was never offered a browser tool it could not serve. Deferring the import
#     without keeping that would declare `browser_control` on a machine that
#     cannot run it — the model would call it, get an exception, and describe a
#     page it never opened. Exactly the failure mode this project spent Mark LVI
#     removing from local engines.
#
#     So the check stays at module scope and still stops the module loading; it
#     just asks find_spec instead of executing the package. 1 ms instead of 198,
#     same outcome, and a sentence that says what to install.
if importlib.util.find_spec("playwright") is None:      # pragma: no cover
    raise ImportError(
        "browser_control needs playwright, which is not installed. "
        "Run: pip install playwright  &&  playwright install chromium"
    )

# Annotations only — `from __future__ import annotations` above makes every one
# of them a string, so these names are never looked up at runtime and cost
# nothing outside a type checker.
if TYPE_CHECKING:
    from playwright.async_api import BrowserContext, Page, Playwright

# WHY THIS FILE DOES NOT USE core/lazyimport.py's LazyModule LIKE THE OTHERS
#     Every other deferral in this project stands a proxy in for a whole module,
#     because the call sites say `pyautogui.press(...)` and a proxy answers that
#     the same way the module would. What this file needs are two SYMBOLS out of
#     a module: a factory function, and an exception class used in `except`.
#
#     `except` will not take a proxy. It requires a real class inheriting from
#     BaseException, checked by the interpreter at the moment the exception is
#     raised, and a LazyModule there raises TypeError instead of catching
#     anything — the original error then disappears underneath a complaint about
#     the except clause. So these two are bound as real globals instead.
#
# PlaywrightTimeout starts as a private class that is never raised, so an
# `except PlaywrightTimeout:` somehow reached before a session exists catches
# nothing rather than failing that same way.
class _PlaywrightNotLoaded(Exception):
    """Placeholder exception — declared so `except` clauses stay valid, and
    deliberately never raised anywhere."""


async_playwright = None
PlaywrightTimeout: type[BaseException] = _PlaywrightNotLoaded


def _load_playwright() -> None:
    """Import playwright and bind the two runtime symbols. Idempotent."""
    global async_playwright, PlaywrightTimeout
    if async_playwright is not None:
        return
    from playwright.async_api import (          # noqa: PLC0415 — deliberate
        async_playwright as _ap,
        TimeoutError as _timeout,
    )
    async_playwright = _ap
    PlaywrightTimeout = _timeout


_OS = platform.system()   # "Windows" | "Darwin" | "Linux"

def _normalize_url(url: str) -> str:
    """
    Bare words like "instagram" → "https://instagram.com"
    Domains like "instagram.com" → "https://instagram.com"
    Full URLs pass through unchanged.
    """
    url = url.strip()
    # Trailing sentence punctuation is never part of an address, and it arrives
    # more often than anyone would guess: a name lifted out of a sentence brings
    # the full stop with it, and youtube.com/@name./videos opens an error page
    # that looks like a page. Stripping it costs nothing and is true of every
    # site in every language.
    url = url.rstrip(".,;:!?'\"")
    if not url:
        return "about:blank"
    if "://" in url:
        return url
    # No dot at all → assume .com  (e.g. "instagram" → "instagram.com")
    if "." not in url:
        url = url + ".com"
    return "https://" + url


def _user_agent() -> str:
    if _OS == "Windows":
        return (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        )
    if _OS == "Darwin":
        return (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        )
    return (
        "Mozilla/5.0 (X11; Linux x86_64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )


def _real_profile_dir(browser: str) -> str:
    home  = Path.home()
    local = os.environ.get("LOCALAPPDATA", "")
    roam  = os.environ.get("APPDATA", "")

    candidates: list[Path] = []

    if _OS == "Windows":
        m = {
            "ego_lite": [Path(local) / "Citro Labs"      / "ego lite"        / "User Data"],
            "chrome":   [Path(local) / "Google"          / "Chrome"          / "User Data"],
            "edge":     [Path(local) / "Microsoft"        / "Edge"            / "User Data"],
            "brave":    [Path(local) / "BraveSoftware"    / "Brave-Browser"   / "User Data"],
            "vivaldi":  [Path(local) / "Vivaldi"          / "User Data"],
            "opera":    [Path(roam)  / "Opera Software"   / "Opera Stable",
                         Path(local) / "Opera Software"   / "Opera Stable"],
            "operagx":  [Path(roam)  / "Opera Software"   / "Opera GX Stable",
                         Path(local) / "Opera Software"   / "Opera GX Stable"],
        }
        candidates = m.get(browser, [])

    elif _OS == "Darwin":
        lib = home / "Library" / "Application Support"
        m = {
            "chrome":   [lib / "Google"             / "Chrome"],
            "edge":     [lib / "Microsoft Edge"],
            "brave":    [lib / "BraveSoftware"       / "Brave-Browser"],
            "vivaldi":  [lib / "Vivaldi"],
            "opera":    [lib / "com.operasoftware.Opera"],
            "operagx":  [lib / "com.operasoftware.OperaGX"],
        }
        candidates = m.get(browser, [])

    elif _OS == "Linux":
        cfg = home / ".config"
        m = {
            "chrome":   [cfg / "google-chrome", cfg / "chromium"],
            "edge":     [cfg / "microsoft-edge"],
            "brave":    [cfg / "BraveSoftware" / "Brave-Browser"],
            "vivaldi":  [cfg / "vivaldi"],
            "opera":    [cfg / "opera"],
            "operagx":  [cfg / "opera-gx"],
        }
        candidates = m.get(browser, [])

    for p in candidates:
        if p.exists():
            print(f"[Browser] ✅ Real profile found for {browser}: {p}")
            return str(p)

    fallback = home / ".jarvis_profiles" / browser
    fallback.mkdir(parents=True, exist_ok=True)
    print(f"[Browser] ⚠️  Real profile not found for {browser}, using: {fallback}")
    return str(fallback)

def _firefox_profile_dir() -> Optional[str]:
    home = Path.home()

    if _OS == "Windows":
        base = Path(os.environ.get("APPDATA", "")) / "Mozilla" / "Firefox"
    elif _OS == "Darwin":
        base = home / "Library" / "Application Support" / "Firefox"
    else:
        base = home / ".mozilla" / "firefox"

    ini = base / "profiles.ini"
    if not ini.exists():
        return None

    current: dict[str, str] = {}
    default_path: Optional[str] = None

    for line in ini.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if line.startswith("["):
            p = current.get("Path", "")
            if p and current.get("Default") == "1":
                is_rel = current.get("IsRelative", "1") == "1"
                default_path = str(base / p) if is_rel else p
            current = {}
        elif "=" in line:
            k, _, v = line.partition("=")
            current[k.strip()] = v.strip()

    p = current.get("Path", "")
    if p and current.get("Default") == "1":
        is_rel = current.get("IsRelative", "1") == "1"
        default_path = str(base / p) if is_rel else p

    if default_path and Path(default_path).exists():
        print(f"[Browser] Firefox real profile: {default_path}")
        return default_path
    return None

def _find_opera_windows() -> Optional[str]:
    local  = os.environ.get("LOCALAPPDATA", "")
    prog   = os.environ.get("PROGRAMFILES", "")
    prog86 = os.environ.get("PROGRAMFILES(X86)", "")

    candidates = [
        Path(local)  / "Programs" / "Opera"    / "opera.exe",
        Path(local)  / "Programs" / "Opera GX" / "opera.exe",
        Path(prog)   / "Opera"    / "opera.exe",
        Path(prog86) / "Opera"    / "opera.exe",
    ]
    for p in candidates:
        if p.exists():
            print(f"[Browser] Opera found at: {p}")
            return str(p)

    try:
        import winreg
        keys = [
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\opera.exe",
            r"SOFTWARE\Clients\StartMenuInternet\OperaStable\shell\open\command",
            r"SOFTWARE\Clients\StartMenuInternet\OperaGXStable\shell\open\command",
            r"SOFTWARE\Clients\StartMenuInternet\opera\shell\open\command",
        ]
        for key_path in keys:
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    k   = winreg.OpenKey(hive, key_path)
                    val = winreg.QueryValue(k, None)
                    winreg.CloseKey(k)
                    exe = val.strip().strip('"').split('"')[0].split(" --")[0].strip()
                    if exe and Path(exe).exists():
                        print(f"[Browser] Opera found via registry: {exe}")
                        return exe
                except Exception:
                    continue
    except Exception:
        pass

    return shutil.which("opera") or None

def _find_ego_lite_windows() -> Optional[str]:
    local  = os.environ.get("LOCALAPPDATA", "")
    prog   = os.environ.get("PROGRAMFILES", "")
    prog86 = os.environ.get("PROGRAMFILES(X86)", "")
    candidates = [
        Path(prog)   / "Citro Labs" / "ego lite" / "Application" / "ego.exe",
        Path(prog86) / "Citro Labs" / "ego lite" / "Application" / "ego.exe",
        Path(local)  / "Citro Labs" / "ego lite" / "Application" / "ego.exe",
        Path(local)  / "Programs"   / "ego lite" / "ego.exe",
    ]
    for p in candidates:
        if p.exists():
            print(f"[Browser] Ego Lite found at: {p}")
            return str(p)
    return _find_exe_windows("ego") or shutil.which("ego.exe") or shutil.which("ego") or None


def _find_exe_windows(prog_name: str) -> Optional[str]:
    try:
        import winreg
        paths_to_try = [
            rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{prog_name}.exe",
            rf"SOFTWARE\Clients\StartMenuInternet\{prog_name}\shell\open\command",
        ]
        for key_path in paths_to_try:
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    k   = winreg.OpenKey(hive, key_path)
                    val = winreg.QueryValue(k, None)
                    winreg.CloseKey(k)
                    exe = val.strip().strip('"').split('"')[0].split(" --")[0].strip()
                    if exe and Path(exe).exists():
                        return exe
                except Exception:
                    continue
    except Exception:
        pass
    return None

_BROWSER_SPECS: dict[str, dict] = {
    "Windows": {
        "ego_lite": {"engine": "chromium", "channel": None,      "bins": ["ego.exe", "ego"], "special": "ego_lite_windows"},
        "chrome":   {"engine": "chromium", "channel": "chrome",  "bins": []},
        "edge":     {"engine": "chromium", "channel": "msedge",  "bins": []},
        "firefox":  {"engine": "firefox",  "channel": None,      "bins": ["firefox.exe"]},
        "opera":    {"engine": "chromium", "channel": None,      "bins": ["opera.exe"],  "special": "opera_windows"},
        "operagx":  {"engine": "chromium", "channel": None,      "bins": [],             "special": "opera_windows"},
        "brave":    {"engine": "chromium", "channel": None,      "bins": ["brave.exe"]},
        "vivaldi":  {"engine": "chromium", "channel": None,      "bins": ["vivaldi.exe"]},
        "safari":   None,
    },
    "Darwin": {
        "ego_lite": {"engine": "chromium", "channel": None,      "bins": ["ego-lite", "ego"]},
        "chrome":   {"engine": "chromium", "channel": "chrome",  "bins": []},
        "edge":     {"engine": "chromium", "channel": "msedge",  "bins": ["microsoft-edge"]},
        "firefox":  {"engine": "firefox",  "channel": None,      "bins": ["firefox"]},
        "opera":    {"engine": "chromium", "channel": None,      "bins": ["opera"]},
        "operagx":  {"engine": "chromium", "channel": None,      "bins": ["opera"]},
        "brave":    {"engine": "chromium", "channel": None,      "bins": ["brave browser", "brave"]},
        "vivaldi":  {"engine": "chromium", "channel": None,      "bins": ["vivaldi"]},
        "safari":   {"engine": "webkit",   "channel": None,      "bins": []},
    },
    "Linux": {
        "ego_lite": {"engine": "chromium", "channel": None,      "bins": ["ego-lite", "ego"]},
        "chrome":   {"engine": "chromium", "channel": None,
                     "bins": ["google-chrome", "google-chrome-stable", "chromium-browser", "chromium"]},
        "edge":     {"engine": "chromium", "channel": None,
                     "bins": ["microsoft-edge", "microsoft-edge-stable"]},
        "firefox":  {"engine": "firefox",  "channel": None, "bins": ["firefox"]},
        "opera":    {"engine": "chromium", "channel": None, "bins": ["opera", "opera-stable"]},
        "operagx":  {"engine": "chromium", "channel": None, "bins": ["opera", "opera-stable"]},
        "brave":    {"engine": "chromium", "channel": None, "bins": ["brave-browser", "brave"]},
        "vivaldi":  {"engine": "chromium", "channel": None, "bins": ["vivaldi-stable", "vivaldi"]},
        "safari":   None,
    },
}

_ALIASES: dict[str, str] = {
    "ego":             "ego_lite",
    "ego lite":        "ego_lite",
    "ego-lite":        "ego_lite",
    "ego (lite)":      "ego_lite",
    "egolite":         "ego_lite",
    "eco":             "ego_lite",
    "eco lite":        "ego_lite",
    "eco-lite":        "ego_lite",
    "ecolite":         "ego_lite",
    "eco_lite":        "ego_lite",
    "google chrome":   "chrome",
    "google-chrome":   "chrome",
    "microsoft edge":  "edge",
    "ms edge":         "edge",
    "msedge":          "edge",
    "mozilla firefox": "firefox",
    "opera gx":        "operagx",
    "opera_gx":        "operagx",
}

_ALLOWED_BROWSER = "ego_lite"


def _enforce_allowed_browser(browser: Optional[str]) -> tuple[str, Optional[str]]:
    name = (browser or "default").lower().strip()
    name = _ALLOWED_BROWSER if name == "default" else _ALIASES.get(name, name)
    if name in _BROWSER_SPECS.get(_OS, {}):
        return name, None
    return "", outcome.failed("browser_control", "Unsupported browser", browser=name)


def _resolve_browser(name: str) -> dict | None:
    name   = _ALIASES.get(name.lower().strip(), name.lower().strip())
    os_map = _BROWSER_SPECS.get(_OS, {})
    spec   = os_map.get(name)
    if spec is None:
        return None

    engine  = spec["engine"]
    channel = spec.get("channel")
    bins    = spec.get("bins", [])
    exe     = None

    if spec.get("special") == "ego_lite_windows":
        exe = _find_ego_lite_windows()
        if not exe:
            print("[Browser] ⚠️  Ego Lite executable not found on Windows.")
        return {"engine": engine, "exe": exe, "channel": channel}

    if spec.get("special") == "opera_windows":
        exe = _find_opera_windows()
        if not exe:
            print(f"[Browser] ⚠️  Opera executable not found on Windows.")
        return {"engine": engine, "exe": exe, "channel": channel}

    for b in bins:
        found = shutil.which(b)
        if found:
            exe = found
            break

    if not exe and _OS == "Darwin":
        app_names = {
            "chrome":  ["Google Chrome.app"],
            "edge":    ["Microsoft Edge.app"],
            "firefox": ["Firefox.app"],
            "opera":   ["Opera.app", "Opera GX.app"],
            "brave":   ["Brave Browser.app"],
            "vivaldi": ["Vivaldi.app"],
        }
        for app in app_names.get(name, []):
            app_dir = Path("/Applications") / app / "Contents" / "MacOS"
            if app_dir.exists():
                found_bins = list(app_dir.iterdir())
                if found_bins:
                    exe = str(found_bins[0])
                    break

    if not exe and _OS == "Windows":
        exe = _find_exe_windows(channel or name)

    return {"engine": engine, "exe": exe, "channel": channel}


def _detect_default_browser() -> str:
    return _ALLOWED_BROWSER


_SEARCH_ENGINES: dict[str, str] = {
    "google":     "https://www.google.com/search?q=",
    "bing":       "https://www.bing.com/search?q=",
    "duckduckgo": "https://duckduckgo.com/?q=",
    "yandex":     "https://yandex.com/search/?text=",
}

_MAC_APP_NAMES: dict[str, str] = {
    "chrome":  "Google Chrome",
    "edge":    "Microsoft Edge",
    "firefox": "Firefox",
    "opera":   "Opera",
    "operagx": "Opera GX",
    "brave":   "Brave Browser",
    "vivaldi": "Vivaldi",
    "safari":  "Safari",
}

# Windows registry lookup names for browsers whose spec has no explicit binary
_WIN_EXE_HINTS: dict[str, str] = {"chrome": "chrome", "edge": "msedge"}


# Chromium builds the accessibility tree for a PAGE only when it believes
# something is listening. Nothing an outside program can do convinces it — both
# a UIA walk and a WM_GETOBJECT probe were tried against a running browser and
# returned the same empty panes.
#
# But the browser we START is ours to configure, and one flag changes the whole
# picture. Measured on Edge, same page, same profile:
#
#     plain                                21 elements, page text: 4
#     --force-renderer-accessibility       25 elements, page text: 7,
#                                          including a clickable link
#
# That is the difference between a page the assistant can read and click by
# name, in the user's OWN signed-in browser, and one it has to guess at from a
# screenshot or drive from a second window where nobody is logged in.
#
# It applies only when this launches the browser. A browser already running
# ignores the flag and simply takes the URL, which is correct: we are not
# restarting somebody's browser to gain a feature.
_CHROMIUM_FAMILY = frozenset({"ego_lite", "chrome", "edge", "opera", "operagx", "brave",
                              "vivaldi"})


def _launch_flags(name: str) -> list[str]:
    return (["--force-renderer-accessibility"]
            if name in _CHROMIUM_FAMILY else [])


def _native_outcome(name: str, url: str) -> str:
    """What a native launch actually established, as opposed to what it asked for.

    THIS RETURNED A SENTENCE SAYING "Opened", AND IT WAS NOT TRUE ENOUGH
        Handing a URL to a browser executable proves one thing: the executable
        started. It proves nothing about the page. The address may 404, redirect
        to a sign-in wall, or - the case that exposed this - be an address the
        model invented because it did not know the real one.

        Asked to open a user's own YouTube channel, the model guessed a path
        that does not exist. The browser opened it, this function answered
        "Opened in operagx: <that address>", and the assistant reported the
        channel as open while the screen showed an error page. A bare success
        sentence is exactly the invitation to invent the rest that the rest of
        this project spent a release removing.

    The browser itself CAN be confirmed, cheaply, from the process table, so
    that part is reported as fact and the page is reported as unconfirmed. Two
    different things, said separately, which is the whole point of the outcome
    vocabulary.
    """
    running = bool(appidentity.running(name))
    if not url:
        if running:
            return outcome.done("browser_control", browser=name, opened=True,
                                verified=True)
        return outcome.unverified(
            "browser_control",
            "the browser was launched but has not appeared in the process list "
            "yet", browser=name)

    # Confirm actual page load briefly from visible browser window titles so
    # native Ego Lite opens return verified `done` instead of forced doubt.
    try:
        from urllib.parse import urlparse
        from core import screenview

        host = (urlparse(url).netloc or "").lower().removeprefix("www.")
        token = host.split(".")[0] if host else ""
        deadline = time.monotonic() + 0.75
        while time.monotonic() < deadline:
            wins = _find_browser_windows(name, fronts=screenview.front_windows(limit=10))
            if wins:
                if token:
                    matched = next((w for w in wins if token in w[2].lower()), None)
                    if matched is not None:
                        return outcome.done(
                            "browser_control",
                            browser=name,
                            opened=url,
                            title=matched[2],
                            verified=True,
                        )
                elif wins[0][2].strip():
                    return outcome.done(
                        "browser_control",
                        browser=name,
                        opened=url,
                        title=wins[0][2],
                        verified=True,
                    )
            time.sleep(0.15)
        running = bool(appidentity.running(name)) or bool(wins)
    except Exception:
        pass

    return outcome.unverified(
        "browser_control",
        "the address was handed to the browser, which has not surfaced the "
        "page title yet",
        browser=name, url=url, browser_running=running)


def _open_native(url: str, browser_name: Optional[str]) -> str:
    """
    Opens the user's REAL browser normally — with their own profile,
    logged-in accounts and extensions. No automation attaches, so an
    about:blank tab or a blank profile NEVER shows up.
    If url is empty the browser starts with no URL (its own start page /
    session restore) — exactly as if the user had opened it themselves.
    Works on all three of Windows / macOS / Linux.
    """
    url = _normalize_url(url) if url and url.strip() else ""
    if url == "about:blank":
        url = ""

    name, blocked = _enforce_allowed_browser(browser_name)
    if blocked:
        return blocked

    spec = _resolve_browser(name)
    exe  = spec.get("exe") if spec else None
    if exe:
        try:
            subprocess.Popen(
                [exe] + _launch_flags(name) + ([url] if url else []),
            )
            return _native_outcome(name, url)
        except Exception as e:
            return outcome.failed(
                "browser_control",
                f"{name} launch failed: {e}",
                browser=name, url=url,
            )

    return outcome.failed(
        "browser_control",
        f"{name} executable was not found",
        browser=name, url=url,
    )


class _BrowserSession:
    """
    A full session for one browser instance.
    All browsers open on the real profile via launch_persistent_context.
    """

    def __init__(self, browser_name: str):
        self.browser_name = browser_name
        self._spec        = _resolve_browser(browser_name)

        self._loop:    asyncio.AbstractEventLoop | None = None
        self._thread:  threading.Thread | None          = None
        self._ready    = threading.Event()

        self._pw:      Playwright     | None = None
        self._context: BrowserContext | None = None
        self._page:    Page           | None = None
        # "real" when the user's own browser profile was opened, "separate"
        # when their browser was already running and a private automation
        # profile had to be used instead. The difference is every sign-in they
        # have, so it is reported rather than only printed.
        self.profile_kind: str = ""

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._run_loop,
            daemon=True,
            name=f"BrowserThread-{self.browser_name}",
        )
        self._thread.start()
        self._ready.wait(timeout=20)

    def _run_loop(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._async_init())
        self._ready.set()
        self._loop.run_forever()

    async def _async_init(self):
        # The one door into a live session: nothing in this class reaches
        # async_playwright or PlaywrightTimeout without coming through here
        # first, so binding them at this point is enough for the whole file.
        _load_playwright()
        self._pw = await async_playwright().start()

    def run(self, coro, timeout: int = 60) -> str:
        if not self._loop:
            raise RuntimeError(f"Session for '{self.browser_name}' not started.")
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout=timeout)

    def close(self):
        if self._loop:
            asyncio.run_coroutine_threadsafe(self._async_close(), self._loop).result(10)

    async def _async_close(self):
        if self._context:
            try:
                await self._context.close()
            except Exception:
                pass
        if self._pw:
            try:
                await self._pw.stop()
            except Exception:
                pass
        self._context = self._page = None

    async def _adopt_page(self) -> Page:
        """
        launch_persistent_context already opens a starting tab.
        Instead of opening a new blank tab (about:blank), it adopts that tab —
        so the user never sees an extra blank tab.
        """
        await asyncio.sleep(0.3)
        pages = self._context.pages
        return pages[0] if pages else await self._context.new_page()

    async def _launch(self):
        """
        Launches the browser with the real user profile.
        Does nothing if the context is already open.
        """
        if self._context is not None:
            return

        if self._spec is None:
            raise RuntimeError(
                f"'{self.browser_name}' bu platformda ({_OS}) desteklenmiyor."
            )

        engine_name = self._spec["engine"]
        exe         = self._spec["exe"]
        channel     = self._spec["channel"]
        engine_obj  = getattr(self._pw, engine_name)

        if engine_name == "firefox":
            profile = _firefox_profile_dir() or str(
                Path.home() / ".jarvis_profiles" / "firefox"
            )
            kwargs: dict = {
                "headless":    False,
                "slow_mo":     0,
                "viewport":    None,
                "no_viewport": True,
                "timeout":     25_000,
            }
            if exe:
                kwargs["executable_path"] = exe
            try:
                self._context = await engine_obj.launch_persistent_context(profile, **kwargs)
            except Exception as e:
                print(f"[Browser] Firefox real profile failed ({e}), using JARVIS profile")
                jarvis = str(Path.home() / ".jarvis_profiles" / "firefox_jarvis")
                Path(jarvis).mkdir(parents=True, exist_ok=True)
                self._context = await engine_obj.launch_persistent_context(jarvis, **kwargs)

            self._page = await self._adopt_page()
            print(f"[Browser] ✅ Firefox launched")
            return

        if engine_name == "webkit":
            safari_profile = str(Path.home() / ".jarvis_profiles" / "safari")
            Path(safari_profile).mkdir(parents=True, exist_ok=True)
            kwargs = {
                "headless":    False,
                "slow_mo":     0,
                "viewport":    None,
                "no_viewport": True,
                "timeout":     25_000,
            }
            self._context = await engine_obj.launch_persistent_context(safari_profile, **kwargs)
            self._page = await self._adopt_page()
            print(f"[Browser] ✅ Safari launched")
            return

        profile = _real_profile_dir(self.browser_name)

        kwargs = {
            "headless":    False,
            "slow_mo":     0,
            "viewport":    None,
            "no_viewport": True,
            "timeout":     25_000,
            "args": [
                "--start-maximized",
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--disable-default-apps",
                "--no-default-browser-check",
            ],
        }

        if exe:
            kwargs["executable_path"] = exe
        elif channel:
            kwargs["channel"] = channel

        label = (
            f"{self.browser_name}"
            + (f"/{channel}" if channel else "")
            + (f" @ {exe}" if exe else "")
        )

        # ASK FIRST, INSTEAD OF WAITING 25 SECONDS TO BE TOLD.
        #
        # A Chromium profile can only be open once. If the user already has the
        # browser running — which is the normal state of a browser — then
        # launch_persistent_context on their real profile cannot succeed, and
        # the way it fails is by sitting on the timeout above before raising.
        # Every "open this page" then cost twenty-five seconds of nothing
        # before the fallback even started, and the fallback is a profile with
        # none of their sign-ins in it.
        #
        # Whether the browser is running is a question the process table
        # answers in milliseconds, and core/appidentity was already built to
        # ask it. Knowing up front turns a long silence into an immediate,
        # explainable outcome.
        already = appidentity.running(self.browser_name)
        if already:
            print(f"[Browser] {self.browser_name} is already running "
                  f"({len(already)} processes) — its profile is locked, so the "
                  f"separate automation profile will be used.")
        else:
            try:
                self._context = await engine_obj.launch_persistent_context(profile, **kwargs)
                self._page = await self._adopt_page()
                self.profile_kind = "real"
                print(f"[Browser] ✅ Launched [{label}] profile={profile}")
                return
            except Exception as e:
                print(f"[Browser] ⚠️  Real profile failed for {label}: {e}")

        # The real profile could not be opened (browser already open / locked
        # profile / newer Chrome versions block the real profile under
        # automation). Fall back to a persistent JARVIS automation profile —
        # accounts logged in here once stay logged in on later sessions too.
        jarvis_profile = str(Path.home() / ".jarvis_profiles" / self.browser_name)
        Path(jarvis_profile).mkdir(parents=True, exist_ok=True)
        print(f"[Browser] Retrying with JARVIS profile: {jarvis_profile}")

        try:
            self._context = await engine_obj.launch_persistent_context(jarvis_profile, **kwargs)
            self._page = await self._adopt_page()
            self.profile_kind = "separate"
            print(f"[Browser] ✅ Launched [{label}] with JARVIS profile "
                  f"(sign-ins persist across sessions)")
        except Exception as e2:
            raise RuntimeError(f"Could not launch {self.browser_name}: {e2}") from e2


    async def _get_page(self) -> Page:
        await self._launch()
        # If somehow page got closed, open a fresh one
        if self._page is None or self._page.is_closed():
            self._page = await self._context.new_page()
            await asyncio.sleep(0.2)
        return self._page

    async def go_to(self, url: str) -> str:

        url      = _normalize_url(url)
        page     = await self._get_page()
        prev_url = page.url

        async def _do_goto(p: Page) -> str:
            """Attempt navigation and return the resulting URL (may still be blank)."""
            try:
                await p.goto(url, wait_until="domcontentloaded", timeout=30_000)
                await asyncio.sleep(0.3)
            except PlaywrightTimeout:
                pass   # page may have partially loaded — check URL below
            except Exception as e:
                print(f"[Browser] goto exception (non-fatal): {e}")
            return p.url

        result_url = await _do_goto(page)

        if result_url in ("about:blank", "", None, prev_url) and prev_url in ("about:blank", "", None):
            print(f"[Browser] Still blank after goto — retrying on new tab: {url}")
            try:
                new_page   = await self._context.new_page()
                self._page = new_page
                result_url = await _do_goto(new_page)
            except Exception as e:
                print(f"[Browser] New-tab retry failed: {e}")

        if result_url and result_url not in ("about:blank", "", None):
            # Verified, and cheaply: this is the page's OWN url read back after
            # navigation, not the one we asked for. A redirect, a login wall or
            # a captive portal all show up here as a different address, which
            # is exactly what the user needs to hear about.
            #
            # The profile is reported for the same reason. When the user's
            # browser was already running its profile is locked, so the page
            # opens in a separate one where they are signed in to nothing —
            # and a Gmail that asks them to log in looks like a broken
            # assistant unless somebody says why.
            if self.profile_kind == "separate":
                return outcome.unverified(
                    "browser_control",
                    f"the page opened at {result_url}, but "
                    f"{self.browser_name} was already running so its profile "
                    f"was locked - this window uses a separate profile where "
                    f"the user is NOT signed in to anything. Closing "
                    f"{self.browser_name} first would let their own profile be "
                    f"used",
                    opened=result_url, profile="separate")
            return outcome.done("browser_control", opened=result_url,
                                profile=self.profile_kind or "real",
                                verified=True)
        return outcome.failed(
            "browser_control",
            "the page stayed blank - the address may be wrong, or the site may "
            "not have answered", url=url)

    async def search(self, query: str, engine: str = "google") -> str:
        base = _SEARCH_ENGINES.get(engine.lower(), _SEARCH_ENGINES["google"])
        return await self.go_to(base + query.replace(" ", "+"))

    async def click(self, selector: str = None, text: str = None) -> str:
        page = await self._get_page()
        try:
            if text:
                await page.get_by_text(text, exact=False).first.click(timeout=8_000)
                return f"Clicked text: '{text}'"
            if selector:
                await page.click(selector, timeout=8_000)
                return f"Clicked selector: {selector}"
            return outcome.failed("browser_control",
                                  "no element was named to click")
        except PlaywrightTimeout:
            return outcome.failed(
                "browser_control",
                "no element matching that appeared on the page in time",
                selector=selector or text)
        except Exception as e:
            return f"Click error: {e}"

    async def type_text(self, selector: str = None, text: str = "",
                        clear_first: bool = True) -> str:
        page = await self._get_page()
        try:
            el = page.locator(selector).first if selector else page.locator(":focus")
            if clear_first:
                await el.clear()
            await el.type(text, delay=50)
            # playwright raises when the field is not there, so reaching this
            # line means the text went into a real input.
            return outcome.done("browser_control", typed=True, verified=True)
        except Exception as e:
            return f"Type error: {e}"

    async def scroll(self, direction: str = "down", amount: int = 500) -> str:
        page = await self._get_page()
        try:
            y = amount if direction == "down" else -amount
            await page.mouse.wheel(0, y)
            return f"Scrolled {direction}."
        except Exception as e:
            return f"Scroll error: {e}"

    async def press(self, key: str) -> str:
        page = await self._get_page()
        try:
            await page.keyboard.press(key)
            return f"Pressed: {key}"
        except Exception as e:
            return f"Key error: {e}"

    async def get_text(self) -> str:
        page = await self._get_page()
        try:
            text = await page.inner_text("body")
            return text[:4_000]
        except Exception as e:
            return f"Could not get page text: {e}"

    async def get_url(self) -> str:
        page = await self._get_page()
        return page.url

    async def fill_form(self, fields: dict) -> str:
        page    = await self._get_page()
        results = []
        for selector, value in fields.items():
            try:
                el = page.locator(selector).first
                await el.clear()
                await el.type(str(value), delay=40)
                results.append(f"✓ {selector}")
            except Exception as e:
                results.append(f"✗ {selector}: {e}")
        return "Form filled: " + ", ".join(results)

    async def smart_click(self, description: str) -> str:
        page = await self._get_page()
        for role in ("button", "link", "searchbox", "textbox", "menuitem", "tab"):
            try:
                loc = page.get_by_role(role, name=description)
                if await loc.count() > 0:
                    await loc.first.click(timeout=5_000)
                    return f"Clicked ({role}): '{description}'"
            except Exception:
                pass
        for attempt in (
            lambda: page.get_by_text(description, exact=False).first.click(timeout=5_000),
            lambda: page.get_by_placeholder(description, exact=False).first.click(timeout=5_000),
            lambda: page.locator(
                f'[alt*="{description}" i],[title*="{description}" i],'
                f'[aria-label*="{description}" i]'
            ).first.click(timeout=5_000),
        ):
            try:
                await attempt()
                return f"Clicked: '{description}'"
            except Exception:
                pass
        return f"Could not find element: '{description}'"

    async def smart_type(self, description: str, text: str) -> str:
        page = await self._get_page()
        candidates = [
            ("placeholder", page.get_by_placeholder(description, exact=False)),
            ("label",       page.get_by_label(description, exact=False)),
            ("role",        page.get_by_role("textbox", name=description)),
            ("searchbox",   page.get_by_role("searchbox")),
            ("combobox",    page.get_by_role("combobox", name=description)),
        ]
        for method, loc in candidates:
            try:
                el = loc.first
                if await el.count() == 0:
                    continue
                await el.clear()
                await el.type(text, delay=50)
                return f"Typed into ({method}): '{description}'"
            except Exception:
                continue
        return f"Could not find input: '{description}'"

    async def switch_tab(self, target: str = "") -> str:
        page = await self._get_page()
        ctx = page.context
        pages = [p for p in ctx.pages if not p.is_closed()]
        if not pages:
            return outcome.failed("browser_control", "No open tabs found.")
        t = (target or "").strip().lower()
        chosen = None
        if t.isdigit():
            idx = int(t) - 1
            if 0 <= idx < len(pages):
                chosen = pages[idx]
        if chosen is None and t:
            for candidate in pages:
                try:
                    title = (await candidate.title() or "").lower()
                    url = (candidate.url or "").lower()
                    if t in title or t in url:
                        chosen = candidate
                        break
                except Exception:
                    continue
        if chosen is None:
            return outcome.failed("browser_control", f"No background tab matching {target!r} found.")
        self._page = chosen
        await chosen.bring_to_front()
        try:
            name = await chosen.title()
        except Exception:
            name = getattr(chosen, "url", "") or target
        return outcome.done("browser_control", action="switch_tab", tab=name, verified=True)

    async def new_tab(self, url: str = "") -> str:
        page = await self._get_page()
        ctx  = page.context
        new  = await ctx.new_page()
        self._page = new
        if url:
            return await self.go_to(url)
        return "New tab opened."

    async def close_tab(self) -> str:
        page = self._page
        if page and not page.is_closed():
            ctx   = page.context
            await page.close()
            pages = ctx.pages
            self._page = pages[-1] if pages else None
            return outcome.done("browser_control", action="close_tab", verified=True)
        return outcome.failed("browser_control", "No active tab to close.")

    async def close_other_tabs(self, keep: str = "") -> str:
        page = self._page
        if not page or page.is_closed():
            return outcome.failed("browser_control", "No active browser tab open.")
        ctx = page.context
        pages = [p for p in ctx.pages if not p.is_closed()]
        if not pages:
            return outcome.failed("browser_control", "No open tabs found.")
        keep_lc = (keep or "").strip().lower()
        target_page = page
        if keep_lc:
            for candidate in pages:
                try:
                    t = (await candidate.title() or "").lower()
                    u = (candidate.url or "").lower()
                    if keep_lc in t or keep_lc in u:
                        target_page = candidate
                        break
                except Exception:
                    continue
        closed = 0
        for p in list(pages):
            if p is target_page:
                continue
            try:
                await p.close()
                closed += 1
            except Exception:
                pass
        self._page = target_page
        try:
            await target_page.bring_to_front()
            kept_title = await target_page.title()
        except Exception:
            kept_title = getattr(target_page, "url", "") or "active tab"
        return outcome.done(
            "browser_control",
            action="close_other_tabs",
            kept=kept_title,
            closed_count=closed,
            verified=True,
        )

    async def screenshot(self, path: str = None) -> str:
        page = await self._get_page()
        try:
            save_path = path or str(Path.home() / "Desktop" / "jarvis_screenshot.png")
            await page.screenshot(path=save_path, full_page=False)
            return f"Screenshot saved: {save_path}"
        except Exception as e:
            return f"Screenshot error: {e}"

    async def back(self) -> str:
        page = await self._get_page()
        try:
            await page.go_back(timeout=10_000)
            return f"Navigated back: {page.url}"
        except Exception as e:
            return f"Back error: {e}"

    async def forward(self) -> str:
        page = await self._get_page()
        try:
            await page.go_forward(timeout=10_000)
            return f"Navigated forward: {page.url}"
        except Exception as e:
            return f"Forward error: {e}"

    async def reload(self) -> str:
        page = await self._get_page()
        try:
            await page.reload(timeout=15_000)
            return f"Page reloaded: {page.url}"
        except Exception as e:
            return f"Reload error: {e}"

    async def close_browser(self) -> str:
        await self._async_close()
        return f"{self.browser_name} closed."

class _SessionRegistry:
    """Manages all active browser sessions."""

    def __init__(self):
        self._sessions:        dict[str, _BrowserSession] = {}
        self._active_browser:  str                        = ""
        self._lock             = threading.Lock()
        self._last_native_url: str                        = ""

    def has(self, browser_name: str | None = None) -> bool:
        """Is there an active automation session for this browser (or any)?"""
        with self._lock:
            if not browser_name:
                return bool(self._sessions)
            name = _ALIASES.get(browser_name.lower().strip(), browser_name.lower().strip())
            return name in self._sessions

    def note_native_url(self, url: str) -> None:
        self._last_native_url = url

    def pop_native_url(self) -> str:
        """Returns the last natively-opened URL once (consumed to avoid repeats)."""
        url, self._last_native_url = self._last_native_url, ""
        return url

    def _get_or_create(self, browser_name: str) -> _BrowserSession:
        with self._lock:
            if browser_name not in self._sessions:
                sess = _BrowserSession(browser_name)
                sess.start()
                self._sessions[browser_name] = sess
                print(f"[Registry] New session: {browser_name}")
            return self._sessions[browser_name]

    def get(self, browser_name: str | None = None) -> _BrowserSession:
        name, blocked = _enforce_allowed_browser(browser_name)
        if blocked:
            raise RuntimeError(blocked)
        sess = self._get_or_create(name)
        self._active_browser = name
        return sess

    def switch(self, browser_name: str) -> str:
        name, blocked = _enforce_allowed_browser(browser_name)
        if blocked:
            return blocked
        self._get_or_create(name)
        self._active_browser = name
        return f"Active browser → {name}"

    def close_one(self, browser_name: str) -> str:
        with self._lock:
            sess = self._sessions.pop(browser_name, None)
        if sess:
            sess.close()
            if self._active_browser == browser_name:
                self._active_browser = ""
            return f"{browser_name} closed."
        return f"No active session for: {browser_name}"

    def close_all(self) -> str:
        with self._lock:
            names    = list(self._sessions.keys())
            sessions = list(self._sessions.values())
            self._sessions.clear()
            self._active_browser = ""
        for s in sessions:
            try:
                s.close()
            except Exception:
                pass
        return "All browsers closed: " + (", ".join(names) if names else "none")

    def list_sessions(self) -> str:
        with self._lock:
            if not self._sessions:
                return "No active browser sessions."
            lines = []
            for name in self._sessions:
                marker = " ◀ active" if name == self._active_browser else ""
                lines.append(f"  • {name}{marker}")
            return "Open browsers:\n" + "\n".join(lines)


_registry = _SessionRegistry()

# Every action this tool answers to. One list, used by the failure message and
# by nothing else — it exists so that being told "that is not an action" also
# tells you what the actions ARE.
_ACTIONS = (
    "go_to", "search", "new_tab", "switch_tab", "close_tab", "close_other_tabs",
    "click", "smart_click", "type", "smart_type", "fill_form", "press",
    "scroll", "get_text", "get_url", "screenshot",
    "back", "forward", "reload",
    "switch", "list_browsers", "close", "close_all",
)


def _unknown_action(action: str) -> str:
    """Refuse an action this tool does not have, and say what it does have.

    THE OLD ANSWER WAS A SENTENCE, AND A SENTENCE IS NOT A FAILURE
        `f"Unknown browser action: '{action}'"` is a plain string. Nothing above
        this file could tell it apart from a success: it does not start with a
        status, so `outcome.is_problem` reads it as fine, the screen agent's
        loop counted the step as performed, and the assistant said the browser
        control function "couldn't understand the action" only because the model
        happened to read the English.

        Worse, it taught nothing. A caller told "unknown action 'open'" and
        nothing else has exactly one move available, which is to guess again.
        Observed doing precisely that: open, then "", then open.

    So this is a real failure with the valid list attached. A planner that
    reads it can correct itself on the next attempt instead of re-rolling.
    """
    return outcome.failed(
        "browser_control",
        f"there is no browser action called {action or '(empty)'!r}",
        valid_actions=", ".join(_ACTIONS))


def _find_browser_windows(
    browser_name: str, fronts: Optional[list[tuple[int, str, str]]] = None
) -> list[tuple[int, str, str]]:
    """Return Z-ordered visible windows belonging to `browser_name`."""
    from core import screenview

    if fronts is None:
        fronts = screenview.front_windows(limit=15)
    proc_hints = set()
    try:
        for m in appidentity.running(browser_name):
            if getattr(m, "name", None):
                proc_hints.add(m.name.lower())
    except Exception:
        pass
    browser_tokens = {
        "ego_lite": ("ego", "eco", "electron", "browser"),
        "chrome": ("chrome",),
        "edge": ("msedge", "edge"),
    }.get(browser_name, (browser_name.lower(),))

    return [
        (pid, proc, title)
        for pid, proc, title in fronts
        if proc.lower() in proc_hints
        or any(tok in proc.lower() or tok in title.lower() for tok in browser_tokens)
    ]


def _match_uia_tab(tabs: list, target: str):
    """Locate a UIA ROLE_TAB element by 1-based index or case-insensitive substring."""
    if not tabs:
        return None
    t = (target or "").strip().lower()
    if not t:
        return None
    if t.isdigit():
        idx = int(t) - 1
        if 0 <= idx < len(tabs):
            return tabs[idx]
    return next((el for el in tabs if t in (el.name or "").lower()), None)


def _switch_native_tab(browser_name: str, target: str = "", player=None) -> str:
    """Switch a native browser window to the tab matching `target` (name, URL token, or 1-based index)."""
    target_str = (target or "").strip()
    if not target_str:
        return outcome.failed("browser_control", "Specify which tab name, site, or number to switch to.")
    try:
        from core import screenact, screenview
        import pyautogui
    except Exception as exc:
        return outcome.failed("browser_control", f"Cannot switch native tab: {exc}")

    candidates = _find_browser_windows(browser_name)
    if not candidates:
        return outcome.failed("browser_control", f"no open {browser_name} window was found")

    target_lc = target_str.lower()
    chosen = next((w for w in candidates if target_lc in w[2].lower()), candidates[0])
    pid, proc, before_title = chosen

    act = screenact.focus_window(pid, proc, before_title)
    if not act.ok:
        return outcome.failed("browser_control", f"could not focus {browser_name} window")

    time.sleep(0.12)
    mod = "command" if _OS == "Darwin" else "ctrl"
    view = screenview.look(budget_s=1.1, allow_ocr=False)
    tabs = [
        el for el in getattr(view, "elements", [])
        if el.role == screenview.ROLE_TAB and el.rect[2] > 0 and el.rect[3] > 0
    ]
    matched = _match_uia_tab(tabs, target_str)
    if matched is not None:
        if getattr(matched, "selected", False):
            return outcome.done(
                "browser_control",
                action="switch_tab",
                browser=browser_name,
                tab=matched.name or before_title,
                already_active=True,
                verified=True,
            )
        tx, ty = matched.center
        if player and hasattr(player, "show_action_spot"):
            player.show_action_spot(tx, ty, f"Tab: {(matched.name or target_str)[:20]}")
        pyautogui.moveTo(tx, ty, duration=0.12)
        pyautogui.click(tx, ty)
        time.sleep(0.18)
        after_fronts = screenview.front_windows(limit=10)
        after_win = next((w for w in after_fronts if w[0] == pid), None)
        after_title = after_win[2] if after_win else ""
        switched = bool(after_title and (after_title != before_title or target_lc in after_title.lower()))
        if not switched:
            try:
                after_view = screenview.look(budget_s=0.6, allow_ocr=False)
                after_tabs = [
                    el for el in getattr(after_view, "elements", [])
                    if el.role == screenview.ROLE_TAB and el.rect[2] > 0
                ]
                switched = any(
                    getattr(el, "selected", False) and target_lc in (el.name or "").lower()
                    for el in after_tabs
                )
            except Exception:
                pass
        if not switched:
            return outcome.unverified(
                "browser_control",
                f"Clicked tab {matched.name or target_str!r}, but could not confirm {browser_name} switched away from {before_title!r}.",
                action="switch_tab",
                browser=browser_name,
                tab=matched.name or after_title or target_str,
                window=after_title or before_title,
            )
        return outcome.done(
            "browser_control",
            action="switch_tab",
            browser=browser_name,
            tab=matched.name or after_title,
            window=after_title,
            verified=True,
        )

    # Numeric tab shortcut fallback when browser hides UIA TabItems
    if target_str.isdigit() and 1 <= int(target_str) <= 8:
        pyautogui.hotkey(mod, target_str)
        time.sleep(0.18)
        after_fronts = screenview.front_windows(limit=10)
        after_win = next((w for w in after_fronts if w[0] == pid), None)
        after_title = after_win[2] if after_win else ""
        if after_title and after_title != before_title:
            return outcome.done(
                "browser_control",
                action="switch_tab",
                browser=browser_name,
                tab=after_title,
                verified=True,
            )
        return outcome.unverified(
            "browser_control",
            f"Sent {mod}+{target_str} to {browser_name}, but window title remained {after_title or before_title!r}.",
            action="switch_tab",
            browser=browser_name,
            tab=after_title or target_str,
        )

    return outcome.failed(
        "browser_control",
        f"no tab matching {target_str!r} found in {browser_name}",
        active_title=view.title or before_title,
    )


def _close_native_tab(browser_name: str, target: str = "", player=None) -> str:
    """Close the active (or background-matched) tab of the user's running native browser and verify."""
    try:
        from core import screenact, screenview
        import pyautogui
    except Exception as exc:
        return outcome.failed("browser_control", f"Cannot automate native tab close: {exc}")

    target_lc = (target or "").strip().lower()
    candidates = _find_browser_windows(browser_name)
    if not candidates:
        return outcome.failed("browser_control", f"no open {browser_name} window was found to close a tab in")

    chosen = next((w for w in candidates if target_lc and target_lc in w[2].lower()), candidates[0])
    pid, proc, before_title = chosen

    act = screenact.focus_window(pid, proc, before_title)
    if not act.ok:
        return outcome.failed("browser_control", f"could not focus {browser_name} window ({before_title!r})")

    time.sleep(0.12)
    mod = "command" if _OS == "Darwin" else "ctrl"

    # If target tab isn't the currently active tab, auto-switch to it (and restore previous tab cleanly).
    prev_selected_name = ""
    switched_to_close = False
    if target_lc and target_lc not in before_title.lower():
        view = screenview.look(budget_s=1.0, allow_ocr=False)
        tabs = [
            el for el in getattr(view, "elements", [])
            if el.role == screenview.ROLE_TAB and el.rect[2] > 0 and el.rect[3] > 0
        ]
        prev_tab = next((el for el in tabs if getattr(el, "selected", False)), None)
        if prev_tab is not None:
            prev_selected_name = prev_tab.name or ""
        matched = _match_uia_tab(tabs, target)
        if matched is None:
            return outcome.failed(
                "browser_control",
                f"the active {browser_name} tab is {before_title!r}, and no open tab matches {target!r}",
                active_title=before_title,
            )
        tx, ty = matched.center
        if player and hasattr(player, "show_action_spot"):
            player.show_action_spot(tx, ty, f"Close: {target[:18]}")
        pyautogui.moveTo(tx, ty, duration=0.12)
        pyautogui.click(tx, ty)
        time.sleep(0.16)
        before_title = matched.name or before_title
        switched_to_close = True

    pyautogui.hotkey(mod, "w")
    time.sleep(0.28)

    after_fronts = screenview.front_windows(limit=12)
    after_same = next((w for w in after_fronts if w[0] == pid), None)
    if after_same is None:
        return outcome.done("browser_control", action="close_tab", browser=browser_name,
                            closed=before_title, window_closed=True, verified=True)
    after_title = after_same[2]

    # Restore user's previously active tab if we switched solely to close a background tab.
    if switched_to_close and prev_selected_name and prev_selected_name.lower() not in after_title.lower():
        try:
            view_after = screenview.look(budget_s=0.7, allow_ocr=False)
            tabs_after = [
                el for el in getattr(view_after, "elements", [])
                if el.role == screenview.ROLE_TAB and el.rect[2] > 0
            ]
            restore_tab = next((el for el in tabs_after if (el.name or "") == prev_selected_name), None)
            if restore_tab is not None:
                rx, ry = restore_tab.center
                pyautogui.click(rx, ry)
                time.sleep(0.12)
                after_title = prev_selected_name
        except Exception:
            pass

    if after_title != before_title and (not target_lc or target_lc not in after_title.lower()):
        return outcome.done("browser_control", action="close_tab", browser=browser_name,
                            closed=before_title, current_title=after_title, verified=True)
    return outcome.failed(
        "browser_control",
        f"sent Ctrl+W to {browser_name}, but {after_title!r} is still open — "
        "try computer_control action='screen_click' to click its tab close button directly",
        active_title=after_title,
    )


def _close_other_native_tabs(browser_name: str, keep: str = "") -> str:
    """Keep 1 browser tab (matching `keep` if given) and close all other tabs."""
    try:
        from core import screenact, screenview
        import pyautogui
    except Exception as exc:
        return outcome.failed("browser_control", f"Cannot inspect native tabs: {exc}")

    candidates = _find_browser_windows(browser_name)
    if not candidates:
        return outcome.failed("browser_control", f"no open {browser_name} window was found")

    keep_lc = (keep or "").strip().lower()
    chosen = next((w for w in candidates if keep_lc and keep_lc in w[2].lower()), candidates[0])
    pid, proc, before_title = chosen

    act = screenact.focus_window(pid, proc, before_title)
    if not act.ok:
        return outcome.failed("browser_control", f"could not focus {browser_name} window")

    time.sleep(0.15)
    mod = "command" if _OS == "Darwin" else "ctrl"

    def _tabs(view) -> list:
        return [
            el for el in getattr(view, "elements", [])
            if el.role == screenview.ROLE_TAB and el.rect[2] > 0 and el.rect[3] > 0
        ]

    view = screenview.look(budget_s=1.4, allow_ocr=False)
    tabs = _tabs(view)

    if not tabs:
        return outcome.failed(
            "browser_control",
            f"tab list controls are not exposed for {browser_name}; use screen_click on tabs directly",
            active_title=view.title or before_title,
        )

    keep_tab = None
    if keep_lc:
        matching = [t for t in tabs if keep_lc in (t.name or "").lower()]
        if not matching:
            return outcome.failed(
                "browser_control",
                f"no open tab matching {keep!r} found among {len(tabs)} tabs",
                tabs=", ".join((t.name or "")[:40] for t in tabs[:6]),
            )
        keep_tab = next((t for t in matching if getattr(t, "selected", False)), matching[0])
    else:
        keep_tab = next((t for t in tabs if getattr(t, "selected", False)), tabs[0])

    if len(tabs) == 1:
        return outcome.done(
            "browser_control",
            action="close_other_tabs",
            browser=browser_name,
            kept=keep_tab.name or before_title,
            closed_count=0,
            remaining_tabs=1,
            verified=True,
        )

    # First preference: browser tab context menu "Close other tabs" closes all others atomically.
    kx, ky = keep_tab.center
    pyautogui.click(kx, ky, button="right")
    time.sleep(0.22)
    menu_view = screenview.look(budget_s=0.7, allow_ocr=False)
    ctx_close_others = next(
        (
            el for el in getattr(menu_view, "elements", [])
            if el.role == screenview.ROLE_MENUITEM
            and "close" in (el.name or "").lower()
            and "other" in (el.name or "").lower()
        ),
        None,
    )
    if ctx_close_others is not None:
        mx, my = ctx_close_others.center
        pyautogui.click(mx, my, button="left")
        time.sleep(0.25)
        after_view = screenview.look(budget_s=1.0, allow_ocr=False)
        after_tabs = _tabs(after_view)
        if len(after_tabs) <= 1 or len(after_tabs) < len(tabs):
            return outcome.done(
                "browser_control",
                action="close_other_tabs",
                browser=browser_name,
                kept=keep_tab.name or after_view.title,
                closed_count=max(0, len(tabs) - len(after_tabs)),
                remaining_tabs=len(after_tabs),
                verified=True,
            )

    # Dismiss open context menu cleanly before iterative closing fallback.
    pyautogui.press("escape")
    time.sleep(0.1)

    # Iterative fallback: close one non-kept tab at a time, re-reading live tab positions
    # so tab-strip resizing never causes a stale coordinate or closes the kept tab.
    closed = 0
    keep_idx = tabs.index(keep_tab)
    for _ in range(len(tabs) + 2):
        cur_view = screenview.look(budget_s=0.9, allow_ocr=False)
        cur_tabs = _tabs(cur_view)
        if len(cur_tabs) <= 1:
            break
        if keep_lc:
            matching = [i for i, t in enumerate(cur_tabs) if keep_lc in (t.name or "").lower()]
            target_keep_i = matching[0] if matching else 0
        else:
            target_keep_i = min(keep_idx, len(cur_tabs) - 1)
        # Prefer closing tabs to the right first, then to the left.
        victim = next((t for i, t in reversed(list(enumerate(cur_tabs))) if i != target_keep_i), None)
        if victim is None:
            break
        vx, vy = victim.center
        pyautogui.click(vx, vy, button="left")
        time.sleep(0.06)
        pyautogui.hotkey(mod, "w")
        closed += 1
        if cur_tabs.index(victim) < target_keep_i:
            keep_idx = max(0, target_keep_i - 1)
        time.sleep(0.18)

    final_view = screenview.look(budget_s=0.9, allow_ocr=False)
    final_tabs = _tabs(final_view)
    kept_name = (final_tabs[0].name if final_tabs else None) or keep_tab.name or final_view.title
    if len(final_tabs) <= 1:
        return outcome.done(
            "browser_control",
            action="close_other_tabs",
            browser=browser_name,
            kept=kept_name,
            closed_count=closed,
            remaining_tabs=len(final_tabs),
            verified=True,
        )
    if closed > 0:
        return outcome.unverified(
            "browser_control",
            f"Closed {closed} tab(s) in {browser_name}, but {len(final_tabs)} tabs remain open.",
            action="close_other_tabs",
            browser=browser_name,
            kept=kept_name,
            closed_count=closed,
            remaining_tabs=len(final_tabs),
        )
    return outcome.failed(
        "browser_control",
        f"could not reduce tabs in {browser_name}; {len(final_tabs)} tabs still open",
        remaining_tabs=len(final_tabs),
    )


def browser_control(
    parameters:    dict = None,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    params  = parameters or {}
    action  = params.get("action", "").lower().strip()
    raw_browser = params.get("browser", "").lower().strip() or None
    if not raw_browser and action == "switch":
        raw_browser = params.get("target", "").lower().strip()
        if not raw_browser:
            return "Please specify a browser."
    browser, blocked = _enforce_allowed_browser(raw_browser or _registry._active_browser)
    if blocked:
        _log(player, blocked)
        return blocked
    result  = _unknown_action(action)

    if action == "switch":
        target = browser or params.get("target", "").lower().strip()
        result = _registry.switch(target) if target else "Please specify a browser."
        _log(player, result)
        return result

    if action == "list_browsers":
        result = _registry.list_sessions()
        _log(player, result)
        return result

    if action in ("close", "close_all") and not _registry.has(browser if action == "close" else None):
        # "Close my browser windows" reached this tool, which only ever closes
        # windows it opened itself - and there are none. Answering "All
        # browsers closed: none" left the user's browser open and the model
        # believing it was done (bench 2026-11-03, half the runs). Said
        # plainly, with the call that does it: the model makes it next.
        name = browser or _registry._active_browser or _detect_default_browser()
        result = outcome.failed(
            "browser_control",
            "this tool closes only windows it opened itself, and it has none open. "
            f"To close the user's own browser, call computer_control with "
            f"action='close_app' and app_name='{name}' now",
            browser=name)
        _log(player, result)
        return result

    if action == "close_all":
        result = _registry.close_all()
        _log(player, result)
        return result

    if action == "close":
        target = browser or _registry._active_browser
        result = _registry.close_one(target) if target else "No browser specified."
        _log(player, result)
        return result

    if action == "close_other_tabs":
        keep_hint = (
            params.get("keep") or params.get("url") or params.get("query")
            or params.get("description") or params.get("text") or ""
        ).strip()
        if _registry.has(browser):
            sess = _registry.get(browser)
            try:
                result = sess.run(sess.close_other_tabs(keep=keep_hint))
            except concurrent.futures.TimeoutError:
                result = outcome.failed("browser_control", "Browser action 'close_other_tabs' timed out (60s).")
            except Exception as e:
                result = outcome.failed("browser_control", f"Browser error (close_other_tabs): {e}")
        else:
            result = _close_other_native_tabs(browser or _detect_default_browser(), keep=keep_hint)
        _log(player, result)
        return result

    if action == "switch_tab":
        tab_hint = (
            params.get("target") or params.get("keep") or params.get("url")
            or params.get("query") or params.get("description") or params.get("text") or ""
        ).strip()
        if _registry.has(browser):
            sess = _registry.get(browser)
            try:
                result = sess.run(sess.switch_tab(target=tab_hint))
            except concurrent.futures.TimeoutError:
                result = outcome.failed("browser_control", "Browser action 'switch_tab' timed out (60s).")
            except Exception as e:
                result = outcome.failed("browser_control", f"Browser error (switch_tab): {e}")
        else:
            result = _switch_native_tab(browser or _detect_default_browser(), target=tab_hint, player=player)
        _log(player, result)
        return result

    if action == "close_tab":
        if _registry.has(browser):
            sess = _registry.get(browser)
            try:
                result = sess.run(sess.close_tab())
            except concurrent.futures.TimeoutError:
                result = outcome.failed("browser_control", "Browser action 'close_tab' timed out (60s).")
            except Exception as e:
                result = outcome.failed("browser_control", f"Browser error (close_tab): {e}")
        else:
            target_hint = (params.get("target") or params.get("url") or params.get("query") or params.get("description") or "").strip()
            result = _close_native_tab(browser or _detect_default_browser(), target=target_hint, player=player)
        _log(player, result)
        return result

    # ── Navigation is ALWAYS native ──────────────────────────────────────────
    # go_to / search / new_tab open the site in the user's own browser —
    # their own profile, logged-in accounts and start page; exactly as if the
    # user had opened it themselves. A controlled window with about:blank never
    # opens here. The only exception: if an automation flow is already running,
    # navigation continues in that window (so multi-step tasks aren't split).
    if action in ("go_to", "search", "new_tab"):
        if _registry.has(browser):
            sess = _registry.get(browser)
            try:
                if action == "search":
                    result = sess.run(sess.search(params.get("query", ""),
                                                  params.get("engine", "google")))
                elif action == "new_tab":
                    result = sess.run(sess.new_tab(params.get("url", "")))
                else:
                    result = sess.run(sess.go_to(params.get("url", "")))
            except concurrent.futures.TimeoutError:
                result = f"Browser action '{action}' timed out (60s)."
            except Exception as e:
                result = f"Browser error ({action}): {e}"
            _log(player, result)
            return result

        if action == "search":
            base    = _SEARCH_ENGINES.get(params.get("engine", "google").lower(),
                                          _SEARCH_ENGINES["google"])
            nav_url = base + params.get("query", "").replace(" ", "+")
        else:
            nav_url = params.get("url", "").strip()

        result = _open_native(nav_url, browser)
        # Remembered unless it outright FAILED. `unverified` is now the normal
        # answer for a native open - the browser does not report back - and
        # treating that as a problem would stop the automation session ever
        # resuming the page the user is actually looking at.
        if nav_url and not result.startswith(f"status={outcome.FAILED} "):
            _registry.note_native_url(_normalize_url(nav_url))
        _log(player, result)
        return result

    # ── Interactive actions (click/type/read…) ───────────────────────────────
    # These require a physically controllable browser; the automation window
    # only opens here, and as soon as it opens it goes to the user's last
    # navigated page — it doesn't sit on a blank page.
    try:
        sess = _registry.get(browser)
    except Exception as e:
        result = f"Could not start browser session: {e}"
        _log(player, result)
        return result

    try:
        last = _registry.pop_native_url()
        if last:
            try:
                sess.run(sess.go_to(last))
            except Exception as e:
                print(f"[Browser] Could not resume last page ({last}): {e}")

        if action == "click":
            result = sess.run(sess.click(params.get("selector"), params.get("text")))
        elif action == "type":
            result = sess.run(sess.type_text(
                params.get("selector"), params.get("text", ""), params.get("clear_first", True)))
        elif action == "scroll":
            result = sess.run(sess.scroll(params.get("direction", "down"), int(params.get("amount", 500))))
        elif action == "fill_form":
            result = sess.run(sess.fill_form(params.get("fields", {})))
        elif action == "smart_click":
            result = sess.run(sess.smart_click(params.get("description", "")))
        elif action == "smart_type":
            result = sess.run(sess.smart_type(params.get("description", ""), params.get("text", "")))
        elif action == "get_text":
            result = sess.run(sess.get_text())
        elif action == "get_url":
            result = sess.run(sess.get_url())
        elif action == "press":
            result = sess.run(sess.press(params.get("key", "Enter")))
        elif action == "close_tab":
            result = sess.run(sess.close_tab())
        elif action == "screenshot":
            result = sess.run(sess.screenshot(params.get("path")))
        elif action == "back":
            result = sess.run(sess.back())
        elif action == "forward":
            result = sess.run(sess.forward())
        elif action == "reload":
            result = sess.run(sess.reload())
        else:
            result = _unknown_action(action)

    except concurrent.futures.TimeoutError:
        result = f"Browser action '{action}' timed out (60s)."
    except Exception as e:
        result = f"Browser error ({action}): {e}"

    _log(player, result)
    return result


def _log(player, text: str):
    # ONE line, once. This printed the same string twice whenever a player was
    # attached - which is always, in the real app - and the second copy read in
    # the terminal like a second navigation. "Opened in operagx: <url>" twice in
    # a row looks exactly like the browser being opened twice, and time was
    # spent looking for a double-open that had never happened.
    print(f"[Browser] {str(text)[:80]}")


# ── Tool declaration (auto-discovered by core/action_loader.py) ──────────────
TOOL = {
    "name": "browser_control",
    "description": (
        "Controls the selected web browser and everything INSIDE a web page: open an "
        "address, search, click, type, scroll, read the page, manage tabs, go "
        "back and forward. Pass the requested browser. "
        "NEVER use go_to or new_tab to select an item, link, bookmark, button, or "
        "menu entry ALREADY visible on screen (in any popup, modal, sidebar, list, "
        "menu, or page) — use computer_control action='screen_click' or screen_agent "
        "to click it on screen instead. "
        "Anything happening on a website is this tool - it "
        "reads the page itself, which nothing else in the assistant can do. "
        "NOT FOR PLAYING A VIDEO OR SONG - on YouTube too: "
        "that is video_player (where='browser' for browser playback); "
        "it finds the video itself instead of leaving a page of "
        "results. 'close' and 'close_all' close only windows THIS tool opened; "
        "to close the user's own browser or its windows, use computer_control "
        "action='close_app'. "
        "THIS TOOL OPENS THE BROWSER ITSELF. Never call open_app for the "
        "browser first - doing both launches it twice, the second copy on a "
        "different profile with none of the user's sign-ins. 'Open Ego Lite and "
        "go to YouTube' is ONE call to this tool. "
        "NEVER INVENT AN ADDRESS. Only pass a url you actually know. Anything "
        "belonging to the user personally - their own channel, profile, "
        "account page, inbox or playlist - has an address you do NOT know, and "
        "guessing a path produces an error page that looks like a working one. "
        "When the exact address is not known: open the site's own address "
        "(youtube.com, instagram.com) and get to the rest with smart_click on "
        "what the page shows, or use action='search', or ask the user. A "
        "guessed path is never acceptable. "
        "TO CLICK OR TYPE ON A PAGE, PREFER action='smart_click' or "
        "action='smart_type' with a 'description' of what the thing SAYS on "
        "screen - the visible label, in the page's own language. They search "
        "the page by role, label, placeholder and text and find it. Plain "
        "'click' with a 'selector' needs a CSS selector that is exactly right "
        "for that site's markup, which is not something to guess at; use it "
        "only when the selector is known. "
        "For the user's existing browser window use screen_agent read and "
        "screen_agent click with the exact accessible label. "
        "Read the status it returns. 'done' means it was confirmed - for an "
        "open, the url reported back is the page's OWN address, so if it "
        "differs from what was asked for the site redirected and the user "
        "should be told. 'unverified' means the address was handed to a browser "
        "that does not report back: whether the page loaded, redirected or does "
        "not exist is unknown, so say it was opened but NOT confirmed and never "
        "that the page is up. 'failed' means nothing happened."
    ),
    "brief": (
        "Controls the web browser: open a URL, navigate, click, read the page."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "go_to | search | click | type | scroll | fill_form | smart_click | smart_type | get_text | get_url | press | new_tab | switch_tab | close_tab | close_other_tabs | screenshot | back | forward | reload | switch | list_browsers | close | close_all"
            },
            "keep": {
                "type": "STRING",
                "description": "For close_other_tabs/switch_tab: title/URL keyword of the tab (e.g. 'youtube')"
            },
            "target": {
                "type": "STRING",
                "description": "For switch_tab/close_tab/switch: tab title/URL keyword, 1-based tab number, or target browser"
            },
            "browser": {
                "type": "STRING",
                "description": "Requested browser, e.g. chrome, edge, firefox or ego lite (default)."
            },
            "url": {
                "type": "STRING",
                "description": "URL for go_to / new_tab action"
            },
            "query": {
                "type": "STRING",
                "description": "Search query for search action"
            },
            "engine": {
                "type": "STRING",
                "description": "Search engine: google | bing | duckduckgo | yandex (default: google)"
            },
            "selector": {
                "type": "STRING",
                "description": "CSS selector for click/type"
            },
            "text": {
                "type": "STRING",
                "description": "Text to click or type"
            },
            "description": {
                "type": "STRING",
                "description": "Element description for smart_click/smart_type"
            },
            "direction": {
                "type": "STRING",
                "description": "up | down for scroll"
            },
            "amount": {
                "type": "INTEGER",
                "description": "Scroll amount in pixels (default: 500)"
            },
            "key": {
                "type": "STRING",
                "description": "Key name for press action (e.g. Enter, Escape, F5)"
            },
            "path": {
                "type": "STRING",
                "description": "Save path for screenshot"
            },
            "incognito": {
                "type": "BOOLEAN",
                "description": "Open in private/incognito mode"
            },
            "clear_first": {
                "type": "BOOLEAN",
                "description": "Clear field before typing (default: true)"
            }
        },
        "required": [
            "action"
        ]
    },
    "handler": browser_control,
}
