"""Who is hitting him, when nothing he has targeted is.

Live 20261228-063455, the Venture Co. camp in Stonetalon: the Logger he was fighting ran
off, a second one threw axes at him from 29 yards, and he pressed Tab, looked around and
stood there from 642 health down to 112. The game client says whom each creature is
after, where it stands and how much health it has: turn to that one and fight it.
"""
from time import sleep as real_sleep

from wotlkbuddy.live.control import LiveControlError

REACH = 40.             # yards; one farther off is out of every spell's range
GONE_SECONDS = 1.       # not seen for this long: one missed reading does not end a fight


def nearby(state, driver):
    """(creatures, his position) read from the client, or None when that is not possible now."""
    awareness, locate = getattr(driver, 'awareness', None), getattr(driver, 'combat_position', None)
    if not callable(getattr(awareness, 'read', None)) or not callable(locate):
        return None
    try:
        here = locate(state).position
        return awareness.read(state, here), here
    except (OSError, ValueError, RuntimeError, TimeoutError, LiveControlError):
        return None


def on_him(state, driver):
    """GUIDs of all within reach that have him as their target.

    Live 20261228-074748: he watched the sheep for eight seconds, too short for a
    bandage, while a Foreman nobody had noted threw torches at him.
    """
    found = nearby(state, driver)
    return set() if found is None else {
        m.guid for m in found[0] if getattr(m, 'on_him', None) is True and m.health != 0
        and m.position.distance_to(found[1]) <= REACH}


def has_left(state, enemy, driver, seen, now):
    """The enemy he was fighting is dead, out of sight, or far off and after somebody else.

    `seen` is when it was last there (None at first); returns (left, seen).
    """
    found = nearby(state, driver)
    if found is None:
        return False, now
    rows, here = found
    row = next((m for m in rows if m.guid == enemy.guid), None)
    if row is not None and row.health != 0 and (getattr(row, 'on_him', None) is True
                                           or row.position.distance_to(here) <= REACH):
        return False, now
    seen = now if seen is None else seen
    return now-seen >= GONE_SECONDS, seen


def let_go(state, fight, driver, log, now):
    """An enemy that has left does not hold up the fight with the others.

    Live 20261228-040248 and -063455: it had run off, and he sheeped the last one
    again and again to finish it first, for a minute and a half.
    """
    if fight.primary_dead or fight.opening_aggro or not state.player.in_combat:
        return
    fight.primary_dead, fight.primary_seen = has_left(state, fight.primary, driver, fight.primary_seen, now)
    if fight.primary_dead:
        log('The one he was fighting is dead or gone; the next one now')


def find_attacker(state, *, driver, fresh, log):
    """Turn to the nearest one that has him as its target, and select it. (state, True) when he did."""
    state, enemy = turn_to_one_on_him(state, driver=driver, fresh=fresh, log=log)
    return state, enemy is not None


def turn_to_one_on_him(state, *, driver, fresh, log, skip=()):
    """(state, the enemy he now has selected), or (state, None) when none of them could be."""
    from wotlkbuddy.combat.crowd_control import protected_control_target, select_exact
    from wotlkbuddy.live.face_point import face_point
    from wotlkbuddy.questing.encounter import Enemy
    found = nearby(state, driver)
    if found is None or not state.player.in_combat:
        return state, None
    rows, here = found
    fight = getattr(driver, 'linked_fight', None)
    held = getattr(getattr(fight, 'secondary', None), 'guid', None)
    after_him = sorted((m for m in rows if getattr(m, 'on_him', None) is True and m.health
                        and m.guid not in skip and m.position.distance_to(here) <= REACH),
                       key=lambda m: (m.guid == held, m.position.distance_to(here)))
    for mob in after_him:
        name = getattr(driver.awareness, 'names', {}).get(mob.entry, '')
        enemy = Enemy(mob.guid, mob.entry, name, mob.position, mob.level, 'unknown', mob.health)
        if hasattr(getattr(driver, 'keyboard', None), 'key_down'):
            try:
                state = face_point(mob.position, capture=lambda: fresh(state, .05), keyboard=driver.keyboard,
                                   position=driver.combat_position,
                                   stop_requested=lambda: driver.emergency_stop_requested()
                                   or not driver.wow_is_foreground())
            except LiveControlError:
                state = fresh(state)        # knocked about while he turned; he may still be able to select it
        state = select_exact(state, enemy, driver=driver, fresh=fresh)
        if not state.player.in_combat or state.player.dead:
            return state, enemy
        if state.player.target_guid == mob.guid and not protected_control_target(state, driver):
            log(f'{name or mob.entry} is hitting him from {mob.position.distance_to(here):.0f} yards; fighting it')
            return state, enemy
    return state, None


STILL_HIDDEN = 20.      # seconds; one he could not see just before is no better than the one he cannot see now


def leave_the_hidden_one(state, *, driver, fresh, log, hidden, sleep=real_sleep):
    """His target cannot be seen from here: fight another one that is on him, or step to where he sees it.

    Live 20261228-202656, Bael Modan: a Rifleman 21 yards off behind a wall was his
    target, a Soldier stood beside him. Twenty-five Frostbolts in a row were refused
    ('Target not in line of sight'), for a minute, until the Soldier had killed him.
    Live 20261229-053000: an Engineer and a Builder, neither in sight, and he turned from
    one to the other 350 times in 40 minutes. When he can see none of them he steps.
    """
    from wotlkbuddy.combat.crowd_control import LinkedFight
    guid = state.player.target_guid
    if not state.player.in_combat or not guid or not hidden(guid):
        return state
    fight = getattr(driver, 'linked_fight', None)
    fight = fight if isinstance(fight, LinkedFight) else None
    asleep = {fight.secondary.guid} if fight and not fight.primary_dead else set()
    after_him = on_him(state, driver)
    if asleep and fight.primary.guid == guid and not after_him-asleep and nearby(state, driver) is not None:
        return wake_the_sheep(state, fight, driver=driver, fresh=fresh, log=log)
    unseen = {m for m in after_him if hidden(m, STILL_HIDDEN)}
    if after_him-asleep-unseen-{guid}:
        log('No clear line to his target from here; fighting the one that is on him first')
        state, enemy = turn_to_one_on_him(state, driver=driver, fresh=fresh, log=log, skip={guid, *asleep, *unseen})
        if enemy is not None and fight and not fight.primary_dead and fight.primary.guid == guid:
            fight.remaining = (fight.primary, *(m for m in fight.remaining if m.guid != enemy.guid))
            fight.primary, fight.primary_seen = enemy, None
        return state
    return step_to_see(state, driver=driver, fresh=fresh, log=log, sleep=sleep)


def wake_the_sheep(state, fight, *, driver, fresh, log):
    """The one he meant to kill first is out of sight and not after him: fight the sheep, which is all there is.

    Live 20270102-060110, a slope in Boulderslide Cavern: a hump hid the Rock Keeper behind the sheeped Geomancer. It
    had not noticed him; he cast at it, refused each time, and sheeped the Geomancer again whenever it woke.
    """
    from wotlkbuddy.combat.crowd_control import exact_hostile, select_exact
    from wotlkbuddy.questing.defense import note_opened
    primary, asleep = fight.primary, fight.secondary
    state = select_exact(state, asleep, driver=driver, fresh=fresh)
    if exact_hostile(state, asleep):
        driver.linked_fight = None
        note_opened(driver, asleep.guid)
        log(f'{primary.name or primary.entry} cannot be seen from here and is not after him; fighting the sheeped '
            f'{asleep.name or asleep.entry} instead')
    return state


SIDE_ROOM = 12.         # yards: a step does not end this close to somebody who is not in the fight


def step_to_see(state, *, driver, fresh, log, sleep):
    """Two steps toward a target he has no line to; back from it when others stand there, so that it follows."""
    from wotlkbuddy.combat.close_in import STEP_SECONDS, target_and_others
    from wotlkbuddy.combat.mage_tactics import backward_pulse
    from wotlkbuddy.game.types import Vec3
    clear, face = getattr(driver, 'direct_path_clear', None), getattr(driver, 'face_combat_target', None)
    if not callable(clear) or not callable(face):
        return state
    state = face(state)
    me, at, others = target_and_others(state, driver)
    if me is None or at is None or me.distance_to(at) < 1:
        return state
    # Two 0.4 s steps: 5.6 yards forward at a run, 3.6 backward.
    for direction, yards in (('forward', 5.6), ('backward', -3.6)):
        f = yards/me.distance_to(at)
        end = Vec3(me.x+(at.x-me.x)*f, me.y+(at.y-me.y)*f, me.z+(at.z-me.z)*max(0., f))
        if any(p.distance_to(end) < min(SIDE_ROOM, p.distance_to(me)) for p in others) or clear(me, end) is not True:
            continue
        log(f'No clear line to his target from here; stepping {direction} until he sees it')
        for _ in range(2):
            backward_pulse(driver, sleep, STEP_SECONDS, direction)
            state = fresh(state, .05)
        return state
    return fresh(state, .5)
