"""The newest version, without the operator typing the update commands.

The operator 20261227: 'update the install locally and then restart wotlkbuddy then
put wow as the foreground app ... then I would save time'. His install is the git
checkout itself, so a pull is the whole update. `run --only continuous` therefore
starts a small keeper that pulls and then runs the bot as its child; the child looks
for a newer version between two tasks and ends with RESTART, and the keeper pulls and
starts it again. WoW stays in front the whole time.
"""
from __future__ import annotations

import ntpath
import os
import subprocess
import sys
import time
from pathlib import Path

RESTART = 75                    # exit code: a newer version is out, start me again
FAULT = 76                      # exit code: a fault in the bot itself, not Escape or another window
REFUSED = 77                    # exit code: it stopped on an error, and not because the operator wanted it to
GOOD = 'refs/wotlkbuddy/good'   # the last version that ran for a while, also after the window was closed


class BotFault(Exception):
    """A fault in the bot in the middle of a run, whatever Python calls it."""


STARTED = 'WOTLKBUDDY_STARTED'  # the child's version; '' when it must not look for another
AGAIN = 'WOTLKBUDDY_AGAIN'      # set after an update: WoW is in front already
RELOAD = 'WOTLKBUDDY_RELOAD'    # the addon was replaced: /reload before the first look
LOOK_EVERY = 60.


def checkout() -> Path | None:
    root = Path(__file__).resolve().parents[3]
    return root if (root / '.git').exists() else None


def git(root, *words, timeout=60.) -> str:
    done = subprocess.run(['git', '-C', str(root), *words], capture_output=True, encoding='utf-8',
                          errors='replace', timeout=timeout, env={**os.environ, 'GIT_TERMINAL_PROMPT': '0'})
    if done.returncode:
        raise OSError((done.stderr or done.stdout).strip() or f'git {words[0]} failed')
    return done.stdout.strip()


def pull(root, log, *, git=git) -> bool:
    """True when the checkout is the newest main. His own changes are never thrown away."""
    try:
        if git(root, 'rev-parse', '--abbrev-ref', 'HEAD') != 'main':
            return False
        before = git(root, 'rev-parse', 'HEAD')
        git(root, 'pull', '--ff-only', '--quiet', 'origin', 'main')
        if git(root, 'rev-parse', 'HEAD') != before:
            log('Updated to the newest version: ' + git(root, 'log', '-1', '--format=%b').split('\n')[0])
        return True
    except (OSError, subprocess.SubprocessError) as exc:
        log(f'Could not update, running the version that is here: {exc}')
        return False


def newer_version(root, started, *, git=git) -> bool:
    try:
        git(root, 'fetch', '--quiet', 'origin', 'main', timeout=20.)
        newest = git(root, 'rev-parse', 'FETCH_HEAD')
        if newest == started:
            return False
        git(root, 'merge-base', '--is-ancestor', started, newest)     # fails: not an update of this one
        return True
    except (OSError, subprocess.SubprocessError):
        return False


class Watch:
    """The child's side: is a newer version out? Asked between two tasks."""

    def __init__(self, *, environ=os.environ, clock=time.monotonic, newer=newer_version):
        self.started, self.clock, self.newer = environ.get(STARTED), clock, newer
        self.looked = clock()

    def due(self, capture) -> bool:
        """Never in a fight, so nothing happens to him while the bot restarts. Nothing can happen to a ghost:
        one that cannot get up may well be what the newer version is for."""
        if not self.started or self.clock()-self.looked < LOOK_EVERY:
            return False
        try:
            state = capture()
        except (OSError, ValueError, RuntimeError):         # the next task's start looks again
            return False
        ghost = getattr(getattr(state, 'death_state', None), 'ghost', False) is True
        if state.truncated or state.player.dead and not ghost or state.player.in_combat:
            return False
        self.looked = self.clock()
        return self.newer(checkout(), self.started)


def run_child(command, environ) -> int:
    """Ctrl+C reaches the child too; it lets go of the keys itself, so wait for it."""
    child = subprocess.Popen(command, env=environ)
    while True:
        try:
            return child.wait()
        except KeyboardInterrupt:
            continue


def addon_outdated(root, wow_exe) -> bool:
    folder = Path('Interface', 'AddOns', 'WotLKBuddyTelemetry')
    ours, installed = root/'addons'/'WotLKBuddyTelemetry', Path(ntpath.dirname(wow_exe))/folder
    return any(not (installed/file.name).is_file() or (installed/file.name).read_bytes() != file.read_bytes()
               for file in ours.iterdir() if file.suffix in ('.lua', '.toc'))


def update_addon(root, log, *, wow=None) -> bool:
    """True when a changed addon was copied into WoW and needs a /reload."""
    from wotlkbuddy.live.install import install_addon
    try:
        window = (wow or wow_window)()
        if window is None or not addon_outdated(root, window[1]):
            return False
        install_addon(ntpath.dirname(window[1]), source_root=root/'addons'/'WotLKBuddyTelemetry')
    except (OSError, ValueError, AttributeError) as exc:
        log(f'Could not copy the new addon into WoW: {exc}')
        return False
    log('The WoW addon was updated too; the interface reloads once')
    return True


def kept() -> bool:
    return STARTED in os.environ


def let_go_of_keys() -> None:
    """A fault in mid-step may leave a key down, and he would run on while the bot starts again."""
    if os.name == 'nt':
        from wotlkbuddy.live.control import WindowsKeyboard
        WindowsKeyboard()._release_held()


def wait_for_a_fix(root, started, log, *, git=git, sleep=time.sleep) -> None:
    """The same version stopped twice within a minute: only another one gets any further."""
    log('The bot stopped twice on a fault of its own; it starts again when a newer version is out (Ctrl+C ends it)')
    while not newer_version(root, started, git=git):
        sleep(LOOK_EVERY)


def step_back(root, good, log, *, git=git) -> bool:
    """The version that ran before this one, until a newer one than the faulty one is out."""
    try:
        git(root, 'checkout', '--quiet', '--detach', good)
    except (OSError, subprocess.SubprocessError) as exc:
        log(f'Could not go back to the version before: {exc}')
        return False
    log(f'The newest version stops at once; carrying on with the one before it ({good[:7]}) until a fix is out')
    return True


def last_good(root, *, git=git):
    try:
        return git(root, 'rev-parse', '--verify', '--quiet', GOOD)
    except (OSError, subprocess.SubprocessError):
        return None


def remember_good(root, version, *, git=git) -> None:
    try:
        git(root, 'update-ref', GOOD, version)
    except (OSError, subprocess.SubprocessError):
        pass


def on_main(root, log, *, git=git) -> None:
    try:
        if git(root, 'rev-parse', '--abbrev-ref', 'HEAD') == 'HEAD':
            git(root, 'checkout', '--quiet', 'main')
    except (OSError, subprocess.SubprocessError) as exc:
        log(f'Could not return to the newest version: {exc}')


def keep_running(argv, *, root, log=print, run=run_child, git=git, clock=time.monotonic,
                 addon=update_addon, wait=wait_for_a_fix) -> int:
    """Pull, run, and again after a newer version or a fault. Anything else ends it.

    Live 20261227-211933: an AttributeError ended the run and he stood in the Barrens
    until the operator would have noticed. Live 20261230-064336: a new version stopped at once,
    twice, and he stood in Thousand Needles all night waiting for a fix; now the last version
    that ran goes on, and looks for one newer than the faulty one. Live 20261230-164942: it also
    has to when the new one gives up with an error of the bot's own, and at the operator's own start.
    """
    extra, again, faults, good, bad = [], False, 0, last_good(root, git=git), None
    while True:
        on_main(root, log, git=git)
        newest = pull(root, log, git=git)
        version = git(root, 'rev-parse', 'HEAD') if newest else ''
        back = bool(version) and version == bad and good is not None and step_back(root, good, log, git=git)
        environ = {**os.environ, STARTED: version}
        environ[AGAIN], environ[RELOAD] = '1' if again else '', '1' if addon(root, log) else ''
        started = clock()
        code = run([sys.executable, '-m', 'wotlkbuddy', *argv, *extra], environ)
        at_once = clock()-started < LOOK_EVERY
        if not at_once and not back and version:
            good = version
            remember_good(root, good, git=git)
        older = not back and good is not None and version and good != version
        if code not in (RESTART, FAULT) and not (code == REFUSED and at_once and older):
            on_main(root, log, git=git)
            return code
        faults = faults+1 if code == FAULT and at_once else 0
        if older and (faults > 1 or code == REFUSED):
            bad, faults = version, 0
        elif faults > 1:
            wait(root, environ[STARTED], log)
        elif code == FAULT:
            log('Starting again after a fault of the bot itself')
        again, extra = True, ['--countdown', '2', '--no-town-start']


def keeper_wanted(args) -> bool:
    return (os.name == 'nt' and getattr(args, 'only', None) == 'continuous' and args.enable_input
            and args.self_update and not args.check_data and STARTED not in os.environ and checkout() is not None)


def wow_window():
    """(window handle, path of Wow.exe) of the running game, or None."""
    import ctypes
    from ctypes import wintypes
    from wotlkbuddy.live.control import PROCESS_QUERY_LIMITED_INFORMATION
    user32, kernel32 = ctypes.WinDLL('user32'), ctypes.WinDLL('kernel32')
    visitor = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [visitor, wintypes.LPARAM]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    found = []

    def look(window, _):
        pid = wintypes.DWORD()
        if user32.IsWindowVisible(window) and user32.GetWindowThreadProcessId(window, ctypes.byref(pid)):
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
            if handle:
                path = ctypes.create_unicode_buffer(32768)
                size = wintypes.DWORD(len(path))
                if (kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size))
                        and ntpath.basename(path.value).casefold() == 'wow.exe'):
                    found.append((window, path.value))
                kernel32.CloseHandle(handle)
        return not found
    user32.EnumWindows(visitor(look), 0)
    return found[0] if found else None


def wow_to_front(keyboard, log) -> bool:
    """At the operator's own start only; later he may have another window up on purpose."""
    import ctypes
    from ctypes import wintypes
    window = wow_window()
    if window is None:
        log('WoW is not running')
        return False
    user32 = ctypes.WinDLL('user32')
    for name in ('IsIconic', 'SetForegroundWindow'):
        getattr(user32, name).argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    if user32.IsIconic(window[0]):
        user32.ShowWindow(window[0], 9)         # SW_RESTORE
    # Windows lets only the program that had the last key press change the front window.
    keyboard._emit(0x38, release=False)         # Alt
    try:
        user32.SetForegroundWindow(window[0])
    finally:
        keyboard._emit(0x38, release=True)
    time.sleep(.5)
    return keyboard._wow_in_front_now()


def ready_wow(log, *, countdown, environ=os.environ, sleep=time.sleep, keyboard=None, front=wow_to_front,
              look=None, driver=None) -> None:
    """WoW in front, and its interface reloaded when the addon has changed."""
    if STARTED not in environ:                  # started without the keeper: the operator switches himself
        log(f'Switch to WoW now; continuous quest progression starts in {countdown:g}s.')
        sleep(countdown)
        return
    log(f'Version {environ[STARTED][:7] or "of this folder; not looking for newer ones"}')
    if environ.get(AGAIN):
        log(f'Newer version running; carrying on in {countdown:g}s')
    else:
        if keyboard is None:
            from wotlkbuddy.live.control import WindowsKeyboard
            keyboard = WindowsKeyboard()
        if front(keyboard, log):
            countdown = min(countdown, 1.)
        else:
            log(f'Switch to WoW now; starting in {countdown:g}s')
    sleep(countdown)
    if environ.get(RELOAD):
        reload_interface(sleep=sleep, look=look, driver=driver)


def reload_interface(*, sleep, look=None, driver=None) -> None:
    from wotlkbuddy.live.capture import capture_once
    from wotlkbuddy.questing.interaction import KeyboardQuestInput
    (driver or KeyboardQuestInput()).chat('/reload')
    sleep(5.)
    for _ in range(30):
        try:
            return (look or capture_once)()
        except Exception:                       # still loading: nothing of the addon on the screen yet
            sleep(1.)
