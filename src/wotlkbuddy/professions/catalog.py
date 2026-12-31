"""Realm facts for Herbalism and Alchemy, and the plain arithmetic on them."""
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

from wotlkbuddy.game.types import Vec3


class Professions(NamedTuple):
    """What the addon reports about his professions and the bags."""
    herbalism: int
    herbalism_cap: int
    alchemy: int
    alchemy_cap: int
    free_slots: int            # main professions he can still learn; -1 = not reported
    window_open: bool          # the Alchemy window
    recipes: int               # bit n-1 = craft number n is learned; -1 = window not seen yet
    held: dict                 # item id -> quantity
    teleports: int = -1        # bit per known teleport (questing/teleports.tsv); -1 = older addon

    def knows(self, craft):
        return self.recipes >= 0 and bool(self.recipes >> (craft-1) & 1)


class Herb(NamedTuple):
    name: str
    item: int
    skill: int
    entries: tuple


class Potion(NamedTuple):
    craft: int
    item: int
    name: str
    skill: int
    heals: int
    yellow: int
    grey: int
    reagents: tuple


class Trainer(NamedTuple):
    entry: int
    name: str
    profession: str
    least: int                 # below this skill he offers no training
    cap: int


class Seller(NamedTuple):
    entry: int
    name: str


class Spot(NamedTuple):
    map_id: int
    entry: int
    position: Vec3
    zone: str
    respawn: int               # seconds after someone picked it


def _rows(name):
    text = Path(__file__).with_name(name).read_text(encoding='utf-8')
    return [line.split('\t') for line in text.splitlines() if line and not line.startswith('#')]


HERBS = tuple(Herb(n, int(i), int(s), tuple(map(int, e.split(',')))) for n, i, s, e in _rows('herbs.tsv'))
HERB_BY_ENTRY = {entry: herb for herb in HERBS for entry in herb.entries}
HERB_BY_ITEM = {herb.item: herb for herb in HERBS}
POTIONS = tuple(Potion(int(c), int(i), n, int(s), int(h), int(y), int(g), tuple(map(int, r.split(','))))
                for c, i, n, s, h, y, g, r in _rows('potions.tsv'))
TRAINERS = tuple(Trainer(int(e), n, p, int(least), int(c)) for e, n, p, least, c in _rows('trainers.tsv'))
RECIPES = {int(i): (n, int(s)) for i, n, s in _rows('recipes.tsv')}     # item that teaches Alchemy: (name, skill)
VIAL_SELLERS = tuple(Seller(int(e), n) for e, n in _rows('vial_sellers.tsv'))
MINOR, LESSER, HEALING, GREATER = POTIONS
EMPTY_VIAL, LEADED_VIAL = 3371, 3372
VIALS = (EMPTY_VIAL, LEADED_VIAL)
PEACEBLOOM, SILVERLEAF, BRIARTHORN, BRUISEWEED = 2447, 765, 2450, 2453
POTION_STACK = 20
REAGENTS = frozenset(i for p in POTIONS for i in p.reagents)
# The order of the item counts in the addon's PR row.
ROW_ITEMS = (2447, 765, 2449, 785, 2450, 2453, 3356, 3357, 3371, 3372, 118, 858, 929, 1710, 17031)


@lru_cache(maxsize=1)
def herb_spots():
    return tuple(Spot(int(m), int(e), Vec3(float(x), float(y), float(z)), zone, int(back))
                 for m, e, x, y, z, zone, back in _rows('herb_spots.tsv'))


def craft_chance(potion, skill):
    """Chance that one more of these raises Alchemy (AzerothCore SkillGainChance)."""
    if skill >= potion.grey:
        return 0.
    if skill >= (potion.grey+potion.yellow)//2:
        return .25
    return .75 if skill >= potion.yellow else 1.


def herb_chance(herb, skill):
    """Chance that picking this one raises Herbalism (AzerothCore UpdateGatherSkill)."""
    if skill < herb.skill or skill >= herb.skill+100:
        return 0.
    return 1. if skill < herb.skill+25 else .75 if skill < herb.skill+50 else .25


def pickable(herb, row):
    return row.herbalism > 0 and row.herbalism >= herb.skill


def wasted_skill(herb, row):
    """At the cap no herb teaches him anything until a trainer raises it."""
    return row.herbalism >= row.herbalism_cap or herb_chance(herb, row.herbalism) <= 0


def held(row, item):
    return row.held.get(item, 0)


def minors_to_brew(row):
    """Minor Healing Potions still to brew before Alchemy can reach Healing Potion (110).

    Minors raise the skill past 55; then each Lesser uses one Minor and a
    Briarthorn. The answer is the expected number, counting the ones he has.
    """
    for brewed in range(200):
        skill = float(max(1, row.alchemy))
        for _ in range(brewed):
            skill += craft_chance(MINOR, skill)
        for _ in range(held(row, MINOR.item)+brewed if skill >= LESSER.skill else 0):
            skill += craft_chance(LESSER, skill)
        if skill >= HEALING.skill:
            return brewed
    return 200


def potion_herbs(row):
    """The herbs his next better potions wait for: Briarthorn turns a Minor into a Lesser one."""
    return frozenset((BRIARTHORN, BRUISEWEED)) if row.alchemy > 0 else frozenset()


def potions_short(row):
    """True while he has fewer than a stack of potions better than the Minor ones."""
    return row.alchemy > 0 and sum(held(row, p.item) for p in (LESSER, HEALING, GREATER)) < POTION_STACK


def stack_herbs(row):
    """{herb: how many} to fill up to a stack of good potions, with what he can brew now."""
    n, minors = POTION_STACK-sum(held(row, p.item) for p in (LESSER, HEALING, GREATER)), held(row, MINOR.item)
    if n <= 0:
        return {}
    if row.knows(HEALING.craft) and pickable(HERB_BY_ITEM[BRUISEWEED], row):
        return {BRIARTHORN: n, BRUISEWEED: n}
    if minors and row.alchemy >= LESSER.skill:
        return {BRIARTHORN: min(n, minors)}
    return {SILVERLEAF: n, PEACEBLOOM: n}


def heals_enough(item, player):
    """A potion counts for a hard fight when it gives back a fifth of his health.

    A Minor Healing Potion heals about 80; with 458 health it does not make
    two attackers at once survivable. He carries them to brew better ones.
    """
    potion = next((p for p in POTIONS if p.item == item), None)
    health = getattr(player, 'max_health', None)
    return potion is None or not isinstance(health, int) or potion.heals >= .2*health
