"""Clear the mobs guarding an objective, one at a time, from outside the camp.

Ten Dalaran Apprentices stand around the Border Crossings crate, five within
20 yards of it and several about 10 yards from each other. Walking to the
crate meant three to five casters at once, and Frost Nova does not stop a
caster. A level 17 mage beats one or two of them easily. So:

1. List the mobs that would notice the character standing at the objective
   (each mob's notice range is ~20 yards, a yard less per level below the
   character).
2. For the one with the fewest neighbours, find a firing spot 26-30 yards
   from it that every other mob is out of range of, reachable by a route
   that also stays out of every mob's range. Higher ground is preferred: it
   gives line of sight over the camp.
3. Rest to full, walk there, pull it with a ranged opener and let the normal
   defensive combat finish it (a neighbour that comes along is sheeped).
4. Repeat until nothing guards the objective; then the caller walks in.

It never pulls from inside a mob's notice range and never walks through the
camp. When no safe firing spot exists for any guard it says so and stops.
"""
from __future__ import annotations

from math import cos, pi, sin
from time import monotonic

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError

NOTICE_BASE = 20.
ASSIST = 10.
FIRING_RADII = (27., 29., 25.)
ANGLES = 16
SPOT_MARGIN = 4.
PATH_MARGIN = 3.
CAMP_RADIUS = 55.
MAX_PULLS = 8
MAX_WALK_FAILURES = 3
BUDGET_SECONDS = 900.


def notice_range(player_level, mob_level):
    """Approximate aggro radius: 20 yards at equal level, a yard per level."""
    return max(5., min(45., NOTICE_BASE + (mob_level - player_level)))


def _flat(a, b):
    return ((a.x - b.x) ** 2 + (a.y - b.y) ** 2) ** .5


def camp_guards(enemies, objective, player_level, map_id=None):
    """Ordinary mobs that would notice the character standing at the objective.

    Not one behind a wall or on another floor: at the keep's Dusty Shelf that
    was the whole building.
    """
    from wotlkbuddy.questing.isolation import apart
    from wotlkbuddy.questing.sight import walled
    return [e for e in enemies
            if e.classification in ('normal', 'unknown') and e.level
            and _flat(e.position, objective) <= notice_range(player_level, e.level) + 2
            and not apart(e.position, objective) and not walled(map_id, e.position, objective)]


def neighbours(enemy, enemies):
    return sum(1 for o in enemies if o.guid != enemy.guid and _flat(o.position, enemy.position) <= ASSIST)


def outside_everyone(point, enemies, player_level, margin, *, except_guid=None):
    return all(_flat(point, o.position) > notice_range(player_level, o.level or player_level) + margin
               for o in enemies if o.guid != except_guid)


def firing_spots(nav, map_id, target, enemies, player_level):
    """Mesh points 25-29 yards from `target`, clear of every other mob, high first."""
    spots = []
    for radius in FIRING_RADII:
        for i in range(ANGLES):
            angle = 2 * pi * i / ANGLES
            raw = Vec3(target.position.x + radius * cos(angle),
                       target.position.y + radius * sin(angle), target.position.z)
            try:
                point = nav.nearest_point(map_id, raw)
            except (OSError, ValueError, RuntimeError, TimeoutError):
                point = None
            if point is None or _flat(point, raw) > 4 or abs(point.z - target.position.z) > 12:
                continue
            reach = _flat(point, target.position)
            if not 22 <= reach <= 30:
                continue
            if not outside_everyone(point, enemies, player_level, SPOT_MARGIN, except_guid=target.guid):
                continue
            # Out of the target's own range too, so the opener is the pull.
            if reach <= notice_range(player_level, target.level or player_level) + 1:
                continue
            spots.append(point)
    # Higher ground first (sight over the camp), then the farther-out ring.
    return sorted(spots, key=lambda p: (-(p.z - target.position.z), -_flat(p, target.position)))


def safe_route(nav, map_id, start, spot, enemies, player_level):
    """A complete mesh route to `spot` that stays out of every mob's range."""
    try:
        path = nav.find_path(map_id, start, spot)
    except (OSError, ValueError, RuntimeError, TimeoutError):
        return None
    if not path or _flat(path[0], start) > 3 or _flat(path[-1], spot) > 3:
        return None
    if sum(_flat(a, b) for a, b in zip(path, path[1:])) > 260:
        return None
    route = (start, *path[1:]) if _flat(path[0], start) > .5 else tuple(path)
    if not legs_clear(nav, map_id, route):
        return None
    for a, b in zip(route, route[1:]):
        steps = max(1, int(_flat(a, b) // 3))
        for k in range(steps + 1):
            p = Vec3(a.x + (b.x - a.x) * k / steps, a.y + (b.y - a.y) * k / steps, a.z)
            if not keeps_clear(p, start, enemies, player_level):
                return None
    return route


def keeps_clear(point, start, enemies, player_level):
    """Outside every mob's range plus margin, or at least no closer than we
    already stand. Live, the character stood 18 y from an apprentice (inside
    its 17 y range plus margin), so every route failed at its first sample
    and no firing spot was ever used."""
    for o in enemies:
        limit = notice_range(player_level, o.level or player_level) + PATH_MARGIN
        here = _flat(point, o.position)
        if here <= limit and here < _flat(start, o.position) - .5:
            return False
    return True


def legs_clear(nav, map_id, route):
    """The walker refuses a leg that crosses blocked geometry; so does the plan."""
    check = getattr(nav, 'segment_clear', None)
    if not callable(check):
        return True
    try:
        return all(check(map_id, a, b) for a, b in zip(route, route[1:]))
    except (OSError, ValueError, RuntimeError, TimeoutError):
        return False


def sight_line(nav, map_id, spot, target):
    """Static line of sight where the collision atlas covers it, else a mesh hint."""
    from wotlkbuddy.questing.geometry_firing_route import static_visibility_hint
    from wotlkbuddy.questing.ranged_pull import ranged_approach_clear
    try:
        hint = static_visibility_hint(map_id, spot, target.position)
    except (OSError, ValueError, RuntimeError):
        hint = None
    if hint is not None:
        return bool(hint)
    try:
        return bool(ranged_approach_clear(nav, map_id, spot, target.position))
    except (OSError, ValueError, RuntimeError, TimeoutError):
        return False


PULL_REACH = 30.


def lone_guard_in_reach(guard, position, enemies, player_level):
    """In spell range, and no other mob would notice the character here."""
    return (_flat(guard.position, position) <= PULL_REACH
            and outside_everyone(position, enemies, player_level, 0., except_guid=guard.guid))


def potion_safe_guards(state, guards, camp, log, driver=None):
    """Leave out guards whose neighbours would come too, when there is no potion.

    The operator 20261221: two at once needs a healing potion or he dies.
    """
    from wotlkbuddy.questing.fight_verdict import pair_needs_potion, want_potions
    from wotlkbuddy.questing.isolation import apart
    kept = []
    for guard in guards:
        near = tuple(o for o in camp if o.guid != guard.guid and _flat(o.position, guard.position) <= ASSIST
                     and not apart(o.position, guard.position))
        if near and pair_needs_potion(state, state.player, (guard, *near)):
            log(f'Camp clearing: {guard.name} would bring {len(near)} more and there is no '
                'healing potion in the bags; not pulling two at once')
            continue
        kept.append(guard)
    if guards and not kept:
        want_potions(state, driver, (guards[0], *(o for o in camp if o.guid != guards[0].guid
                                                  and _flat(o.position, guards[0].position) <= ASSIST)))
    return kept


def plan_next_pull(nav, map_id, start, guards, enemies, player_level, refused=()):
    """(guard, spot, route) for the safest next pull, or None with a reason."""
    reasons = []
    for guard in sorted(guards, key=lambda e: (neighbours(e, enemies), _flat(e.position, start))):
        spots = firing_spots(nav, map_id, guard, enemies, player_level)
        if not spots:
            reasons.append(f'{guard.guid}: no firing spot outside the others')
            continue
        spots = [p for p in spots if all(_flat(p, r) > 3 for r in refused)]
        for spot in spots[:10]:
            route = safe_route(nav, map_id, start, spot, enemies, player_level)
            if route is None:
                continue
            if not sight_line(nav, map_id, spot, guard):
                continue
            return (guard, spot, route), ''
        reasons.append(f'{guard.guid}: no safe route with line of sight to its spots')
    return None, '; '.join(reasons) or 'no guards'


def pull_exact(state, enemy, *, driver, fresh, log):
    """Ranged opener on exactly `enemy`, then the normal defensive fight."""
    from wotlkbuddy.combat.crowd_control import exact_hostile, select_exact
    from wotlkbuddy.combat.runtime import selected_action
    from wotlkbuddy.questing.hunt_attack import observe_cast
    state = select_exact(state, enemy, driver=driver, fresh=fresh, max_tabs=4)
    if not exact_hostile(state, enemy):
        log(f'Camp clearing: could not target {enemy.name} {enemy.guid} exactly; skipping it')
        return state, False
    state = driver.face_combat_target(state)
    if state.player.in_combat:
        return driver.on_aggro(state), True
    awareness = getattr(driver, 'awareness', None)
    locate = getattr(driver, 'combat_position', None)
    if callable(locate) and callable(getattr(awareness, '_fresh', None)):
        from wotlkbuddy.questing.pull_windows import time_guard_pull
        where = locate(state)
        state, enemies, unknown = awareness.survey(state, where, probe=False)
        primary = next((m for m in enemies if m.guid == enemy.guid), None)
        if state.player.in_combat:
            return driver.on_aggro(state), True
        if not primary or any(_flat(m.position, where.position) < 25 or
                              _flat(m.position, primary.position) < 18 for m in unknown):
            return state, False
        state, current = time_guard_pull(state, primary, enemies, where, awareness=awareness,
            player_position=locate, sleep=awareness.sleep, log=log)
        if state.player.in_combat:
            return driver.on_aggro(state), True
        if (current is None or not exact_hostile(state, enemy) or
                not outside_everyone(where.position, current, state.player.level, 1, except_guid=enemy.guid)):
            return state, False
    action = selected_action(state, opening=True)
    if action is None:
        return state, False
    from wotlkbuddy.questing.fight_verdict import bars, rested_for
    if not rested_for(state.player, state.resources, (enemy,), bars(state, (enemy,))):
        log(f'Camp clearing: not rested for {enemy.name}: {state.player.health}/{state.player.max_health} health')
        return state, False
    log(f'Camp clearing: {action.name} on {enemy.name} {enemy.guid} from outside the camp')
    driver.cast_action_spell(state, action.spell_id)
    state = observe_cast(state, action=action, target_guid=enemy.guid, fresh=fresh)
    for _ in range(8):
        if state.player.in_combat:
            return driver.on_aggro(state), True
        if state.player.target_guid == enemy.guid and state.combat_target and state.combat_target.dead:
            driver.remember_defeated(state)
            return driver.drain_encounter_loot(state), True
        state = fresh(state, .35)
    return state, False


def clear_camp(state, objective, *, map_id, sample, driver, nav, capture, fresh, rest,
               walk, log, now=monotonic, budget=BUDGET_SECONDS, max_pulls=MAX_PULLS):
    """Pull the objective's guards one by one.

    True when nothing (or a single guard, which normal combat handles) is left;
    None when two or more remain and no safe pull exists; False otherwise.
    """
    awareness = getattr(driver, 'awareness', None)
    if awareness is None:
        return False
    started = now()
    pulls = 0
    refused = []
    while pulls < max_pulls and now() - started < budget:
        state, where = sample()
        if state.player.dead:
            return False
        if state.player.in_combat:
            state = driver.on_aggro(state)
            continue
        _, enemies, _ = awareness.survey(state, where, probe=False)
        camp = [e for e in enemies if _flat(e.position, objective) <= CAMP_RADIUS]
        guards = camp_guards(camp, objective, state.player.level, map_id)
        if not guards:
            if pulls:
                log(f'Camp clearing: nothing left that would notice the objective ({pulls} pulls)')
            return True
        guards = potion_safe_guards(state, guards, camp, log, driver)
        if not guards:
            return None
        plan, why = plan_next_pull(nav, map_id, where.position, guards, camp, state.player.level, refused)
        if plan is None:
            log(f'Camp clearing: {len(guards)} guards remain but no safe pull: {why}')
            if len(guards) == 1 and lone_guard_in_reach(guards[0], where.position, camp, state.player.level):
                # One apprentice between us and the crate, in spell range, with
                # nobody else close enough to join: pull it from here. Live,
                # walking away from this exact case cost the crate and a hearth.
                rest(state)
                state, fought = pull_exact(state, guards[0], driver=driver, fresh=fresh, log=log)
                if state.player.dead:
                    return False
                if fought:
                    pulls += 1
                    continue
            return True if len(guards) == 1 else None
        guard, spot, route = plan
        log(f'Camp clearing: {len(guards)} guards on the objective; next {guard.name} '
            f'(level {guard.level}, {neighbours(guard, camp)} neighbours) from a spot '
            f'{_flat(spot, guard.position):.0f}y away, {spot.z - guard.position.z:+.0f}y higher')
        rest(state)
        try:
            state = walk(route, spot)
        except LiveControlError as exc:
            # Never pick the same refused spot again: last night one spot was
            # retried 579 times in seven minutes.
            refused.append(spot)
            log(f'Camp clearing: walk to the firing spot stopped ({len(refused)}/{MAX_WALK_FAILURES}): {exc}')
            if len(refused) >= MAX_WALK_FAILURES:
                return None
            state, _ = sample()
            if state.player.in_combat:
                state = driver.on_aggro(state)
                pulls += 1
            continue
        state, _ = sample()
        if state.player.in_combat:
            state = driver.on_aggro(state)
            pulls += 1
            continue
        state, fought = pull_exact(state, guard, driver=driver, fresh=fresh, log=log)
        if state.player.dead:
            return False
        pulls += 1 if fought else 0
        if not fought:
            # Untargetable or out of sight from here: do not retry the same spot forever.
            refused.append(spot)
            max_pulls -= 1
    log(f'Camp clearing stopped after {pulls} pulls (budget or pull limit)')
    return None
