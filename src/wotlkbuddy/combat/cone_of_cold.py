"""Cone of Cold: two or more in front of him, hurt and slowed to half speed at once, every 10 seconds.

The operator 20261227, after three Kolkar beat him down: 'could have used blizzard, blink,
cone of cold'. All eleven buttons are taken, so it is cast by name; the addon reads no
cooldown for it, so the time is kept here.
"""
from math import atan2, cos, pi, sin
from time import monotonic

LEVEL = 26
COOLDOWN = 10.3
REACH = 9.              # yards; the spell reaches 10
HALF_ANGLE = pi/4       # it covers 104 degrees; a little less, as they move
UNKNOWN_AFTER = 3       # tries without effect: he has not learned it
MANA_SHARE = .1         # of a full bar; it costs a little less


def in_the_cone(state, driver):
    """Those on him that it would hit, or () when it would also wake his sheep for only two."""
    where = driver.combat_position(state)
    _, enemies, _ = driver.awareness.survey(state, where, probe=False)
    sheep = getattr(getattr(getattr(driver, 'linked_fight', None), 'secondary', None), 'guid', None)

    def ahead(m):
        turn = atan2(m.position.y-where.position.y, m.position.x-where.position.x)-where.facing_rad
        return (m.health > 0 and m.position.distance_to(where.position) <= REACH
                and abs(atan2(sin(turn), cos(turn))) <= HALF_ANGLE)
    hit = [m for m in enemies if ahead(m)]
    awake = tuple(m for m in hit if m.guid != sheep
                  and (m.guid == state.player.target_guid or getattr(m, 'on_him', None) is True))
    # With three more beating him the sheep is no longer worth the spell.
    return awake if len(awake) >= 3 or all(m.guid != sheep for m in hit) else ()


def cone_of_cold(state, *, driver, fresh, log, now=monotonic):
    from wotlkbuddy.combat.blink import FROZEN
    level, resources = getattr(state.player, 'level', 0), getattr(state, 'resources', None)
    if (not isinstance(level, int) or level < LEVEL or getattr(driver, 'cone_unknown', 0) >= UNKNOWN_AFTER
            or now()-getattr(driver, 'last_cone', -1e9) < COOLDOWN
            or not state.player.in_combat or state.player.dead or state.truncated
            or resources is None or resources.mana < MANA_SHARE*resources.max_mana
            or FROZEN.intersection(state.target_auras)          # it would break the root
            or state.current_cast_remaining_ms or state.fireball_cast_remaining_ms
            or not callable(getattr(driver, 'combat_position', None)) or getattr(driver, 'awareness', None) is None):
        return state
    hit = in_the_cone(state, driver)
    if len(hit) < 2:
        return state
    for _ in range(8):          # the global cooldown would swallow it
        if not any(a.name == 'Frostbolt' and a.cooldown_ms > 0 for a in state.action_spells):
            break
        state = fresh(state, .15)
        if state.player.dead or not state.player.in_combat or state.resources is None:
            return state
    before = state.resources.mana
    driver.last_cone = now()
    driver.chat('/cast Cone of Cold')
    for _ in range(4):
        state = fresh(state, .12)
        if 'Cone of Cold' in state.target_auras or state.resources is not None and state.resources.mana < before-20:
            driver.cone_unknown = 0
            log(f'Cone of Cold on {len(hit)} attackers')
            return state
        if state.player.dead or not state.player.in_combat:
            return state
    driver.cone_unknown = getattr(driver, 'cone_unknown', 0)+1
    log('Cone of Cold did not go off')
    return state
