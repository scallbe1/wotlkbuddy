"""Mage cloth, main-hand and wand upgrades from live inventory telemetry.

Weapon scoring uses caster stats and item level, with a proficiency gate.
Off-hand combinations are not automatically replaced. Verify exact slots.
"""
from __future__ import annotations

from time import monotonic, sleep as real_sleep
from typing import Callable
from wotlkbuddy.live.codec import ClientTelemetry, BagArmor
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.activity_priority_hud import restores_priority, show_activity_priority

SLOT_NAMES = {1: 'head', 2: 'neck', 11: 'first ring finger', 12: 'second ring finger',
              13: 'first trinket', 14: 'second trinket', 3: 'shoulders', 5: 'chest', 6: 'waist', 7: 'legs',
              8: 'feet', 9: 'wrists', 10: 'hands', 15: 'back', 16: 'main hand',
              18: 'ranged (wand)'}
_STAT_WORDS = {'SPD': 'Spell Power', 'INT': 'Intellect', 'SPI': 'Spirit',
               'STA': 'Stamina', 'HST': 'Haste', 'CRT': 'Crit', 'DPS': 'damage per second',
               'ARM': 'Armor'}


def _stats_human(stats: str) -> str:
    """Render 'INT15,STA8' as '+15 Intellect, +8 Stamina' for the log."""
    words = []
    for token in (t for t in stats.split(',') if t):
        word = _STAT_WORDS.get(token[:3])
        if word:
            value = token[3:]
            words.append(f'{value if value.startswith("-") else "+" + value} {word}')
    return ', '.join(words) if words else 'no caster stats'


def _item_human(name: str, item_level: int, stats: str, score: int) -> str:
    return (f'{name} (item level {item_level}; '
            f'{_stats_human(stats)}; mage score {score})')


def skip_reason(item, existing, state, copies, excluded):
    if (item.item_id, item.inventory_slot) in excluded:
        return 'previous equip attempt still cooling down'
    if item.required_level > state.player.level:
        return f'requires level {item.required_level}, currently {state.player.level}'
    if not item.equippable:
        return 'client reports item cannot be equipped'
    if copies != 1:
        return 'multiple copies in bags'
    if existing is None and item.score < 0:
        return 'worse than an empty slot'
    if item.inventory_slot == 16 and state.weapon_swap_safe is not True:
        return 'main-hand swap not verified safe'
    if existing and (item.score,item.item_level) <= (existing.score,existing.item_level):
        return 'no improvement in Mage score or item-level tie-break'
    return None


def explain_skips(state, driver, excluded, log):
    """Explain each distinct decision once, including items we cannot wear yet."""
    worn = {item.inventory_slot:item for item in state.equipped_armor}
    seen = getattr(driver, '_gear_decisions', None)
    if not isinstance(seen, set):
        seen = set()
    decisions = set()
    for item in state.bag_armor:
        current = worn.get(item.inventory_slot)
        copies = sum(other.item_id == item.item_id for other in state.bag_armor)
        reason = skip_reason(item,current,state,copies,excluded)
        key = (state.player.guid,item.item_id,item.score,item.item_level,reason,
               current.item_id if current else None,current.score if current else None)
        if reason and key not in seen and key not in decisions:
            slot = SLOT_NAMES.get(item.inventory_slot, str(item.inventory_slot))
            old = _item_human(current.name,current.item_level,current.stats,current.score) if current else 'empty'
            new = _item_human(item.name,item.item_level,item.stats,item.score)
            log(f'Gear {slot}: keeping {old}; skipped {new} ({reason})')
        decisions.add(key)
    driver._gear_decisions = decisions


def best_cloth_upgrade(state: ClientTelemetry, *, excluded=()) -> BagArmor | None:
    if not state.gear_scan_complete:
        raise LiveControlError('Complete inventory gear scan unavailable; update addon and /reload')
    if state.resources is None or state.resources.class_token.upper() != 'MAGE':
        raise LiveControlError('Mage class not verified; no equipment action')
    if state.player.dead or state.player.in_combat:
        raise LiveControlError('Cannot change gear during combat or death')
    worn = {item.inventory_slot: item for item in state.equipped_armor}
    counts: dict[int, int] = {}
    for item in state.bag_armor:
        counts[item.item_id] = counts.get(item.item_id, 0) + 1
    candidates = []
    for item in state.bag_armor:
        if skip_reason(item,worn.get(item.inventory_slot),state,counts[item.item_id],excluded):
            continue
        candidates.append(item)
    # Prefer the largest observed value improvement, deterministic by bag.
    if not candidates:
        return None
    candidates.sort(key=lambda i: (
        i.score - (worn[i.inventory_slot].score if i.inventory_slot in worn else -1),
        i.item_level - (worn[i.inventory_slot].item_level if i.inventory_slot in worn else -1),
        -i.bag, -i.slot), reverse=True)
    return candidates[0]


def equip_verified_candidate(candidate,verified,*,capture,driver,check,sleep,now,log):
    """One transaction, one optional bind confirmation, fresh slot evidence."""
    popup=verified.equip_bind_popup
    if popup not in (None,0):
        log('Equipment deferred: an existing confirmation dialog is not ours')
        return verified,False
    if popup is None:
        # Legacy addon: ordinary non-binding equipment remains supported.
        driver.chat(f'/run EquipItemByName({candidate.item_id},{candidate.inventory_slot})')
    else:
        driver.chat(f'/wbtequip {candidate.bag} {candidate.slot} {candidate.item_id} {candidate.inventory_slot}')
    before=verified
    deadline=now()+6
    confirmed=False
    while now()<deadline:
        sleep(.6)
        after=capture()
        check(after)
        if after.sequence==before.sequence:
            continue
        if any(item.inventory_slot==candidate.inventory_slot and
               item.item_id==candidate.item_id for item in after.equipped_armor):
            return after,True
        if popup==0 and not confirmed and after.equip_bind_popup in (1,2,3,4):
            driver.chat(f'/wbtequipconfirm {after.equip_bind_popup} {candidate.item_id} {candidate.inventory_slot}')
            log(f'Confirming binding for selected equipment upgrade: {candidate.name}')
            confirmed=True
            deadline=now()+6
        elif after.equip_bind_popup==-1:
            return after,False
        before=after
    return before,False


@restores_priority
def equip_mage_upgrades(
    *, capture: Callable[[], ClientTelemetry], driver,
    max_equips: int = 6, sleep: Callable[[float], None] = real_sleep,
    now: Callable[[], float] = monotonic,
    log: Callable[[str], None] = lambda _: None,
) -> tuple[int, ...]:
    if not 1 <= max_equips <= 12:
        raise ValueError('Equip limit outside safe bounds')
    first = capture()
    guid = first.player.guid
    if not guid:
        raise LiveControlError('Player GUID unavailable before equipment scan')

    def check(s: ClientTelemetry) -> None:
        if (s.truncated or s.player.guid != guid or s.player.dead or
                s.player.in_combat or
                driver.emergency_stop_requested() or not driver.wow_is_foreground()):
            raise LiveControlError('Unsafe identity, combat or input focus during gear change')
        if not s.gear_scan_complete:
            raise LiveControlError('Gear telemetry incomplete; no equipment change')

    equipped = []
    deferred=getattr(driver,'gear_retry_after',None)
    if not isinstance(deferred,dict):
        deferred={}
        driver.gear_retry_after=deferred
    state = first
    for _ in range(max_equips):
        check(state)
        excluded={key for key,until in deferred.items() if now()<until}
        candidate = best_cloth_upgrade(state,excluded=excluded)
        explain_skips(state,driver,excluded,log)
        if candidate is None:
            break
        # This precise ID and source must remain stable in the next full frame.
        deadline = now() + 6
        verified = None
        while now() < deadline:
            sleep(0.55)
            nxt = capture()
            check(nxt)
            if nxt.sequence == state.sequence:
                continue
            latest = best_cloth_upgrade(nxt,excluded=excluded)
            if latest == candidate:
                verified = nxt
            break
        if verified is None:
            log('Gear inventory changed before equip; reassessing next phase')
            break
        kind={2:'necklace',11:'ring',12:'ring',13:'trinket',14:'trinket',16:'weapon',18:'wand'}.get(candidate.inventory_slot,'cloth')
        worn = {i.inventory_slot: i for i in verified.equipped_armor}.get(
            candidate.inventory_slot)
        place = SLOT_NAMES.get(candidate.inventory_slot,
                               f'inventory slot {candidate.inventory_slot}')
        if worn is None:
            log(f'Inspecting Mage {kind} {place}: empty')
        else:
            log(f'Inspecting Mage {kind} {place}: worn '
                f'{_item_human(worn.name or f"item {worn.item_id}", worn.item_level, worn.stats, worn.score)}')
        verdict = (f'better than worn (mage score {worn.score})' if worn and candidate.score != worn.score
                   else 'replaces empty slot' if worn is None
                   else 'equal score at higher item level than worn')
        show_activity_priority(driver,'gear',detail=candidate.name)
        log(f'Found {kind} {_item_human(candidate.name, candidate.item_level, candidate.stats, candidate.score)}: '
            f'{verdict}, equipping')
        state,success=equip_verified_candidate(candidate,verified,capture=capture,driver=driver,
            check=check,sleep=sleep,now=now,log=log)
        key=(candidate.item_id,candidate.inventory_slot)
        if success:
            equipped.append(candidate.item_id)
            deferred.pop(key,None)
            log(f'Equipment confirmed in inventory slot {candidate.inventory_slot}')
        else:
            deferred[key]=now()+120.
            log('Equip command or binding confirmation unverified; deferring this upgrade for 120s, continuing questing')
            break
    return tuple(equipped)
