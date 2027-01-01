"""How much XP a run brings, and how much of it from quests: without that no plan can be compared with another."""
from time import monotonic

REPORT_EVERY = 1800.


def gained(before, after):
    """XP won from one frame to a later one, over at most one new level; 0 when it cannot be told."""
    if None in (getattr(before, 'player_xp', None), getattr(before, 'player_xp_max', None), getattr(after, 'player_xp', None)) or before.player.guid != after.player.guid:
        return 0
    up = after.player.level-before.player.level
    won = after.player_xp-before.player_xp+(before.player_xp_max if up == 1 else 0)
    return won if up in (0, 1) and won > 0 else 0


class XpLog:
    def __init__(self, now=monotonic):
        self.now = now
        self.start()

    def start(self):
        self.last, self.started, self.told = None, self.now(), self.now()
        self.total = self.quests = self.handed_in = 0

    def note(self, state):
        if getattr(state, 'player_xp', None) is None or getattr(state, 'truncated', True):
            return
        if self.last is not None:
            self.total += gained(self.last, state)
        self.last = state

    def hand_in(self, before, after):
        """Counts a hand-in; its XP for the log line."""
        xp = gained(before, after)
        self.quests += xp
        self.handed_in += 1
        return f'{xp:,} XP; ' if xp else ''

    def report(self, log, *, final=False):
        """One line every half hour, at a new level, and at the end of the run."""
        if final:
            helper_cost(log)
        state = self.last
        if state is None or self.total == 0:
            return
        level, hours = state.player.level, (self.now()-self.started)/3600
        if not (final or self.now()-self.told >= REPORT_EVERY or level > getattr(self, 'level', level)):
            self.level = level
            return
        self.level, self.told = level, self.now()
        log(f'XP this run: {self.total:,} in {hours:.1f} hours ({self.total/max(hours, 1/60):,.0f} an hour), '
            f'{self.quests:,} of it from {self.handed_in} quests; level {level}, '
            f'{state.player_xp:,} of {state.player_xp_max:,} to the next')
        if not final:
            helper_cost(log)


def helper_cost(log):
    from wotlkbuddy.navigation.proxy import SPENT
    if SPENT['trips']:
        log(f"Map helper: {SPENT['questions']:,} questions in {SPENT['trips']:,} trips took {SPENT['seconds']:.0f}s, "
            f"{SPENT['worker']:.0f}s of it in the helper itself")


XP = XpLog()
