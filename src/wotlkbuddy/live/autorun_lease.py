"""Autorun ownership contract for a future verified WotLK client adapter.

A toggle cannot be safely inferred from keyboard events or the Num Lock LED.
No live adapter is installed by this module.
"""
from contextlib import contextmanager
from wotlkbuddy.live.control import LiveControlError


class AutorunLease:
    """Start only from verified off; stop only a run we actually own."""

    def __init__(self, *, read_state, toggle_on, stop_owned, guard):
        self.read_state = read_state
        self.toggle_on = toggle_on
        self.stop_owned = stop_owned
        self.guard = guard
        self.owned = False

    def start(self):
        self.guard()
        if self.owned or self.read_state() is not False:
            raise LiveControlError('Autorun requires verified inactive state')
        # Ownership becomes uncertain as soon as the toggle is attempted.
        # The adapter's stop_owned must be idempotent and able to stop
        # even if focus changes or the start acknowledgement is lost.
        self.owned = True
        try:
            self.toggle_on()
            self.guard()
            if self.read_state() is not True:
                raise LiveControlError('Autorun start not verified')
        except BaseException:
            self.stop()
            raise

    def stop(self):
        if not self.owned:
            return
        self.stop_owned()
        if self.read_state() is not False:
            raise LiveControlError('Autorun stop not verified; block all further navigation')
        self.owned = False

    @contextmanager
    def running(self):
        self.start()
        try:
            yield
        finally:
            self.stop()
