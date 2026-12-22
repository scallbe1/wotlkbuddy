"""Which bolt hits harder per second of casting, from his learned ranks.

The operator 20261221: Fireball at level 18-19, because there it does far more
damage (demo 20261221-125252); 'at level 20 he gets other spells'. The ranks
leapfrog: Fireball rank 4 comes at 18, Frostbolt rank 4 at 20, Fireball
rank 5 at 24, Frostbolt rank 5 at 26. So the choice is worked out from the
ranks on his bar (realm Spell.dbc damage and cast time, bolt_ranks.tsv) and
the Improved Frostbolt points his talent plan has spent by his level,
never from a fixed level.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

IMPROVED_FROSTBOLT_MS = 100   # each point takes 0.1 s off Frostbolt's cast
FIRST_TALENT_LEVEL = 10


@lru_cache(maxsize=1)
def ranks():
    rows = {}
    path = Path(__file__).with_name('bolt_ranks.tsv')
    for line in path.read_text().splitlines()[1:]:
        spell_id, name, level, low, high, cast = line.split('\t')
        rows[int(spell_id)] = (name, int(level), (int(low) + int(high)) / 2, int(cast))
    return rows


def improved_frostbolt_points(level):
    """Points in Improved Frostbolt his talent plan has spent by `level`.

    The plan lists target ranks in order (('Precision', 2) then later
    ('Precision', 3)); one point comes per level from level 10.
    """
    from wotlkbuddy.combat.mage_profile import MAGE
    left, have = max(0, level - FIRST_TALENT_LEVEL + 1), {}
    for talent, target in MAGE.talents:
        step = min(left, max(0, target - have.get(talent, 0)))
        have[talent] = have.get(talent, 0) + step
        left -= step
        if left <= 0:
            break
    return have.get('Improved Frostbolt', 0)


def damage_rate(spell_id, level):
    row = ranks().get(spell_id)
    if row is None:
        return None
    name, _, damage, cast = row
    if name == 'Frostbolt':
        cast -= IMPROVED_FROSTBOLT_MS * improved_frostbolt_points(level)
    return damage / max(500, cast) * 1000


def harder_bolt(spell_ids, level):
    """'Fireball' or 'Frostbolt', whichever of his best ranks does more per second; None if unknown."""
    best = {}
    for spell_id in spell_ids:
        row = ranks().get(spell_id)
        if row and (row[0] not in best or row[1] > ranks()[best[row[0]]][1]):
            best[row[0]] = spell_id
    if set(best) != {'Fireball', 'Frostbolt'}:
        return None
    fire, frost = (damage_rate(best[n], level) for n in ('Fireball', 'Frostbolt'))
    return 'Frostbolt' if frost > fire else 'Fireball'
