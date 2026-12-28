"""Blink: 20 yards forward, at once, 15 seconds apart.

It sat on the bar from level 20 and was never pressed (the operator, 20261223).
His recording 20261215-231117: 19.4 yards exactly where he faced, for 88 mana.

In a fight it is the answer when Frost Nova is on cooldown and a slowed enemy
stands on him: straight past it, then the turn back costs nothing, because the
global cooldown has to run out anyway. On the road it saves three seconds on
open straight ground, from mana he has to spare (live/travel_blink.py).
"""
from math import cos, hypot, sin

from wotlkbuddy.game.types import Vec3

BLINK_YARDS = 20.
SLOWED = frozenset({'Frostbolt', 'Chilled', 'Cone of Cold'})
FROZEN = frozenset({'Frost Nova', 'Frostbite'})     # Frostbite: a chill of his froze it, 5 seconds
ON_HIM = 6.             # yards: it is hitting him
GRAY_QUIET = 10.
QUIET = 25.             # yards round the landing: nobody else to wake
STILL_WHOLE = .85       # above this one enemy is not worth a global cooldown
NEARLY_DEAD = .25
NOVA_SOON_MS = 1500


def ready_blink(state):
    if (state.truncated or state.player.dead or getattr(state, 'actionbar_page', None) != 1
            or getattr(state, 'current_cast_remaining_ms', 0) or getattr(state, 'fireball_cast_remaining_ms', 0)
            or getattr(state, 'spell_targeting', None)):
        return None
    found = [a for a in state.action_spells if a.name == 'Blink' and a.usable
             and a.cooldown_ms == 0 and 1 <= a.slot <= 10]
    return found[0] if len(found) == 1 else None


def landing(where, yards=BLINK_YARDS):
    at = where.position
    return Vec3(at.x+yards*cos(where.facing_rad), at.y+yards*sin(where.facing_rad), at.z)


def nobody_near(point, mobs, yards):
    return all(hypot(m.position.x-point.x, m.position.y-point.y) > yards
               or abs(m.position.z-point.z) > 12 for m in mobs)


def blink_past(state, *, driver, fresh, log):
    """Leave a frozen or slowed melee attacker 14 yards or more behind, or change nothing.

    The operator 20261224: once an enemy is frozen, Blink away and go on casting.
    """
    target, cast = state.combat_target, getattr(driver, 'cast_blink', None)
    if (not callable(cast) or target is None or target.dead or target.attacks_player is not True
            or not state.player.in_combat or ready_blink(state) is None
            or not (SLOWED | FROZEN).intersection(state.target_auras)
            or target.health <= NEARLY_DEAD*max(1, target.max_health)
            or not FROZEN.intersection(state.target_auras) and any(a.name == 'Frost Nova' and a.cooldown_ms <= NOVA_SOON_MS for a in state.action_spells)):
        return state
    frozen = bool(FROZEN.intersection(state.target_auras))
    locate, clear = getattr(driver, 'combat_position', None), getattr(driver, 'direct_path_clear', None)
    awareness = getattr(driver, 'awareness', None)
    if not callable(locate) or not callable(clear) or awareness is None:
        return state
    from wotlkbuddy.combat.mob_roles import holds_nova_for_casts
    from wotlkbuddy.questing.defense import seen_attackers
    where = locate(state)
    _, enemies, unknown = awareness.survey(state, where, probe=False)
    him = where.position
    fighting = {state.player.target_guid, *seen_attackers(driver)}
    beside = [m for m in enemies if m.guid in fighting and m.position.distance_to(him) <= ON_HIM
              and not holds_nova_for_casts(m.entry)]
    if (not any(m.guid == state.player.target_guid for m in beside)
            or not frozen and len(beside) < 2 and state.player.health > STILL_WHOLE*state.player.max_health):
        return state
    there = landing(where)
    others = [m for m in (*enemies, *unknown) if m.guid not in fighting]
    # One far below him notices him only up close (live 20261228-000131: 'held' for a level 15).
    from wotlkbuddy.questing.encounter import gray_to
    gray = [m for m in others if gray_to(state.player, m)]
    refusal = ('another enemy is near the landing' if not (
                   nobody_near(there, [m for m in others if m not in gray], QUIET) and nobody_near(there, gray, GRAY_QUIET))
               else '' if clear(him, there) else 'the way ahead is not open for 20 yards')
    if refusal:
        if getattr(driver, 'blink_refused', None) != state.player.target_guid:
            driver.blink_refused = state.player.target_guid
            log(f'Blink held: {refusal}')
        return state
    cast(state)
    for _ in range(4):
        state = fresh(state)
        moved = locate(state).position.distance_to(him)
        if moved > BLINK_YARDS/3 or not state.player.in_combat or state.player.dead:
            break
    why = 'it is frozen' if frozen else 'Frost Nova is on cooldown and it is slowed'
    log(f'Blink past {target.entry_id}: {why}; moved {moved:.0f} yards'
        + ('' if moved > BLINK_YARDS/3 else ' (it did not take him away)'))
    driver.blinked_away = moved > BLINK_YARDS/3
    return state
