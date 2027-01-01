"""Stop a hand-in trip for a quest giver he is walking past.

Quests are picked up when a cycle starts within 160 yards of their giver, but
a trip can run for minutes. Live 20261223-182326: the bot had listed Time To
Strike from Deathstalker Lesh, walked by her 30 yards away on the road into
Hillsbrad, and went on to Tarren Mill without it.
"""
from math import hypot

PASSING_YARDS = 60.     # near enough to his way to stop for
TOWN_YARDS = 160.       # givers this near the receiver are visited after the hand-in
_known = {}             # what he could accept, until his level or quests change
_met = set()            # (character, giver, quest) he stopped for or asked about in this run


def known_givers(state, spawns, where):
    """(entry, name, position, quest) for every quest on this map he may take now."""
    from wotlkbuddy.questing import leveling_plan, pace
    from wotlkbuddy.questing.group_quests import takes
    from wotlkbuddy.questing.quest_metadata import metadata_for
    from wotlkbuddy.questing.realm_object_spawns import object_search_points
    from wotlkbuddy.questing.realm_profile import PICKUP_LEVEL_MARGIN, local_relation_step
    active = frozenset(q.quest_id for q in state.quests)
    done = frozenset(qid for qid, flag in state.quest_completions if flag)
    key = (state.player.guid, state.player.level, where.map_id, active, done, pace.step())
    if _known.get('key') == key:
        return _known['givers']
    catalog, out = metadata_for(spawns), []
    above = pace.SOON if leveling_plan.active() else PICKUP_LEVEL_MARGIN
    for qid, rule in catalog.items() if hasattr(catalog, 'records') else ():
        node = catalog.records[qid]
        if (int(node.get('level', 0)) > state.player.level+above or not takes(qid, state.player.level, node)
                or leveling_plan.active() and not leveling_plan.fits(rule.level, state.player.level, above)
                or not catalog.discovery_eligible(rule, state, active, done)
                or local_relation_step(node, 'turnin', spawns, where) is None):
            continue
        for giver in node.findall('Giver'):
            entry, name = int(giver.get('entry', 0)), giver.get('name')
            points = (object_search_points(spawns, entry, where, float('inf'))
                      if giver.get('kind') == 'gameobject'
                      else [s.position for s in spawns.find(entry, where.map_id, 100)])
            if name and 0 < len(points) < 10:
                out.extend((entry, name, point, node.get('title')) for point in points)
    _known.update(key=key, givers=tuple(out))
    return _known['givers']


def asked(state, spawns, where, entry):
    """He has been at this giver: what it seemed to have for him is no reason to stop there again."""
    if hasattr(state, 'quest_completions') and hasattr(spawns, 'find'):
        _met.update((state.player.guid, entry, title)
                    for giver, _, _, title in known_givers(state, spawns, where) if giver == entry)


def met_now(entry, state, where, *, driver, spawns, at):
    """Where to meet this giver: where he is seen when he walks a route, else where he starts it.

    Out of sight he is still worth stopping for: the visit waits on his route until he comes by. The operator
    20261230: taken only when in sight, 'there is a risk you will never get that quest'.
    """
    route = getattr(spawns, 'patrol', None)
    if getattr(driver, 'awareness', None) is None or not (callable(route) and route(entry, where.map_id, at)):
        return at
    from wotlkbuddy.questing.npc_patrol import nearby_npc
    seen = nearby_npc(state, where, driver, entry)
    return at if seen is None else seen.position


def passing_giver(state, where, *, destination, spawns, log, driver=None):
    """(state, where) unchanged, or end this part of the trip beside a new quest giver."""
    if (state.player.in_combat or state.player.dead or len(state.quests) >= 23
            or not hasattr(state, 'quest_completions') or not hasattr(spawns, 'find')):
        return state, where
    from wotlkbuddy.questing.timed_quests import running
    if running(state) is not None:
        return state, where
    here = where.position
    for entry, name, home, title in known_givers(state, spawns, where):
        if (state.player.guid, entry, title) in _met:
            continue
        point = met_now(entry, state, where, driver=driver, spawns=spawns, at=home)
        if (hypot(point.x-here.x, point.y-here.y) <= PASSING_YARDS and abs(point.z-here.z) <= 20
                and point.distance_to(destination) > TOWN_YARDS):
            _met.add((state.player.guid, entry, title))
            from wotlkbuddy.questing.return_turnin import DeliverySliceExpired
            log(f'{name} has a quest for him ({title!r}) and stands '
                f'{here.distance_to(point):.0f} yards from the way; stopping to pick it up')
            raise DeliverySliceExpired(f'Stopped for quest giver {name}; resume completed quest next cycle')
    return state, where
