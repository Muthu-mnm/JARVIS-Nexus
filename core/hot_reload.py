"""Automatic live code watcher and seamless relaunch helper for JARVIS.

Monitors Python source files (and core/prompt.txt) across the project root and
runtime packages using stdlib directory scanning. When valid edits settle after
a short debounce window, invokes `on_reload` so JARVIS cleanly tears down and
re-launches itself without requiring the user to quit manually.
"""
from __future__ import annotations

import ast
import os
import platform
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Iterable, Optional

_ROOT_FILES = ("main.py", "ui.py")
_WATCH_DIRS = ("actions", "core", "gui", "memory", "plugins", "providers")
_SKIP_DIRS = {"__pycache__", ".git", ".venv", ".pytest_cache", "logs", "data"}
_WATCH_EXTS = {".py", ".qss"}
_EXTRA_FILES = {"core/prompt.txt"}


def wait_for_parent_exit(pid: int, timeout: float = 3.0) -> None:
    """Wait briefly until the previous JARVIS process exits before acquiring devices."""
    if pid <= 0:
        return
    deadline = time.monotonic() + timeout
    if platform.system() == "Windows":
        try:
            import ctypes
            from ctypes import wintypes

            SYNCHRONIZE = 0x00100000
            WAIT_OBJECT_0 = 0
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
            kernel.OpenProcess.restype = wintypes.HANDLE
            kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
            kernel.CloseHandle.argtypes = (wintypes.HANDLE,)

            handle = kernel.OpenProcess(SYNCHRONIZE, False, int(pid))
            if handle:
                try:
                    ms = max(1, int(timeout * 1000))
                    kernel.WaitForSingleObject(handle, ms)
                finally:
                    kernel.CloseHandle(handle)
                return
        except Exception:
            pass
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except OSError:
            return
        time.sleep(0.03)


def consume_after_pid_arg(argv: list[str] | None = None) -> Optional[int]:
    """Extract and remove `--after-pid <pid>` from argv if present."""
    args = sys.argv if argv is None else argv
    if "--after-pid" not in args:
        return None
    idx = args.index("--after-pid")
    pid: Optional[int] = None
    if idx + 1 < len(args):
        try:
            pid = int(args[idx + 1])
        except ValueError:
            pid = None
        del args[idx : idx + 2]
    else:
        del args[idx : idx + 1]
    return pid


def spawn_relaunch(
    root: Path,
    extra_env: Optional[dict[str, str]] = None,
    after_pid: Optional[int] = None,
) -> subprocess.Popen:
    """Launch a fresh JARVIS instance detached from this dying process."""
    script = root / "main.py"
    cmd = [sys.executable, str(script)]
    if after_pid:
        cmd.extend(["--after-pid", str(int(after_pid))])

    env = os.environ.copy()
    env["JARVIS_HOT_RELOAD"] = "1"
    if extra_env:
        env.update(extra_env)

    kwargs: dict = {
        "cwd": str(root),
        "env": env,
        "close_fds": True,
    }
    if platform.system() == "Windows":
        kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
    else:
        kwargs["start_new_session"] = True

    popen_cls = getattr(subprocess, "_OrigPopen", None) or subprocess.Popen
    return popen_cls(cmd, **kwargs)


def validate_python_files(paths: Iterable[Path]) -> Optional[str]:
    """Return None when all existing .py files parse cleanly, else an error message."""
    for p in paths:
        if p.suffix != ".py" or not p.is_file():
            continue
        try:
            source = p.read_text(encoding="utf-8")
            ast.parse(source, filename=str(p))
        except SyntaxError as exc:
            return f"{p.name}:{exc.lineno}: {exc.msg}"
        except OSError:
            continue
    return None


class HotReloader:
    """Background daemon polling runtime source files and triggering `on_reload`."""

    def __init__(
        self,
        root: Path,
        on_reload: Callable[[list[str]], None],
        on_error: Optional[Callable[[str], None]] = None,
        poll_interval: float = 0.65,
        debounce_sec: float = 0.85,
    ) -> None:
        self._root = Path(root).resolve()
        self._on_reload = on_reload
        self._on_error = on_error
        self._poll_interval = max(0.2, float(poll_interval))
        self._debounce_sec = max(0.2, float(debounce_sec))
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._baseline: dict[Path, tuple[int, int]] = {}
        self._last_reported_err = ""

    def _is_watched(self, path: Path) -> bool:
        try:
            rel = path.relative_to(self._root).as_posix()
        except ValueError:
            return False
        if rel in _EXTRA_FILES:
            return True
        if path.suffix in _WATCH_EXTS:
            return True
        return False

    def _snapshot(self) -> dict[Path, tuple[int, int]]:
        snap: dict[Path, tuple[int, int]] = {}
        for name in _ROOT_FILES:
            p = self._root / name
            try:
                st = p.stat()
                if p.is_file():
                    snap[p] = (st.st_mtime_ns, st.st_size)
            except OSError:
                pass

        for folder in _WATCH_DIRS:
            base = self._root / folder
            if not base.is_dir():
                continue
            stack = [base]
            while stack:
                cur = stack.pop()
                try:
                    with os.scandir(cur) as it:
                        for entry in it:
                            if entry.name in _SKIP_DIRS or entry.name.startswith("."):
                                continue
                            ep = Path(entry.path)
                            try:
                                if entry.is_dir(follow_symlinks=False):
                                    stack.append(ep)
                                elif entry.is_file(follow_symlinks=False) and self._is_watched(ep):
                                    st = entry.stat(follow_symlinks=False)
                                    snap[ep] = (st.st_mtime_ns, st.st_size)
                            except OSError:
                                pass
                except OSError:
                    pass
        return snap

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._baseline = self._snapshot()
        self._thread = threading.Thread(target=self._loop, name="hot-reloader", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        pending: set[Path] = set()
        pending_since = 0.0

        while not self._stop.wait(self._poll_interval):
            cur = self._snapshot()
            changed = {
                p for p, sig in cur.items()
                if self._baseline.get(p) != sig
            }
            removed = {p for p in self._baseline if p not in cur}
            diff = changed | removed

            if diff:
                self._baseline = cur
                pending.update(diff)
                pending_since = time.monotonic()
                continue

            if not pending:
                continue

            if (time.monotonic() - pending_since) < self._debounce_sec:
                continue

            err = validate_python_files(pending)
            if err:
                if err != self._last_reported_err:
                    self._last_reported_err = err
                    print(f"[HotReload] Waiting for valid syntax ({err})")
                    if self._on_error:
                        try:
                            self._on_error(err)
                        except Exception:
                            pass
                # Re-arm wait until user/agent finishes editing the invalid file.
                pending_since = time.monotonic()
                continue

            self._last_reported_err = ""
            rel_list = []
            for p in sorted(pending):
                try:
                    rel_list.append(p.relative_to(self._root).as_posix())
                except ValueError:
                    rel_list.append(str(p))
            pending.clear()
            self._stop.set()
            try:
                self._on_reload(rel_list)
            except Exception as exc:
                print(f"[HotReload] Reload callback failed: {exc!r}")
            return
