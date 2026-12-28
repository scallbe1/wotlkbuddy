"""What on this PC locks the screen by itself; the screen saver is off while he runs.

The operator, 20261227: 'The screen had locked. I thought you were going to stop that from
happening'. The idle clock was reset every 30 seconds by a mouse movement of nothing, and he
had pressed keys seconds before. Windows can be set to ignore a program's input there
(SPI_GETBLOCKSENDINPUTRESETS), and it can lock when a paired phone goes out of reach. Asked
whether the bot should switch the screen saver and its lock off while he runs, he said yes.
"""
import ctypes
import os
from contextlib import contextmanager

SCREENSAVER_TIMEOUT, SCREENSAVER_ACTIVE, SCREENSAVER_LOCKS, IGNORES_PROGRAMS = 0x000E, 0x0010, 0x0076, 0x1026
SET_SCREENSAVER_ACTIVE = 0x0011
SWITCH_DESKTOP = 0x0100
POLICY = (r'SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System', 'InactivityTimeoutSecs')
CHOSEN = (r'Control Panel\Desktop', 'ScreenSaveActive')       # his own choice, which stays as it is
PHONE = (r'Software\Microsoft\Windows NT\CurrentVersion\Winlogon', 'EnableGoodbye')


def read_settings():
    import winreg
    user32 = ctypes.WinDLL('user32', use_last_error=True)

    def system(what):
        value = ctypes.c_int(0)
        return value.value if user32.SystemParametersInfoW(what, 0, ctypes.byref(value), 0) else 0

    def registry(root, place):
        try:
            with winreg.OpenKey(root, place[0]) as key:
                return int(winreg.QueryValueEx(key, place[1])[0])
        except (OSError, TypeError, ValueError):
            return 0
    return dict(saver=system(SCREENSAVER_ACTIVE), saver_seconds=system(SCREENSAVER_TIMEOUT),
                saver_locks=system(SCREENSAVER_LOCKS), ignores_programs=system(IGNORES_PROGRAMS),
                policy_seconds=registry(winreg.HKEY_LOCAL_MACHINE, POLICY),
                phone=registry(winreg.HKEY_CURRENT_USER, PHONE))


def what_locks_it(settings):
    """In words, each thing that can lock this screen without anybody asking for it."""
    out = []
    if settings['saver'] and settings['saver_seconds']:
        out.append(f"the screen saver after {settings['saver_seconds']//60} minutes"
                   + (', with a password' if settings['saver_locks'] else ''))
    if settings['policy_seconds']:
        out.append(f"a Windows policy after {settings['policy_seconds']//60} minutes without input")
    if settings['phone']:
        out.append('Dynamic Lock, when the paired phone goes out of reach')
    if out and settings['ignores_programs']:
        out.append("and Windows does not count the bot's key presses as input")
    return out


def report(log, read=read_settings):
    if read is read_settings and os.name != 'nt':
        return
    try:
        found = what_locks_it(read())
    except (OSError, AttributeError, ImportError) as exc:
        log(f'Screen lock settings could not be read: {exc}')
        return
    log('What can lock this screen: ' + ('; '.join(found) or 'nothing found'))


def saver_calls():
    """(his own choice, switch it for this sign-in only: nothing is written to his settings)."""
    import winreg
    user32 = ctypes.WinDLL('user32', use_last_error=True)

    def chosen():
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CHOSEN[0]) as key:
                return str(winreg.QueryValueEx(key, CHOSEN[1])[0]) == '1'
        except OSError:
            return False

    def switch(on):
        return bool(user32.SystemParametersInfoW(SET_SCREENSAVER_ACTIVE, int(on), None, 0))
    return chosen, switch


@contextmanager
def saver_off(log, *, calls=None):
    """No screen saver, nor the lock that comes with it, until the run ends.

    Back on by what his settings say, not by how it was found: a run that was killed
    leaves it off, and the next one puts that right.
    """
    if calls is None and os.name != 'nt':
        yield
        return
    chosen, switch = calls or saver_calls()
    wanted = chosen()
    if wanted:
        log('The screen saver and its lock are off until this run ends' if switch(False)
            else 'Windows did not let the bot switch the screen saver off; the screen may lock')
    try:
        yield
    finally:
        if wanted:
            log('The screen saver is on again' if switch(True)
                else 'Could not switch the screen saver on again; signing out and in does')


def locked():
    """True while the lock screen is up."""
    if os.name != 'nt':
        return False
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    user32.OpenInputDesktop.restype = ctypes.c_void_p
    user32.CloseDesktop.argtypes = [ctypes.c_void_p]
    desktop = user32.OpenInputDesktop(0, False, SWITCH_DESKTOP)
    if not desktop:
        return True
    user32.CloseDesktop(desktop)
    return False
