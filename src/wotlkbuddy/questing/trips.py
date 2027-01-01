"""How far a place is for somebody who can fly there, and which finished quest to hand in first.

Live 20270101-202856: two quests to hand in. The one in the Crossroads was 1,588 yards away and the one in Camp
Taurajo 1,337, with a flight from there to the Crossroads; he walked the 1,588. The operator: 'maximize the use of
hearthstones and flights to minimize time traveling'.

Until learn() has been called, and for everything his flights do not help with, a place is as far as it is.
"""
from contextlib import contextmanager
from itertools import permutations
from types import SimpleNamespace as NS

MOST_STOPS = 6          # finished quests to put in order; the nearest ones
_now = NS(map_id=None, hops=(), home=None)


def learn(state, where, *, driver, spawns):
    """Note the flights he can take on this continent now, and his inn when the Hearthstone is ready."""
    from wotlkbuddy.questing.hearth_travel import FLIGHT_YARDS_PER_SECOND, RUN_YARDS_PER_SECOND, bound_anchor
    from wotlkbuddy.questing.flight_travel import BOARDING_SECONDS, FARE_RESERVE, flight_context
    from wotlkbuddy.live.faction_catalog import character_team
    _now.map_id, _now.hops, _now.home = where.map_id, (), None
    context, team = flight_context(driver, where.map_id), character_team(state)
    cash = getattr(getattr(state, 'resources', None), 'money_copper', None)
    if context is not None and team is not None and cash is not None:
        network, _, known, _, _ = context
        at = {n: network.nodes[n].position for n in known
              if n in network.nodes and network.nodes[n].map_id == where.map_id and network.nodes[n].supports(team)}
        _now.hops = tuple(
            (at[n], at[e.destination], RUN_YARDS_PER_SECOND*(BOARDING_SECONDS+e.yards/FLIGHT_YARDS_PER_SECOND))
            for n in at for e in network.direct_options(n, known, team, cash, reserve=FARE_RESERVE) if e.destination in at)
    memory = getattr(driver, 'hearth_memory', None)
    if getattr(getattr(state, 'hearth', None), 'cooldown_remaining', None) == 0 and isinstance(memory, dict):
        found = bound_anchor(state, where, memory, spawns)
        _now.home = None if found is None else found[1]


def way(a, b):
    """(yards, what of it he walks): on foot, or by the best flight, whose time counts as the yards he would run in it."""
    flown = min(((a.distance_to(up)+cost+down.distance_to(b), ((a, up), (down, b))) for up, down, cost in _now.hops),
                key=lambda w: w[0], default=None)
    walked = a.distance_to(b)
    return (walked, ((a, b),)) if flown is None or walked <= flown[0] else flown


@contextmanager
def on_foot():
    """Distances as they are, for what the operator reads."""
    hops, _now.hops = _now.hops, ()
    try:
        yield
    finally:
        _now.hops = hops


def yards(a, b):
    return way(a, b)[0]


def from_here(here, stop):
    """Yards to his first stop, for which the Hearthstone is there as well."""
    from wotlkbuddy.questing.hearth_travel import HEARTH_SECONDS, RUN_YARDS_PER_SECOND
    direct = yards(here, stop)
    return direct if _now.home is None else min(direct, HEARTH_SECONDS*RUN_YARDS_PER_SECOND+yards(_now.home, stop))


def first_stop(here, stops, level_yards):
    """The quest to hand in first for the shortest way round all of them; stops: {quest: (place, level)}.

    A quest a level lower may make it level_yards longer.
    """
    near = sorted(stops, key=lambda q: from_here(here, stops[q][0]))[:MOST_STOPS]

    def whole(order):
        places = [stops[q][0] for q in order]
        return (from_here(here, places[0])+sum(yards(a, b) for a, b in zip(places, places[1:]))
                + level_yards*stops[order[0]][1])
    return min(permutations(near), key=whole)[0]
