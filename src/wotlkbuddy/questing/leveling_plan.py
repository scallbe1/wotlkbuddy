"""Which zones at which level, and which quests to leave or to wait with: one XML file for a kind of character.

leveling_plans/*.xml. The operator, 20261229: 'develop a most efficient plan' for the Undead Mage. The first
one there was made from the logs; a character without a plan follows the Auto-Loader as before.
"""
from dataclasses import dataclass, replace
from functools import lru_cache
from math import inf
from pathlib import Path
import xml.etree.ElementTree as ET

from wotlkbuddy.game.types import Vec3

PLANS = Path(__file__).resolve().parent.parent/'leveling_plans'
WORTH_IT = 5            # a quest this many levels below him still pays in full, one more a fifth less, and so on;
                        # the operator 20261231, level 14, on level 8 ones: 'is that optimal for us?'
CONTINENTS = {'Eastern Kingdoms': 0, 'Kalimdor': 1}
ABOVE = 2               # and one this many above him is still better than none
_active = [None]


class PlanError(ValueError):
    pass


@dataclass(frozen=True)
class Stage:
    first: int
    last: int
    map_id: int
    zones: tuple        # (name, only these quests or None)


@dataclass(frozen=True)
class Plan:
    name: str
    race: str
    class_name: str
    stages: tuple
    skip: frozenset
    wait: tuple         # (quest, level)
    wait_to_hand_in: frozenset = frozenset()

    def at(self, level):
        """The index of the stage for this level."""
        return next((i for i, s in enumerate(self.stages) if level <= s.last), len(self.stages)-1)


def load(path):
    try:
        root = ET.parse(path).getroot()
        stages = tuple(Stage(int(s.get('from')), int(s.get('to')), CONTINENTS[s.get('continent')], tuple(
            (z.attrib['name'], frozenset(map(int, z.get('only').split())) if z.get('only') else None)
            for z in s.findall('Zone'))) for s in root.findall('Stage'))
        plan = Plan(root.attrib['name'], root.attrib['race'], root.attrib['class'], stages,
                    frozenset(int(q.attrib['quest']) for q in root.findall('Skip')),
                    tuple((int(q.attrib['quest']), int(q.attrib['until'])) for q in root.findall('Wait')),
                    frozenset(int(q.attrib['quest']) for q in root.findall('Wait') if q.get('hand_in') == 'yes'))
    except (ET.ParseError, KeyError, TypeError, ValueError) as exc:
        raise PlanError(f'{Path(path).name}: {exc!r}') from exc
    if not stages or stages[0].first != 1 or any(b.first != a.last+1 for a, b in zip(stages, stages[1:])):
        raise PlanError(f'{Path(path).name}: the stages must follow one another from level 1 on')
    for stage in stages:
        unknown = [name for name, _ in stage.zones if not profiles(name)]
        if unknown or not stage.zones:
            raise PlanError(f'{Path(path).name}: no quest profile for {unknown or stage.first}')
    return plan


@lru_cache(maxsize=None)
def plan_for(race, class_name):
    """The plan made for this race and class, or None."""
    return next((p for p in map(load, sorted(PLANS.glob('*.xml')))
                 if (p.race, p.class_name) == (race, class_name)), None)


def use(race, class_name):
    """From now on this character's plan, or none, counts."""
    found = plan_for(race, class_name)
    if found is not _active[0]:
        from wotlkbuddy.questing import pace
        pace.reset()
    _active[0] = found
    return _active[0]


def active():
    return _active[0]


@lru_cache(maxsize=None)
def profiles(zone):
    """The Horde quest profiles of a zone, the bot's own first."""
    from wotlkbuddy.questing.profile import bundled_questing_profiles, native_profiles_root
    own = [p for p in (native_profiles_root()/'Horde').rglob('*.xml') if p.stem.startswith(zone.replace(' ', '-')+'-')]
    pack = [p for p in (bundled_questing_profiles()/'Profile v3'/'Horde').glob('*.xml')
            if p.stem.partition('_')[2].partition(' (')[0] == zone]
    return tuple(sorted(own)+sorted(pack, key=lambda p: (first_level(p), p.name)))


def first_level(path):
    found = path.stem.rpartition(' (')[2].partition('-')[0]
    return int(found) if found.isdigit() else 0


@lru_cache(maxsize=None)
def loaded(path):
    from wotlkbuddy.questing.profile import load_questing_profile
    return load_questing_profile(path)


@lru_cache(maxsize=None)
def skipped(plan):
    """What the plan never takes: its Skip rows, and what a zone with `only` has besides."""
    besides = {s.quest_id for stage in plan.stages for name, only in stage.zones if only is not None
               for p in profiles(name) for s in loaded(p).steps if s.kind == 'pickup' and s.quest_id not in only}
    return plan.skip | besides


def left_out(quest_id):
    return _active[0] is not None and quest_id in skipped(_active[0])


def waits_until(quest_id):
    return 0 if _active[0] is None else dict(_active[0].wait).get(quest_id, 0)


def hand_ins_waiting(state):
    """Hand-ins whose receiver stands where he is not yet strong enough to go: the plan says so, or it is a
    message to carry somewhere for a character of a higher level (Journey to the Marsh, 38, at 31)."""
    if _active[0] is None:
        return frozenset()
    level = state.player.level
    return frozenset(q for q in _active[0].wait_to_hand_in if level < waits_until(q)) | {
        q.quest_id for q in state.quests if not (getattr(q, 'complete', False) or getattr(q, 'objectives', ()))
        and getattr(q, 'level', 0) > level+ABOVE}


def fits(quest_level, level, above=ABOVE):
    """Neither worthless to him nor too hard; a level of 0 or less goes with his own."""
    return quest_level <= 0 or level-WORTH_IT <= quest_level <= level+above


@lru_cache(maxsize=None)
def giver_stands(step, db, map_id):
    """Somebody on this continent gives it: not an item he may find some day, nor one missing on this realm.

    One quest that can never be taken would hold him in its stage for good.
    """
    from wotlkbuddy.questing.npc_catalog import quest_giver_position
    if step.giver_type == 'object' or db is None:
        return step.world_position is not None
    return bool(step.npc_name) and quest_giver_position(
        db, step, map_id=map_id, origin=step.world_position or Vec3(0, 0, 0), radius=inf) is not None


def open_quests(stage, state, db, above=0, *, beside=None):
    """The quests of this stage he could go and take now; above: also those so many levels above him.

    beside(step): only from those he need not walk to, and then also what he will work on soon."""
    from wotlkbuddy.questing.group_quests import not_for_him, takes
    from wotlkbuddy.questing.quest_metadata import QuestCatalog, catalog_giver_matches, metadata_for
    metadata = metadata_for(db)
    level = state.player.level
    catalog = metadata if isinstance(metadata, QuestCatalog) else QuestCatalog(metadata)
    active_ids = {q.quest_id for q in state.quests}
    done = {q for q, finished in state.quest_completions if finished}
    found = set()
    for name, _ in stage.zones:
        for path in profiles(name):
            for step in loaded(path).steps:
                rule = metadata.get(step.quest_id) if step.kind == 'pickup' and step.supported else None
                if (rule is not None and step.quest_id not in active_ids | done
                        and fits(rule.level, level, above)
                        and (takes(step.quest_id, level, getattr(catalog, 'records', {}).get(step.quest_id)) if beside else not not_for_him(step.quest_id, level))
                        and catalog.discovery_eligible(rule, state, active_ids, done)
                        and (rule.previous <= 0 or rule.previous in done)
                        and catalog_giver_matches(metadata, step) and giver_stands(step, db, stage.map_id)
                        and (beside is None or beside(step))):
                    found.add(step.quest_id)
    return frozenset(found)


def quests_now(plan, state, db, map_id, *, stay=False):
    """(stage, its quests to take now), or (None, none).

    His level's stage comes first; then the quests up to two levels above him there, or in the nearest stage
    on this continent. The other continent is for his level's stage only, or when all of this is empty:
    a crossing takes longer than a quest or two pay for. stay: this continent only.
    """
    here = plan.at(state.player.level)
    by_distance = sorted(range(len(plan.stages)), key=lambda i: (abs(i-here), -i))
    ashore = [i for i in by_distance if plan.stages[i].map_id == map_id]
    own = [] if stay and here not in ashore else [(here, 0), (here, ABOVE)]
    for i, above in [*own, *((i, 0) for i in ashore), *((i, ABOVE) for i in ashore)]:
        found = open_quests(plan.stages[i], state, db, above)
        if found:
            return plan.stages[i], found
    if stay:
        return None, frozenset()
    most = max(((i, open_quests(plan.stages[i], state, db)) for i in by_distance), key=lambda x: len(x[1]))
    return (plan.stages[most[0]], most[1]) if most[1] else (None, frozenset())


def wanted_map(state, map_id, db):
    """The continent his next quests are on, or None: no plan, or nothing left in it."""
    from wotlkbuddy.questing import pace
    if _active[0] is not None and pace.next_map() is not None:
        return pace.next_map()
    stage = None if _active[0] is None else quests_now(_active[0], state, db, map_id)[0]
    return None if stage is None else stage.map_id


def first_profile(plan, level, map_id):
    """The profile whose vendors and places fit: his stage's, or the last one before it on this continent."""
    here = plan.at(level)
    order = [*range(here, -1, -1), *range(here+1, len(plan.stages))]
    fits = [plan.stages[i] for i in order if map_id in (None, plan.stages[i].map_id)]
    at_level = [p for name, _ in (fits or [plan.stages[here]])[0].zones for p in profiles(name)]
    return max((p for p in at_level if first_level(p) <= level), key=first_level, default=at_level[0])


def with_stage(profile, state, map_id, db, log, chosen=None):
    """The profile with the quests to be taken in his stage of the plan, and no others to be taken.

    chosen: [(stage, quests)] when that is settled already."""
    plan = _active[0]
    if plan is None or state.truncated:
        return profile
    if chosen is None:
        found = quests_now(plan, state, db, map_id)
        chosen = [found] if found[1] else []
    journal = {q.quest_id for q in state.quests}
    # The hand-in of a quest he has not got would hold back every other quest of that giver.
    steps = tuple(s for s in profile.steps if s.kind != 'pickup' and (s.quest_id <= 0 or s.quest_id in journal))
    if not chosen:
        log(f'{plan.name}: no quest to take')
    quests = tuple(profile.quests)
    for stage, wanted in chosen:
        names = ', '.join(name for name, _ in stage.zones)
        log(f'{plan.name}: {len(wanted)} quests to take in {names}')
        if stage.map_id == map_id:
            taken = {s.quest_id for s in steps if s.kind == 'pickup'}
            quests, steps = with_quests(stage, wanted-taken, quests, steps)
    return replace(profile, quests=quests, steps=steps)


def with_quests(stage, wanted, quests, steps):
    """quests and steps with those of the stage's profiles for `wanted`."""
    sources = [loaded(path) for name, _ in stage.zones for path in profiles(name)]
    # One quest comes whole from one profile, one that has its hand-in too if there is any:
    # two sets of steps for it name two receivers.
    for kinds in ({'pickup', 'turnin'}, {'pickup'}):
        for source in sources:
            has = {kind: {s.quest_id for s in source.steps if s.kind == kind} for kind in kinds}
            new = wanted.intersection(*has.values())
            wanted -= new
            quests = tuple(q for q in quests if q.quest_id not in new)+tuple(
                q for q in source.quests if q.quest_id in new)
            steps += tuple(s for s in source.steps if s.quest_id in new)
    return quests, steps
