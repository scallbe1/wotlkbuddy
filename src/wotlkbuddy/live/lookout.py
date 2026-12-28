"""Eyes open while he works out a way.

Live 20261228-025304: he stood 48 seconds asking for ways to a herb nobody can reach, a
Theramore Marine hit him all the while, and the operator turned him round by hand. Every
question to the navmesh now looks at the game first when nothing else has for a moment.
"""
from time import monotonic

from wotlkbuddy.live.control import LiveControlError

BLIND_SECONDS = 1.5     # without a look at the game
EVERY = .5


class UnderAttack(LiveControlError):
    """A fight began while he was looking for a way: every further question fails until he has looked."""


class Lookout:
    def __init__(self, now=monotonic):
        self.now, self.seen, self.checked, self.calm, self.read, self.attacked = now, None, 0., False, None, False

    def note(self, state, read):
        """The game was looked at by whoever needed it; `read` looks again."""
        self.seen, self.read, self.attacked = self.now(), read, False
        player = getattr(state, 'player', None)
        self.calm = player is not None and not player.in_combat and not player.dead

    def check(self):
        if self.attacked:
            raise UnderAttack('Unsafe encounter: attacked while looking for a way')
        now = self.now()
        if self.seen is None or not self.calm or now-self.seen < BLIND_SECONDS or now-self.checked < EVERY:
            return
        self.checked = now
        try:
            state = self.read()
        except Exception:       # an unreadable frame says nothing; the next question looks again
            return
        if state.player.in_combat:
            self.attacked = True
            from wotlkbuddy.live.console_log import log_console
            log_console('Attacked while looking for a way; defending first')
            raise UnderAttack('Unsafe encounter: attacked while looking for a way')


LOOKOUT = Lookout()
