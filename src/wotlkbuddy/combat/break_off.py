"""Too many came: leave, while he still can.

Live 20270102-000545: one Grimtotem was pulled as 'three in that fight'; seven came in 33 seconds. He stood where he
was, cast Frostbolt at one after the other and died with Blink and Frost Nova ready. Nothing in the fight asked
whether it could still be won.

Three or more on him with more health together than he can burn down: Frost Nova on those at his side, then he runs,
with Blink as it is ready, by the way with the fewest enemies on it. The realm lets a creature go that has not been
hurt for a while and is away from its place (AzerothCore CanCreatureAttack), so he does not stop to cast. Those who
came count as one pull from then on (questing/lost_fights).
"""
from dataclasses import replace
from math import cos, hypot, pi, sin
from time import monotonic

from wotlkbuddy.live.control import LiveControlError

MANY = 3
BURNS = 2.              # times the health he has now: what he can burn down before they have him
FAR = (90., 60.)        # yards to run
ENOUGH = 8.             # he gets away from where he was: if they still follow, again from there (live 20270102-045825: 9 yards, and he stopped)
LOOK_SECONDS = 1.
NO_WAY_SECONDS = 10.    # before he looks for a way again
LANDS_OFF = 15.         # yards from anyone who is not in the fight yet


class _Free(Exception):
    """Nobody is on him any more."""


def too_many(state, driver, log):
    """Those on him, his target among them, when he cannot win against them; else ()."""
    from wotlkbuddy.combat.crowd_control import others_on_him
    from wotlkbuddy.questing.ward import current
    target = state.combat_target
    if current() is not None or getattr(state, 'swimming', None) is True or state.player.dead:
        return ()
    others = others_on_him(state, driver, log)
    his = target is not None and not target.dead and target.attacks_player is True
    if len(others)+his < MANY:
        return ()
    total = sum(e.health for e in others)+(target.health if his else 0)
    return others if total > BURNS*state.player.health else ()


def way_out(where, followers, find_path, crowd):
    """The walk with the fewest enemies on it, away from those on him, or None."""
    at, started, best = where.position, monotonic(), None
    near = crowd.fights([at]) if crowd is not None else set()
    for far in FAR:
        goals = [on_the_ground(where, far, k*pi/8) for k in range(16)]

        def cost(path):
            behind = sum(min(0., hypot(p.x-e.position.x, p.y-e.position.y)-hypot(at.x-e.position.x, at.y-e.position.y))
                         for p in path[1:2] for e in followers)
            return (len(crowd.fights(path)-near) if crowd is not None else 0)*40.-behind*5.
        straight = sorted((cost(steps(at, g)), i) for i, g in enumerate(goals))
        for _, i in straight:
            if monotonic()-started > LOOK_SECONDS:
                break
            path = tuple(find_path(at, goals[i]) or ())
            length = sum(a.distance_to(b) for a, b in zip(path, path[1:]))
            if len(path) < 2 or path[-1].distance_to(at) < far*.6 or length > far*1.6:
                continue
            dense = [q for a, b in zip(path, path[1:]) for q in between(a, b)]
            price = cost((at, *dense))+length-far
            if best is None or price < best[0]:
                best = price, path
            if price < 20.:
                break
        if best:
            return best[1]
    return None


def on_the_ground(where, far, heading):
    from wotlkbuddy.navigation.realm_terrain import default_atlas
    p, atlas = where.position, default_atlas()
    x, y = p.x+far*cos(heading), p.y+far*sin(heading)
    z = atlas.height(where.map_id, x, y) if atlas is not None else None
    return type(p)(x, y, p.z if z is None or abs(z-p.z) > far/2 else z)


def between(a, b, step=8.):
    n = max(1, int(a.distance_to(b)//step)+1)
    return [type(a)(a.x+(b.x-a.x)*i/n, a.y+(b.y-a.y)*i/n, a.z+(b.z-a.z)*i/n) for i in range(1, n+1)]


def steps(a, b):
    return [a, *between(a, b)]


def hold_them(state, driver, followers, where, log):
    """Frost Nova on the fighters at his side; he is off before it shows."""
    from wotlkbuddy.combat.mob_roles import holds_nova_for_casts
    cast = getattr(driver, 'cast_frost_nova', None)
    beside = [e for e in followers if e.position.distance_to(where.position) <= 8. and not holds_nova_for_casts(e.entry)]
    ready = [a for a in state.action_spells if a.name == 'Frost Nova' and a.usable and a.cooldown_ms == 0
             and a.in_range is not False and a.key in '1234567890']
    if not beside or not ready or not callable(cast) or state.current_cast_remaining_ms or state.fireball_cast_remaining_ms:
        return
    try:
        cast(state, ready[0].spell_id)
        log('Frost Nova on those at his side, then away')
    except LiveControlError as exc:
        log(f'Frost Nova not cast ({exc}); away without it')


def ground_for_blink(driver, on_him):
    """Blink's ground check while he runs for it: those behind him do not matter, others where he lands do."""
    from wotlkbuddy.live.travel_blink import WORTH_IT, reach

    def ground(state, where):
        at, clear = where.position, getattr(driver, 'direct_path_clear', None)
        there = reach(where.map_id, at, where.facing_rad)
        if not callable(clear) or hypot(there.x-at.x, there.y-at.y) < WORTH_IT or not clear(at, there):
            return False
        _, enemies, _ = driver.awareness.survey(state, where, probe=False)
        return all(e.guid in on_him or e.position.distance_to(there) > LANDS_OFF for e in enemies)
    return ground


def run(state, path, *, driver, fresh, log, on_him):
    """(newest state, yards he got away)."""
    from wotlkbuddy.live.world_travel import follow_world_path, validate_nav_path
    newest = [state]
    start = driver.combat_position(state)

    def sample():
        newest[0] = seen = fresh(newest[0], .05)
        where = driver.combat_position(seen)
        if not seen.player.in_combat:
            raise _Free
        return replace(seen, player=replace(seen.player, in_combat=False)), where

    def glance(snapshot, radius):
        return driver.fast_travel_observe(snapshot, radius)[0], False
    keyboard, kept = driver.keyboard, getattr(driver.keyboard, 'blink', None)
    try:
        if kept is not None:
            keyboard.blink = ground_for_blink(driver, on_him), kept[1]
        report = follow_world_path(
            validate_nav_path(path, start.position, path[-1], max_step=18.), sample=sample, keyboard=keyboard,
            stop_requested=driver.emergency_stop_requested, expected_quest_id=None, expected_map_id=start.map_id,
            waypoint_spacing=18., continuous_forward=True, fast_observe=glance, max_recoveries=0, fleeing=True,
            progress=lambda text: log(text) if text.startswith('Blink') else None)
        if report.stopped_reason != 'complete':
            log(f'The run stopped: {report.stopped_reason}')
    except _Free:
        pass
    finally:
        if kept is not None:
            keyboard.blink = kept
    state = fresh(newest[0], .05)       # raises when he died or the operator took over
    return state, driver.combat_position(state).position.distance_to(start.position)


def break_off(state, *, driver=None, fresh=None, log=None, now=monotonic, **_):
    """Run when too many are on him; raises 'Unsafe encounter' once he is free of them."""
    find_path, observe = getattr(driver, 'combat_way', None), getattr(driver, 'fast_travel_observe', None)
    if (not callable(find_path) or not callable(observe) or getattr(driver, 'keyboard', None) is None
            or not state.player.in_combat or now() < getattr(driver, 'no_way_until', 0.)):
        return state
    followers = too_many(state, driver, log)
    if not followers:
        return state
    from wotlkbuddy.live.world_position import observed_race_token
    from wotlkbuddy.navigation.crowd_model import Crowd
    from wotlkbuddy.questing.hunt_routes import remember_pack
    from wotlkbuddy.questing.lost_fights import remember_pack as one_pull
    guids = frozenset((state.player.target_guid, *(e.guid for e in followers)))
    try:
        where = driver.combat_position(state)
        path = way_out(where, followers, find_path, Crowd(where.map_id, state.player.level, observed_race_token(state)))
    except (OSError, ValueError, RuntimeError, TimeoutError):
        path = None
    if path is None:
        driver.no_way_until = now()+NO_WAY_SECONDS
        log(f'{len(guids)} on him and no way out; fighting here')
        return state
    log(f'Too many: {len(guids)} on him with {state.player.health} health left; running '
        f'{sum(a.distance_to(b) for a, b in zip(path, path[1:])):.0f} yards until they give up')
    one_pull(state.player.guid, state.player.level, guids, lambda _: None)
    remember_pack(driver, [e.position for e in followers], now())
    hold_them(state, driver, followers, where, log)
    state, yards = run(state, path, driver=driver, fresh=fresh, log=log, on_him=guids)
    if not state.player.in_combat:
        log(f'Got away from them after {yards:.0f} yards')
        driver.linked_fight = None
        raise LiveControlError(f'Unsafe encounter: {len(guids)} came and he ran clear of them; another way')
    log(f'Ran {yards:.0f} yards and is still followed')
    if yards < ENOUGH:
        driver.no_way_until = now()+NO_WAY_SECONDS
    return state


__all__ = ['break_off', 'too_many', 'way_out']
