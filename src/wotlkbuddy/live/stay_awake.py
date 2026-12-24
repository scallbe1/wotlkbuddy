"""Keep the screen on while a run is going.

Live 20261224-042841: he stood waiting for a vendor and pressed nothing for
exactly five minutes. Windows blanked the screen, the bot could no longer see
the game, and the run ended.
"""
import ctypes
import os
from contextlib import contextmanager
from threading import Event, Thread

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002
MOUSEEVENTF_MOVE = 0x0001
EVERY_SECONDS = 30.


def windows_calls():
    """(set the thread's execution state, move the mouse by nothing)."""
    from ctypes import wintypes
    from wotlkbuddy.live.control import _INPUT, _INPUT_UNION, _MOUSEINPUT
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.SetThreadExecutionState.argtypes = [wintypes.DWORD]
    kernel32.SetThreadExecutionState.restype = wintypes.DWORD
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT

    def still_here():
        record = _INPUT(0, _INPUT_UNION(mi=_MOUSEINPUT(0, 0, 0, MOUSEEVENTF_MOVE, 0, 0)))
        user32.SendInput(1, ctypes.byref(record), ctypes.sizeof(_INPUT))
    return kernel32.SetThreadExecutionState, still_here


def keep_awake(stop, state, still_here, *, every=EVERY_SECONDS):
    """Until stop is set. The display request alone does not hold off every
    screen saver (Microsoft's own page says so), so the idle clock is reset too."""
    state(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED)
    try:
        while not stop.wait(every):
            still_here()
    finally:
        state(ES_CONTINUOUS)        # Windows' own settings apply again


@contextmanager
def screen_kept_on(log=lambda _: None, *, calls=None):
    """Normal screen saver, lock and sleep settings return when the run ends."""
    if calls is None and os.name != 'nt':
        yield
        return
    try:
        state, still_here = calls or windows_calls()
    except (OSError, AttributeError) as exc:
        log(f'Could not keep the screen on: {exc}')
        yield
        return
    stop = Event()
    worker = Thread(target=keep_awake, args=(stop, state, still_here), name='stay-awake', daemon=True)
    worker.start()
    log('Screen saver and sleep are held off until this run ends')
    try:
        yield
    finally:
        stop.set()
        worker.join(2.)
