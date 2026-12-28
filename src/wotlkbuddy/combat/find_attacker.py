"""Who is hitting him, when nothing he has targeted is.

Live 20261228-063455, the Venture Co. camp in Stonetalon: the Logger he was fighting ran
off, a second one threw axes at him from 29 yards, and he pressed Tab, looked around and
stood there from 642 health down to 112. The game client says whom each creature is
after, where it stands and how much health it has: turn to that one and fight it.
"""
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
    from wotlkbuddy.combat.crowd_control import protected_control_target, select_exact
    from wotlkbuddy.live.face_point import face_point
    from wotlkbuddy.questing.encounter import Enemy
    found = nearby(state, driver)
    if found is None or not state.player.in_combat:
        return state, False
    rows, here = found
    fight = getattr(driver, 'linked_fight', None)
    held = getattr(getattr(fight, 'secondary', None), 'guid', None)
    after_him = sorted((m for m in rows if getattr(m, 'on_him', None) is True and m.health
                        and m.position.distance_to(here) <= REACH),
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
            return state, True
        if state.player.target_guid == mob.guid and not protected_control_target(state, driver):
            log(f'{name or mob.entry} is hitting him from {mob.position.distance_to(here):.0f} yards; fighting it')
            return state, True
    return state, False
