"""One run-wide clock on the telemetry frame the AddOn paints.

The AddOn repaints its grid about every 0.15 seconds and stamps a sequence
number on each repaint, so a captured frame whose sequence stops moving means
the picture stopped arriving. That is not a failed quest step, and re-running
the phase that noticed it cannot make the screen change: one live run
restarted the quest cycle 60 times in eight minutes this way and moved zero
yards, spending 59 of its 80 cycles standing still.

This module answers three questions for whoever is waiting: how long has the
frame been frozen, is it worth a log line yet, and has the patience run out.
"""
from time import monotonic
from time import sleep as real_sleep

from wotlkbuddy.live.control import LiveControlError

STALLED_POLL_SECONDS = 0.08
STALLED_WAIT_SECONDS = 3.
STALLED_LOG_SECONDS = 30.
# Live 20261228-032016: two minutes, and the run was over for the rest of the evening.
STALLED_HOLD_SECONDS = 3600.


class TelemetryStalled(LiveControlError):
    """The painted frame stopped advancing; waiting can help, questing cannot."""

    def __init__(self, message, *, frozen_for=0.):
        super().__init__(message)
        self.frozen_for = frozen_for


class FrameStall:
    """Tracks when the painted frame last changed, across every caller."""

    def __init__(self, *, now=monotonic, log=None, screen=None):
        self.now = now
        if log is None:
            from wotlkbuddy.live.console_log import log_console as log
        self.log = log
        self.screen = screen
        self.sequence = None
        self.changed_at = None
        self.reported_at = None
        self.screen_digest = None

    def attach_screen_probe(self, screen):
        """Enable the check that tells a dead AddOn from a frozen screen."""
        self.screen = screen

    def note(self, sequence):
        """Record one captured frame; a new sequence restarts the frozen clock."""
        if sequence != self.sequence:
            self.sequence = sequence
            self.changed_at = self.now()
            self.reported_at = None
            self.screen_digest = None

    def frozen_for(self):
        if self.changed_at is None:
            return 0.
        return max(0., self.now() - self.changed_at)

    def report(self, why):
        """Say once per STALLED_LOG_SECONDS how long the picture has been frozen.

        The whole-screen fingerprint decides which fault it is: identical bytes
        mean nothing reached the capture (display asleep, locked, or a stale
        composited frame); changing bytes mean the game draws and only the
        AddOn frame stopped.
        """
        now = self.now()
        if self.reported_at is not None and now - self.reported_at < STALLED_LOG_SECONDS:
            return
        self.reported_at = now
        from wotlkbuddy.live.screen_lock import locked
        if locked():
            self.log('The screen is locked. Unlock it and he carries on')
            return
        detail = f'Telemetry frame unchanged for {self.frozen_for():.1f}s ({why})'
        if self.screen is None:
            self.log(f'{detail}; screen fingerprint unavailable')
            return
        try:
            digest = self.screen()
        except Exception:
            digest = None
        if digest is None:
            self.log(f'{detail}; screen fingerprint unavailable')
        elif self.screen_digest is None:
            self.screen_digest = digest
            self.log(f'{detail}; comparing screen fingerprint on the next report')
        elif digest == self.screen_digest:
            self.log(f'{detail}; whole screen identical, so display or capture is frozen')
        else:
            self.log(f'{detail}; whole screen still changing, so the AddOn frame '
                     'is not repainting')


def await_frame(*, capture, sequence, guard, tracker, message, sleep=real_sleep,
                first_wait=0., limit=STALLED_WAIT_SECONDS,
                poll=STALLED_POLL_SECONDS):
    """Return the first frame whose sequence differs from the caller's frame.

    Callers keep the wait they already had, so a rest interval is still a rest
    interval. After that the screen is captured before sleeping and the
    patience is one shared number: a half-second stutter used to end a quest
    cycle at 0.95 seconds.
    """
    if first_wait:
        sleep(first_wait)
    started = tracker.now()
    while True:
        current = capture()
        guard(current)
        tracker.note(current.sequence)
        if current.sequence != sequence:
            return current
        if tracker.now() - started >= limit:
            tracker.report(message)
            raise TelemetryStalled(
                f'{message}; frame unchanged for {tracker.frozen_for():.1f}s',
                frozen_for=tracker.frozen_for())
        sleep(poll)


def hold_for_frame(*, capture, tracker, sleep=real_sleep, limit=STALLED_HOLD_SECONDS, stop=lambda: False):
    """Stand still and wait for the picture to return; stop the run if it does not.

    Returning lets the session restart its phase once. Raising ends the run
    with the reason, which is what a screen that never updates deserves
    instead of another hundred quest cycles.
    """
    from wotlkbuddy.questing.session_supervisor import SessionTelemetryFrozen
    began = tracker.frozen_for()
    sequence = tracker.sequence
    started = tracker.now()
    while tracker.now() - started < limit:
        if stop():
            raise LiveControlError('Escape pressed')
        tracker.report('waiting in place for the screen')
        sleep(1.)
        try:
            tracker.note(capture().sequence)
        except Exception:
            continue
        if tracker.sequence != sequence:
            tracker.log(f'Telemetry resumed after {began + (tracker.now() - started):.1f}s; '
                        'resuming from live state')
            return True
    raise SessionTelemetryFrozen(
        f'Telemetry unchanged for {began + (tracker.now() - started):.0f}s; the game or the '
        'screen capture stopped updating, so the run stopped instead of restarting quest cycles')


RELOAD_AGAIN = 300.         # seconds: a reload that did not help is not repeated at once
_reloaded = [None]


def revive_addon(*, capture, reload, front, log, screen=None, window=lambda: False, redraw=lambda: None,
                 now=monotonic, sleep=real_sleep):
    """The grid does not change any more while the game runs: reload the interface. True when he did.

    Live 20261229-122628: after a teleport the same frame stood there for an hour and a half. The game
    went on, he even turned when told to, and 41 tries in a row ended at 'telemetry stalled'.
    """
    try:
        first = capture().sequence
        started = now()
        while capture().sequence == first:
            if now()-started >= STALLED_WAIT_SECONDS:
                break
            sleep(STALLED_POLL_SECONDS)
        else:
            return False
    except Exception:                       # no grid at all: loading, or something in front of it
        return False
    if not front() or _reloaded[0] is not None and now()-_reloaded[0] < RELOAD_AGAIN:
        return False
    before = screen and screen()
    sleep(1.)
    drawn = screen and screen() != before
    if screen and not drawn:                # the monitor is off, and the game goes on behind it
        log('The whole picture of the screen stands still, as with the monitor off')
        redraw()
        try:
            if capture().sequence != first:
                log('WoW draws again')
                return True
        except Exception:                   # not up yet; the window is asked next
            pass
        if not window():
            _reloaded[0] = now()
            log('He sees nothing until the monitor is on again')
            return False
        return True
    log('The addon stopped reporting; reloading the interface')
    _reloaded[0] = now()
    try:
        after = reload()
    except LiveControlError as exc:         # WoW lost the focus just then
        log(f'Not reloaded: {exc}')
        return False
    if after is not None:
        sleep(1.)
        try:
            moving = capture().sequence != after.sequence
        except Exception:
            moving = False
        log('The addon reports again' if moving else 'The addon still does not report after the reload')
    return True


_tracker = None


def tracker():
    """The run-wide frame clock: one client, one screen, one clock."""
    global _tracker
    if _tracker is None:
        _tracker = FrameStall()
    return _tracker
