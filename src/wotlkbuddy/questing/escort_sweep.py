"""Before he takes an escort he kills those who would go for the one he escorts.

Live 20261228-044200, Gilthares Firebough in Northwatch Hold: 24 of Theramore's soldiers
within reach of the first 250 yards of his way. The mage stayed with him and killed one
after another, but three and four came at a time and Gilthares was dead in two minutes.
The operator, 20261228: 'Yes teach him'.

He walks the way ahead, shoots whoever stands near it, and comes back along it. What he kills
first is back first, so he turns round while those beside the start are still gone.
"""
from math import hypot
from time import monotonic

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.recorded_clear import RUN_YARDS, SHOT_YARDS, Clear, Stop

REACH = 20.             # yards at which one his own level goes for him, and a little
FLOOR = 6.
WORTH_IT = 4            # fewer than this at a time he fights as they come
AT_A_TIME = 40.         # yards of the way: those beside so much of it come together
RESPAWN = 270.          # seconds: Northwatch Hold's soldiers; most others take longer
SETTING_OUT = 40.       # of those, to rest and take the quest and for the escort to get past the first of them


def dense(points, step=4.):
    out = [points[0]]
    for a, b in zip(points, points[1:]):
        n = max(1, int(a.distance_to(b)/step))
        out += [Vec3(a.x+(b.x-a.x)*i/n, a.y+(b.y-a.y)*i/n, a.z+(b.z-a.z)*i/n) for i in range(1, n+1)]
    return out


def length(way):
    return sum(a.distance_to(b) for a, b in zip(way, way[1:]))


def nearest(way, here):
    return min(range(len(way)), key=lambda i: way[i].distance_to(here))


def beside(place, points):
    return any(abs(p.z-place.z) < FLOOR and hypot(p.x-place.x, p.y-place.y) <= REACH for p in points)


def stretch(route, crowd):
    """(points of the way through the camp it starts in, how many live beside them); ((), 0) without one.

    A camp is those of one faction: Theramore's soldiers in the hold, not the pirates on the beach after it.
    It ends where they no longer stand close together. Live 20270102-034742, Kaya Flathoof: four in the camp he is held in
    and four more, one by one, along 400 yards of road, and the mage set out to walk all of it before he took the quest.
    """
    way, seen, camp = dense(route), {}, None
    for i, p in enumerate(way):
        for s in crowd.near(p, 45.):
            t = crowd.templates.get(s[0])
            if t is None or not crowd.hostile(t) or not beside(Vec3(*s[1:4]), (p,)):
                continue
            camp = t.faction if camp is None else camp
            if t.faction == camp:
                seen.setdefault(s, i)
    found = sorted(seen.values())
    close = [(a, b) for a, b in zip(found, found[WORTH_IT-1:]) if length(way[a:b+1]) <= AT_A_TIME]
    end = close[-1][1] if close else -1
    return tuple(way[:end+1]), sum(i <= end for i in found)


class Sweep(Clear):
    """Clear along the way of the one he will escort: all who would go for him, gray to the mage or not."""

    def __init__(self, way, **services):
        super().__init__(tuple(Stop(p) for p in way), **services)
        self.way = way

    what, finished = 'Escort: clearing the way', 'time to go back, before those he killed first return'

    def in_the_way(self, state, where, enemies, points, stop=None):
        from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy
        from wotlkbuddy.questing.sight import no_shot
        here = where.position
        return [m for m in enemies if m.health > 0 and not unwinnable_enemy(state.player, m)
                and m.position.distance_to(here) <= SHOT_YARDS and beside(m.position, self.way)
                and here.distance_to(self.skipped.get(m.guid, Vec3(1e9, 0., 0.))) >= 3.
                and not no_shot(where.map_id, here, m.position)]

    def best(self, state, where, enemies, wanted, spot=None):
        """The one that brings the fewest, helpers far below him included; nobody whose company is too much."""
        from wotlkbuddy.questing.fight_verdict import fits, with_gray_helpers
        from wotlkbuddy.questing.isolation import forecast
        spot = spot or where.position
        found = [with_gray_helpers(forecast(m, enemies, spot, player=state.player, driver=self.driver,
                                            map_id=where.map_id), enemies, state.player) for m in wanted]
        found = [f for f in found if fits(state.player, (f.chosen, *f.joiners))]
        return min(found, key=lambda f: (f.count, f.chosen.position.distance_to(spot)), default=None), False


def sweep(route, crowd, *, log, now=monotonic, who='the one he escorts', quest='the quest', **services):
    """Out along the camp part of the way and back. False when there is no camp worth it."""
    way, living = stretch(route, crowd)
    if not living:
        return False
    log(f'Escort: {living} enemies live along the first {length(way):.0f} yards {who} walks; killing them before he takes {quest}')
    started = now()

    def time_to_turn(_state):
        here = services['sample']()[1].position
        return now()-started > RESPAWN-SETTING_OUT-length(way[:nearest(way, here)+1])/RUN_YARDS
    Sweep(way, log=log, now=now, done=time_to_turn, **services).run(0)
    here = services['sample']()[1].position
    back = way[:nearest(way, here)+1][::-1]
    log(f'Escort: going back to {who} to take {quest}')
    Sweep(back, log=log, now=now, **services).run(0)
    return True


def escort_offered(npc_id, state, catalog):
    """The escort this one still has for him, or None."""
    from wotlkbuddy.questing.escort import escort_definition
    from wotlkbuddy.questing.quest_metadata import nearby_offer_eligible
    done = {q for q, finished in state.quest_completions if finished}
    active = {q.quest_id for q in state.quests}
    for quest_id in getattr(catalog, 'givers', {}).get(('creature', npc_id), ()):
        found = escort_definition(catalog.records[quest_id])
        if (found is not None and found.npc_entry == npc_id
                and nearby_offer_eligible(catalog.get(quest_id), state, metadata=catalog, active=active, done=done)):
            return found
    return None


def clear_the_way_for(npc_id, *, capture, driver, nav, pid, log):
    """Sweep the way of this one's escort, if he has one for the mage. True when he walked anywhere."""
    from wotlkbuddy.live.world_position import observed_race_token, verified_live_position
    from wotlkbuddy.live.world_travel import follow_world_path
    from wotlkbuddy.navigation.crowd_model import Crowd
    from wotlkbuddy.questing.quest_items import known_catalog
    from time import sleep
    first = capture()
    escort = escort_offered(npc_id, first, known_catalog())
    if escort is None or getattr(driver, 'awareness', None) is None or not callable(getattr(driver, 'on_aggro', None)):
        return False

    def sample():
        state = capture()
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            raise LiveControlError('Escape pressed or WoW no longer has focus')
        if state.truncated or state.player.guid != first.player.guid or state.player.dead:
            raise LiveControlError('Character changed or died while clearing the way')
        return state, verified_live_position(state, pid=pid)[1]
    where = sample()[1]
    if where.position.distance_to(escort.route[0]) > 40.:
        return False
    crowd = Crowd(where.map_id, first.player.level, observed_race_token(first))
    try:
        return sweep(escort.route, crowd, who=escort.npc_name, quest=repr(escort.title), driver=driver, nav=nav, travel=follow_world_path, sample=sample, sleep=sleep, log=log)
    except LiveControlError as exc:
        sample()                # dead, Escape or another window ends it here
        log(f'Escort: clearing the way stopped ({exc}); taking the quest as it is')
        return True
