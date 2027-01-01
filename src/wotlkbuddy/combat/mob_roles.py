"""Mob role and detection-radius lookups compiled from the live realm.

The data file ``mob_roles.tsv`` sits next to this module and is regenerated
by ``tools/build_mob_roles.py`` from the realm database plus the deployed
client's Spell.dbc -- never hand-edited, never copied from a wiki.  It carries
a row for every creature the realm spawns, on every continent, because a roster
built for one zone silently turns every mob elsewhere into a guess.  Roles:
``healer`` (casts a heal), ``caster`` (casts a hostile spell), ``ranged``
(ranged physical attacker), ``melee`` (everything else).  Entries missing
from the roster default to melee with no measured detection radius.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

_DATA = Path(__file__).with_name('mob_roles.tsv')
_DEFAULT_DETECTION_YARDS = 20.0
VOIDWALKER = 1860


@lru_cache(maxsize=1)
def _roster() -> dict[int, tuple[str, float, str]]:
    roster: dict[int, tuple[str, float, str]] = {}
    try:
        lines = _DATA.read_text(encoding='utf-8').splitlines()
    except OSError:
        return roster
    for line in lines:
        if not line or line.startswith('#'):
            continue
        parts = line.split('\t')
        if len(parts) < 4:
            continue
        try:
            roster[int(parts[0])] = (parts[2], float(parts[3]), parts[4] if len(parts)>4 else '')
        except ValueError:
            continue
    return roster


@lru_cache(maxsize=1)
def realm_names() -> dict[int, str]:
    """Names from the existing realm roster, for acquisition hints only."""
    names={VOIDWALKER:'Voidwalker'}      # only ever summoned, so no realm spawn lists it
    try:
        lines=_DATA.read_text(encoding='utf-8').splitlines()
    except OSError:
        return names
    for line in lines:
        fields=line.split('\t')
        if len(fields)>=4 and fields[0].isdigit() and fields[1]:
            names[int(fields[0])]=fields[1]
    from wotlkbuddy.questing.death_summons import names_of_summoned
    names.update(names_of_summoned())
    return names


def known_capabilities(entry: object) -> tuple[str, float, str] | None:
    """Return roster evidence only; an unlisted creature's role is unknown."""
    return _roster().get(_as_entry(entry))


@lru_cache(maxsize=1)
def _types() -> dict[int, str]:
    try:
        lines = _DATA.with_name('creature_types.tsv').read_text(encoding='utf-8').splitlines()
    except OSError:
        return {}
    return {int(entry): kind for entry, kind in
            (line.split('\t') for line in lines if line[:1].isdigit())}


def creature_type(entry: object) -> str:
    """'Undead', 'Humanoid'... from the realm, before he has targeted one; '' if unlisted."""
    return _types().get(_as_entry(entry), '')


def role_of(entry: object) -> str:
    record = _roster().get(_as_entry(entry))
    return record[0] if record else 'melee'


def is_healer(entry: object) -> bool:
    return role_of(entry) == 'healer'


SELF_HEALS = ('heal', 'renew', 'rejuvenation', 'regrowth', 'holy light', 'flash of light')


def is_heal(spell: str) -> bool:
    """A cast that gives an enemy health back, by its name; a totem or ward is not one."""
    name = spell.casefold()
    return any(w in name for w in (*SELF_HEALS, 'mend')) and 'ward' not in name and 'totem' not in name


def heals_itself(entry: object) -> bool:
    """A healer that casts a heal on itself (Healing Wave, Heal, Renew...), not a ward or totem.

    Live 20261221-043443: Vile Fin Oracles (Healing Wave) healed 180 of their
    433 health back again and again; four deaths in one run. The Lakestalker's
    Healing Ward, a totem he can outlast, was beaten.
    """
    record = _roster().get(_as_entry(entry))
    if not record or record[0] != 'healer':
        return False
    abilities = [a.split(':', 1)[-1].strip().casefold() for a in record[2].split(';')]
    return any(any(word in a for word in SELF_HEALS) and 'ward' not in a and 'totem' not in a
               for a in abilities)


def summons_voidwalker(entry: object) -> bool:
    record = _roster().get(_as_entry(entry))
    return bool(record and record[0] == 'caster' and 'Summon Voidwalker' in record[2])


def is_caster(entry: object) -> bool:
    """True for any mob whose role threatens an in-progress cast."""
    return role_of(entry) in ('healer', 'caster')


@lru_cache(maxsize=1)
def _brawlers():
    try:
        lines = _DATA.with_name('brawlers.tsv').read_text(encoding='utf-8').splitlines()
    except OSError:
        return frozenset()
    return frozenset(int(line.split('\t')[0]) for line in lines if line[:1].isdigit())


def casts_at_range(entry: object) -> bool:
    """A healer, or a caster whose spells can hurt or hold him from a distance.

    Live 20261222-135258: Rot Hides count as casters for a -3 Stamina curse.
    With two on him he left the one he was killing to 'focus the uncontrolled
    healer', tried to sheep undead, and held Frost Nova against a brawler
    already hitting him. brawlers.tsv (Spell.dbc) lists such creatures.
    """
    return is_caster(entry) and _as_entry(entry) not in _brawlers()


def detection_yards(entry: object) -> float | None:
    """Realm ``creature_template.detection_range`` for rostered entries."""
    record = _roster().get(_as_entry(entry))
    return record[1] if record else None


def default_detection_yards() -> float:
    return _DEFAULT_DETECTION_YARDS


def _as_entry(entry: object) -> int:
    try:
        return int(entry)
    except (TypeError, ValueError):
        return -1


BOLTS=('bolt','smite','fireball','wrath','blast','lightning','moonfire','shoot','word: pain','frost shock','flame shock','starfire')


def holds_nova_for_casts(entry):
    """A curse alongside a melee attack or enrage still leaves a rootable brawler."""
    if not casts_at_range(entry):
        return False
    record=known_capabilities(entry)
    if record and record[0]=='healer' and record[2] and not heals_itself(entry):
        # Live 20261230-205519: the Grimtotem Stomper, a fighter with a Healing Ward and an Earth Shock.
        return any(word in record[2].casefold() for word in BOLTS)
    if not record or record[0]!='caster' or not record[2]:
        return True
    # Sunder Armor, Savage Rage and Curse of Thule. Require positive melee
    # evidence and keep the veto for any additional or unrecognized spell.
    spells={cast.strip().partition(':')[0] for cast in record[2].split(';')}
    return not (spells & {'11971','3258'} and spells <= {'11971','3258','3237'})
