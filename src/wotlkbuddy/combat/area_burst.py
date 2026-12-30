"""Two or more beside him: Frost Nova, Cone of Cold and Arcane Explosion until they are down.

The operator 20261230: 'he wasnt using frost nova, cone of cold, or blizzard, but these would be useful for
dealing out lots of damage'. Live 20261230-205519 he died five times to three Grimtotem at once: a Fireball
every ten seconds, pushed back by every blow, and sheep and wards seen to in between. Arcane Explosion (rank 3
at 30) does about 105 to each within ten yards, at once, every 1.5 seconds: to two of them twice what his
Fireball does to one. Nova, steps back and Blizzard stay the first answer to fighters (mage_tactics).
"""
from time import monotonic

from wotlkbuddy.combat.blizzard import TOTEM_HEALTH

LEVEL, STRONG_LEVEL = 14, 30    # its first rank; the rank that is worth it for two
REACH = 9.                      # yards; the spell reaches 10
WAKES = 11.                     # one this near that is not in the fight would join it
MANA_SHARE = .1
UNKNOWN_AFTER = 3               # tries without effect: he has not learned it


def beside_him(state, driver):
    """(those on him within reach and awake, why Arcane Explosion must wait or None)"""
    from wotlkbuddy.questing.encounter import gray_to
    where = driver.combat_position(state)
    _, enemies, unknown = driver.awareness.survey(state, where, probe=False)
    sheep = getattr(getattr(getattr(driver, 'linked_fight', None), 'secondary', None), 'guid', None)

    def gap(m):
        return m.position.distance_to(where.position)

    def on_him(m):
        return m.guid == state.player.target_guid or getattr(m, 'on_him', None) is True
    near = [m for m in enemies if m.health > TOTEM_HEALTH and on_him(m) and m.guid != sheep and gap(m) <= REACH]
    if len(near) < 3 and any(m.guid == sheep and gap(m) <= WAKES for m in enemies):
        return near, 'the sheep'
    idle = any(gap(m) <= WAKES and getattr(m, 'health', 1) > TOTEM_HEALTH and m.guid != sheep and not on_him(m)
               and not gray_to(state.player, m) for m in (*enemies, *unknown))
    return near, 'one that is not in the fight' if idle else None


def after_the_cooldown(state, fresh):
    for _ in range(10):
        if not any(a.name == 'Frostbolt' and a.cooldown_ms > 0 for a in state.action_spells):
            break
        state = fresh(state, .15)
        if state.player.dead or not state.player.in_combat or state.truncated:
            break
    return state


def area_burst(state, *, driver, fresh, log, now=monotonic):
    """One area spell when there are enough of them; driver.area_cast says that this beat is spent."""
    from wotlkbuddy.combat.cone_of_cold import cone_of_cold
    driver.area_cast = False
    level, resources = getattr(state.player, 'level', 0), getattr(state, 'resources', None)
    if (not isinstance(level, int) or level < LEVEL or not state.player.in_combat or state.player.dead
            or getattr(state, 'truncated', False) or resources is None or resources.mana < MANA_SHARE*resources.max_mana
            or state.current_cast_remaining_ms or state.fireball_cast_remaining_ms
            or not callable(getattr(driver, 'combat_position', None)) or getattr(driver, 'awareness', None) is None):
        return state
    near, waits = beside_him(state, driver)
    if len(near) < 2:
        return state
    before = getattr(driver, 'last_cone', None)
    state = cone_of_cold(state, driver=driver, fresh=fresh, log=log, now=now)
    if getattr(driver, 'last_cone', None) != before and not getattr(driver, 'cone_unknown', 0):
        driver.area_cast = True
        return state
    if (waits or len(near) < (2 if level >= STRONG_LEVEL else 3)
            or getattr(driver, 'explosion_unknown', 0) >= UNKNOWN_AFTER):
        return state
    state = after_the_cooldown(state, fresh)
    if state.player.dead or not state.player.in_combat or state.truncated or state.resources is None:
        return state
    mana = state.resources.mana
    driver.chat('/cast Arcane Explosion')
    for _ in range(4):
        state = fresh(state, .12)
        if state.player.dead or not state.player.in_combat or state.resources is None:
            return state
        if state.resources.mana < mana-20:
            driver.explosion_unknown = 0
            driver.area_cast = True
            log(f'Arcane Explosion on {len(near)} attackers')
            return state
    driver.explosion_unknown = getattr(driver, 'explosion_unknown', 0)+1
    log('Arcane Explosion did not go off')
    return state


def spent(driver):
    """True once after an area spell: no Fireball in the same beat."""
    done, driver.area_cast = getattr(driver, 'area_cast', False) is True, False
    return done
