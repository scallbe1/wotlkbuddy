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

from wotlkbuddy.live.standings import FRIENDLY, HOSTILE

LOG = logging.getLogger(__name__)
RACE_FACTIONS = {
    'human': 1, 'orc': 2, 'dwarf': 3, 'nightelf': 4, 'scourge': 5,
    'undead': 5, 'tauren': 6, 'gnome': 8, 'troll': 9,
    'bloodelf': 914, 'draenei': 927,
}
HORDE = frozenset({'orc', 'scourge', 'undead', 'tauren', 'troll', 'bloodelf'})
ALLIANCE_RACES = frozenset({'human', 'dwarf', 'nightelf', 'gnome', 'draenei'})
PLAYER, ALLIANCE, HORDE_MASK = 1, 2, 4
CONTESTED_GUARD, HATES_ALL = 0x1000, 0x2000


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


RACE_IDS = {'human': 1, 'orc': 2, 'dwarf': 3, 'nightelf': 4, 'scourge': 5, 'undead': 5,
            'tauren': 6, 'gnome': 7, 'troll': 8, 'bloodelf': 10, 'draenei': 11}
HOSTILE_BELOW = -3000  # Hostile standing starts at -3001 and attacks on sight


def signed(value):
    return value - 2**32 if value >= 2**31 else value


@dataclass(frozen=True)
class Faction:
    id: int
    reputation_index: int
    race_masks: tuple = ()
    base_reputation: tuple = ()
    name: str = ''

    @classmethod
    def from_row(cls, row, strings=b'\0'):
        from wotlkbuddy.navigation.taxi_network import text_at
        return cls(row[0], -1 if row[1] == 0xffffffff else row[1],
                   tuple(row[2:6]), tuple(signed(v) for v in row[10:14]),
                   text_at(strings, row[23]))

    @property
    def standing(self):
        """His own standing now (1 to 8), or None while the client has not shown it."""
        from wotlkbuddy.live.standings import standing
        return standing(self.name) if self.reputation_index >= 0 else None

    def starting_reputation(self, race):
        """Base standing for this race, or None when the race is unknown."""
        race_id = RACE_IDS.get((race or '').replace(' ', '').replace('_', '').casefold())
        if race_id is None:
            return None
        bit = 1 << (race_id-1)
        for mask, base in zip(self.race_masks, self.base_reputation):
            if mask & bit:
                return base
        return 0


@dataclass(frozen=True)
class FactionCatalog:
    templates: dict
    factions: dict

    @classmethod
    def load(cls, source):
        """Read from a DBC directory or from the realm DBC archive (.tar.gz)."""
        source = Path(source)
        if source.is_file():
            from wotlkbuddy.navigation.taxi_network import read_table
            template_rows = read_table(source, 'FactionTemplate.dbc', 14)[0]
            faction_rows, strings = read_table(source, 'Faction.dbc', 57)
        else:
            template_rows = dbc_rows(source/'FactionTemplate.dbc', 14)
            faction_rows = dbc_rows(source/'Faction.dbc', 57)
            data = (source/'Faction.dbc').read_bytes()
            strings = data[20+len(faction_rows)*57*4:]
        templates = {r[0]: Template.from_row(r) for r in template_rows}
        factions = {r[0]: Faction.from_row(r, strings) for r in faction_rows}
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
        faction = self.factions.get(npc.faction)
        if faction is not None and faction.standing is not None and not npc.flags & HATES_ALL:
            # As the server does it: with a faction that keeps a reputation, his
            # standing decides, whatever the tables say (Timbermaw Hold).
            return ('hostile' if faction.standing <= HOSTILE else
                    'friendly' if relation == 'friendly' or faction.standing >= FRIENDLY else 'neutral')
        if relation == 'hostile' or player.relation(npc) == 'hostile':
            return 'hostile'
        if npc.flags & HATES_ALL:
            return 'unknown'
        if npc.flags & CONTESTED_GUARD:
            return 'unknown'
        if npc.faction and faction is None:
            return 'unknown'
        if relation == 'friendly':
            # Static same-team friendly hint; reputation can still override.
            return 'friendly'
        if faction is not None and faction.reputation_index >= 0:
            # A faction he has not met: only its starting reputation is known.
            return 'unknown'
        return 'neutral'

    def reputation_only(self, creature_template, player_template=None, race=''):
        """True when the route relation is 'unknown' only because the NPC's
        faction keeps a reputation (Argent Dawn, Cenarion Circle...): no
        hostile template relation and no hates-all flag."""
        npc = self.templates.get(creature_template)
        player = self.player(player_template, race)
        if npc is None or player is None:
            return False
        if npc.relation(player) == 'hostile' or player.relation(npc) == 'hostile':
            return False
        # A contested guard (0x1000) only goes for players who fight other
        # players. Live 20261228-005350: the level 57 bruiser at Ratchet's gate
        # counted as a deadly enemy, and he stood 45 yards before the town.
        if npc.flags & HATES_ALL:
            return False
        faction = self.factions.get(npc.faction)
        if faction is None:
            return False
        if faction.reputation_index < 0:
            return bool(npc.flags & CONTESTED_GUARD)
        # A faction that starts Hostile (Timbermaw, Bloodsail, Syndicate)
        # attacks on sight; Argent Dawn starts Neutral (+200).
        base = faction.starting_reputation(race)
        return base is not None and base >= HOSTILE_BELOW


def faction_source():
    """WOTLKBUDDY_DBC_DIR if set, else the realm DBC archive in this checkout.

    The old default, ~/CopilotBuddy/datadb, is only a fallback for checkouts
    without the archive: the same two tables ship in datadb/realm-source.
    """
    configured = os.environ.get('WOTLKBUDDY_DBC_DIR')
    if configured:
        return Path(configured).expanduser()
    from wotlkbuddy.live.world_map_catalog import default_dbc_source
    archive = default_dbc_source()
    return archive if archive.is_file() else Path.home()/'CopilotBuddy'/'datadb'


@lru_cache(maxsize=1)
def realm_factions():
    """Load once per process from faction_source()."""
    configured = os.environ.get('WOTLKBUDDY_DBC_DIR')
    directory = faction_source()
    try:
        result = FactionCatalog.load(directory)
    except (OSError, ValueError) as exc:
        if configured or (directory/'FactionTemplate.dbc').exists():
            LOG.warning('Faction DBC unavailable; using legacy hints: %s', exc)
        return None
    LOG.info('Loaded %d faction templates from %s', len(result.templates), directory)
    return result
