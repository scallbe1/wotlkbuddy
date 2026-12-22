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


@lru_cache(maxsize=1)
def _wards():
    try:
        lines = TABLE.with_name('school_wards.tsv').read_text(encoding='utf-8').splitlines()
    except OSError:
        return {}
    return {int(c[0]): c[2] for c in (line.split('\t') for line in lines
                                      if line and not line.startswith('#'))}


def warded_school(entry):
    """'fire' or 'frost' when the realm has this creature ward that school, else None."""
    return _wards().get(entry)


def resisted_bolt(entry, available):
    """The bolt to leave out against `entry`, or None.

    Only when the other bolt is ready and this creature resists this bolt's
    school more: Fireball against a fire-resistant elemental, Frostbolt
    against a frost-resistant one. Equal resistances change nothing.

    A creature that wards a school comes first: live 20261222-014157 a Vile
    Fin Tidehunter opens every fight with Quick Frost Ward (ten seconds of
    frost immunity, again every 15-30 s); Frostbolt after Frostbolt did
    nothing and three level 13s killed a level 20 mage. Dalaran Wizards do
    the same; Dalaran Mages ward fire.
    """
    if not {'Fireball', 'Frostbolt'} <= set(available):
        return None
    ward = warded_school(entry)
    if ward is not None:
        return next(bolt for bolt, school in BOLTS.items() if school == ward)
    fire, frost = resistance(entry, 'fire'), resistance(entry, 'frost')
    if fire > frost:
        return 'Fireball'
    if frost > fire:
        return 'Frostbolt'
    return None
