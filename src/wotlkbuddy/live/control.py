"""Bounded, focus-guarded *manual test* of keyboard movement in WoW 3.3.5a.

This is not a navigator and MUST NOT be called from the QuestBot. It performs
one short key pulse following explicit human opt-in and releases the key even
when interrupted. It never injects into the WoW process.
"""
from __future__ import annotations

import ctypes
import ntpath
import os
from ctypes import wintypes
from time import monotonic, sleep as real_sleep
from typing import Callable, Protocol


# Set-1 scan codes used for the ordinary WoW WASD movement keys.
# The user must keep the default WoW movement key bindings for this test.
_MOVEMENT_SCANCODES = {
    'forward': 0x11,      # W
    'backward': 0x1F,     # S
    'turn-left': 0x1E,    # A
    'turn-right': 0x20,   # D
    'strafe-left': 0x10,  # Q, default strafe left
    'strafe-right': 0x12, # E, default strafe right
}

JUMP_SCANCODE = 0x39    # Space

KEYEVENTF_SCANCODE = 0x0008
KEYEVENTF_KEYUP = 0x0002
INPUT_KEYBOARD = 1
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class LiveControlError(RuntimeError):
    """Failed a live-control safety guard or Windows API call."""


class TaskInterrupted(LiveControlError):
    """An action failed; its goal may be retried from fresh observations."""


class MovementInterrupted(TaskInterrupted):
    """A movement attempt failed without authorizing an unsafe movement."""


class TurnInterrupted(MovementInterrupted):
    """Verified steering feedback failed; invalidate calibration."""


class TargetInterrupted(TaskInterrupted):
    """The expected target or its eligibility could not be retained."""


class CombatInterrupted(TaskInterrupted):
    """A bounded combat action failed or needs reassessment."""


class SupplyInterrupted(TaskInterrupted):
    """A resource preparation attempt needs another strategy."""


class KeyboardDriver(Protocol):
    """Testable boundary for Windows focus inspection and keyboard events."""

    def wow_is_foreground(self) -> bool: ...
    def key_down(self, scan_code: int) -> None: ...
    def key_up(self, scan_code: int) -> None: ...


# How long a run waits for the user to click back into WoW before it gives up.
FOCUS_GRACE_SECONDS = 120.0  # The operator (20261227): two minutes, no longer 15 seconds
FOCUS_COUNTDOWN_SECONDS = 15    # say what is left this often, and every second of the last 15
FOCUS_POLL_SECONDS = 0.25


def wait_for_foreground(foreground: Callable[[], bool], *, stop: Callable[[], bool],
                        release: Callable[[], None], restore: Callable[[], None],
                        grace: float = FOCUS_GRACE_SECONDS, log: Callable[[str], None] = lambda _: None,
                        now: Callable[[], float] = monotonic,
                        sleep: Callable[[float], None] = real_sleep,
                        memory: dict | None = None) -> bool:
    """Give the user some time to bring WoW back to the front.

    Held keys are released the moment focus is lost, so nothing keeps
    walking while another window has the keyboard, and no other input is sent
    until WoW is verified in front again. Escape ends the wait at once.
    """
    memory = {} if memory is None else memory
    if foreground():
        memory.pop('expired', None)
        return True
    release()
    if stop():
        return False
    if memory.get('expired'):
        # The grace already ran out and the run is stopping: every later
        # check answers at once instead of waiting (and logging) again.
        return False
    log(f'WoW lost focus; waiting up to {grace:g}s for it to return (Escape stops the run)')
    deadline = now() + grace
    announced = int(grace)
    while now() < deadline:
        sleep(FOCUS_POLL_SECONDS)
        if stop():
            return False
        if foreground():
            log('WoW is back in front; continuing')
            restore()
            return True
        left = int(deadline - now() + .999)
        if 0 < left < announced:
            announced = left
            if left < FOCUS_COUNTDOWN_SECONDS or left % FOCUS_COUNTDOWN_SECONDS == 0:
                log(f'WoW in the background: stopping in {left}s unless it comes back to the front')
    log(f'WoW stayed in the background for {grace:g}s; stopping')
    memory['expired'] = True
    return False


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ('dx', wintypes.LONG), ('dy', wintypes.LONG),
        ('mouseData', wintypes.DWORD), ('dwFlags', wintypes.DWORD),
        ('time', wintypes.DWORD), ('dwExtraInfo', ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ('wVk', wintypes.WORD), ('wScan', wintypes.WORD),
        ('dwFlags', wintypes.DWORD), ('time', wintypes.DWORD),
        ('dwExtraInfo', ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ('uMsg', wintypes.DWORD), ('wParamL', wintypes.WORD),
        ('wParamH', wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [('mi', _MOUSEINPUT), ('ki', _KEYBDINPUT), ('hi', _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [('type', wintypes.DWORD), ('data', _INPUT_UNION)]


class WindowsKeyboard:
    """SendInput with a strict check of the foreground process executable."""

    _escape_latched = False
    # Shared by every instance: several drivers can press keys in one run.
    _held: set[int] = set()
    _focus_memory: dict = {}

    def __init__(self) -> None:
        if os.name != 'nt':
            raise OSError('Live movement testing requires Windows')
        self._user32 = ctypes.WinDLL('user32', use_last_error=True)
        self._kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)

        self._user32.GetForegroundWindow.argtypes = []
        self._user32.GetForegroundWindow.restype = wintypes.HWND
        self._user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self._user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        self._user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
        self._user32.SendInput.restype = wintypes.UINT
        self._user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        self._user32.GetAsyncKeyState.restype = ctypes.c_short

        self._kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self._kernel32.OpenProcess.restype = wintypes.HANDLE
        self._kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
        ]
        self._kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        self._kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        self._kernel32.CloseHandle.restype = wintypes.BOOL

    def wow_is_foreground(self) -> bool:
        """True while WoW is in front, after a short grace period if it is not."""
        from wotlkbuddy.live.console_log import log_console
        return wait_for_foreground(self._wow_in_front_now, stop=self.emergency_stop_requested,
                                   release=self._release_held, restore=self._restore_held,
                                   log=log_console, memory=WindowsKeyboard._focus_memory)

    def _release_held(self) -> None:
        for scan in sorted(WindowsKeyboard._held):
            self._emit(scan, release=True)

    def _restore_held(self) -> None:
        for scan in sorted(WindowsKeyboard._held):
            self._emit(scan, release=False)

    def _wow_in_front_now(self) -> bool:
        hwnd = self._user32.GetForegroundWindow()
        if not hwnd:
            return False
        pid = wintypes.DWORD()
        if not self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)) or pid.value == 0:
            return False
        handle = self._kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not handle:
            # Fail closed if process can't be queried.
            return False
        try:
            path = ctypes.create_unicode_buffer(32768)
            count = wintypes.DWORD(len(path))
            if not self._kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(count)):
                return False
            return ntpath.basename(path.value).casefold() == 'wow.exe'
        finally:
            self._kernel32.CloseHandle(handle)

    def _emit(self, scan_code: int, *, release: bool) -> None:
        flags = KEYEVENTF_SCANCODE | (KEYEVENTF_KEYUP if release else 0)
        record = _INPUT(INPUT_KEYBOARD, _INPUT_UNION(ki=_KEYBDINPUT(0, scan_code, flags, 0, 0)))
        sent = self._user32.SendInput(1, ctypes.byref(record), ctypes.sizeof(_INPUT))
        if sent != 1:
            raise LiveControlError('Windows SendInput failed (possibly UIPI/integrity level); '
                                   f'Win32 last error {ctypes.get_last_error()}')

    def emergency_stop_requested(self) -> bool:
        """Latch a verified Escape stop for the lifetime of this process."""
        if self._user32.GetAsyncKeyState(0x1B) & 0x8000:
            WindowsKeyboard._escape_latched = True
        return WindowsKeyboard._escape_latched

    def key_down(self, scan_code: int) -> None:
        self._emit(scan_code, release=False)
        WindowsKeyboard._held.add(scan_code)

    def key_up(self, scan_code: int) -> None:
        WindowsKeyboard._held.discard(scan_code)
        self._emit(scan_code, release=True)

