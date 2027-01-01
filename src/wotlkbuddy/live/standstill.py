"""Give up on what he is doing when nothing at all has changed for minutes.

Live 20261229-053000: his quest item was to call up a robot, the same robot stands there for
show and cannot be selected, and he turned to face it for two hours. Whatever he waits for,
some of this changes while it works: his place, health, mana, target, spell, bags or journal.
"""
from time import monotonic

from wotlkbuddy.live.control import LiveControlError

NOTHING_CHANGED = 240.      # seconds; no wait of his that comes to something is as long


_expected = [0.]            # until then he is waiting for somebody whose round takes longer


class Standstill(LiveControlError):
    pass


def expect(seconds, *, now=monotonic):
    """He stands and waits on purpose for up to this long; 0 ends it."""
    _expected[0] = now()+seconds if seconds else 0.


def signs(state):
    p, r = state.player, state.resources
    return (p.guid, p.level, p.health, p.in_combat, p.target_guid, round(p.map_x, 4), round(p.map_y, 4), p.zone_name,
            r and (r.mana, r.free_bag_slots, r.money_copper), state.current_cast_name,
            tuple((q.quest_id, q.complete, tuple((o.description, o.done) for o in q.objectives)) for q in state.quests))


def watched(capture, *, now=monotonic):
    """`capture`, raising Standstill when the client has shown the same for NOTHING_CHANGED seconds."""
    seen, since = None, 0.

    def look():
        nonlocal seen, since
        state = capture()
        current = signs(state)
        if current != seen or state.player.dead:
            seen, since = current, now()
        elif now()-since >= NOTHING_CHANGED and now() >= _expected[0]:
            seen = None         # the next activity starts afresh
            raise Standstill(f'nothing has changed for {NOTHING_CHANGED/60:.0f} minutes')
        return state
    return look
