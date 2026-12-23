"""Vendor trip policy: which roads are worth walking at which level.

The realm catalog says what a vendor sells and what it costs. It cannot say
what the walk costs, and that is the difference between an errand and a fight:
the direct line to Wallace the Blind runs past Dalaran Apprentice camps and the
Son of Arugal patrol, which a level 16 mage cannot clear on the way to three
potions. Roads are therefore recorded here, keyed by NPC entry, and a held
vendor is demoted rather than removed -- an empty potion reserve still beats a
hard road.
"""
from pathlib import Path

_CACHE = {}
NEVER = 10**6  # 'never' in the policy file: the road is closed at every level


def gates(path=None):
    """Map NPC entry to the level from which that vendor's road is walkable."""
    path = Path(path) if path else Path(__file__).with_name('verified_vendor_roads.tsv')
    key = str(path)
    cached = _CACHE.get(key)
    if cached is not None:
        return cached
    table = {}
    if path.is_file():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            parts = line.split('\t')
            if len(parts) < 3:
                raise ValueError('Invalid vendor road policy row')
            entry = int(parts[0])
            minimum = NEVER if parts[2].strip().lower() == 'never' else int(parts[2])
            if entry <= 0 or not (1 <= minimum <= 80 or minimum == NEVER):
                raise ValueError('Invalid vendor road policy level')
            if entry in table and table[entry] != minimum:
                raise ValueError('Conflicting vendor road policy rows')
            table[entry] = minimum
    _CACHE[key] = table
    return table


def held_for_level(entry, level, *, path=None):
    """Level still needed for this vendor's road, or None when it is open."""
    minimum = gates(path).get(entry)
    return None if minimum is None or minimum <= level else minimum


def open_only(options, *, level, log=lambda _: None, path=None):
    """Journey options whose road is open at this level; held roads are dropped.

    A held road used to be only demoted, so it was still walked whenever it was
    the sole offer. Wallace the Blind's road crosses the Dalaran Apprentice
    camps near Ambermill: three potion walks there ended in three deaths in one
    run. Below its level a held road is not walked at all; the potion waits.
    """
    kept = []
    for target in options:
        gate = held_for_level(target[0].entry, level, path=path)
        if gate is None:
            kept.append(target)
        elif gate == NEVER:
            log(f'Vendor road closed: {target[1]} is never walked to; not walking it')
        else:
            log(f'Vendor road held until level {gate}: {target[1]}; not walking it')
    return kept


def enemies_at(state, map_id):
    """point -> True where a creature he cannot beat would notice him, or None if unknown."""
    level = getattr(getattr(state, 'player', None), 'level', None)
    race = getattr(getattr(state, 'resources', None), 'race_token', '')
    if not isinstance(level, int) or not isinstance(race, str) or not race:
        return None
    from wotlkbuddy.navigation.crowd_model import Crowd
    crowd = Crowd(map_id, level, race)
    return lambda point: bool(crowd.killers_at(point))


def not_among_enemies(options, *, state, map_id, log=lambda _: None):
    """Vendors he can stand in front of alive.

    Live 20261223-214205: the best potions within reach were Nandar Branson's,
    in Southshore. The level 55 guards of that Alliance town killed the Undead
    Mage on the way in, and twice more as he walked away from his body.
    """
    deadly = enemies_at(state, map_id)
    if deadly is None:
        return options
    kept = []
    for target in options:
        if deadly(target[0].position):
            log(f'Vendor {target[1]} skipped: enemies far above his level stand there')
        else:
            kept.append(target)
    return tuple(kept)


def open_first(options, *, level, log=lambda _: None, path=None):
    """Order rank-first supplier options by open road first, then held roads.

    Called only for journeys: a vendor already reached on a town errand is not a
    road at all. If every offer is held the original rank order stands, because
    a mage with no healing potions walks the hard road.
    """
    held = [(target, held_for_level(target[0].entry, level, path=path))
            for target in options]
    held = [(target, gate) for target, gate in held if gate != NEVER]
    options = tuple(target for target, _ in held)
    ready = [target for target, gate in held if gate is None]
    if not ready:
        names = ', '.join(f'{target[1]} (level {gate})' for target, gate in held)
        log(f'Every potion road is held above this level: {names}; '
            'walking the best offer anyway')
        return options
    for target, gate in held:
        if gate is not None:
            log(f'Vendor road held until level {gate}: {target[1]}; '
                'trying an open road first')
    return tuple(ready + [target for target, gate in held if gate is not None])
