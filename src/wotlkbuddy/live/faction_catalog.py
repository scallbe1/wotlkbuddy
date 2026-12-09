"""Realm-local WotLK 3.3.5a faction data for non-authoritative route planning.

FactionTemplate stores relationships; Faction stores reputation metadata.
Current selected-unit reaction always outranks these static hints.
"""
from dataclasses import dataclass
from functools import lru_cache
import logging
import os
from pathlib import Path
import struct

LOG = logging.getLogger(__name__)
RACE_FACTIONS = {
    'human': 1, 'orc': 2, 'dwarf': 3, 'nightelf': 4, 'scourge': 5,
    'undead': 5, 'tauren': 6, 'gnome': 8, 'troll': 9,
    'bloodelf': 914, 'draenei': 927,
}
HORDE = frozenset({'orc', 'scourge', 'undead', 'tauren', 'troll', 'bloodelf'})
ALLIANCE_RACES = frozenset({'human', 'dwarf', 'nightelf', 'gnome', 'draenei'})
PLAYER, ALLIANCE, HORDE_MASK = 1, 2, 4


def faction_of(race):
    """Return 'horde' or 'alliance' for a race name or client race token.

    Unknown or missing races return None: callers decide how to fail closed
    instead of assuming a faction.
    """
    key = (race or '').replace(' ', '').replace('_', '').casefold()
    if key in HORDE:
        return 'horde'
    if key in ALLIANCE_RACES:
        return 'alliance'
    return None


def character_team(state):
    """Faction of the live character from its telemetry race token, or None."""
    return faction_of(getattr(getattr(state, 'resources', None), 'race_token', ''))


def dbc_rows(path, fields):
    """Validate the WDBC header and record dimensions before reading integers."""
    data = path.read_bytes()
    if len(data) < 20:
        raise ValueError(f'{path.name}: truncated header')
    magic, count, width, record_size, strings = struct.unpack_from('<4s4I', data)
    if (magic != b'WDBC' or width != fields or record_size != fields*4
            or not 0 < count <= 100000 or strings < 1
            or len(data) != 20+count*record_size+strings):
        raise ValueError(f'{path.name}: incompatible WotLK DBC layout')
    rows = tuple(struct.iter_unpack(f'<{fields}I', data[20:20+count*record_size]))
    if len({r[0] for r in rows}) != count:
        raise ValueError(f'{path.name}: duplicate IDs')
    return rows


@dataclass(frozen=True)
class Template:
    id: int
    faction: int
    flags: int
    group: int
    friends: int
    enemies: int
    enemy_ids: tuple
    friend_ids: tuple

    @classmethod
    def from_row(cls, row):
        return cls(*row[:6], tuple(row[6:10]), tuple(row[10:14]))

    def relation(self, other):
        if other.faction and other.faction in self.enemy_ids:
            return 'hostile'
        if other.faction and other.faction in self.friend_ids:
            return 'friendly'
        if self.enemies & other.group:
            return 'hostile'
        if (self.id == other.id or self.friends & other.group
                or self.group & other.friends):
            return 'friendly'
        return 'neutral'


@dataclass(frozen=True)
class Faction:
    id: int
    reputation_index: int

    @classmethod
    def from_row(cls, row):
        return cls(row[0], -1 if row[1] == 0xffffffff else row[1])


@dataclass(frozen=True)
class FactionCatalog:
    templates: dict
    factions: dict

    @classmethod
    def load(cls, directory):
        directory = Path(directory)
        templates = {r[0]: Template.from_row(r)
                     for r in dbc_rows(directory/'FactionTemplate.dbc', 14)}
        factions = {r[0]: Faction.from_row(r)
                    for r in dbc_rows(directory/'Faction.dbc', 57)}
        return cls(templates, factions)

    def player(self, player_template, race):
        if player_template:
            return self.templates.get(player_template)
        # No guessed template ID: find a unique race faction/player group.
        faction = RACE_FACTIONS.get(race.lower())
        if faction is None:
            return None
        mask = PLAYER | (HORDE_MASK if race.lower() in HORDE else ALLIANCE)
        matches = [t for t in self.templates.values()
                   if t.faction == faction and t.group & mask == mask]
        return matches[0] if len(matches) == 1 else None

    def route_relation(self, creature_template, player_template=None, race=''):
        npc = self.templates.get(creature_template)
        player = self.player(player_template, race)
        if npc is None or player is None:
            return 'unknown'
        # Hates-all-except-friends or contested-PvP flags require special
        # live state. Never suppress an explicit hostile relationship.
        relation = npc.relation(player)
        if relation == 'hostile' or player.relation(npc) == 'hostile':
            return 'hostile'
        if npc.flags & (0x1000 | 0x2000):
            return 'unknown'
        faction = self.factions.get(npc.faction)
        if npc.faction and faction is None:
            return 'unknown'
        if relation == 'friendly':
            # Static same-team friendly hint; reputation can still override.
            return 'friendly'
        if faction is not None and faction.reputation_index >= 0:
            # Reputation/at-war is character-specific and not in these DBCs.
            return 'unknown'
        return 'neutral'


@lru_cache(maxsize=1)
def realm_factions():
    """Load once per process; explicit override or established local datadb."""
    configured = os.environ.get('WOTLKBUDDY_DBC_DIR')
    directory = Path(configured) if configured else Path.home()/'CopilotBuddy'/'datadb'
    try:
        result = FactionCatalog.load(directory)
    except (OSError, ValueError) as exc:
        if configured or (directory/'FactionTemplate.dbc').exists():
            LOG.warning('Faction DBC unavailable; using legacy hints: %s', exc)
        return None
    LOG.info('Loaded %d faction templates from %s', len(result.templates), directory)
    return result
