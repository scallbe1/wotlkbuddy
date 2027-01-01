"""Readable, optional terminal colors for live diagnostic messages."""
from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic

# Route diagnostics measure quiet time without calling the HUD from a worker.
_last_console_line = 0.0


def last_console_line():
    return _last_console_line


_elapsed_start = ContextVar('elapsed_console_start', default=None)


@contextmanager
def elapsed_console(*, enabled=True, now=monotonic):
    """Use one monotonic origin for a whole CLI invocation, including retries."""
    token = _elapsed_start.set((now, now()) if enabled else None)
    try:
        yield
    finally:
        _elapsed_start.reset(token)


def elapsed_prefix():
    clock = _elapsed_start.get()
    if clock is None:
        return ''
    now, started = clock
    tenths = max(0, int(round((now()-started)*10)))
    minutes, remainder = divmod(tenths, 600)
    return f'[+ {minutes}m{remainder/10:04.1f}s] '


def category_color(line: str) -> str:
    text=line.lower()
    if text.startswith('error:') or 'critical health' in text or 'verified death' in text:
        return '91'
    if text.startswith('priority '):
        return '97'
    if any(word in text for word in ('deferred:', 'not confirmed', 'target skipped',
            'unsafe encounter', 'wall/collision', 'avoiding', 'stopped:', 'no observable',
            'incomplete detour', 'combat recovery', 'unresolved aggro', 'excluding',
            'different floor', 'blocked', 'avoid:')):
        return '93'
    if any(word in text for word in ('corpse processed', 'quest journal objective progress',
            'recovery complete', 'resurrection verified', 'equipment confirmed',
            'bag upgrade confirmed', 'finished food regeneration', 'finished water regeneration')):
        return '92'
    if any(word in text for word in ('casting ', 'defensive ', 'preemptive ', 'engaging ',
            'fireball impact', 'defending against', 'defeated', 'attacker')):
        return '91'
    if any(word in text for word in ('encounter loot', 'loot approach', 'collectitem',
            'collecting item', 'vendor', 'cash ', 'corpse')):
        return '95'
    if any(word in text for word in ('navigation goal', 'navigating waypoint',
            'world waypoint', 'smooth travel', 'smooth ghost', 'detour approaching',
            'distant camp transit', 'alternate hunting plan')):
        return '96'
    if any(word in text for word in ('conjur', 'restoring buff', 'restoring mana',
            'regeneration', 'using verified conjured', 'resting')):
        return '94'
    return ''


# dead or in danger red, a fight yellow, food and repairs blue, errands magenta, quests cyan, in passing green
TIER_COLORS = {1: '91', 2: '93', 3: '94', 4: '95', 5: '96', 6: '92'}

_run_log = None  # active mirror target, set by start_run_log()


def start_run_log(directory, *, version, stamp=None, force=False):
    """Mirror subsequent log_console lines to a dated file under ``directory``.

    One file per CLI process, created lazily-safe: failures disable mirroring
    rather than interrupting the run. ``set_run_log_identity`` renames the
    file with character name, class and level once telemetry identifies them.
    Tests driving the session entry points opt out automatically (no stray
    files, no leaked global) unless they pass ``force=True``.
    """
    global _run_log
    import atexit
    import datetime
    if not force and os.environ.get('PYTEST_CURRENT_TEST'):
        return None
    if _run_log is not None:
        return _run_log['path']
    stamp = stamp or datetime.datetime.now(
        datetime.timezone.utc).strftime('%Y%m%d-%H%M%S')
    try:
        os.makedirs(os.fspath(directory), exist_ok=True)
        path = os.path.join(os.fspath(directory), f'run-{stamp}.log')
        handle = open(path, 'a', encoding='utf-8')
    except OSError:
        return None
    from wotlkbuddy.live.plain_log import PlainLog
    _run_log = {'path': path, 'handle': handle, 'version': str(version),
                'stamp': stamp, 'plain': PlainLog(), 'details': _open_details(path)}
    atexit.register(stop_run_log)
    return path


def _open_details(path):
    """The full log, every measurement in it: logs/details/ under the same name."""
    folder, name = os.path.split(path)
    try:
        os.makedirs(os.path.join(folder, 'details'), exist_ok=True)
        return open(os.path.join(folder, 'details', name), 'a', encoding='utf-8')
    except OSError:
        return None


def write_details(text):
    handle = (_run_log or {}).get('details')
    if handle is not None:
        try:
            handle.write(text)
            handle.flush()
        except (OSError, ValueError):
            _run_log['details'] = None


def set_run_log_identity(name, player_class, level):
    """Rename the active run log once the active character is verified."""
    global _run_log
    if _run_log is None:
        return None
    def keep(text):
        cleaned = ''.join(ch for ch in str(text)
                          if ch.isalnum() or ch in ('-', '_'))
        return cleaned or 'unknown'
    old = _run_log['path']
    target = os.path.join(os.path.dirname(old),
        f"{keep(name)}_{keep(player_class)}_lvl{int(level)}"
        f"_v{_run_log['version']}_{_run_log['stamp']}.log")
    try:
        _run_log['handle'].close()
        os.replace(old, target)
        _run_log['handle'] = open(target, 'a', encoding='utf-8')
        _run_log['path'] = target
        if _run_log['details'] is not None:
            _run_log['details'].close()
            folder, name = os.path.split(old)
            os.replace(os.path.join(folder, 'details', name),
                       os.path.join(folder, 'details', os.path.basename(target)))
            _run_log['details'] = _open_details(target)
        # Re-print the path: the startup line named the pre-rename file, and
        # a stale path sent both the operator and me hunting for a missing log.
        log_console(f'Run log file: {target}')
    except OSError:
        try:
            _run_log['handle'] = open(old, 'a', encoding='utf-8')
        except OSError:
            _run_log = None
    return _run_log['path'] if _run_log else None


def stop_run_log():
    global _run_log
    if _run_log is None:
        return
    for handle in (_run_log['handle'], _run_log['details']):
        try:
            if handle is not None:
                handle.close()
        except OSError:
            pass
    _run_log = None


def log_console(line: str, *, stream=None) -> None:
    """Color terminal diagnostics only; preserve redirected text and JSON."""
    global _last_console_line
    _last_console_line = monotonic()
    stream=sys.stderr if stream is None else stream
    color=category_color(line)
    if _run_log is not None:
        write_details(''.join(elapsed_prefix()+part+'\n' for part in line.split('\n')))
        line='\n'.join(filter(None,map(_run_log['plain'].tagged,line.split('\n'))))
        if not line:
            return
        color=TIER_COLORS.get(_run_log['plain'].tier,'')
    enabled=bool(color and 'NO_COLOR' not in os.environ and stream.isatty())
    if enabled and os.name=='nt':
        try:
            from colorama import just_fix_windows_console
            just_fix_windows_console()
            if stream is not sys.stderr and stream is not sys.stdout:
                enabled=False
        except ImportError:
            enabled=False
    line = '\n'.join(elapsed_prefix()+part for part in line.split('\n'))
    print(f'\x1b[{color}m{line}\x1b[0m' if enabled else line,
          file=stream,flush=True)
    if _run_log is not None:
        try:
            _run_log['handle'].write(line + '\n')
            _run_log['handle'].flush()
        except OSError:
            stop_run_log()


class _MirroredStream:
    """A text stream that also copies what is written into the run log."""

    def __init__(self, stream):
        self._stream = stream
        self._pending = ''

    def write(self, text):
        if _run_log is None or not self._stream.isatty():
            written = self._stream.write(text)
        else:
            written = len(text)     # said below in plain words
        if _run_log is not None and text:
            self._pending += text
            *lines, self._pending = self._pending.split('\n')
            for line in lines:
                write_details(elapsed_prefix()+line+'\n')
                line = _run_log['plain'].tagged(line)
                if not line:
                    continue
                if self._stream.isatty():
                    self._stream.write(elapsed_prefix()+line+'\n')
                try:
                    _run_log['handle'].write(elapsed_prefix()+line+'\n')
                    _run_log['handle'].flush()
                except OSError:
                    stop_run_log()
                    break
        return written

    def flush(self):
        self._stream.flush()

    def __getattr__(self, name):
        return getattr(self._stream, name)


def log_fault(exc):
    import traceback
    write_details(elapsed_prefix()+'Unhandled error:\n'+''.join(traceback.format_exception(exc)))
    log_console(f'The bot stopped on a fault of its own: {type(exc).__name__}: {exc}')


@contextmanager
def mirror_output():
    """Everything the run prints goes into the run log too.

    log_console() lines were already mirrored; plain prints (the session
    summary, other commands' output) and error tracebacks were not, so the
    log missed things the console showed.
    """
    original = sys.stdout
    sys.stdout = _MirroredStream(original)
    try:
        yield
    except BaseException as exc:
        if _run_log is not None and not isinstance(exc, (KeyboardInterrupt, SystemExit)):
            log_fault(exc)
        raise
    finally:
        sys.stdout = original
