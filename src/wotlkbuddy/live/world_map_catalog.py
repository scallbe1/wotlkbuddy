"""Zone sizes and town continents read from the realm's own client DBC files.

Nothing here lists a zone or town by name: every answer comes from
WorldMapArea, DungeonMap, AreaTable and Map in the realm DBC archive. When the
archive is missing or a name is unknown or ambiguous, the answer is None and
callers refuse to guess.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import logging
import os
from pathlib import Path
from struct import pack, unpack

LOG = logging.getLogger(__name__)


def default_dbc_source() -> Path:
    """The realm DBC archive shipped with this checkout, or an explicit override."""
    configured = os.environ.get('WOTLKBUDDY_DBC_ARCHIVE')
    if configured:
        return Path(configured).expanduser()
    return Path(__file__).resolve().parents[3] / 'datadb' / 'realm-source' / 'dbc.tar.gz'


def _floats(fields):
    return unpack(f'<{len(fields)}f', pack(f'<{len(fields)}I', *fields))


def _signed(value):
    return unpack('<i', pack('<I', value))[0]


@dataclass(frozen=True)
class ZoneSpan:
    map_id: int
    width: float
    height: float


@dataclass(frozen=True)
class WorldMapCatalog:
    spans: dict[str, ZoneSpan]
    town_maps: dict[str, frozenset[int]]
    # AreaTable ExplorationLevel by subzone name; an inn subzone (level 0)
    # takes its town's level: Gallows' End Tavern -> Brill (5).
    town_levels: dict[str, int] = None

    @classmethod
    def load(cls, source) -> 'WorldMapCatalog':
        from wotlkbuddy.navigation.taxi_network import read_table, text_at
        floors = {r[0]: (r[1], *_floats(r[3:7]))
                  for r in read_table(source, 'DungeonMap.dbc', 8)[0]}
        rows, strings = read_table(source, 'WorldMapArea.dbc', 11)
        spans = {}
        for r in rows:
            name = text_at(strings, r[3])
            left, right, top, bottom = _floats(r[4:8])
            width, height = left - right, top - bottom
            floor = floors.get(_signed(r[9]))
            if width <= 0 and floor is not None and floor[0] == r[1]:
                # City maps drawn as floors (Dalaran) take the default floor's size.
                _, f_left, f_right, f_top, f_bottom = floor
                width, height = abs(f_left - f_right), abs(f_top - f_bottom)
            if name and width > 0 and height > 0:
                spans.setdefault(name, []).append(ZoneSpan(r[1], width, height))
        world_maps = {r[0] for r in read_table(source, 'Map.dbc', 66)[0] if r[2] == 0}
        areas, area_strings = read_table(source, 'AreaTable.dbc', 36)
        towns: dict[str, set[int]] = {}
        by_id = {r[0]: r for r in areas}
        # An inn subzone has no level of its own and often hangs straight off
        # its zone (Gallows' End Tavern -> Tirisfal Glades, level 0), so take
        # the typical level of that zone's other areas instead.
        zone_levels: dict[int, list[int]] = {}
        for r in areas:
            if r[10] > 0:
                zone_levels.setdefault(r[2], []).append(r[10])
        def typical(zone_id):
            values = sorted(zone_levels.get(zone_id, ()))
            return values[len(values) // 2] if values else 0
        levels: dict[str, set[int]] = {}
        for r in areas:
            name = text_at(area_strings, r[11]).strip().casefold()
            if name and r[1] in world_maps:
                towns.setdefault(name, set()).add(r[1])
                level, parent = r[10], by_id.get(r[2])
                if level <= 0 and parent is not None:
                    level = parent[10] if parent[2] != 0 and parent[10] > 0 else typical(parent[0])
                if level > 0:
                    levels.setdefault(name, set()).add(level)
        return cls({k: v[0] for k, v in spans.items() if len(v) == 1},
                   {k: frozenset(v) for k, v in towns.items()},
                   {k: next(iter(v)) for k, v in levels.items() if len(v) == 1})

    def zone_span(self, map_token: str) -> ZoneSpan | None:
        return self.spans.get(map_token)

    def town_map(self, town: str) -> int | None:
        """Continent of a subzone name such as GetBindLocation reports, if unique."""
        maps = self.town_maps.get((town or '').strip().casefold(), frozenset())
        return next(iter(maps)) if len(maps) == 1 else None


    def town_level(self, town: str) -> int | None:
        """The realm's level for a town or inn subzone name, if known and unique."""
        return (self.town_levels or {}).get((town or '').strip().casefold())


@lru_cache(maxsize=4)
def world_map_catalog(source: str | None = None) -> WorldMapCatalog | None:
    """Load once per process; None when the realm DBC archive is unavailable."""
    path = Path(source) if source else default_dbc_source()
    try:
        return WorldMapCatalog.load(path)
    except (OSError, ValueError, KeyError) as exc:
        LOG.warning('World map DBC data unavailable (%s): %s', path, exc)
        return None


def zone_span(map_token: str) -> ZoneSpan | None:
    catalog = world_map_catalog()
    return None if catalog is None else catalog.zone_span(map_token)


def town_map(town: str) -> int | None:
    catalog = world_map_catalog()
    return None if catalog is None else catalog.town_map(town)


def town_level(town: str) -> int | None:
    catalog = world_map_catalog()
    return None if catalog is None else catalog.town_level(town)
