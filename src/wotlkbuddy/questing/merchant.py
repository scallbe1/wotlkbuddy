"""Merchant UI, safe nonquest inventory sales and bag-space recovery.

All merchant identities and coordinates originate in local profile XML and must
be verified against CreatureSpawns.db. Only exact observed bag slots with safe
metadata can be sold, one at a time, with a fresh full-frame comparison.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import inf
from time import monotonic, sleep as real_sleep
from typing import Callable

from wotlkbuddy.questing.combat import creature_entry_from_guid
from wotlkbuddy.questing.npc_catalog import nearby_service_npcs
from wotlkbuddy.questing.npc_visit import visit_npc, NpcTargetUnavailable
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
from wotlkbuddy.questing.bag_pressure import BagSpaceBlocked, MIN_PULL_FREE_SLOTS
from wotlkbuddy.questing.profile import QuestingProfile
from wotlkbuddy.live.codec import ClientTelemetry, MerchantItem
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_position import observed_race_token, verified_live_position


class MerchantUnavailable(LiveControlError):
    """Verified merchant never opened a window; no transaction was attempted."""


def should_vendor_before_training(state, goal, resale, *, minimum_slots=3):
    """An optional cash trip must solve an observed funds or space shortage."""
    if resale is None or resale<=0:
        return False
    if state.resources.free_bag_slots<minimum_slots:
        return True
    return bool(goal is not None and goal.pending and
                state.resources.money_copper<goal.next_cost)


@dataclass(frozen=True)
class VendorSaleReport:
    npc_name: str
    npc_id: int
    before_free: int
    after_free: int
    items_sold: tuple[tuple[int, int, int, int], ...]
    copper_received: int


from wotlkbuddy.questing.object_rewards import enabled as object_rewards_enabled


def next_ready_profile_turnin(profile: QuestingProfile, state: ClientTelemetry, *, rank=None, excluded=()):
    """Identify the next active, complete journal quest with exact XML turn-in.

    Never re-submit an absent journal quest merely because a previous reward
    command returned an ambiguous completion response.
    """
    if state.truncated or state.resources is None:
        raise LiveControlError('Quest journal state incomplete before hand-in')
    from wotlkbuddy.questing.delivery_readiness import can_visit_receiver
    journal = {q.quest_id: q for q in state.quests}
    history = dict(state.quest_completions)
    ready = []
    for step in profile.steps:
        if (step.kind != 'turnin' or not step.supported or
                (getattr(step,'giver_type','npc')=='object' and not object_rewards_enabled()) or
                not step.npc_name or step.entry <= 0):
            continue
        quest = journal.get(step.quest_id)
        if step.quest_id in excluded or quest is None or quest.title != step.name or not can_visit_receiver(profile, quest):
            continue
        if history.get(quest.quest_id) is True:
            raise LiveControlError(
                f'Quest {quest.quest_id} is both server-completed and '
                'active in journal; refusing duplicate reward submission')
        if rank is None:
            return quest
        ready.append(quest)
    return min(ready,key=rank,default=None)


def safe_sale_candidates(
    state: ClientTelemetry, *, protected_item_ids: frozenset[int],
    require_open: bool = True, protect_upgrades: bool = False, needed: dict | None = None,
) -> tuple[MerchantItem, ...]:
    """Never sell an XML quest item, quest-flagged item or unsupported rarity.

    Grey junk, ordinary white stock and unused low-rarity equipment are eligible.
    Vendor-priced white food and drink are eligible; healing/mana potions,
    equipped bag containers and rare/epic items stay. A bag carried inside
    another bag is eligible: all four bag slots are already worn, so a spare
    is paying rent in a slot. The vendor refuses a filled bag, and the sale
    loop verifies each transaction by freed space, so that guess costs one
    skipped row rather than a lost item.
    Slumber Sand (3434) is explicitly eligible as unused vendor stock unless
    protected by the profile or quest flags.
    Of weapons and armor a quest asks for, `needed` says how many; the rest is sold.
    """
    if ((require_open and not state.merchant_open) or not state.merchant_scan_complete or
            state.resources is None or state.truncated):
        raise LiveControlError('Complete live merchant inventory scan unavailable')
    allowed = []
    retain={row[2] for row in getattr(state,'item_quest_starters',())}
    protect_upgrades=protect_upgrades or state.inventory_sale_scan
    if protect_upgrades:
        worn={a.inventory_slot:a for a in state.equipped_armor}
        for a in state.bag_armor:
            current=worn.get(a.inventory_slot)
            if not a.equippable and state.weapon_swap_safe is True:
                continue        # a weapon he has not learned (Simple Dagger at 7): never an upgrade
            if (a.inventory_slot==16 and state.weapon_swap_safe is not True) or current is None or (a.score,a.item_level)>(current.score,current.item_level):
                retain.add(a.item_id)
    from wotlkbuddy.combat.consumables import HEALING_POTIONS
    from wotlkbuddy.questing.teleport import RUNE
    essentials={6948,RUNE,2455,3385,3827,6149,13443,13444,22832,33448,
                }
    from wotlkbuddy.questing.first_aid import first_aid_sale_allowed
    from wotlkbuddy.professions.craft import extra_herbs, reagent_sale_allowed
    pieces={}
    extra=extra_herbs(state.merchant_items, getattr(state, 'professions', None))
    for item in state.merchant_items:
        if item.vendor_price<=0 or item.item_id in HEALING_POTIONS or item.item_id in essentials:
            continue
        # Live 20261228-074748: every Razormane wand and dagger past the one the quest
        # wanted stayed, a slot each, and he left the camp to sell after every few kills.
        pieces[item.item_id]=pieces.get(item.item_id,0)+1
        surplus=(item.equip_loc.startswith('INVTYPE_') and
                 pieces[item.item_id]>(needed or {}).get(item.item_id,inf))
        if (item.item_id in protected_item_ids and not surplus) or item.item_id in retain or item.quest_flag != 0 or item.locked:
            continue
        if id(item) not in extra and reagent_sale_allowed(item, getattr(state, 'professions', None)) is False:
            continue
        aid_sale = first_aid_sale_allowed(item, getattr(state, 'mage_supplies', None))
        if aid_sale is not None:
            if aid_sale:
                allowed.append(item)
            continue
        if protect_upgrades and item.equip_loc.startswith('INVTYPE_') and not state.gear_scan_complete:
            continue
        if item.quality == 0 or (item.quality==1 and item.equip_loc=='VENDOR_JUNK') or (
                item.quality==2 and item.equip_loc=='VENDOR_RECIPE') or (
                0 < item.quality <= 2 and item.equip_loc.startswith('INVTYPE_')
                and item.equip_loc not in ('INVTYPE_BAG', 'INVTYPE_AMMO',
                                           'INVTYPE_QUIVER', 'INVTYPE_TABARD')) or (
                item.equip_loc == 'VENDOR_GEM') or (
                item.equip_loc == 'INVTYPE_BAG' and spare_bag(state, item)):
            allowed.append(item)
    from wotlkbuddy.questing.quest_sets import left_over, spare_pieces
    return (*allowed, *(MerchantItem(p.bag, p.slot, p.item, p.quantity, 1, p.price, 0, False, 'VENDOR_JUNK')
                        for p in (*(p for p in spare_pieces(state) if p.item not in protected_item_ids),
                                  *left_over(state))))


def spare_bag(state, item):
    """A carried bag no bigger than every worn bag, with all four bag slots filled.

    The operator: as bags get upgraded, sell the smaller ones, and once all four worn
    bags are a size, sell extra bags of that size. The addon used to leave
    every container out of the sale list, so replaced bags piled up in the
    bags they were taking room from. A bag whose size is not reported (a
    special-purpose bag) or that would be an upgrade is kept.
    """
    from wotlkbuddy.live.bag_memory import bag_size, worn_bags
    worn = [row for row in worn_bags(state) if 1 <= row[0] <= 4]
    if len(worn) != 4 or any(not row[1] or not row[2] for row in worn):
        return False
    size = next((row[3] for row in getattr(state, 'bag_candidates', ())
                 if (row[0], row[1], row[2]) == (item.bag, item.slot, item.item_id)), None)
    if size is None:
        size = bag_size(state, item.item_id)   # the merchant window hides the snapshot
    return size is not None and size <= min(row[2] for row in worn)


def protected_profile_items(state,profile):
    from wotlkbuddy.questing.quest_items import journal_item_needs
    active={q.quest_id for q in state.quests}
    done={qid for qid,complete in state.quest_completions if complete}
    return frozenset(obj.entry for quest in profile.quests
                     if quest.quest_id in active or quest.quest_id not in done
                     for obj in quest.objectives if obj.kind=='CollectItem') | frozenset(journal_item_needs(state))


def needed_pieces(state,profile):
    """{item: how many} for all quests he has, or has yet to do."""
    from wotlkbuddy.questing.quest_items import journal_item_needs
    needs=journal_item_needs(state)
    done={qid for qid,complete in state.quest_completions if complete}
    wanted={}
    for quest in profile.quests:
        for obj in quest.objectives:
            if obj.kind=='CollectItem' and quest.quest_id not in done:
                wanted[obj.entry]=wanted.get(obj.entry,0)+max(1,int(getattr(obj,'count',None) or 1))
    return {item:max(needs.get(item,0),wanted.get(item,0)) for item in {*needs,*wanted}}


def estimated_vendor_copper(state, profile):
    if not state.inventory_sale_scan or not state.merchant_scan_complete or state.truncated:
        return None
    protected=protected_profile_items(state,profile)
    items=safe_sale_candidates(state,protected_item_ids=protected,require_open=False,protect_upgrades=True,
                               needed=needed_pieces(state,profile))
    return sum(i.vendor_price*i.quantity for i in items)


def _capture_fresh(capture, first, guard, *, sleep, now, timeout=6):
    end = now() + timeout
    while now() < end:
        sleep(.25)
        observed = capture()
        guard(observed)
        if observed.sequence != first.sequence:
            return observed
    raise LiveControlError('Merchant telemetry stopped updating')


def verify_merchant_state(s, *, guid, merchant_guid, npc_name, npc_id, driver, transaction_started):
    """Distinguish recoverable pre-sale target loss from unsafe player state."""
    if driver.emergency_stop_requested():
        raise LiveControlError('Merchant interrupted by Escape')
    if not driver.wow_is_foreground():
        raise LiveControlError('Merchant interrupted: WoW lost foreground')
    if (s.truncated or s.player.guid!=guid or s.player.dead or s.player.in_combat or
            s.resources is None or s.resources.class_token.upper()!='MAGE'):
        raise LiveControlError('Merchant player identity, combat or telemetry changed')
    if (not merchant_guid or s.player.target_guid!=merchant_guid or
            s.player.target_name!=npc_name or creature_entry_from_guid(merchant_guid)!=npc_id):
        message=(f'{npc_name}: merchant target changed from {merchant_guid or "<none>"} '
                 f'to {s.player.target_guid or "<none>"} ({s.player.target_name or "no target"})')
        if not transaction_started and not s.merchant_open and (s.dialog is None or s.dialog.kind=='none'):
            raise MerchantUnavailable(message+'; no transaction attempted')
        raise LiveControlError(message+'; refusing further merchant input')


def wait_merchant_closed(state,*,capture,guard,sleep,now,npc_name,log):
    """Require two consecutive fresh closed frames before leaving the NPC."""
    deadline=now()+8
    closed=0
    while now()<deadline:
        state=_capture_fresh(capture,state,guard,sleep=sleep,now=now,
                            timeout=min(2,max(.5,deadline-now())))
        if not state.merchant_open:
            closed+=1
            if closed>=2:
                log(f'{npc_name}: merchant window closed and verified')
                return state
        else:
            closed=0
    raise LiveControlError(f'{npc_name}: merchant close command sent, but two consecutive closed telemetry frames were not observed within 8 seconds')


def wait_merchant_scan(state,*,capture,guard,sleep,now,log,npc_name,timeout=8):
    """An open window is not proof the verified sale-candidate batch is ready."""
    deadline=now()+timeout
    waiting=False
    while state.merchant_open and not state.merchant_scan_complete:
        guard(state)
        if not waiting:
            log(f'{npc_name}: merchant window open; waiting for complete inventory scan (verified sale candidates)')
            waiting=True
        if now()>=deadline:
            break
        state=_capture_fresh(capture,state,guard,sleep=sleep,now=now,
                            timeout=min(2,max(.5,deadline-now())))
    guard(state)
    if state.merchant_open and state.merchant_scan_complete:
        if waiting:
            log(f'{npc_name}: complete merchant inventory scan confirmed')
        return state
    raise MerchantUnavailable(f'{npc_name}: complete merchant inventory scan unavailable after waiting; no further sale authorized')


def _pace_and_tap(command, last_tap, between_sales, *, driver, sleep, now):
    """Space UseContainerItem taps; a sustained ~1/s rate drops commands."""
    if last_tap:
        gap = now() - last_tap
        if 0 <= gap < between_sales:
            sleep(between_sales - gap)
    driver.chat(command)
    return now()


def _observe_sale(baseline, latest, item, seconds, *, capture, guard, sleep, now):
    """Poll one sale. Confirmed needs slot-empty plus payment vs ``baseline``.

    ``baseline`` is the frame captured before the first tap, so a re-issued
    tap cannot lose credit for a sale that actually landed.
    """
    def held(s):
        return any(x.bag == item.bag and x.slot == item.slot and
                   x.item_id == item.item_id for x in s.merchant_items)
    deadline = now() + seconds
    emptied = None
    while True:
        cleared = (latest.merchant_open and latest.merchant_scan_complete
                   and not held(latest))
        if (cleared and latest.resources.money_copper >=
                baseline.resources.money_copper +
                item.vendor_price * item.quantity):
            return 'confirmed', latest
        if cleared:
            # Auto-use items (right-click equips/consumes) empty the slot with
            # no payment ever arriving; a short grace covers payment lag, then
            # stop burning the full observation window on a dead sale.
            emptied = emptied or now()
            if now() - emptied >= 2.5:
                return 'gone-unpaid', latest
        else:
            emptied = None
        if now() >= deadline:
            break
        latest = _capture_fresh(capture, latest, guard, sleep=sleep,
                                now=now, timeout=2)
    if not latest.merchant_open:
        return 'window-closed', latest
    return ('gone-unpaid' if latest.merchant_scan_complete and not held(latest)
            else 'unconfirmed'), latest


def _sell_item(item, fresh, *, driver, capture, guard, sleep, now, log,
               between_sales, last_tap):
    """Tap once, re-issue once on doubt. Returns (status, state, last_tap)."""
    command = f'/run UseContainerItem({item.bag},{item.slot})'
    last_tap = _pace_and_tap(command, last_tap, between_sales,
                             driver=driver, sleep=sleep, now=now)
    after = _capture_fresh(capture, fresh, guard, sleep=sleep, now=now)
    status, after = _observe_sale(fresh, after, item, 7, capture=capture,
                                  guard=guard, sleep=sleep, now=now)
    if status != 'unconfirmed':
        return status, after, last_tap
    log(f'Sale of item {item.item_id} unconfirmed; pacing past the client '
        'command gap and re-issuing the sale tap once')
    last_tap = _pace_and_tap(command, last_tap, between_sales,
                             driver=driver, sleep=sleep, now=now)
    after = _capture_fresh(capture, after, guard, sleep=sleep, now=now,
                           timeout=2)
    status, after = _observe_sale(fresh, after, item, 5, capture=capture,
                                  guard=guard, sleep=sleep, now=now)
    return status, after, last_tap


def _sale_skip_message(item, status, skipped_count):
    if status == 'gone-unpaid':
        return (f'Item {item.item_id} at bag {item.bag} slot {item.slot} left '
                'the bag without observed vendor payment (auto-use or price '
                'mismatch); not crediting copper')
    return (f'Sale of item {item.item_id} at bag {item.bag} slot '
            f'{item.slot} unconfirmed after re-tap; skipping item and '
            f'continuing ({skipped_count} skipped this visit)')


def armor_note(state):
    """Which quest items he keeps, and why old armor may be among the rest."""
    quest=', '.join(f'{i.item} x{i.quantity}' for i in getattr(state,'quest_items',None) or ())
    return (f'; quest items: {quest}' if quest else '') + (
        '' if state.gear_scan_complete else ' (armor and weapons only because the list of what he wears did not arrive)')


def list_past(kept, state, *, driver, fresh):
    """Ask the addon to list what he keeps last; the list that follows, or None when all of it is known.

    The list is cut to what fits in a frame. Live 20261225-043841: four stacks
    of potions he keeps filled it, the cloaks and gloves behind them were never
    listed, and the run ended with full bags and 'nothing to sell'.
    """
    unsent = sorted({x.item_id for x in state.merchant_items}-kept)[:20]
    if not unsent:
        return None
    kept.update(unsent)
    driver.chat('/wbtkeep '+','.join(map(str, unsent)))
    before = state.merchant_items
    for _ in range(4):
        state = fresh(state)
        if state.merchant_open and state.merchant_scan_complete and state.merchant_items != before:
            break
    return state


def sell_at_verified_merchant(
    *, npc_name: str, npc_id: int, profile: QuestingProfile,
    capture: Callable[[], ClientTelemetry], driver,
    min_free_slots: int = 3, max_sales: int = 36, between_sales: float = 1.5,
    protect_mage_gear: bool = False,
    sleep: Callable[[float], None] = real_sleep,
    now: Callable[[], float] = monotonic,
    log: Callable[[str], None] = lambda _: None,
) -> VendorSaleReport:
    """UseContainerItem only after two matching frames for each item/slot.

    Sales are paced because a sustained tap rate silently drops client
    commands; an unconfirmed sale re-issues once, then skips only that item.
    Caller has already navigated to the profile/DB-verified merchant NPC.
    """
    if not 1 <= min_free_slots <= 64 or not 1 <= max_sales <= 64:
        raise ValueError('Invalid vendor limits')
    first = capture()
    guid = first.player.guid
    if not guid:
        raise LiveControlError('Player GUID missing before merchant transaction')
    protected, needed = protected_profile_items(first,profile), needed_pieces(first,profile)

    merchant_guid=first.player.target_guid
    transaction_started=False

    def guard(s: ClientTelemetry):
        verify_merchant_state(s, guid=guid, merchant_guid=merchant_guid,
                              npc_name=npc_name,npc_id=npc_id,driver=driver,
                              transaction_started=transaction_started)

    guard(first)
    s = first
    if not s.merchant_open:
        log(f'Opening profile merchant {npc_name} ({npc_id})')
        for attempt in range(3):
            guard(s)
            # Never interact again once a dialog has actually opened.
            if s.merchant_open or (s.dialog and s.dialog.kind!='none'):
                break
            if attempt:
                log(f'{npc_name}: retrying verified merchant interaction {attempt+1}/3')
            driver.interact()
            s = _capture_fresh(capture, s, guard, sleep=sleep, now=now)
            end = now() + 4
            while now() < end and not (s.merchant_open or (s.dialog and s.dialog.kind!='none')):
                s = _capture_fresh(capture,s,guard,sleep=sleep,now=now,timeout=2)
            if s.merchant_open or (s.dialog and s.dialog.kind!='none'):
                break
        if not s.merchant_open:
            if s.dialog is None or s.dialog.kind == 'none':
                raise MerchantUnavailable(f'{npc_name} did not open merchant or service gossip UI after three attempts')
            if s.dialog.kind != 'gossip':
                raise LiveControlError(f'{npc_name} opened an unexpected dialog; refusing further input')
            choices = [o for o in s.gossip_services
                       if o.kind.casefold() in ('vendor', 'merchant')]
            if not s.gossip_services_complete or len(choices) != 1:
                raise LiveControlError(
                    f'{npc_name} has no uniquely verified merchant gossip option')
            confirmed = _capture_fresh(capture, s, guard, sleep=sleep, now=now)
            if (confirmed.dialog is None or
                    confirmed.dialog.kind != 'gossip' or
                    confirmed.gossip_services != s.gossip_services or
                    not confirmed.gossip_services_complete):
                raise LiveControlError('Merchant gossip changed before selection')
            chosen = choices[0]
            log(f'{npc_name}: selecting observed merchant option {chosen.index}')
            driver.chat(f'/run SelectGossipOption({chosen.index})')
            s = confirmed
            end = now() + 7
            while now() < end:
                s = _capture_fresh(
                    capture, s, guard, sleep=sleep, now=now, timeout=2)
                if s.merchant_open:
                    break
    if not s.merchant_open:
        raise LiveControlError(f'{npc_name}: merchant window did not open')

    try:
        s=wait_merchant_scan(s,capture=capture,guard=guard,sleep=sleep,
            now=now,log=log,npc_name=npc_name)
    except MerchantUnavailable:
        # No sale was sent. Close only a freshly observed open window,
        # then allow the existing alternate-merchant policy.
        s=capture()
        guard(s)
        if s.merchant_open:
            driver.chat('/click MerchantFrameCloseButton')
            wait_merchant_closed(s,capture=capture,guard=guard,sleep=sleep,
                now=now,npc_name=npc_name,log=log)
        raise
    transaction_started=True
    before_free = first.resources.free_bag_slots
    starting_money = first.resources.money_copper
    sold = []
    skipped = []
    unstable_frames = 0; last_tap = 0.; kept = set()
    close_requested = False
    try:
        for _ in range(max_sales):
            guard(s)
            eligible_items=lambda state:safe_sale_candidates(state,protected_item_ids=protected,protect_upgrades=protect_mage_gear,needed=needed)
            eligible = [x for x in eligible_items(s)
                        if (x.bag, x.slot, x.item_id) not in skipped]
            if not eligible:
                if (further := list_past(kept, s, driver=driver, fresh=lambda x: _capture_fresh(capture, x, guard, sleep=sleep, now=now))) is not None:
                    s = further
                    continue
                log(f'No further verified sale candidates; items kept: {sorted(kept)}{armor_note(s)}. Full bag audit: /wbt vendor; excluded items are not listed here.')
                break
            item = eligible[0]
            # A consecutive fresh frame must preserve the exact slot and
            # contents before issuing the single bounded UseContainerItem.
            fresh = _capture_fresh(capture, s, guard, sleep=sleep, now=now)
            if fresh.merchant_open and not fresh.merchant_scan_complete:
                try:
                    fresh=wait_merchant_scan(fresh,capture=capture,guard=guard,sleep=sleep,
                        now=now,log=log,npc_name=npc_name)
                except MerchantUnavailable as exc:
                    if sold:
                        log(f'Merchant scan unavailable mid-sale; keeping {len(sold)} verified sales')
                        s = capture()
                        break
                    raise LiveControlError('Merchant scan incomplete during sale verification; no items sold') from exc
            if not fresh.merchant_open:
                log('Merchant window closed before the next sale; keeping partial results')
                s = fresh
                break
            if eligible_items(fresh) != eligible_items(s):
                unstable_frames += 1
                if unstable_frames >= 3:
                    raise LiveControlError('Merchant bag contents changed between sale verification frames')
                s = fresh
                continue
            unstable_frames = 0
            log(f'Selling verified non-quest item {item.item_id} x{item.quantity} in bag {item.bag} slot {item.slot}')
            status, after, last_tap = _sell_item(item, fresh, driver=driver, capture=capture, guard=guard, sleep=sleep, now=now, log=log, between_sales=between_sales, last_tap=last_tap)
            if status == 'confirmed':
                sold.append((item.bag, item.slot, item.item_id, item.quantity))
                s = after
                continue
            if status == 'window-closed':
                log('Merchant window closed during sale verification; keeping partial results')
                s = after
                break
            skipped.append((item.bag, item.slot, item.item_id))
            log(_sale_skip_message(item, status, len(skipped)))
            s = after
        under_target = s.resources.free_bag_slots < min_free_slots
        if under_target and not sold:
            raise BagSpaceBlocked(f'Only {s.resources.free_bag_slots} free bag slots after {len(sold)} verified sales; require {min_free_slots}. Non-quest sellable items may be exhausted.')
        log(f'Vendor bag-space recovery {"partial" if under_target else "complete"}: {before_free} -> {s.resources.free_bag_slots} free slots; {len(sold)} stacks sold' + (f'; {len(skipped)} stacks skipped unconfirmed' if skipped else '') + (f'; require {min_free_slots}' if under_target else ''))
        result = VendorSaleReport(
            npc_name, npc_id, before_free, s.resources.free_bag_slots,
            tuple(sold), s.resources.money_copper - starting_money)
        driver.chat('/click MerchantFrameCloseButton')
        close_requested = True
        s=wait_merchant_closed(s,capture=capture,guard=guard,sleep=sleep,
            now=now,npc_name=npc_name,log=log)
        return result
    finally:
        # Do not click again when the close action was already sent. A second
        # close command after delayed telemetry is unnecessary and can change
        # another UI state. Only attempt cleanup for earlier sale failures.
        if (not close_requested and s.merchant_open and
                driver.wow_is_foreground() and
                not driver.emergency_stop_requested()):
            driver.chat('/click MerchantFrameCloseButton')


def free_bag_space(*,driver,**kwargs):
    """Own one vendor trip, including its defensive combat callbacks."""
    if getattr(driver,'vendor_trip_active',False) is True:
        raise BagSpaceBlocked('Vendor trip already active; refusing nested travel')
    driver.vendor_trip_active=True
    driver.vendor_hearth_attempted=False
    driver.vendor_escape_origins=[]
    try:
        return _free_bag_space(driver=driver,**kwargs)
    finally:
        driver.vendor_trip_active=False


def static_merchants(options,spawns,map_id,log):
    """An optional sale is not worth waiting for a vendor walking his rounds.

    Live: after a turn-in in Undercity the bot waited about a minute at Morley
    Bates' patrol crossing to sell junk, with a new quest waiting at the NPC it
    had just left.
    """
    kept=[target for target in options if not patrols(spawns,target,map_id)]
    for target in options:
        if target not in kept:
            log(f'Opportunistic sale: skipping {target.name}, who walks a patrol route')
    return type(options)(kept) if isinstance(options,tuple) else kept


PATROL_EXTRA_WALK_YARDS = 400.


def prefer_static_merchants(options,spawns,map_id,log,*,extra_walk_yards=PATROL_EXTRA_WALK_YARDS):
    """On a planned trip a patrolling vendor is tried only as a last resort.

    Live 20261217-104158: three merchants named by the profile failed target
    verification inside seventy seconds, the fourth candidate at 100.6 yards was
    Hamlin Atkins, and because the candidate list is pure distance order he won
    over vendors who stand still and sell the same goods. Standing on a patrol
    route cost 15.5 minutes. Distance order still wins when the nearest vendor
    who stands still is a genuinely long way off -- an hour of walking is worse
    than a wait that might pay.
    """
    still=[target for target in options if not patrols(spawns,target,map_id)]
    walking=[target for target in options if target not in still]
    if not still or not walking:
        return options
    if walking[0].distance+extra_walk_yards<still[0].distance:
        log(f'Nearest merchant who stands still is {still[0].distance:.0f} y away; visiting '
            f'{walking[0].name}, {walking[0].distance:.0f} y away, who walks a patrol route')
        return options
    log(f'Visiting {still[0].name}, {still[0].distance:.0f} y away, who stands still, before '
        f'{walking[0].name} {walking[0].distance:.0f} y away, who walks a patrol route')
    ranked=still+walking
    return type(options)(ranked) if isinstance(options,tuple) else ranked


def patrols(spawns,target,map_id):
    lookup=getattr(spawns,'patrol',None)
    if not callable(lookup):
        return False
    try:
        return bool(lookup(target.entry,map_id,target.position))
    except (OSError,ValueError):
        return False


FAR_MERCHANT_YARDS = 4000

# Where merchants stood whom he got stuck on the way to, this run: (map, place). Live 20261230-022238:
# the gate of the Hall of Legends is shut and the walking map does not know it; he tried the same
# merchant behind it 78 times in 50 minutes, with nine others in the city.
STUCK_ON_THE_WAY = []
SAME_BUILDING_YARDS = 40.


def got_stuck(error):
    """Any walk to him that ended on the way, whatever stopped it (npc_visit words them all like this).

    Two known wordings were not enough: live 20261230-034845 the third was 'Unexpected movement
    during wall backtrack', and he went back to the same gate.
    """
    text=str(error)
    return text.startswith('NPC visit to ') and ' stopped: ' in text


def behind_the_same_gate(target,map_id):
    return any(m==map_id and target.position.distance_to(p)<=SAME_BUILDING_YARDS for m,p in STUCK_ON_THE_WAY)


def one_by_one(options,map_id):
    """The nearest first; where he got stuck before, only when nobody else is left."""
    left=list(options)
    while left:
        target=min(left,key=lambda t:behind_the_same_gate(t,map_id))
        left.remove(target)
        yield target


def visit_far_merchant(*,radius,**where):
    """The ordinary town travel: safe legs, a flight or the Hearthstone when they are quicker."""
    from wotlkbuddy.questing.service_travel import visit_service_npc
    return visit_service_npc(visit=visit_npc,**where)


def _free_bag_space(
    *, profile: QuestingProfile, profiles_root: str, pid: int,
    capture: Callable[[], ClientTelemetry], driver, nav, spawns,
    min_free_slots: int = 3,
    raise_cash: bool = False,
    force_sale: bool = False,
    local_only: bool = False,
    log: Callable[[str], None] = lambda _: None,
) -> VendorSaleReport | None:
    """Find a real local merchant, sell verified junk/gear, return to caller."""
    initial = capture()
    if (initial.truncated or not initial.player.guid or
            initial.player.dead or initial.player.in_combat or
            initial.resources is None):
        raise LiveControlError('Cannot recover bags without safe player telemetry')
    if not (raise_cash or force_sale) and initial.resources.free_bag_slots >= min_free_slots:
        return None
    real_pid, world = verified_live_position(initial, pid=pid)
    if real_pid != pid:
        raise LiveControlError('WoW process changed during vendor routing')
    radius=120 if local_only else 600
    def catalog(origin,map_id):
        return nearby_service_npcs(profile=profile,spawns=spawns,origin=origin,
            map_id=map_id,role='merchant',profiles_root=profiles_root,radius=radius,race=observed_race_token(initial))
    from wotlkbuddy.questing.vendor_egress import vendor_hearth
    def position(state):
        return verified_live_position(state,pid=pid)
    def rank(options):
        # A vendor walking his rounds is a last resort, even on a planned trip.
        return (static_merchants(options,spawns,world.map_id,log) if local_only else
                prefer_static_merchants(options,spawns,world.map_id,log))
    options,visit=rank(catalog(world.position,world.map_id)),visit_npc
    if (not options and not (local_only or raise_cash or force_sale)
            and initial.resources.free_bag_slots>=MIN_PULL_FREE_SLOTS):
        # Live 20261230-000749: 18 of 30 eyes, two slots free where one is enough to go on, and the
        # Hearthstone took him 3870 yards off to sell. He took up another quest there.
        raise EncounterRouteUnavailable('Full bags soon: no merchant within 600 yards')
    if not options and not local_only and initial.resources.free_bag_slots<MIN_PULL_FREE_SLOTS:
        # Live 20261225-143150: inside Durnholde Keep the nearest was 671 yards off, and 72 cycles ended
        # on 'no merchant within 600 yards'. Before the Hearthstone: live 20261228-144543 it took him
        # 5300 yards from Camp Taurajo, 1500 yards off, where he sells and had a quest to hand in.
        radius,visit=FAR_MERCHANT_YARDS,visit_far_merchant
        options=rank(catalog(world.position,world.map_id))[:4]
    if not local_only and vendor_hearth(state=initial,where=world,options=options,catalog=catalog,
            spawns=spawns,driver=driver,capture=capture,world_position=position,log=log):
        initial=capture()
        real_pid,world=position(initial)
        if real_pid!=pid or initial.player.dead or initial.player.in_combat:
            raise LiveControlError('Unsafe player state after vendor Hearthstone')
        radius,visit=600,visit_npc
        options=rank(catalog(world.position,world.map_id))
    if not options:
        if local_only:
            return None
        raise EncounterRouteUnavailable(
            'Full bags: no merchant named by profile XML and verified in '
            'CreatureSpawns.db within 600 yards')
    reason=('Opportunistic town sale' if local_only else 'Explicit vendor sale' if force_sale else 'Raising training cash' if raise_cash else f'Bags low ({initial.resources.free_bag_slots} free)')
    last_error=None
    log(f'{len(options)} verified merchant candidate(s) within {radius}y')
    # The catalog is bounded to the same map and 600y search radius.
    # A rejected path must not consume all viable merchant alternatives.
    for target in one_by_one(options[:24],world.map_id):
        log(f'{reason}; visiting merchant {target.name} ({target.entry}), {target.distance:.1f}y from initial position; {target.source}')
        try:
            visit(npc_name=target.name,npc_id=target.entry,pid=pid,capture=capture,driver=driver,
                nav=nav,spawns=spawns,radius=radius,destination_hint=target.position,log=log)
            return sell_at_verified_merchant(npc_name=target.name,npc_id=target.entry,
                profile=profile,capture=capture,driver=driver,min_free_slots=min_free_slots,
                protect_mage_gear=True,log=log)
        except LiveControlError as exc:
            stuck=got_stuck(exc)
            if not stuck and not isinstance(exc,(MerchantUnavailable,EncounterRouteUnavailable,NpcTargetUnavailable)):
                raise
            if stuck:
                STUCK_ON_THE_WAY.append((world.map_id,target.position))
            last_error=exc
            s=capture()
            if (s.truncated or s.player.guid!=initial.player.guid or s.player.dead or s.player.in_combat or
                    s.resources is None or s.merchant_open or (s.dialog and s.dialog.kind!='none') or
                    driver.emergency_stop_requested() or not driver.wow_is_foreground()):
                raise LiveControlError('Unsafe state after merchant interaction failure') from exc
            log(str(exc))
            actual,here=position(s)
            if actual!=pid:
                raise LiveControlError('WoW PID changed during vendor recovery')
            if local_only:
                log('Optional local vendor unavailable; retaining loot for next town visit')
                return None
            if stuck:
                log(f'No way through to {target.name}; trying the next merchant')
                continue
            if isinstance(exc, NpcTargetUnavailable):
                # The road was fine; the merchant was not there. Others in
                # the same town are a short walk, the Hearthstone is not.
                log('Merchant absent at its spawn; trying the next verified merchant')
                continue
            if vendor_hearth(state=s,where=here,options=options,catalog=catalog,
                    spawns=spawns,driver=driver,capture=capture,world_position=position,
                    log=log,blocked=True):
                # Restart selection at the real landing position, not the
                # stale list of merchants near the original field.
                return _free_bag_space(profile=profile,profiles_root=profiles_root,pid=pid,
                    capture=capture,driver=driver,nav=nav,spawns=spawns,
                    min_free_slots=min_free_slots,raise_cash=raise_cash,force_sale=force_sale,log=log)
            if raise_cash and s.resources.free_bag_slots>=3:
                log('Optional cash sale deferred; continuing with existing funds')
                return None
            log('Trying another independently verified merchant if available')
    raise EncounterRouteUnavailable(
        f'No reachable responsive merchant after {min(len(options),24)} candidates: {last_error}') from last_error
