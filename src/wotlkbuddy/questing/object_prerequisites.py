"""Quest objects that need an item in bags first, and fetching that item.

Some UseObject objectives only work while the character carries an item that
the imported quest data does not list. object_prerequisites.tsv records each
such pairing with the creature that drops the item and an optional sourced
search landmark. Fetching reuses the guarded CollectItem combat/loot routine
with a *synthetic read-only journal* containing inventory progress; it never
fakes game/UI state or mutates WoW. Other quests are unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
from math import isfinite
from pathlib import Path
from time import sleep as real_sleep
from typing import Callable

from wotlkbuddy.questing.combat import hunt_kill_objectives
from wotlkbuddy.questing.profile import (
    QuestingProfile, ObjectiveSpec, OrderStep, QuestSpec, Source)
from wotlkbuddy.questing.worlddata import Spawn
from wotlkbuddy.live.codec import QuestObjective, QuestRecord
from wotlkbuddy.live.control import LiveControlError

PREREQUISITES_TSV = 'object_prerequisites.tsv'
MAX_FETCH_SECONDS = 900  # as long as any other hunt
KILLS_PER_ITEM = 3


@dataclass(frozen=True)
class ObjectPrerequisite:
    quest_id: int
    object_entry: int
    object_name: str
    item_id: int
    item_name: str
    item_count: int
    source_entry: int
    source_name: str
    landmark: Spawn | None

    def item_in_bags(self, state) -> bool:
        return (state.tracked_item_id == self.item_id and
                state.tracked_item_count is not None and
                state.tracked_item_count >= self.item_count)


def _entry(text: str) -> int:
    if not text.isdecimal() or not 0 < int(text) < 2**24:
        raise ValueError(f'{PREREQUISITES_TSV}: invalid entry {text!r}')
    return int(text)


def _row(fields: list[str]) -> ObjectPrerequisite:
    if len(fields) != 13:
        raise ValueError(f'{PREREQUISITES_TSV}: expected 13 columns, got {len(fields)}')
    (quest, obj, obj_name, item, item_name, count, source, source_name,
     lmap, lx, ly, lz, _url) = (f.strip() for f in fields)
    if not (obj_name and item_name and source_name and count.isdecimal()
            and 1 <= int(count) <= 20):
        raise ValueError(f'{PREREQUISITES_TSV}: incomplete row for quest {quest}')
    landmark = None
    if any((lmap, lx, ly, lz)):
        x, y, z = float(lx), float(ly), float(lz)
        if not lmap.isdecimal() or not all(isfinite(v) for v in (x, y, z)):
            raise ValueError(f'{PREREQUISITES_TSV}: invalid landmark for quest {quest}')
        landmark = Spawn(_entry(source), int(lmap), x, y, z)
    return ObjectPrerequisite(_entry(quest), _entry(obj), obj_name, _entry(item),
                              item_name, int(count), _entry(source), source_name,
                              landmark)


@lru_cache(maxsize=1)
def object_prerequisites() -> dict[tuple[int, int], ObjectPrerequisite]:
    path = Path(__file__).with_name(PREREQUISITES_TSV)
    rows = {}
    if path.is_file():
        for line in path.read_text(encoding='utf-8').splitlines():
            if line.strip() and not line.startswith('#'):
                record = _row(line.split('\t'))
                key = (record.quest_id, record.object_entry)
                if key in rows:
                    raise ValueError(f'{PREREQUISITES_TSV}: duplicate row {key}')
                rows[key] = record
    return rows


def prerequisite_for(quest_id: int, object_entry: int) -> ObjectPrerequisite | None:
    return object_prerequisites().get((quest_id, object_entry))


def object_name(entry: int) -> str:
    """The object's name when the prerequisite data names it unambiguously."""
    names = {p.object_name for p in object_prerequisites().values()
             if p.object_entry == entry}
    return next(iter(names)) if len(names) == 1 else ''


def collect_prerequisite_item(
    prereq: ObjectPrerequisite, *, profile: QuestingProfile, pid: int,
    capture: Callable, driver, nav, spawns, log=lambda _:None,
    hunt: Callable=hunt_kill_objectives,
    sleep: Callable=real_sleep,
):
    """Only fight the source creature while the quest is active and the item missing."""
    original=capture()
    if (original.truncated or original.player.dead or
            original.player.in_combat or original.resources is None or
            not original.player.guid or
            original.resources.class_token.upper() != 'MAGE'):
        raise LiveControlError('Cannot prepare quest prerequisite without safe Mage')
    quest=next((q for q in original.quests if q.quest_id==prereq.quest_id),None)
    matching=next((q for q in profile.quests if q.quest_id==prereq.quest_id),None)
    def expected(o):
        # The Rescue has two prisoners, each with a key of his own.
        return (o.kind=='UseObject' and prerequisite_for(prereq.quest_id,o.entry) is not None or
                o.kind=='CollectItem' and o.entry==prereq.item_id and
                o.count==prereq.item_count)
    if (quest is None or quest.complete or matching is None or
            not any(o.kind=='UseObject' and o.entry==prereq.object_entry
                    for o in matching.objectives) or
            not all(expected(o) for o in matching.objectives)):
        raise LiveControlError(
            f'{prereq.object_name} prerequisite not confirmed by active XML/journal')
    driver.chat(f'/wbttrack {prereq.item_id}')
    latest=capture()
    for _ in range(8):
        if (latest.tracked_item_id==prereq.item_id and
                latest.tracked_item_count is not None):
            break
        sleep(.35)
        latest=capture()
    else:
        raise LiveControlError(
            f'{prereq.item_name} item tracker unavailable; updated addon required')
    def name_conflicts(state):
        return (state.tracked_item_name and
                state.tracked_item_name.casefold()!=prereq.item_name.casefold())
    if name_conflicts(latest):
        raise LiveControlError(
            f'Tracked item name conflicts with source-verified {prereq.item_name}')
    if latest.tracked_item_count>=prereq.item_count:
        log(f'{prereq.item_name} already in bags; no extra combat required')
        return None

    hotspots=(prereq.landmark.position,) if prereq.landmark else ()
    fake_spec=QuestSpec(
        prereq.quest_id,quest.title,
        (ObjectiveSpec('CollectItem',prereq.item_id,prereq.item_count,
          (Source('mob',prereq.source_entry,prereq.source_name),),
          hotspots),))
    fake_steps=(OrderStep('objective',quest_id=prereq.quest_id,
               name=quest.title,entry=prereq.item_id,
               objective_type='CollectItem',count=prereq.item_count),)
    fake_profile=replace(profile,quests=(
        *tuple(q for q in profile.quests if q.quest_id!=prereq.quest_id),
        fake_spec),steps=fake_steps)

    def capture_adapted():
        state=capture()
        if (state.truncated or state.player.guid!=original.player.guid or
                state.player.dead or
                state.tracked_item_id!=prereq.item_id or
                state.tracked_item_count is None or
                not any(q.quest_id==prereq.quest_id for q in state.quests)):
            raise LiveControlError(
                f'{prereq.source_name} prerequisite tracker or real quest changed during fight')
        live_quest=next(q for q in state.quests if q.quest_id==prereq.quest_id)
        if live_quest.complete:
            raise LiveControlError(
                f'Quest {prereq.quest_id} unexpectedly completed during item farm')
        if name_conflicts(state):
            raise LiveControlError(
                f'Tracked item name conflicts with source-verified {prereq.item_name}')
        count=min(prereq.item_count,state.tracked_item_count)
        done=count>=prereq.item_count
        # GetItemInfo can be uncached before the first drop. The trusted
        # source name is only a local report label; the collected item count
        # remains bound to the client's numeric item ID.
        item_name=state.tracked_item_name or prereq.item_name
        simulated=QuestRecord(
            prereq.quest_id,live_quest.level,done,live_quest.title,
            (QuestObjective(
                1,done,'item',
                f'{item_name}: {count}/{prereq.item_count}'),))
        adapted=replace(state, tracked_item_name=item_name)
        return replace(adapted, quests=tuple(
            simulated if q.quest_id==prereq.quest_id else q
            for q in state.quests))

    log(f'{prereq.item_name} missing; collecting item {prereq.item_id} from '
        f'source-confirmed {prereq.source_name} NPC {prereq.source_entry} '
        f'before {prereq.object_name} interaction')
    if prereq.landmark is not None:
        log(f'{prereq.source_name} search: using local CreatureSpawns.db first; '
            f'if entry {prereq.source_entry} is absent nearby, use the sourced '
            'landmark as a navigation hint, never as proof of the live creature')
    result=hunt(
        profile=fake_profile,quest_id=prereq.quest_id,
        pid=pid,capture=capture_adapted,driver=driver,nav=nav,spawns=spawns,
        collect_items=True,max_kills=KILLS_PER_ITEM*prereq.item_count,
        max_seconds=MAX_FETCH_SECONDS,log=log,
        reference_search_points=(prereq.landmark,) if prereq.landmark else ())
    final=capture()
    if not result.objectives_complete or not prereq.item_in_bags(final):
        raise LiveControlError(
            f'{prereq.source_name} was hunted but {prereq.item_name} not verified')
    log(f'{prereq.item_name} item {prereq.item_id} confirmed; '
        f'proceed to {prereq.object_name}')
    return result
