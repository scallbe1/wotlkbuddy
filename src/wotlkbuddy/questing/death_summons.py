"""Creatures that only appear when another creature dies (realm SmartAI).

Data: tools/extract_death_summons.py -> death_summons.tsv. The Dead Fields
(437): Nightlash has no spawn; a Rot Hide Mystic summons her at the Dead
Fields when it dies (20% chance). The hunt kills Mystics until she comes,
then kills her for the Essence.
"""
from functools import lru_cache
from pathlib import Path
from time import monotonic
from types import SimpleNamespace

from wotlkbuddy.game.types import Vec3

NEAR_YARDS = 100.       # from where it appears, for a few minutes only: from farther off he would not see it
HEARD_YARDS = 450.      # when the dying one cries out for it: a minute's run
THERE_YARDS = 25.
A_LUCKY_KILL = 10       # times in 100 or fewer that it comes: how long that takes nobody can say
_STAYS = {}             # summoned creature -> seconds, for those he hears about
_CALLED, _GONE = {}, {} # summoned creature -> when it came; when he found it gone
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
            if len(row) > 7:
                _STAYS[int(row[0])] = float(row[7])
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
        current, radius = SimpleNamespace(map_id=current.map_id, position=place), within(entry)
    return tuple(p for s in killed for p in points_of(s, current, radius))


def within(entry):
    """How far from where it appears a kill is still of use."""
    return HEARD_YARDS if entry in _STAYS else NEAR_YARDS


def names_of_summoned():
    _summoners()
    return dict(_NAMES)


def out_of_sight(entries, place):
    """A kill here could bring the one of these he wants, and he would not know."""
    places = [(_PLACES[e], within(e)) for e in entries if summoners_of(e) and e in _PLACES]
    return bool(places) and all(p.distance_to(place) > yards for p, yards in places)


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


def in_earshot(entries, places, position=lambda s: s.position):
    """Without the places too far from where the one he waits for appears, when he hears of its coming.

    Live 20270102-005344: on his way to the tent he found Kolkars 600 yards short of it, and hunted those five,
    far apart, instead of the thirty round it. The operator: 'killing things far away from where he will appear'.
    """
    return places if not any(e in _STAYS for e in entries if summoners_of(e)) else [
        p for p in places if not out_of_sight(entries, position(p))]


def listen(state, now=monotonic):
    """Note whom a dying creature, or the summoned one itself, has just cried out."""
    _summoners()
    for ago, who, text in getattr(state, 'yells', ()) or ():
        for entry in _STAYS:
            name = _NAMES[entry]
            if who == name or name.split()[0] in text:
                came = now()-ago
                if came > max(_GONE.get(entry, -1e9), _CALLED.get(entry, -1e9))+2.:
                    _CALLED[entry] = came


def waiting(entries, now=monotonic):
    """(creature, place) of the one that has come and has not been found yet, or None."""
    return next(((e, _PLACES[e]) for e in entries if e in _STAYS and e in _PLACES
                 and now()-_CALLED.get(e, -1e9) < _STAYS[e]), None)


def by_luck(quest, now=monotonic):
    """All this quest still waits for comes only when a kill is lucky, and it has not come now.

    The operator 20270101 on Verog the Dervish (3 in 100): 'is this quest even worth doing? sounds like we could be
    there a long time'. The kills pay about as well as other work, but while it was open he took no easier quests, and
    being of a low level it came before all others. It is done when there is nothing else; a Kolkar killed on the way counts.
    """
    from wotlkbuddy.questing.quest_ways import quest_ways, way_for
    rows = [r for r in getattr(quest, 'objectives', ()) or () if not r.done]
    ways = [way_for(r, quest_ways().get(quest.quest_id, ()), 'loot') for r in rows]
    entries = [e for w in ways if w is not None for e, _ in w.sources]
    return bool(rows) and None not in ways and all(
        summoners_of(e) and max(_CHANCES[e, s] for s in summoners_of(e)) <= A_LUCKY_KILL for e in entries
        ) and waiting(entries, now) is None


def look_for(state, entries, rows, where, log, now=monotonic):
    """(those he may go for, True when nobody else counts): the summoned one alone, once it is there or has come."""
    there = [m for m in rows if summoners_of(m.entry)]
    listen(state, now)
    came = waiting(entries, now)
    if there or came is None:
        return there or rows, bool(there)
    entry, place = came
    if place.distance_to(where.position) <= THERE_YARDS:
        _CALLED.pop(entry)
        _GONE[entry] = now()
        log(f'{_NAMES[entry]} is not here any more')
        return rows, False
    log(f'{_NAMES[entry]} has come; going to him, {place.distance_to(where.position):.0f} yards away')
    return [], True


def with_summoners(sources):
    """Hunt targets: the sources, plus what must die for a summoned one to appear."""
    out = list(sources)
    for entry in sources:
        out.extend(s for s in summoners_of(entry) if s not in out)
    return tuple(out)
