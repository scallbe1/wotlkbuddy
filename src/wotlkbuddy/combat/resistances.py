"""Fire, frost and arcane resistances of the realm's creatures (resistances.tsv)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

TABLE = Path(__file__).with_name('resistances.tsv')
# The bolt each school's resistance steers away from, and its replacement.
BOLTS = {'Fireball': 'fire', 'Frostbolt': 'frost'}


@lru_cache(maxsize=1)
def _table():
    rows = {}
    try:
        lines = TABLE.read_text(encoding='utf-8').splitlines()
    except OSError:
        return rows
    for line in lines:
        if not line or line.startswith('#'):
            continue
        entry, fire, frost, arcane = line.split('\t')[:4]
        rows[int(entry)] = {'fire': int(fire), 'frost': int(frost), 'arcane': int(arcane)}
    return rows


def resistance(entry, school):
    return _table().get(entry, {}).get(school, 0)


def resisted_bolt(entry, available):
    """The bolt to leave out against `entry`, or None.

    Only when the other bolt is ready and this creature resists this bolt's
    school more: Fireball against a fire-resistant elemental, Frostbolt
    against a frost-resistant one. Equal resistances change nothing.
    """
    if not {'Fireball', 'Frostbolt'} <= set(available):
        return None
    fire, frost = resistance(entry, 'fire'), resistance(entry, 'frost')
    if fire > frost:
        return 'Fireball'
    if frost > fire:
        return 'Frostbolt'
    return None
