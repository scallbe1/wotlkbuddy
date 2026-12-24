"""Close on a caster that shoots him from beyond his own spell range.

Live 20261221-033956: a level 19 Dalaran Wizard, opened on at 32 yards while
it walked away, kept casting its 40-yard Frostbolt from beyond his 35-yard
Fireball. The defence would not move ('unsafe combat pursuit is
unavailable'), and he stood and took bolts from 307 health to death. A caster
that is already hitting him is fought from closer, not from where it stands:
a few short forward steps toward it, only with no other enemy near it or him.
"""
from __future__ import annotations

from time import monotonic, sleep as real_sleep

CLOSE_TO = 30.          # yards: inside Frostbolt's 30 and Fireball's 35
STEP_SECONDS = .4       # one forward step
MAX_STEPS = 8           # about 3 seconds, 20 yards at most
ALONE_YARDS = 20.       # another enemy this close to him or the caster: no closing


def target_and_others(state, driver):
    """(position of the selected attacker, other enemies' positions), or (None, ())."""
    locate = getattr(driver, 'combat_position', None)
    awareness = getattr(driver, 'awareness', None)
    if not callable(locate) or awareness is None:
        return None, None, ()
    try:
        where = locate(state)
        _, enemies, unknown = awareness.survey(state, where, probe=False)
    except (OSError, ValueError, RuntimeError, TimeoutError, AttributeError):
        return None, None, ()
    target = next((e.position for e in enemies if e.guid == state.player.target_guid), None)
    others = tuple(e.position for e in (*enemies, *unknown) if e.guid != state.player.target_guid)
    return where.position, target, others


def close_on_shooter(state, *, driver, fresh, log, sleep):
    """Step toward the selected attacker until it is in Fireball range; returns the state."""
    target = state.combat_target
    if target is None or target.fireball_in_range is not False:
        return state
    me, at, others = target_and_others(state, driver)
    if me is None or at is None:
        return state
    crowd = [p for p in others if p.distance_to(me) <= ALONE_YARDS or p.distance_to(at) <= ALONE_YARDS]
    if crowd:
        log(f'Attacker beyond Fireball range ({me.distance_to(at):.0f} yards), but {len(crowd)} other '
            'enemies are near; not closing in')
        return state
    log(f'{getattr(target, "name", None) or target.entry_id} hits him from {me.distance_to(at):.0f} yards, '
        f'beyond Fireball range; closing to {CLOSE_TO:.0f}')
    from wotlkbuddy.combat.mage_tactics import backward_pulse
    face = getattr(driver, 'face_combat_target', None)
    for _ in range(MAX_STEPS):
        if callable(face):
            state = face(state)
        backward_pulse(driver, sleep, STEP_SECONDS, 'forward')
        state = fresh(state, .05)
        if (not state.player.in_combat or state.player.dead or state.combat_target is None
                or state.combat_target.fireball_in_range is True):
            break
        me, at, _ = target_and_others(state, driver)
        if me is not None and at is not None and me.distance_to(at) <= CLOSE_TO:
            break
    return state


FOLLOW_FROM = 28.       # a target moving away beyond this is followed back into range
LEAVING_YARDS = .8      # farther by at least this since the last look: moving away
_LAST_SEEN = {}         # target guid -> (time, distance) of the last look


def follow_retreating(state, *, driver, fresh, log, sleep=real_sleep, now=monotonic):
    """Turn to and follow a target that walks or runs away near the edge of his range.

    The operator: when an enemy starts to flee or walks away, turn to follow it or the
    spell misses. Live 20261221-033956: the Dalaran Wizard walked off while
    the Fireball was cast and was out of range when it landed.
    """
    me, at, others = target_and_others(state, driver)
    guid = state.player.target_guid
    if me is None or at is None:
        return state
    distance, seen = me.distance_to(at), now()
    before = _LAST_SEEN.get(guid)
    _LAST_SEEN[guid] = (seen, distance)
    if (before is None or seen - before[0] > 3 or distance - before[1] < LEAVING_YARDS
            or distance < FOLLOW_FROM):
        return state
    name = getattr(state.combat_target, 'name', None) or getattr(state.combat_target, 'entry_id', 'target')
    if any(p.distance_to(me) <= ALONE_YARDS or p.distance_to(at) <= ALONE_YARDS for p in others):
        log(f'{name} is moving away ({before[1]:.0f} -> {distance:.0f} yards), but other enemies '
            'are near; not following')
        return state
    log(f'{name} is moving away ({before[1]:.0f} -> {distance:.0f} yards); turning and following '
        'to keep it in range')
    from wotlkbuddy.combat.mage_tactics import backward_pulse
    face = getattr(driver, 'face_combat_target', None)
    for _ in range(MAX_STEPS):
        if callable(face):
            state = face(state)
        backward_pulse(driver, sleep, STEP_SECONDS, 'forward')
        state = fresh(state)
        if not state.player.in_combat and state.combat_target is None:
            break
        me, at, _ = target_and_others(state, driver)
        if me is None or at is None or me.distance_to(at) <= FOLLOW_FROM - 4:
            break
    if callable(face):
        state = face(state)
    if me is not None and at is not None:
        _LAST_SEEN[guid] = (now(), me.distance_to(at))
    return state


BACK_SOON_SECONDS = 4.      # an enemy that flees for help, or one still on its way


def face_until_in_range(state, *, driver, fresh, log):
    """Keep facing his target while it is out of range, instead of giving the fight up.

    Hillsbrad farmers run at 30% health and come back. Live 20261224-180421 and
    three times that day: 'Verified attacker is outside Fireball range', the
    fight dropped and picked up again. Someone else on him ends the wait.
    """
    from wotlkbuddy.combat.crowd_control import others_on_him
    guid, face = state.player.target_guid, getattr(driver, 'face_combat_target', None)
    said = False
    for _ in range(int(BACK_SOON_SECONDS / .3)):
        target = state.combat_target
        if (target is None or target.dead or target.fireball_in_range is not False
                or state.player.target_guid != guid or not state.player.in_combat or others_on_him(state, driver)):
            break
        if not said:
            log(f'{getattr(target, "name", None) or target.entry_id} is out of range; facing it until it comes back')
            said = True
        if callable(face):
            state = face(state)
        state = fresh(state, .3)
    return state


def close_then_health(state, *, driver, fresh, log, sleep):
    """Follow a retreating target, close on a shooter, then the defence's
    range-checked target health."""
    from wotlkbuddy.questing.defense import verified_defensive_health
    state = follow_retreating(state, driver=driver, fresh=fresh, log=log, sleep=sleep)
    state = close_on_shooter(state, driver=driver, fresh=fresh, log=log, sleep=sleep)
    state = face_until_in_range(state, driver=driver, fresh=fresh, log=log)
    if state.combat_target is None:
        return state, 0
    return state, verified_defensive_health(state)
