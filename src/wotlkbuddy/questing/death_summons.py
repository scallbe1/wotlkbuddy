"""Creatures that only appear when another creature dies (realm SmartAI).

Data: tools/extract_death_summons.py -> death_summons.tsv. The Dead Fields
(437): Nightlash has no spawn; a Rot Hide Mystic summons her at the Dead
Fields when it dies (20% chance). The hunt kills Mystics until she comes,
then kills her for the Essence.
"""
from functools import lru_cache
from pathlib import Path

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
    return out


def summoners_of(entry):
    """Creatures whose death summons this one (it has no spawn of its own)."""
    try:
        return tuple(_summoners().get(int(entry), ()))
    except (TypeError, ValueError):
        return ()


def with_summoners(sources):
    """Hunt targets: the sources, plus what must die for a summoned one to appear."""
    out = list(sources)
    for entry in sources:
        out.extend(s for s in summoners_of(entry) if s not in out)
    return tuple(out)
