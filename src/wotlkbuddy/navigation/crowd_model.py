"""How many fights a route will start, from AzerothCore spawns and templates.

creature_threats.tsv (tools/extract_creature_threats.py) lists every
attackable open-world creature: its level range, faction template, rank and
detection range, and every spawn position. A route walks into a fight with a
creature when it passes inside that creature's aggro range for the player's
level (patrol_model.aggro_radius, which is small for gray creatures but not
zero). Creatures that are not hostile to this character (realm faction
catalog) do not count.

Static spawns can be dead or moved; this is a cost estimate for choosing
between routes, never a safety check. Live scans still decide what to fight.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from math import hypot

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.patrol_model import MARGIN, aggro_radius

CELL = 64.0
FIGHT_SECONDS = 12.0        # a normal fight plus looting, as a travel-time cost
CLOSED_YARDS = 12.0         # a live enemy this near a spawn point is that spawn
GOLD_RANKS = {1, 3}         # elites are the patrol planner's business


@dataclass(frozen=True)
class Template:
    entry: int
    minlevel: int
    maxlevel: int
    faction: int
    rank: int
    detection: float


@lru_cache(maxsize=1)
def load_crowd():
    """(templates by entry, {(map, cx, cy): [(entry, x, y, z), ...]})."""
    text = resources.files('wotlkbuddy.navigation').joinpath('creature_threats.tsv').read_text('utf-8')
    templates, grid = {}, {}
    for line in text.splitlines():
        if not line or line[0] == '#':
            continue
        c = line.split('\t')
        if c[0] == 'T':
            templates[int(c[1])] = Template(int(c[1]), int(c[2]), int(c[3]), int(c[4]),
                                            int(c[5]), float(c[6]))
        elif c[0] == 'S':
            x, y = float(c[3]), float(c[4])
            grid.setdefault((int(c[2]), int(x//CELL), int(y//CELL)), []).append(
                (int(c[1]), x, y, float(c[5])))
    return templates, grid


def gray_level(level):
    if level <= 5:
        return 0
    if level <= 39:
        return level-5-level//10
    if level <= 59:
        return level-1-level//5
    return level-9


@lru_cache(maxsize=4096)
def hostile_template(faction, race_token):
    from wotlkbuddy.live.faction_catalog import realm_factions
    catalog = realm_factions()
    if catalog is None:
        return False
    return catalog.route_relation(faction, None, race_token) == 'hostile'


class Crowd:
    """Fights a path would start for one character."""

    def __init__(self, map_id, player_level, race_token, *, hostile=None):
        self.map_id, self.level, self.race = map_id, player_level, race_token
        self.templates, self.grid = load_crowd()
        self.hostile = hostile or (lambda t: hostile_template(t.faction, race_token))
        self._radius = {}
        self.closed = ()        # positions of enemies he found no pull past

    def radius(self, template):
        """Aggro range for this character, or None if the creature never starts a fight."""
        if template.entry not in self._radius:
            level = template.maxlevel
            # Gray creatures still attack on sight on this server, only from
            # closer (aggro_radius shrinks with the level gap); live
            # 20261213-003718: level 11-12 bears, worgs and Moonrage did.
            ignored = template.rank in GOLD_RANKS or not self.hostile(template)
            # The live checks stop him MARGIN before one far too strong for him
            # notices (planned_route.elite_radius), so a plan must stay out of
            # that too: live 20261227-232053 it led past level 40 Sentinels and
            # was refused half way, again and again.
            keep_off = MARGIN if level > self.level+5 else 0.
            self._radius[template.entry] = None if ignored else keep_off+aggro_radius(
                template.detection, level, self.level)
        return self._radius[template.entry]

    def near(self, point, reach):
        cx, cy = int(point.x//CELL), int(point.y//CELL)
        span = int(reach//CELL)+1
        for gx in range(cx-span, cx+span+1):
            for gy in range(cy-span, cy+span+1):
                yield from self.grid.get((self.map_id, gx, gy), ())

    def fights(self, points):
        """Distinct spawns whose aggro range the path points pass through."""
        hit = set()
        for p in points:
            for spawn in self.near(p, 45.0):
                if spawn in hit:
                    continue
                template = self.templates.get(spawn[0])
                radius = self.radius(template) if template else None
                if radius is not None and abs(spawn[3]-p.z) <= 12 and hypot(spawn[1]-p.x, spawn[2]-p.y) <= radius:
                    hit.add(spawn)
        return hit

    def camp(self, spawn):
        """Every creature that joins when this one is pulled.

        Friends at its side (ASSIST_YARDS) always come; a creature that flees
        or calls for help (realm SmartAI, navigation.assist) brings every
        friend within its assistance radius. Grays only notice from close up.
        """
        from wotlkbuddy.navigation.assist import assist_radius, helps
        from wotlkbuddy.questing.encounter import ASSIST_YARDS
        reach = max(ASSIST_YARDS, assist_radius(spawn[0]))
        out = []
        for other in self.near(Vec3(spawn[1], spawn[2], spawn[3]), reach):
            template = self.templates.get(other[0])
            if (template is None or self.radius(template) is None or not helps(other[0], spawn[0])
                    or abs(other[3]-spawn[3]) > 12
                    or hypot(other[1]-spawn[1], other[2]-spawn[2]) > reach):
                continue
            out.append(other)
        return out

    def refused(self, spawn):
        """He stood in front of this one lately and found no pull he could take, or it is far too strong for him.

        Live 20261227-234220: 73 yards past level 40 Sentinels was 'no clear local
        shortcut', over and over; the way round is 500 yards.
        """
        template = self.templates.get(spawn[0])
        return template is not None and template.maxlevel > self.level+5 or any(hypot(c.x-spawn[1], c.y-spawn[2]) <= CLOSED_YARDS and abs(c.z-spawn[3]) <= 8
                   for c in self.closed)

    def unwinnable(self, spawn):
        """A camp beyond the Mage's pull budget (encounter.assess_encounter's rules)."""
        if self.refused(spawn):
            return True
        key = ('camp', spawn)
        if key not in self._radius:
            levels = [self.templates[o[0]].maxlevel for o in self.camp(spawn)
                      if self.templates[o[0]].maxlevel > gray_level(self.level)]
            deficits = [self.level-lv for lv in levels]
            # A red creature (three or more levels above him) is no fair fight
            # even alone (encounter rules; live 20261213-152034: a level 23
            # Starving Mountain Lion and a level 25 Elder Gray Bear on the
            # 'safe' route through the Hillsbrad hills killed him).
            self._radius[key] = (any(d < -2 for d in deficits)
                                 or len(levels) > 3
                                 or (len(levels) == 3 and not (min(deficits) >= 1 and sum(deficits) >= 6))
                                 or (len(levels) == 2 and min(deficits) < 0))
        return self._radius[key]

    def killers_at(self, point):
        """Red creatures (three or more levels above him) that notice him standing there."""
        return [s for s in self.fights([point])
                if self.templates[s[0]].maxlevel-self.level > 2]

    def blocked(self, points):
        """Spawns on the path whose whole camp he could not survive."""
        return [s for s in self.fights(points) if self.unwinnable(s)]

    def cost(self, points):
        fights = self.fights(points)
        if any(self.unwinnable(s) for s in fights):
            return float('inf')
        return FIGHT_SECONDS*len(fights)
