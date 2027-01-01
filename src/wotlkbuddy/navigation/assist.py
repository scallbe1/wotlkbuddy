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


def runs_at(entry):
    """Share of its health at which this creature runs for help, or 0."""
    try:
        return _table().get(int(entry), (0.0, 0))[1] / 100
    except (TypeError, ValueError):
        return 0.


CALL_YARDS = 10.        # AzerothCore CreatureFamilyAssistanceRadius, from the edge of one body to that of the other


@lru_cache(maxsize=1)
def _bodies():
    text = resources.files('wotlkbuddy.combat').joinpath('combat_reach.tsv').read_text('utf-8')
    return {int(entry): float(yards) for entry, yards in
            (line.split('\t') for line in text.splitlines() if line and not line.startswith('#'))}


def call_yards(friend, caller):
    """How far apart these two (entries) may stand for the one to come when the other is attacked.

    Live 20270101-194754: 11.5 yards were counted for all of them, and Sunscale Scytheclaws came from 14 and 16.
    Of 37 that had come uncounted until then 23 stood within three yards of this, Grimtotem from up to 18.
    """
    bodies = _bodies()
    return CALL_YARDS+bodies.get(friend, 1.5)+bodies.get(caller, 1.5)


def helps(friend, caller):
    """Whether creature `friend` comes when `caller` (entries) is attacked beside it.

    AzerothCore Creature::CanAssistTo: 'only from same creature faction'. The
    Hillsbrad Farmhands (123) beside Farmer Getz (88) do not come for him, nor
    he for them; live 20261224-174931 he was refused as 'two would come' until
    the quest was set aside, while the operator pulled the Farmhand beside him
    alone. What the realm data does not list (summoned pets) counts as help.
    """
    from wotlkbuddy.navigation.crowd_model import load_crowd
    templates = load_crowd()[0]
    a, b = templates.get(friend), templates.get(caller)
    return a is None or b is None or a.faction == b.faction
