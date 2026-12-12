"""Quests whose kill target only appears when another quest is finished.

Proving Allegiance (409): get a Candle of Beckoning from the Crate of Candles
(quest 431, rewarded on the spot), hand it in at Lillith's Dinner Table
(quest 410), which summons Lillith Nefara; kill her. Nothing in the quest's
own data says so: the server's SmartAI does it on quest reward. The links come
from quest_mechanics.tsv (tools/extract_quest_mechanics.py):

  S  a creature summoned when a quest is rewarded, and where
  R  the item a gameobject-given quest rewards
  O  where each quest-giver gameobject stands

A plan is made for any journal quest with an unfinished kill objective whose
creature is only ever summoned that way. The helper quests are taken and
completed at their objects; the summoned creature is then fought where it
appears.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from time import monotonic, sleep as real_sleep

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError

MECHANICS = Path(__file__).with_name('quest_mechanics.tsv')
SUMMON_TRIES = 2       # summon attempts per quest per run
KILL_SECONDS = 90.     # to find and kill the summoned creature
FIND_YARDS = 40.       # how far from the summon point to look for it


class SummonFailed(LiveControlError):
    pass


@dataclass(frozen=True)
class ObjectQuest:
    quest_id: int
    title: str
    object_entry: int
    object_name: str
    position: Vec3
    item: int = 0       # reward item (providers) or required item (summoner)
    count: int = 0


@dataclass(frozen=True)
class SummonPlan:
    quest_id: int
    title: str
    level: int
    target_entry: int
    target_name: str
    summon_point: Vec3
    providers: tuple[ObjectQuest, ...]   # quests that give the items the summoner needs
    summoner: ObjectQuest                 # the quest whose reward summons the target


@lru_cache(maxsize=4)
def load_mechanics(path=MECHANICS):
    objects, rewards, summons = {}, {}, {}
    try:
        lines = Path(path).read_text(encoding='utf-8').splitlines()
    except OSError:
        return objects, rewards, summons
    for line in lines:
        if not line or line.startswith('#'):
            continue
        row = line.split('\t')
        if row[0] == 'O':
            objects.setdefault((int(row[1]), int(row[2])), []).append(
                Vec3(float(row[3]), float(row[4]), float(row[5])))
        elif row[0] == 'R':
            rewards.setdefault(int(row[1]), []).append((int(row[2]), int(row[3])))
        elif row[0] == 'S':
            summons.setdefault(int(row[2]), []).append(
                (int(row[1]), Vec3(float(row[3]), float(row[4]), float(row[5])),
                 int(row[6]), int(row[7])))
    return objects, rewards, summons


def object_relation(node, objects, map_id):
    """The single gameobject that both gives and receives this quest, with its spawn."""
    givers = [g for g in node.findall('Giver') if g.get('kind') == 'gameobject']
    receivers = {int(r.get('entry', 0)) for r in node.findall('Receiver') if r.get('kind') == 'gameobject'}
    for giver in givers:
        entry = int(giver.get('entry', 0))
        spots = objects.get((entry, map_id), ())
        if entry in receivers and len(spots) == 1:
            return entry, giver.get('name', ''), spots[0]
    return None


def summon_plan_for(quest, node, records, mechanics, map_id):
    objects, rewards, summons = mechanics
    for objective in node.findall('Objectives/Objective'):
        if objective.get('type') != 'creature_credit':
            continue
        entry, name = int(objective.get('entry', 0)), objective.get('name', '')
        row = next((o for o in quest.objectives if name and o.description.startswith(name)), None)
        if row is None or row.done:
            continue
        for summoner_id, point, source_type, source_entry in summons.get(entry, ()):
            summoner_node = records.get(summoner_id)
            relation = summoner_node is not None and object_relation(summoner_node, objects, map_id)
            if source_type != 1 or not relation or relation[0] != source_entry:
                continue
            needs = [(int(o.get('entry', 0)), int(o.get('count', 1)))
                     for o in summoner_node.findall('Objectives/Objective')
                     if o.get('type') == 'collect_item']
            providers = []
            for item, count in needs:
                provider = next((ObjectQuest(qid, records[qid].attrib.get('title', ''),
                                             *object_relation(records[qid], objects, map_id),
                                             item=item, count=count)
                                 for qid, items in rewards.items()
                                 if any(i == item for i, _ in items) and qid in records
                                 and object_relation(records[qid], objects, map_id)), None)
                if provider is None:
                    break
                providers.append(provider)
            else:
                summoner = ObjectQuest(summoner_id, summoner_node.attrib.get('title', ''), *relation)
                return SummonPlan(quest.quest_id, quest.title, quest.level or 0, entry, name,
                                  point, tuple(providers), summoner)
    return None


def pending_summon(state, current, catalog, memory, *, mechanics=None, deferred=()):
    """The summon quest to do now, in the lowest-level-first order."""
    records = getattr(catalog, 'records', None)
    if not records:
        return None
    mechanics = load_mechanics() if mechanics is None else mechanics
    plans = []
    for quest in state.quests:
        if quest.complete or quest.quest_id not in records or quest.quest_id in deferred:
            continue
        if memory.get((state.player.guid, quest.quest_id), 0) >= SUMMON_TRIES:
            continue
        plan = summon_plan_for(quest, records[quest.quest_id], records, mechanics, current.map_id)
        if plan is not None:
            plans.append(plan)
    if not plans:
        return None
    plan = min(plans, key=lambda p: (p.level, p.quest_id))
    ids = {p.quest_id for p in plans}
    lower = [q for q in state.quests if not q.complete and q.quest_id not in ids
             and q.quest_id not in deferred and 0 < (q.level or 0) < plan.level]
    return None if lower else plan


def item_count(item, *, cap, driver, sleep=real_sleep):
    driver.chat(f'/wbttrack {item}')
    for _ in range(10):
        state = cap()
        if state.tracked_item_id == item and state.tracked_item_count is not None:
            return state.tracked_item_count
        sleep(.3)
    raise LiveControlError('Item tracker unavailable; the telemetry addon may need reinstalling')


def run_summon(plan, *, cap, driver, log, take_at_object, fight, sleep=real_sleep):
    """Get the items, finish the summoning quest, then fight what it summons."""
    log(f'Summon quest {plan.title!r}: {plan.target_name} only appears when '
        f'{plan.summoner.title!r} is handed in at {plan.summoner.object_name}')
    for provider in plan.providers:
        have = item_count(provider.item, cap=cap, driver=driver, sleep=sleep)
        if have >= provider.count:
            continue
        log(f'Summon quest: taking {provider.title!r} at {provider.object_name} for the item it gives')
        take_at_object(provider)
        if item_count(provider.item, cap=cap, driver=driver, sleep=sleep) < provider.count:
            raise SummonFailed(f'{provider.title!r} did not give the expected item')
    log(f'Summon quest: handing in {plan.summoner.title!r} at {plan.summoner.object_name}; '
        f'{plan.target_name} should appear')
    take_at_object(plan.summoner)
    return fight(plan)


def fight_summoned(plan, *, cap, position, census, walk, engage, defend, log, enemies=None,
                   sleep=real_sleep, now=monotonic):
    """Find the summoned creature near its summon point and kill it."""
    deadline = now() + KILL_SECONDS
    announced = False
    while now() < deadline:
        state = cap()
        quest = next((q for q in state.quests if q.quest_id == plan.quest_id), None)
        if quest is None:
            raise SummonFailed(f'{plan.title!r} left the journal during the fight')
        row = next((o for o in quest.objectives if o.description.startswith(plan.target_name)), None)
        if quest.complete or (row is not None and row.done):
            log(f'Summon quest {plan.title!r}: {plan.target_name} killed')
            return state
        if state.player.dead:
            raise SummonFailed(f'Died fighting {plan.target_name}')
        if state.player.in_combat:
            defend(state)
            continue
        where = position(state)
        target = next((m for m in census(state, where) if m.entry == plan.target_entry
                       and (m.health is None or m.health > 0)
                       and m.position.distance_to(plan.summon_point) <= FIND_YARDS), None)
        if target is None:
            if where.position.distance_to(plan.summon_point) > 20:
                walk(state, where, plan.summon_point)
            else:
                sleep(.5)
            continue
        if not announced:
            log(f'Summon quest: {plan.target_name} is here; attacking')
            announced = True
        from types import SimpleNamespace
        engage(state, SimpleNamespace(guid=target.guid, entry=target.entry, name=plan.target_name,
                                      position=target.position, health=target.health))
    raise SummonFailed(f'{plan.target_name} did not appear or was not killed within {KILL_SECONDS:.0f}s')


def object_quest_dialog(step, *, initial, capture, driver, log, sleep=real_sleep, now=monotonic):
    """Take and complete one quest in an open gameobject dialog.

    Handles the quest list, the offer (accept), the progress panel (complete)
    and the reward panel. Each command is sent once per panel, again only if
    the panel has not changed for 3s.
    """
    from wotlkbuddy.questing.quest_offers import offer_selection_command
    deadline = now() + 15
    sent, sent_at, rewarded = None, 0., False
    while now() < deadline:
        sleep(.3)
        state = capture()
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            raise LiveControlError('Object quest interrupted by Escape or focus')
        dialog = state.dialog
        kind = getattr(dialog, 'kind', 'none')
        if kind == 'none' or dialog is None:
            if rewarded:
                log(f'{step.npc_name}: {step.name!r} handed in')
                return state
            continue
        title_ok = dialog.title in ('', step.name) and dialog.quest_id in (0, step.quest_id)
        command = None
        if kind in ('greeting', 'gossip'):
            offered = [o for o in getattr(state, 'available_quest_menu', ()) or ()
                       if o.source == kind and o.title == step.name]
            active = [o for o in getattr(state, 'quest_menu', ()) or ()
                      if o.source == kind and o.title == step.name]
            if len(offered) == 1:
                command = offer_selection_command(offered[0], kind)
            elif len(active) == 1:
                option = active[0]
                if option.ui_button is not None:
                    frame = 'GossipTitleButton' if kind == 'gossip' else 'QuestTitleButton'
                    command = f'/click {frame}{option.ui_button}'
                else:
                    api = 'SelectGossipActiveQuest' if kind == 'gossip' else 'SelectActiveQuest'
                    command = f'/run {api}({option.index})'
            else:
                raise SummonFailed(f'{step.npc_name} does not list {step.name!r}')
        elif kind == 'detail' and title_ok:
            command = '/run AcceptQuest()'
        elif kind == 'progress' and title_ok:
            command = '/run CompleteQuest()'
        elif kind == 'reward' and title_ok:
            if dialog.required_money:
                raise SummonFailed(f'{step.name!r} asks for money; not handing in')
            choice = 0
            if dialog.reward_choices:
                from wotlkbuddy.questing.turnin import select_mage_reward
                picked = select_mage_reward(state.reward_choices, dialog.reward_choices)
                choice = picked.index if picked is not None else 0
            command = f'/run GetQuestReward({choice})'
            rewarded = True
        else:
            raise SummonFailed(f'{step.npc_name}: unexpected {kind} panel for {dialog.title!r}')
        key = (kind, command)
        if key != sent or now() - sent_at > 3:
            driver.chat(command)
            sent, sent_at = key, now()
    raise SummonFailed(f'{step.npc_name}: {step.name!r} not completed within 15s')
