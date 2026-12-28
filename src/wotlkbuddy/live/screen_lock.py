"""What on this PC locks the screen by itself, and whether it is locked now. Reads only.

The operator, 20261227: 'The screen had locked. I thought you were going to stop that from
happening'. The idle clock was reset every 30 seconds by a mouse movement of nothing, and he
had pressed keys seconds before. Windows can be set to ignore a program's input there
(SPI_GETBLOCKSENDINPUTRESETS), and it can lock when a paired phone goes out of reach.
"""
import ctypes
import os

SCREENSAVER_TIMEOUT, SCREENSAVER_ACTIVE, SCREENSAVER_LOCKS, IGNORES_PROGRAMS = 0x000E, 0x0010, 0x0076, 0x1026
SWITCH_DESKTOP = 0x0100
POLICY = (r'SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System', 'InactivityTimeoutSecs')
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
