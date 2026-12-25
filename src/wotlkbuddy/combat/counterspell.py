"""Counterspell: stop a heal while the enemy is casting it, 24 seconds apart.

The operator 20261225: a healer above his level is a fight he loses 'because he
cant stop their healing', and Counterspell belongs on the bar instead of
Attack. It costs no global cooldown but cannot be pressed during a cast of his
own, so his own cast is dropped for it, unless that lands before the heal does.
"""
from wotlkbuddy.combat.mob_roles import is_heal

PRESS_SECONDS = .3       # from this look to the key arriving
STOP_SECONDS = .5        # and to stop his own cast first


def ready_counterspell(state):
    if state.truncated or state.player.dead or getattr(state, 'actionbar_page', None) != 1:
        return None
    found = [a for a in state.action_spells if a.name == 'Counterspell' and a.usable
             and a.cooldown_ms == 0 and a.in_range is not False]
    return found[0] if len(found) == 1 else None


def heal_to_stop(state):
    """Seconds left of a heal his target is casting that he can still stop, or None."""
    cast, target = getattr(state, 'target_cast', None), state.combat_target
    if (not cast or target is None or target.dead or not state.player.in_combat
            or not cast[2] or not is_heal(cast[0]) or ready_counterspell(state) is None):
        return None
    left = cast[1]/1000
    mine = max(state.current_cast_remaining_ms or 0, state.fireball_cast_remaining_ms or 0)/1000
    if mine and mine+PRESS_SECONDS < left:
        return None         # his own is done first; the next look stops the heal
    return left if left >= PRESS_SECONDS+(STOP_SECONDS if mine else 0.) else None


def counter_heal(state, *, driver, fresh, log):
    """(state, True) when he pressed Counterspell at a heal."""
    press = getattr(driver, 'cast_counterspell', None)
    if not callable(press) or heal_to_stop(state) is None:
        return state, False
    heal, guid = state.target_cast[0], state.player.target_guid
    if state.current_cast_remaining_ms or state.fireball_cast_remaining_ms:
        driver.chat('/stopcasting')
        state = fresh(state, .05)
        if state.player.target_guid != guid or ready_counterspell(state) is None or not state.target_cast:
            log(f'Counterspell: too late for {heal}')
            return state, True      # his own cast is gone all the same
    press(state)
    state = fresh(state, .15)
    if state.target_cast and state.player.target_guid == guid:
        state = fresh(state, .15)
    log(f'Counterspell on {heal}: ' + ('it is still casting' if state.target_cast and
        state.player.target_guid == guid else 'stopped, and nothing of that school for 8 seconds'))
    return state, True
