"""Creatures that only appear when another creature dies (realm SmartAI).

Data: tools/extract_death_summons.py -> death_summons.tsv. The Dead Fields
(437): Nightlash has no spawn; a Rot Hide Mystic summons her at the Dead
Fields when it dies (20% chance). The hunt kills Mystics until she comes,
then kills her for the Essence.
"""
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

from wotlkbuddy.game.types import Vec3

NEAR_YARDS = 100.       # from where it appears, for a few minutes only: from farther off he would not see it
_PLACES = {}            # summoned creature -> where it appears
_NAMES, _CHANCES = {}, {}
_KILLED = {}            # (character, summoned creature) -> those killed for it; one that came back counts again
TABLE = Path(__file__).with_name('death_summons.tsv')


@lru_cache(maxsize=1)
def _summoners():
    out = {}
    try:
        lines = TABLE.read_text(encoding='utf-8').splitlines()
    except OSError:
        return out
    for line in lines:
        if line and not line.startswith('#'):
            row = line.split('\t')
            out.setdefault(int(row[0]), []).append(int(row[1]))
            _NAMES[int(row[0])], _CHANCES[int(row[0]), int(row[1])] = row[6], int(row[2])
            if row[3]:
                _PLACES[int(row[0])] = Vec3(*map(float, row[3:6]))
    return out


def summoners_of(entry):
    """Creatures whose death summons this one (it has no spawn of its own)."""
    try:
        return tuple(_summoners().get(int(entry), ()))
    except (TypeError, ValueError):
        return ()


def summoner_points(entry, current, radius, points_of):
    """Where those stand whose death brings this one, near the place it appears at.

    points_of(creature, from where, yards): its spawns. Verog the Dervish (851) lay in the journal for hours: he has
    no spawn, so nothing was known to do for him.
    """
    killed, place = summoners_of(entry), _PLACES.get(entry)
    if place is not None:
        if place.distance_to(current.position) > radius:
            return ()
        current, radius = SimpleNamespace(map_id=current.map_id, position=place), NEAR_YARDS
    return tuple(p for s in killed for p in points_of(s, current, radius))


def names_of_summoned():
    _summoners()
    return dict(_NAMES)


def out_of_sight(entries, place):
    """A kill here could bring the one of these he wants, and he would not know."""
    places = [_PLACES[e] for e in entries if summoners_of(e) and e in _PLACES]
    return bool(places) and all(p.distance_to(place) > NEAR_YARDS for p in places)


def tell(state, summoned, names, log):
    """What he is waiting for, and how many he has killed for it."""
    from wotlkbuddy.questing.combat import creature_entry_from_guid
    for entry in summoned:
        bringers = summoners_of(entry)
        killed = _KILLED.setdefault((state.player.guid, entry), set())
        killed |= {(serial, guid) for serial, guid, _ in getattr(state, 'recent_kills', ()) or () if creature_entry_from_guid(guid) in bringers}
        name = names.get(entry, entry)
        log(f'{name} comes when one of these dies, about {_CHANCES[entry, bringers[0]]} times in 100: '
            + ', '.join(names.get(b, str(b)) for b in bringers))
        if killed:
            log(f'{len(killed)} killed so far for {name}')


def with_summoners(sources):
    """Hunt targets: the sources, plus what must die for a summoned one to appear."""
    out = list(sources)
    for entry in sources:
        out.extend(s for s in summoners_of(entry) if s not in out)
    return tuple(out)
