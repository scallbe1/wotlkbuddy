"""While every quest waits, fight the ordinary mobs around you instead of idling.

Each pull goes through the milestone grind's single careful pull: exact
target by name, isolated from other creatures, clear line, opener, then the
normal defensive combat and loot. Only mobs that give experience (no more
than four levels below) and are no higher than the character are taken. A
pack is left alone rather than pulled whole.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from time import sleep as real_sleep

from wotlkbuddy.game.types import Vec3

CLEAR_RADIUS = 35.
MAX_PULLS = 3


@dataclass(frozen=True)
class ClearGoal:
    """A milestone-shaped goal for one nearby mob, built from what is there."""
    name: str
    faction: int
    minimum: int
    maximum: int
    hotspot: Vec3
    level: int
    map_id: int
    label: str = 'Clearing nearby'


def clear_candidates(state, where, driver):
    """Nearby ordinary hostiles worth experience, nearest first, with their faction."""
    awareness = getattr(driver, 'awareness', None)
    if awareness is None or state.player.dead or state.player.in_combat:
        return ()
    rows = {r.guid: r for r in awareness.read(state, where.position)}
    _, enemies, _ = awareness.survey(state, where, probe=False)
    level = state.player.level
    found = []
    for enemy in enemies:
        row = rows.get(enemy.guid)
        if (row is None or getattr(row, 'faction', None) is None
                or enemy.classification != 'normal' or enemy.level is None
                or not level - 4 <= enemy.level <= level or not enemy.name
                or enemy.position.distance_to(where.position) > CLEAR_RADIUS):
            continue
        found.append((enemy, row.faction))
    return tuple(sorted(found, key=lambda pair: pair[0].position.distance_to(where.position)))


def clear_nearby(*, location, cap, driver, log, max_pulls=MAX_PULLS, sleep=real_sleep):
    """Up to `max_pulls` careful pulls of nearby mobs; return how many gave XP."""
    from wotlkbuddy.questing.defense import fresh_defense, guard_defense
    from wotlkbuddy.questing.level_milestones import xp_advanced
    from wotlkbuddy.questing.milestone_grind import grind_one_pull
    first, _ = location()
    if first.player_xp is None or first.player_xp_max is None:
        return 0
    guard = partial(guard_defense, guid=first.player.guid, driver=driver)
    fresh = partial(fresh_defense, guard=guard, sleep=sleep, capture=cap, driver=driver)
    pulls = 0
    tried = set()
    for _ in range(max_pulls * 2):
        if pulls >= max_pulls:
            break
        state, where = location()
        if state.player.dead or state.player.in_combat:
            break
        candidates = [c for c in clear_candidates(state, where, driver) if c[0].guid not in tried]
        if not candidates:
            if pulls == 0:
                log(f'Clearing nearby: no isolated ordinary mob within {CLEAR_RADIUS:.0f} yards')
            break
        enemy, faction = candidates[0]
        tried.add(enemy.guid)
        log(f'Clearing nearby while quests wait: {enemy.name} (level {enemy.level}) '
            f'{enemy.position.distance_to(where.position):.0f} yards away')
        goal = ClearGoal(enemy.name, faction, state.player.level - 4, state.player.level,
                         where.position, state.player.level, where.map_id)
        after = grind_one_pull(state, goal=goal, location=location, driver=driver,
                               fresh=fresh, log=log)
        guard(after)
        if xp_advanced(state, after):
            pulls += 1
    if pulls:
        log(f'Clearing nearby: {pulls} kill(s); rechecking quests')
    return pulls
