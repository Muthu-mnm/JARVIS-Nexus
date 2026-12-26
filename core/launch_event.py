"""Signal the running GUI before importing Qt, audio or model libraries."""
import ctypes
from ctypes import wintypes
from pathlib import Path
import zlib

_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel.CreateEventW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR)
_kernel.CreateEventW.restype = wintypes.HANDLE
_kernel.SetEvent.argtypes = (_kernel.CreateEventW.restype,)
_kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
_kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
_handle = None


def notify_existing():
    global _handle
    key = zlib.crc32(str(Path(__file__).resolve()).lower().encode())
    ctypes.set_last_error(0)
    handle = _kernel.CreateEventW(None, False, False, f"Local\\JarvisLaunch_{key}")
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        try:
            return bool(_kernel.SetEvent(handle))
        finally:
            _kernel.CloseHandle(handle)
    _handle = handle  # Owned by the process until it exits.
    return False


def requested():
    return bool(_handle and _kernel.WaitForSingleObject(_handle, 0) == 0)


def release():
    """Close our single-instance launch event handle before hot-relaunch."""
    global _handle
    if _handle:
        try:
            _kernel.CloseHandle(_handle)
        except Exception:
            pass
        _handle = None
