"""Creatures that bring their friends into a fight (realm SmartAI).

Data: tools/extract_flee_assist.py from AzerothCore smart_scripts
(SMART_ACTION_FLEE_FOR_ASSIST / CALL_FOR_HELP). A Vile Fin flees at 15%
health to every friend within 30 yards; pulling one beside four others is a
fight with five (live 20261213-051047, death at Lordamere Lake).
"""
from functools import lru_cache
from importlib import resources


@lru_cache(maxsize=1)
def _table():
    text = resources.files('wotlkbuddy.navigation').joinpath('flee_assist.tsv').read_text('utf-8')
    out = {}
    for line in text.splitlines():
        if line and not line.startswith('#'):
            entry, radius, hp = line.split('\t')[:3]
            out[int(entry)] = (float(radius), int(hp))
    return out


def assist_radius(entry):
    """Yards within which this creature brings friends into the fight, or 0."""
    try:
        return _table().get(int(entry), (0.0, 0))[0]
    except (TypeError, ValueError):
        return 0.0
