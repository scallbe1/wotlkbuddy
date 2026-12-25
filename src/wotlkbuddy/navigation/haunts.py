"""Where each creature belongs and how far it strays: the realm's own spawn data.

The operator 20261225: what matters is to know the positions of the static and
the patrolling enemies and to isolate the fights. Everything used to be learned
by watching: until a guard had been seen for eight seconds any step it took
made it a patrol, and one that stood still for a moment counted as standing.
"""
from functools import lru_cache
from math import hypot
from importlib import resources

CELL = 40.
SLACK = 3.          # yards off its circle that are still home: the walking mesh, a turn


@lru_cache(maxsize=1)
def _homes():
    text = resources.files('wotlkbuddy.navigation').joinpath('creature_threats.tsv').read_text('utf-8')
    grid = {}
    for line in text.splitlines():
        if line[:2] != 'S\t':
            continue
        c = line.split('\t')
        if len(c) > 6 and c[6] != 'w':
            x, y = float(c[3]), float(c[4])
            grid.setdefault((int(c[2]), int(c[1]), int(x//CELL), int(y//CELL)), []).append(
                (x, y, float(c[5]), float(c[6])))
    return grid


@lru_cache(maxsize=4096)
def _find(map_id, entry, x, y, z):
    grid, cx, cy = _homes(), int(x//CELL), int(y//CELL)
    fits = []
    for i in (-1, 0, 1):
        for j in (-1, 0, 1):
            for hx, hy, hz, roam in grid.get((map_id, entry, cx+i, cy+j), ()):
                gap = hypot(x-hx, y-hy)
                if gap <= roam+SLACK and abs(z-hz) <= 6.+roam/2:
                    fits.append((gap-roam, gap, (hx, hy, hz, roam)))
    return min(fits)[2] if fits else None


def haunt(map_id, entry, position):
    """(x, y, z, yards) of the spawn this creature belongs to, or None: a patrol, or somewhere it does not belong."""
    if type(map_id) is not int or type(entry) is not int:
        return None
    return _find(map_id, entry, round(position.x), round(position.y), round(position.z))
