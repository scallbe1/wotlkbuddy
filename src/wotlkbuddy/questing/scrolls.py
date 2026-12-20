"""Read looted stat scrolls instead of selling them.

The operator: "Instead of selling scrolls we should just use them when we
find them." Live 20261219-234134 sold a Scroll of Protection and a Scroll of
Spirit at the inn. A scroll is used out of combat when he is high enough level
for it; the stack going down is the proof. A scroll the client refuses (a
stronger buff of the same kind is already on him, such as Arcane Intellect
over Scroll of Intellect) is left alone for a while and sells as before.
"""
from time import monotonic

from wotlkbuddy.live.potion_telemetry import STAT_SCROLLS

RETRY_SECONDS = 600


def usable_scrolls(state, refused=None, now=None):
    """Ready stat scroll stacks he can read now, oldest bag slot first."""
    obs = getattr(state, 'potion_inventory', None)
    player = state.player
    if (obs is None or not obs.bag_complete or getattr(state, 'truncated', False)
            or player.dead or player.in_combat or getattr(state, 'merchant_open', False)
            or getattr(state, 'current_cast_remaining_ms', 0)):
        return []
    refused = refused or {}
    when = monotonic() if now is None else now
    return sorted((s for s in obs.stacks
                   if s.item in STAT_SCROLLS and s.ready and s.quantity > 0
                   and s.level <= player.level and refused.get(s.item, 0) <= when),
                  key=lambda s: (s.bag, s.slot))


def count(state, item):
    obs = getattr(state, 'potion_inventory', None)
    return sum(s.quantity for s in getattr(obs, 'stacks', ()) if s.item == item)


def read_scrolls(state, *, capture, driver, sleep, log, now=monotonic):
    """Use every readable scroll once; return the latest frame."""
    refused = getattr(driver, 'refused_scrolls', None)
    if not isinstance(refused, dict):
        refused = {}
        driver.refused_scrolls = refused
    for stack in usable_scrolls(state, refused, now()):
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            break
        before = count(state, stack.item)
        sleep(1.6)  # the global cooldown from a buff or the last cast
        state = capture()
        if not usable_scrolls(state, refused, now()) or count(state, stack.item) != before:
            break
        log(f'Reading scroll {stack.item} from bag {stack.bag} slot {stack.slot} instead of selling it')
        driver.chat(f'/use {stack.bag} {stack.slot}')
        for _ in range(12):
            sleep(.25)
            state = capture()
            if state.player.in_combat or count(state, stack.item) < before:
                break
        if state.player.in_combat:
            break
        if count(state, stack.item) < before:
            log(f'Scroll {stack.item} used')
        else:
            refused[stack.item] = now() + RETRY_SECONDS
            log(f'Scroll {stack.item} was not used (a stronger buff of that kind may be on him); '
                f'trying again in {RETRY_SECONDS // 60} minutes, otherwise it sells')
    return state
