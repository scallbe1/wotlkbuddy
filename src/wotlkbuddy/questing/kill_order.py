"""Which journal row belongs to which kill, and which kill to go for first.

Live 20261224-153339, Battle of Hillsbrad: the profile lists Farmer Getz,
Farmer Ray, Hillsbrad Farmer, Hillsbrad Farmhand; the journal lists the two
crowds first. Matched by position, 'Hillsbrad Farmhand slain: 4/6' became
Farmer Ray (232), and he turned down every real Farmhand beside him. 52 of the
217 Horde quests with several kills are listed in another order.
"""
from dataclasses import replace
from time import monotonic

KILL_ROWS = ('monster', 'killmob', 'kill', '')
PUT_OFF_SECONDS = 600.
_put_off = {}


def _row_name(row):
    return row.description.rpartition(':')[0].strip().casefold().removesuffix(' slain')


def rows_in_profile_order(spec, journal):
    """The journal entry with its kill rows in the profile's order, matched by creature name.

    Rows whose name the realm does not confirm keep their order among themselves.
    """
    from wotlkbuddy.combat.mob_roles import realm_names
    rows = tuple(journal.objectives)
    if len(rows) != len(spec.objectives):
        return journal
    wanted = [i for i, o in enumerate(spec.objectives) if o.kind == 'KillMob']
    kills = [r for r in rows if r.kind.lower() in KILL_ROWS]
    if len(wanted) < 2 or len(kills) != len(wanted):
        return journal
    names, placed = realm_names(), {}
    for i in wanted:
        name = names.get(spec.objectives[i].entry, '').casefold()
        same = [r for r in kills if name and _row_name(r) == name]
        if len(same) == 1:
            placed[i] = same[0]
            kills.remove(same[0])
    others = iter([r for r in rows if r.kind.lower() not in KILL_ROWS])
    left = iter(kills)
    ordered = tuple((placed[i] if i in placed else next(left)) if i in wanted else next(others)
                    for i in range(len(rows)))
    return journal if ordered == rows else replace(journal, objectives=ordered)


def put_off(entry, *, now=monotonic):
    """He could not get at this creature: the quest's other kills go first for a while."""
    _put_off[entry] = now() + PUT_OFF_SECONDS


def reachable_first(pairs, *, now=monotonic):
    """The first unfinished kill he has not just been turned away from, or the first."""
    return next((p for p in pairs if _put_off.get(p[0].entry, 0) <= now()), pairs[0])


def comes_later(entry, level):
    """The level at which he can take this creature on, if that is above his; else None.

    Battle of Hillsbrad, part three: five councilmen of 25, and Magistrate
    Burnside of 30. More than two levels up is a fight he refuses
    (elite_avoidance.unwinnable_enemy), so that one waits and the rest goes on.
    """
    from wotlkbuddy.navigation.crowd_model import load_crowd
    known = load_crowd()[0].get(entry)
    return known.minlevel-2 if known and isinstance(level, int) and level < known.minlevel-2 else None


def quest_comes_later(definition, journal, level, *, alone=False):
    """The level an unfinished kill of this quest waits for, or None.

    What he has to pick up or use for the same quest waits with it: it lies at
    that creature's feet (the registry and the proclamation, five yards from Burnside).
    alone: only when no kill is left that he can do now.
    """
    rows = rows_in_profile_order(definition, journal).objectives
    if len(rows) != len(definition.objectives):
        return None
    waits = [comes_later(o.entry, level) for o, r in zip(definition.objectives, rows)
             if o.kind == 'KillMob' and not r.done]
    return None if alone and None in waits else max((n for n in waits if n), default=None)
