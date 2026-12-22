"""First aid: one-shot learn visit, persistent knowledge and visit throttling.

The operator supplies linen cloth; the bot must hold First Aid as a standing
capability so bandages exist for the low-health healing window that the
Polymorph recontrol policy creates. This module owns only the learn side;
crafting and bandage use read the supplies telemetry directly.
"""
from dataclasses import asdict, dataclass
from pathlib import Path
import json
import os
import re
from time import time, sleep
from typing import NamedTuple

from wotlkbuddy.questing.npc_visit import visit_npc
from wotlkbuddy.questing.service_travel import visit_service_npc
from wotlkbuddy.questing.training import train_available_mage_spells
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.activity_priority_hud import activity_priority, show_activity_priority

FIRST_AID_MIN_LEVEL = 5
FIRST_AID_VISIT_RADIUS = 3500.0
FIRST_AID_LOCAL_DETOUR_YARDS = 200.0
FIRST_AID_RETRY_SECONDS = 1800.0
# A finished trainer audit is trusted this many character levels. New
# bandage ranks arrive with skill points (Journeyman at skill 50), and
# skill grows with crafting, which grows with play; a few levels of play
# is the cheapest honest re-trigger for "ask the trainer again".
FIRST_AID_RECHECK_LEVELS = 4


class TrainerCandidate(NamedTuple):
    entry: int
    name: str
    source: str
    position: object | None = None


def _load_trainers():
    rows = []
    path = Path(__file__).with_name('verified_first_aid_trainers.tsv')
    for line in path.read_text(encoding='utf-8').splitlines():
        if not line or line.startswith('#'):
            continue
        entry, name, source = line.split('\t')[:3]
        rows.append(TrainerCandidate(int(entry), name, source))
    return tuple(rows)


FIRST_AID_TRAINERS = _load_trainers()


@dataclass(frozen=True)
class FirstAidMemory:
    known: bool = False
    last_visit: float = 0.0
    # Character level at the last completed trainer audit (or the level
    # that proved knowledge by crafting). A known=True audit is trusted
    # within FIRST_AID_RECHECK_LEVELS levels; further levels re-verify,
    # because new skill ranks arrive with skill gained by crafting.
    level: int = 0
    skill: int = 0
    skill_observed: bool = False


def memory_path(guid, name, root=None):
    # GUID + name, no executable input or arbitrary path components.
    token = re.sub(r'[^A-Za-z0-9_-]', '_', str(guid) + '_' + str(name))[:120]
    return (Path(root) if root is not None
            else Path.home() / '.wotlkbuddy' / 'first_aid') / (token + '.json')


def load_memory(guid, name, root=None):
    try:
        raw = json.loads(memory_path(guid, name, root).read_text(encoding='utf-8'))
        if raw['guid'] != guid or raw['name'] != name:
            return None
        return FirstAidMemory(bool(raw['goal']['known']),
                              float(raw['goal']['last_visit']),
                              int(raw['goal'].get('level', 0)),
                              int(raw['goal'].get('skill', 0)),
                              bool(raw['goal'].get('skill_observed', False)))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save_memory(guid, name, memory, root=None):
    path = memory_path(guid, name, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(
        {'guid': guid, 'name': name, 'goal': asdict(memory)}, indent=2),
        encoding='utf-8')
    os.replace(tmp, path)


def first_aid_service(name, rank):
    label = (name or '').strip().lower()
    # A class trainer sells the skill as 'Apprentice First Aid'; the
    # profession frame lists 'First Aid' and its recipes by product name.
    # Full 3.3.5 recipe list (evowow npc=5759): every bandage rank plus
    # Anti-Venom; skill gates decide what the frame marks available.
    return (label in _FIRST_AID_RECIPE_NAMES or
            label.endswith('first aid'))


_FIRST_AID_RECIPE_NAMES = frozenset((
    'linen bandage', 'heavy linen bandage', 'wool bandage',
    'heavy wool bandage', 'silk bandage', 'heavy silk bandage',
    'mageweave bandage', 'heavy mageweave bandage', 'runecloth bandage',
    'heavy runecloth bandage', 'netherweave bandage', 'heavy netherweave bandage',
    'frostweave bandage', 'heavy frostweave bandage', 'anti-venom',
))


CLOTH_IDS = (2589, 2592, 4306, 4338, 14047, 21877, 33470)
BANDAGE_IDS = (1251, 2581, 3530, 3531, 6450, 6451, 8544, 8545,
               14529, 14530, 21990, 21991, 34721, 34722)
FABRICS = ('Linen', 'Wool', 'Silk', 'Mageweave', 'Runecloth', 'Netherweave', 'Frostweave')
BANDAGE_RESERVE = 20


def recipe_cost(rank):
    """Cloth per bandage: heavy (even ranks) take two, plain ones take one."""
    return 2 if rank % 2 == 0 else 1


def tier_rank(best, tier):
    """The best learned bandage made from `tier` cloth (heavy when known)."""
    heavy = 2*tier + 2
    return heavy if best >= heavy else heavy - 1


def craftable_rank(supply):
    """Best learned bandage the bags have cloth for, or None.

    Only the best known recipe for each fabric is used: with Heavy Linen
    learned, an odd last linen waits for the next one instead of becoming a
    plain Linen Bandage. A better fabric is used before a worse one.
    """
    best = getattr(supply, 'bandage_rank', -1)
    cloth = getattr(supply, 'cloth_totals', ())
    if not 1 <= best <= len(BANDAGE_IDS) or len(cloth) != 7:
        return None
    for tier in range((best-1)//2, -1, -1):
        rank = tier_rank(best, tier)
        if cloth[tier] >= recipe_cost(rank):
            return rank
    return None


def stocked(supply, rank):
    """Bandages at least as good as `rank`: the stack the reserve counts."""
    totals = getattr(supply, 'bandage_totals', ())
    return sum(totals[rank-1:]) if len(totals) == len(BANDAGE_IDS) else 0


def cloth_needed(supply):
    """Cloth per fabric still needed to bring the best bandages up to 20."""
    best = getattr(supply, 'bandage_rank', -1)
    cloth = getattr(supply, 'cloth_totals', ())
    need = [0]*7
    if not 1 <= best <= len(BANDAGE_IDS) or len(cloth) != 7:
        return tuple(need)
    planned = 0
    for tier in range((best-1)//2, -1, -1):
        rank = tier_rank(best, tier)
        deficit = max(0, BANDAGE_RESERVE - stocked(supply, rank) - planned)
        possible = cloth[tier] // recipe_cost(rank)
        wanted_more = raises_skill(supply, rank) or deficit > possible
        crafts = possible if raises_skill(supply, rank) else min(possible, deficit)
        need[tier] = crafts * recipe_cost(rank)
        if wanted_more:
            # Live 20261219-170129: the odd linen left after the last Heavy
            # Linen Bandage was sold at skill 56 with 10 bandages; with the
            # next linen drop it is one more bandage and one more skill point.
            need[tier] = cloth[tier]
        planned += crafts
    return tuple(need)


# Skill at which each bandage recipe turns grey and stops raising First Aid
# (3.3.5 difficulty; ranks in BANDAGE_IDS order, Linen to Heavy Frostweave).
GREY_AT = (60, 100, 150, 185, 210, 240, 270, 300, 320, 350, 365, 375, 410, 460)


def raises_skill(supply, rank):
    """True while crafting `rank` can still raise First Aid toward its cap.

    Live Arlan: crafting stopped at a stack of 20 Linen Bandages, so First Aid
    sat at 21/75 for hours, Heavy Linen (skill 40) was never reached, and the
    spare linen was sold.
    """
    skill = getattr(supply, 'first_aid_skill', 0) or 0
    cap = getattr(supply, 'first_aid_cap', 0) or 0
    return 1 <= rank <= len(GREY_AT) and 0 < skill < cap and skill < GREY_AT[rank-1]


# First Aid skill at which the trainer offers something new: a bandage
# recipe (Heavy Linen at 40, Wool at 80, ...) or the next rank of the skill
# (Journeyman at 50, Expert at 125, Artisan at 200, Master at 275, ...).
TRAINER_NEWS_AT = (40, 50, 80, 115, 125, 150, 180, 200, 210, 240, 260, 275,
                   290, 330, 350, 360, 400)


def trainer_has_more(audited_skill, skill):
    """True once skill has crossed a level where the trainer teaches more."""
    return bool(skill) and any(audited_skill < at <= skill for at in TRAINER_NEWS_AT)


def bandage_recipe(rank):
    return ('Heavy ' if rank % 2 == 0 else '') + FABRICS[(rank-1)//2] + ' Bandage'


def first_aid_sale_allowed(item, supply):
    """None for unrelated items, otherwise a conservative whole-stack decision."""
    if item.item_id not in CLOTH_IDS and item.item_id not in BANDAGE_IDS:
        return None
    rank = getattr(supply, 'bandage_rank', -1)
    totals = getattr(supply, 'bandage_totals', ())
    if not 1 <= rank <= len(BANDAGE_IDS) or len(totals) != len(BANDAGE_IDS):
        return False
    if item.item_id in CLOTH_IDS:
        tier = CLOTH_IDS.index(item.item_id)
        if tier > (rank-1)//2:
            return False  # Cloth for recipes not learned yet: keep for later.
        cloth = getattr(supply, 'cloth_totals', ())
        held = max(cloth[tier] if len(cloth) == 7 else 0, item.quantity)
        # Sell what the 20-bandage stack will not use; keep the rest.
        return held - item.quantity >= cloth_needed(supply)[tier]
    index = BANDAGE_IDS.index(item.item_id)
    if index >= rank:
        return False  # Never discard better bandages found as loot.
    # Keep a stack of 20 at least as good as this one. Learning Wool Bandage
    # once sold every Heavy Linen Bandage he had while he held no wool, and he
    # then fought three losing fights with nothing to heal with.
    return sum(totals[index:])-item.quantity >= BANDAGE_RESERVE


def craft_learned_bandages(state, *, driver, log, fresh, max_casts):
    """Craft one native recipe at a time; verify materials and product."""
    guid = state.player.guid
    for _ in range(max_casts):
        supply = state.mage_supplies
        rank = craftable_rank(supply) or -1
        if (not 1 <= rank <= len(BANDAGE_IDS) or len(supply.cloth_totals) != 7
                or len(supply.bandage_totals) != 14
                or supply.first_aid_open is not True or state.truncated
                or state.player.guid != guid or state.player.dead or state.player.in_combat
                or getattr(state, 'merchant_open', False) or getattr(state, 'trainer_open', False)
                or getattr(state, 'loot_open', False)
                or not driver.wow_is_foreground() or driver.emergency_stop_requested()):
            break
        tier = (rank-1)//2
        before = supply.cloth_totals[tier]
        stock = supply.bandage_totals[rank-1]
        cost = recipe_cost(rank)
        from wotlkbuddy.questing.quest_items import spare
        if spare(CLOTH_IDS[tier], before, state) < cost:
            log(f'First Aid: keeping {FABRICS[tier]} Cloth for a quest in the journal; no bandages from it')
            break
        if before < cost or (state.resources.free_bag_slots < 1 and stock % BANDAGE_RESERVE == 0):
            break
        if stocked(supply, rank) >= BANDAGE_RESERVE and not raises_skill(supply, rank):
            break  # A full stack of 20 and no skill to gain; spare cloth is sold.
        driver.chat(f'/wbtcraft {rank}')
        state = fresh(state, 4.0)
        after = state.mage_supplies
        if (after is None or len(after.cloth_totals) != 7 or len(after.bandage_totals) != 14
                or after.cloth_totals[tier] > before-cost or after.bandage_totals[rank-1] <= stock):
            log(f'First Aid: {bandage_recipe(rank)} not verified; deferring further crafting')
            break
        log(f'First Aid: {bandage_recipe(rank)} stock {stock}->{after.bandage_totals[rank-1]}; '
            f'skill {after.first_aid_skill}/{after.first_aid_cap}')
    return state


def crafting_opportunity(supply):
    """Avoid opening the profession when known materials/skill cannot improve stock."""
    rank=getattr(supply,'bandage_rank',-1)
    cloth=getattr(supply,'cloth_totals',())
    totals=getattr(supply,'bandage_totals',())
    if not 1<=rank<=len(BANDAGE_IDS) or len(cloth)!=7 or len(totals)!=14:
        return True  # Preserve the initial recipe-discovery path.
    rank=craftable_rank(supply)
    return rank is not None and (stocked(supply,rank)<BANDAGE_RESERVE or raises_skill(supply,rank))


def craft_all_cloth(state, *, driver, log, fresh, max_casts=12,
                    memory_root=None, guid=None, name=None):
    """Open the profession, observe the learned recipe, craft, then close."""
    supply = state.mage_supplies
    if (not crafting_opportunity(supply) or getattr(supply, 'first_aid_open', None) is None
            or not (getattr(supply, 'first_aid_skill', 0) > 0
                    or getattr(supply, 'bandage_rank', -1) > 0)
            or not any(getattr(supply, 'cloth_totals', ()))
            or state.resources.free_bag_slots < 1):
        return state
    owner = state.player.guid
    def safe(s):
        return (not s.truncated and s.player.guid == owner and not s.player.dead
                and not s.player.in_combat and driver.wow_is_foreground()
                and not driver.emergency_stop_requested())
    if (not safe(state) or getattr(state, 'merchant_open', False)
            or getattr(state, 'trainer_open', False) or getattr(state, 'loot_open', False)
            or (getattr(state, 'dialog', None) and state.dialog.kind != 'none')):
        return state
    try:
        driver.chat('/wbtcraft open')
        for _ in range(5):
            state = fresh(state, .5)
            if not safe(state):
                return state
            if (state.mage_supplies and state.mage_supplies.first_aid_open is True
                    and state.mage_supplies.bandage_rank > 0):
                break
        else:
            log('First Aid: profession window or recipe list not verified; no crafting attempted')
            return state
        craftable = craftable_rank(state.mage_supplies)
        log(f'First Aid: best learned recipe {bandage_recipe(state.mage_supplies.bandage_rank)}; '
            + (f'crafting {bandage_recipe(craftable)}' if craftable else 'no cloth for any learned recipe'))
        with activity_priority(driver, 'bandages'):
            state = craft_learned_bandages(state, driver=driver, log=log, fresh=fresh, max_casts=max_casts)
    finally:
        if driver.wow_is_foreground() and not driver.emergency_stop_requested() and state.player.guid == owner:
            driver.chat('/wbtcraft close')
    return fresh(state, .3) if safe(state) else state


def craft_at_safe_stop(state, *, capture, driver, log):
    """Use a normal stationary quest-cycle window, with fresh identity checks."""
    supply = getattr(state, 'mage_supplies', None)
    if (getattr(supply, 'bandage_rank', -1) <= 0 and
            not (getattr(supply, 'first_aid_skill', 0) > 0
                 and getattr(supply, 'cloth_count', 0) > 0)):
        return state
    guid = state.player.guid

    def safe(s):
        return (not s.truncated and s.player.guid == guid and not s.player.dead
                and not s.player.in_combat and s.resources is not None
                and not s.merchant_open and not s.trainer_open and not s.loot_open
                and (not s.dialog or s.dialog.kind == 'none')
                and driver.wow_is_foreground() and not driver.emergency_stop_requested())

    def fresh(previous, delay):
        sleep(delay)
        current = capture()
        if not safe(current):
            raise LiveControlError('First Aid interrupted by character, focus or UI state')
        if current.sequence == previous.sequence:
            raise LiveControlError('First Aid telemetry did not refresh')
        return current

    if not safe(state):
        return state
    try:
        return craft_all_cloth(state, driver=driver, log=log, fresh=fresh, max_casts=12)
    except (ValueError, LiveControlError) as exc:
        log(f'First Aid: deferred at safe stop: {exc}')
        return capture()


def bandage_if_hurt(state, *, driver, log, fresh, threshold=0.30):
    """Use one verified bandage when health is below threshold in a safe rest.

    Out of combat, food heals for free. A bandage here starts the 60-second
    Recently Bandaged debuff, which then blocks the bandage the next fight may
    need, so bandages are only for a rest with no food in the bags.
    """
    supply = state.mage_supplies
    if supply is None or supply.bandage_quantity <= 0:
        return state
    if getattr(supply, 'food_count', 0) > 0:
        return state
    ratio = state.player.health / max(1, state.player.max_health)
    if ratio >= threshold:
        return state
    if not (0 <= supply.bandage_bag <= 4 and 1 <= supply.bandage_slot <= 36
            and supply.bandage_item_id > 0):
        return state
    log(f'First aid: bandaging at {ratio:.0%} health '
        f'(bag {supply.bandage_bag} slot {supply.bandage_slot})')
    driver.chat(f'/use {supply.bandage_bag} {supply.bandage_slot}')
    after = fresh(state, 8.0)
    if after.mage_supplies is None:
        return state
    if after.mage_supplies.bandage_quantity < supply.bandage_quantity:
        log(f'First aid: bandage applied; health {state.player.health}->'
            f'{after.player.health}')
        return after
    log('First aid: bandage use produced no verified count change; not repeating')
    return after


def first_aid_trainer(*, spawns, map_id, origin, radius=FIRST_AID_VISIT_RADIUS,
                      trainers=FIRST_AID_TRAINERS):
    """Nearest verified First Aid trainer spawn inside the detour radius."""
    best = None
    best_distance = None
    for candidate in trainers:
        for spawn in spawns.find(candidate.entry, map_id, 100):
            distance = origin.distance_to(spawn.position)
            if distance <= radius and (best_distance is None
                                       or distance < best_distance):
                best = candidate._replace(position=spawn.position)
                best_distance = distance
    return best


def first_aid_phase(args, *, cap, driver, location, pid, nav, db, hud,
                    set_native_status, report, log,
                    memory_root=None, clock=time, hand_in=lambda distance: None):
    """Learn First Aid once from a verified trainer; never break questing."""
    try:
        state, current = location()
        if state.player.level < FIRST_AID_MIN_LEVEL:
            return
        guid, name = state.player.guid, state.player.name
        level = state.player.level
        skill = getattr(getattr(state, 'mage_supplies', None), 'first_aid_skill', 0)
        memory = load_memory(guid, name, memory_root)
        if memory is not None:
            if (memory.known and not memory.skill_observed and skill>1 and
                    level-memory.level<FIRST_AID_RECHECK_LEVELS):
                # Legacy audits stored a purchase Boolean instead of the
                # actual profession skill. Repair once without visiting.
                memory=FirstAidMemory(True,memory.last_visit,memory.level,skill,True)
                save_memory(guid,name,memory,memory_root)
            # An audit stands until the character has gained real levels:
            # new bandage ranks arrive with skill, which tracks play time.
            if (memory.known and
                    level - memory.level < FIRST_AID_RECHECK_LEVELS and
                    (not skill or skill-memory.skill < 10) and
                    not trainer_has_more(memory.skill, skill)):
                return
            if clock() - memory.last_visit < FIRST_AID_RETRY_SECONDS:
                return
        trainer = first_aid_trainer(spawns=db, map_id=current.map_id,
                                    origin=current.position)
        if trainer is None:
            return
        distance = current.position.distance_to(trainer.position)
        automatic = (getattr(args, '_hunt_memory', None) is not None
                     or getattr(args, '_continuous_training_check', False))
        # A new recipe waiting is training, not an errand: live
        # 20261218-045852 reached skill 42 (Heavy Linen Bandage at 40) and
        # deferred the visit at 437y and then 1124y, run after run.
        news = memory is not None and trainer_has_more(memory.skill, skill)
        waiting = hand_in(distance) if news and distance > FIRST_AID_LOCAL_DETOUR_YARDS else None
        if waiting:
            log(f'First Aid priority: a new rank waits at {trainer.name}, {distance:.0f}y away; '
                f'handing in {waiting!r} first, it is nearer')
            return
        if news:
            log(f'First Aid priority: skill {skill} has passed a new trainer rank since the '
                f'audit at {memory.skill}; visiting {trainer.name} {distance:.0f}y away to learn it')
        if automatic and distance > FIRST_AID_LOCAL_DETOUR_YARDS and not news:
            report['first_aid_deferred'] = {'trainer': trainer.name, 'distance_yards': round(distance),
                                            'reason': 'optional town service outside local detour budget'}
            log(f'First Aid priority: {trainer.name} is {distance:.0f}y away; '
                'deferred until nearby quest travel reaches town')
            return
        set_native_status('train')
        show_activity_priority(driver, 'firstaid', distance, detail=trainer.name)
        hud.set(goal=f'Learn First Aid at {trainer.name}',
                action='Navigating to First Aid trainer')
        log(f'First Aid visit: {trainer.name} ({trainer.entry}); '
            f'{distance:.0f}y away; verified realm spawn')
        services=[]

        def service(result):
            services.extend(train_available_mage_spells(
                npc_name=trainer.name, npc_id=trainer.entry, capture=cap,
                driver=driver, log=log, max_spells=4,
                name_filter=first_aid_service))
            return result

        visit_service_npc(npc_name=trainer.name, npc_id=trainer.entry,
                          pid=pid, capture=cap, driver=driver, nav=nav,
                          spawns=db, visit=visit_npc,
                          destination_hint=trainer.position, log=log,
                          service=service)
        report['first_aid_services'] = list(services)
        # A trainer sells the skill as 'Apprentice First Aid'; the old
        # startswith('first aid') check missed that exact string, so even a
        # successful skill purchase never set known and the walk repeated.
        purchased_skill = any('first aid' in str(item).lower() for item in services)
        # A completed visit is proof for right now: it either bought
        # something or the refreshed frame offered nothing learnable at the
        # current skill. At level 5+ an unlearned character is ALWAYS
        # offered Apprentice First Aid, so a silent frame means the skill
        # is held; either way the audit stands until FIRST_AID_RECHECK_LEVELS.
        save_memory(guid, name, FirstAidMemory(True, clock(), level, skill, skill>0),
                    memory_root)
        if purchased_skill:
            log('First Aid skill purchased; linen bandage crafting policy active')
        elif services:
            log(f'First Aid trainer purchased: {", ".join(services)}')
        else:
            log('First Aid trainer had nothing learnable now; audit recorded, '
                f'next check in {FIRST_AID_RECHECK_LEVELS} levels')
    except (OSError, RuntimeError, ValueError, TimeoutError,
            LiveControlError) as exc:
        log(f'First Aid visit deferred: {exc}')
