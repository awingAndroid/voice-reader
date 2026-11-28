"""Windows-safe Win32 clipboard, hotkeys, floating window & MCI audio helpers (pure stdlib ctypes)."""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
import uuid
from ctypes import wintypes
from pathlib import Path
from typing import Any, Callable

IS_WINDOWS = os.name == "nt"
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259

VK_CONTROL = 0x11
VK_MENU = 0x12
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_SPACE = 0x20
VK_LEFT = 0x25
VK_UP = 0x26
VK_RIGHT = 0x27
VK_DOWN = 0x28
KEYEVENTF_KEYUP = 0x0002
INPUT_KEYBOARD = 1

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
ERROR_ALREADY_EXISTS = 183

if IS_WINDOWS:
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _winmm = ctypes.WinDLL("winmm", use_last_error=True)

    _ULONG_PTR = ctypes.c_size_t
    _LONG_PTR = ctypes.c_ssize_t

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", _ULONG_PTR),
        ]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", _ULONG_PTR),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [
            ("mi", MOUSEINPUT),
            ("ki", KEYBDINPUT),
            ("hi", HARDWAREINPUT),
        ]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("_u",)
        _fields_ = [
            ("type", wintypes.DWORD),
            ("_u", _INPUT_UNION),
        ]

    _user32.GetClipboardSequenceNumber.argtypes = []
    _user32.GetClipboardSequenceNumber.restype = wintypes.DWORD

    _user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    _user32.IsClipboardFormatAvailable.restype = wintypes.BOOL

    _user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    _user32.OpenClipboard.restype = wintypes.BOOL

    _user32.CloseClipboard.argtypes = []
    _user32.CloseClipboard.restype = wintypes.BOOL

    _user32.EmptyClipboard.argtypes = []
    _user32.EmptyClipboard.restype = wintypes.BOOL

    _user32.GetClipboardData.argtypes = [wintypes.UINT]
    _user32.GetClipboardData.restype = ctypes.c_void_p

    _user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    _user32.SetClipboardData.restype = ctypes.c_void_p

    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _user32.GetAsyncKeyState.restype = ctypes.c_short

    _user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    _user32.SendInput.restype = wintypes.UINT

    if hasattr(_user32, "GetWindowLongPtrW"):
        _user32.GetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        _user32.GetWindowLongPtrW.restype = _LONG_PTR
        _user32.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, _LONG_PTR]
        _user32.SetWindowLongPtrW.restype = _LONG_PTR
    else:
        _user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        _user32.GetWindowLongW.restype = wintypes.LONG
        _user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.LONG]
        _user32.SetWindowLongW.restype = wintypes.LONG

    _user32.SetWindowPos.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    _user32.SetWindowPos.restype = wintypes.BOOL

    _user32.RegisterHotKey.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    _user32.RegisterHotKey.restype = wintypes.BOOL

    _user32.UnregisterHotKey.argtypes = [ctypes.c_void_p, ctypes.c_int]
    _user32.UnregisterHotKey.restype = wintypes.BOOL

    _kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    _kernel32.GlobalAlloc.restype = ctypes.c_void_p

    _kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    _kernel32.GlobalFree.restype = ctypes.c_void_p

    _kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    _kernel32.GlobalLock.restype = ctypes.c_void_p

    _kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    _kernel32.GlobalUnlock.restype = wintypes.BOOL

    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = ctypes.c_void_p

    _kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
    _kernel32.GetExitCodeProcess.restype = wintypes.BOOL

    _kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    _kernel32.CloseHandle.restype = wintypes.BOOL

    _kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    _kernel32.CreateMutexW.restype = ctypes.c_void_p

    _winmm.mciSendStringW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.UINT, ctypes.c_void_p]
    _winmm.mciSendStringW.restype = wintypes.UINT


def get_clipboard_sequence() -> int:
    if not IS_WINDOWS:
        return 0
    try:
        return int(_user32.GetClipboardSequenceNumber())
    except Exception:
        return 0


def read_clipboard_text() -> str:
    if not IS_WINDOWS:
        return ""
    if not _user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
        return ""
    opened = False
    for _ in range(4):
        if _user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.025)
    if not opened:
        return ""
    try:
        handle = _user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        ptr = _kernel32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr) or ""
        finally:
            _kernel32.GlobalUnlock(handle)
    finally:
        _user32.CloseClipboard()


def write_clipboard_text(text: str) -> bool:
    if not IS_WINDOWS:
        return False
    encoded = (text + "\0").encode("utf-16-le")
    hmem = _kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
    if not hmem:
        return False
    ptr = _kernel32.GlobalLock(hmem)
    if not ptr:
        _kernel32.GlobalFree(hmem)
        return False
    try:
        ctypes.memmove(ptr, encoded, len(encoded))
    finally:
        _kernel32.GlobalUnlock(hmem)

    opened = False
    for _ in range(4):
        if _user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.025)
    if not opened:
        _kernel32.GlobalFree(hmem)
        return False
    try:
        _user32.EmptyClipboard()
        res = _user32.SetClipboardData(CF_UNICODETEXT, hmem)
        if not res:
            _kernel32.GlobalFree(hmem)
            return False
        return True
    finally:
        _user32.CloseClipboard()


def wait_alt_released(timeout_sec: float = 0.6) -> None:
    if not IS_WINDOWS:
        return
    deadline = time.monotonic() + max(0.05, timeout_sec)
    while time.monotonic() < deadline:
        alt_down = (
            (_user32.GetAsyncKeyState(VK_MENU) & 0x8000)
            or (_user32.GetAsyncKeyState(VK_LMENU) & 0x8000)
            or (_user32.GetAsyncKeyState(VK_RMENU) & 0x8000)
        )
        if not alt_down:
            return
        time.sleep(0.015)


def send_ctrl_c() -> None:
    if not IS_WINDOWS:
        return
    events = (INPUT * 4)()
    keys = [
        (VK_CONTROL, 0),
        (0x43, 0),  # 'C'
        (0x43, KEYEVENTF_KEYUP),
        (VK_CONTROL, KEYEVENTF_KEYUP),
    ]
    for idx, (vk, flags) in enumerate(keys):
        events[idx].type = INPUT_KEYBOARD
        events[idx].ki = KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0)
    _user32.SendInput(4, events, ctypes.sizeof(INPUT))


def capture_selected_text(timeout_sec: float = 0.35) -> str:
    if not IS_WINDOWS:
        return ""
    wait_alt_released()
    prev_text = read_clipboard_text()
    seq_before = get_clipboard_sequence()
    send_ctrl_c()

    deadline = time.monotonic() + max(0.08, timeout_sec)
    changed = False
    while time.monotonic() < deadline:
        if get_clipboard_sequence() != seq_before:
            changed = True
            break
        time.sleep(0.02)

    if not changed:
        return ""

    time.sleep(0.03)
    selected = read_clipboard_text().strip()
    if prev_text and prev_text != selected:
        write_clipboard_text(prev_text)
    return selected


_KEY_VK_MAP: dict[str, int] = {
    "LEFT": VK_LEFT,
    "UP": VK_UP,
    "RIGHT": VK_RIGHT,
    "DOWN": VK_DOWN,
    "SPACE": VK_SPACE,
    **{chr(c): c for c in range(ord("A"), ord("Z") + 1)},
    **{str(d): ord("0") + d for d in range(10)},
    **{f"F{n}": 0x70 + n - 1 for n in range(1, 13)},
}


def parse_hotkey_spec(spec: str) -> tuple[int, int] | None:
    raw = str(spec or "").strip()
    if not raw:
        return None
    parts = [p.strip() for p in raw.split("+") if p.strip()]
    if not parts:
        return None
    mods = MOD_NOREPEAT
    vk: int | None = None
    for part in parts:
        upper = part.upper()
        if upper in ("ALT", "LALT", "RALT"):
            mods |= MOD_ALT
        elif upper in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif upper == "SHIFT":
            mods |= MOD_SHIFT
        elif upper in ("WIN", "SUPER"):
            mods |= MOD_WIN
        elif upper in _KEY_VK_MAP:
            vk = _KEY_VK_MAP[upper]
        else:
            return None
    if vk is None:
        return None
    return mods, vk


def apply_floating_window_styles(hwnd: int) -> None:
    if not IS_WINDOWS or not hwnd:
        return
    if hasattr(_user32, "GetWindowLongPtrW"):
        style = int(_user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE))
        _user32.SetWindowLongPtrW(
            hwnd, GWL_EXSTYLE, style | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST
        )
    else:
        style = int(_user32.GetWindowLongW(hwnd, GWL_EXSTYLE))
        _user32.SetWindowLongW(
            hwnd, GWL_EXSTYLE, style | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST
        )
    _user32.SetWindowPos(
        hwnd,
        ctypes.c_void_p(-1),  # HWND_TOPMOST
        0,
        0,
        0,
        0,
        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
    )


def acquire_single_instance_mutex(name: str) -> int | None:
    if not IS_WINDOWS:
        return 1
    handle = _kernel32.CreateMutexW(None, False, name)
    if not handle:
        return None
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        _kernel32.CloseHandle(handle)
        return None
    return int(handle)


def _mci_query(cmd: str) -> tuple[int, str]:
    buf = ctypes.create_unicode_buffer(256)
    err = int(_winmm.mciSendStringW(cmd, buf, 255, None))
    return err, buf.value


def _mci(cmd: str) -> int:
    err, _ = _mci_query(cmd)
    return err


def _calc_mci_volume(ctrl: dict[str, Any]) -> int:
    if ctrl.get("muted"):
        return 0
    vol = float(ctrl.get("volume", 1.0) if ctrl.get("volume") is not None else 1.0)
    vol = max(0.0, min(1.0, vol))
    if vol <= 0.0:
        return 0
    return max(1, int(round((vol ** 1.8) * 1000)))


def play_audio_file_controlled(
    audio_path: Path,
    control_reader: Callable[[], dict[str, Any]],
    initial_stop_epoch: int = 0,
) -> bool:
    """Play an MP3 or WAV file via Windows MCI with live volume, pause, and stop support.

    Returns True if playback completed normally, False if interrupted by stop_epoch.
    """
    if not IS_WINDOWS:
        raise RuntimeError("后台音频播放仅支持 Windows。")
    abs_path = str(Path(audio_path).resolve()).replace('"', "")
    alias = f"agyvr_{os.getpid()}_{uuid.uuid4().hex[:8]}"
    err = _mci(f'open "{abs_path}" type mpegvideo alias {alias}')
    if err != 0:
        raise RuntimeError(f"MCI open failed (code={err})")
    try:
        ctrl = control_reader() or {}
        if int(ctrl.get("stop_epoch", 0) or 0) > initial_stop_epoch:
            return False

        last_vol = _calc_mci_volume(ctrl)
        _mci(f"setaudio {alias} volume to {last_vol}")

        paused = bool(ctrl.get("paused", False))
        play_err = _mci(f"play {alias}")
        if play_err != 0:
            raise RuntimeError(f"MCI play failed (code={play_err})")
        if paused:
            _mci(f"pause {alias}")

        while True:
            time.sleep(0.06)
            ctrl = control_reader() or {}
            if int(ctrl.get("stop_epoch", 0) or 0) > initial_stop_epoch:
                return False

            vol = _calc_mci_volume(ctrl)
            if vol != last_vol:
                _mci(f"setaudio {alias} volume to {vol}")
                last_vol = vol

            want_paused = bool(ctrl.get("paused", False))
            if want_paused and not paused:
                _mci(f"pause {alias}")
                paused = True
            elif not want_paused and paused:
                _mci(f"resume {alias}")
                paused = False

            if not paused:
                q_err, mode = _mci_query(f"status {alias} mode")
                if q_err != 0 or mode.strip().lower() not in ("playing", "seeking"):
                    return True
    finally:
        _mci(f"close {alias}")


def play_audio_file_blocking(audio_path: Path) -> None:
    play_audio_file_controlled(audio_path, lambda: {}, 0)


def pid_is_running(pid: int) -> bool:
    if not IS_WINDOWS or pid <= 0:
        return False
    handle = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return False
    try:
        code = wintypes.DWORD(0)
        if not _kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return int(code.value) == STILL_ACTIVE
    finally:
        _kernel32.CloseHandle(handle)


def _is_pid_file_running(pid_file: Path) -> bool:
    if not pid_file.is_file():
        return False
    try:
        pid = int(pid_file.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    if pid_is_running(pid):
        return True
    try:
        pid_file.unlink()
    except OSError:
        pass
    return False


def _stop_pid_file(pid_file: Path) -> bool:
    if not pid_file.is_file():
        return False
    stopped = False
    try:
        pid = int(pid_file.read_text(encoding="utf-8").strip())
        if pid_is_running(pid):
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                creationflags=flags,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
            stopped = True
    except Exception:
        pass
    try:
        if pid_file.exists():
            pid_file.unlink()
    except OSError:
        pass
    return stopped


def is_background_player_running(data_dir: Path) -> bool:
    return _is_pid_file_running(Path(data_dir) / "bg_player.pid")


def stop_background_player(data_dir: Path) -> bool:
    return _stop_pid_file(Path(data_dir) / "bg_player.pid")


def get_pythonw_executable() -> str:
    exe = Path(sys.executable)
    pw = exe.with_name("pythonw.exe")
    return str(pw) if pw.is_file() else str(exe)


def is_floating_bar_running(data_dir: Path) -> bool:
    return _is_pid_file_running(Path(data_dir) / "floating_bar.pid")


def stop_floating_bar(data_dir: Path) -> bool:
    return _stop_pid_file(Path(data_dir) / "floating_bar.pid")


def launch_floating_bar(plugin_root: Path, data_dir: Path) -> bool:
    data_dir = Path(data_dir)
    if is_floating_bar_running(data_dir):
        return False
    script = Path(plugin_root) / "floating_bar.py"
    if not script.is_file():
        return False
    flags = (
        getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        | getattr(subprocess, "DETACHED_PROCESS", 0)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    )
    subprocess.Popen(
        [get_pythonw_executable(), "-X", "utf8", str(script), "--data-dir", str(data_dir)],
        cwd=str(plugin_root),
        creationflags=flags,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )
    return True
