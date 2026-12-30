"""Buy cloth armor and wand upgrades from vendors on the way.

The operator (20261219): Andrea Boynton, the clothier in the Sepulcher, sells
a substantial number of armor upgrades that we should buy to help protect
ourselves, and checking for them should be something we do.

What every spawned vendor sells comes from the realm data (gear_vendors.tsv,
tools/extract_gear_vendors.py), scored with the addon's own Mage weights
(one point per armor, so plain cloth with more armor is an upgrade). An
offer is an upgrade by the same rule the equipping code uses: a higher Mage
score, or the same score at a higher item level (white cloth with more armor
replaces lower white cloth). One vendor nearby is visited on any town errand;
the run-start visit may walk to one further off, as it does for potions.
The addon verifies every purchase against the open shop, the price, the level
and the reserve before buying exactly one.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from time import monotonic, sleep as real_sleep

from wotlkbuddy.live.control import LiveControlError

CATALOG = Path(__file__).with_name('gear_vendors.tsv')
COLUMNS = ('entry', 'name', 'faction', 'item', 'item_name', 'slot', 'required_level',
           'item_level', 'price', 'armor', 'score')
LOCAL_RADIUS = 120         # a vendor this close is part of any town errand
TRIP_RADIUS = 1800         # the run-start visit walks this far, as for potions
RESERVE_COPPER = 2500      # kept for potions and repairs whatever the armor costs
CASH_SHARE = .60           # of the money above the reserve, per visit
RECHECK_SECONDS = 1800     # a vendor visited without buying is not walked to again soon


@dataclass(frozen=True)
class GearOffer:
    entry: int
    name: str
    faction: int
    item: int
    item_name: str
    slot: int
    required_level: int
    item_level: int
    price: int
    armor: int
    score: int


def load_offers(path=CATALOG):
    path = Path(path)
    if not path.is_file():
        return ()
    with path.open(encoding='utf-8', newline='') as stream:
        reader = csv.DictReader(stream, delimiter='\t')
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ValueError('Unexpected gear vendor catalog columns')
        return tuple(GearOffer(int(r['entry']), r['name'], int(r['faction']), int(r['item']),
                               r['item_name'], int(r['slot']), int(r['required_level']),
                               int(r['item_level']), int(r['price']), int(r['armor']),
                               int(r['score'])) for r in reader)


def spend_limit(money):
    return max(0, int((money - RESERVE_COPPER) * CASH_SHARE))


def better(offer, worn):
    """The equipping rule: higher score, or equal score at a higher item level."""
    return worn is None or (offer.score, offer.item_level) > (worn.score, worn.item_level)


def shopping_list(offers, state, budget):
    """The best affordable upgrade per slot, biggest gain first, within budget.

    Skips slots where a bag item already beats what is worn: that one is
    equipped for free.
    """
    level = state.player.level
    worn = {i.inventory_slot: i for i in state.equipped_armor}
    carried = {}
    for item in state.bag_armor:
        if item.required_level <= level and better(item, carried.get(item.inventory_slot)):
            carried[item.inventory_slot] = item
    best = {}
    for offer in offers:
        current = worn.get(offer.slot)
        if offer.required_level > level or offer.price > budget or not better(offer, current):
            continue
        spare = carried.get(offer.slot)
        if spare is not None and not better(offer, spare):
            continue
        chosen = best.get(offer.slot)
        if chosen is None or (offer.score, offer.item_level, -offer.price) > (
                chosen.score, chosen.item_level, -chosen.price):
            best[offer.slot] = offer

    def gain(o):
        current = worn.get(o.slot)
        return (o.score - (current.score if current else -1),
                o.item_level - (current.item_level if current else 0))
    picks, left = [], budget
    for offer in sorted(best.values(), key=gain, reverse=True):
        if offer.price <= left:
            picks.append(offer)
            left -= offer.price
    return picks


def vendor_plans(offers, state, db, *, origin, map_id, radius, budget, skip=(), friendly=None):
    """(spawn, name, picks) for spawned vendors in reach that sell an upgrade, nearest first."""
    by_vendor = {}
    for offer in offers:
        by_vendor.setdefault(offer.entry, []).append(offer)
    plans = []
    from wotlkbuddy.questing.potion_catalog import VENDOR_HEIGHT_TOLERANCE
    for spawn in db.nearby(map_id, origin, radius=radius, z_band=VENDOR_HEIGHT_TOLERANCE):
        sold = by_vendor.get(spawn.entry)
        if (not sold or spawn.entry in skip or spawn.position.distance_to(origin) > radius
                or (friendly is not None and not friendly(sold[0].faction))):
            continue
        picks = shopping_list(sold, state, budget)
        if picks:
            plans.append((spawn, sold[0].name, tuple(picks)))
    plans.sort(key=lambda p: (origin.distance_to(p[0].position), p[0].entry))
    return plans


def bag_copies(state, item):
    return sum(1 for b in state.bag_armor if b.item_id == item)


REFUSED = set()     # (character, item) no vendor sold him this run


def buy_one(state, offer, *, driver, fresh, log):
    """Send exactly one verified purchase; confirm by bag contents and copper."""
    before, cash = bag_copies(state, offer.item), state.resources.money_copper
    driver.chat(f'/wbtbuygear {offer.item} {offer.price} {state.player.target_guid} {RESERVE_COPPER}')
    for _ in range(12):
        state = fresh(state)
        spent = cash - state.resources.money_copper
        # Reputation lowers merchant prices (live 20261219-175623: Honored
        # with the Undercity, Edwin Harly sold a 100c potion for 95c), so the
        # realm price is the most he pays, not the exact price.
        if bag_copies(state, offer.item) == before + 1 and 0 < spent <= offer.price:
            log(f'Armor bought: {offer.item_name} for {spent}c')
            return state, True
        if spent > offer.price:
            break
    log(f'Armor purchase of {offer.item_name} not confirmed (sold out, dearer than {offer.price}c, or '
        'the addon needs updating with install-addon and /reload); not repeating it')
    REFUSED.add((getattr(state.player, 'guid', None), offer.item))
    return state, False


def shop(state, picks, *, npc_name, npc_id, cap, driver, log, sleep=real_sleep, now=monotonic):
    """At the vendor: buy each pick once; return (state, copper spent, items bought)."""
    from wotlkbuddy.questing.quest_vendor import open_purchase_window
    from wotlkbuddy.questing.merchant import _capture_fresh, verify_merchant_state, wait_merchant_closed
    state = cap()
    owner, target_guid = state.player.guid, state.player.target_guid

    def guard(s):
        verify_merchant_state(s, guid=owner, merchant_guid=target_guid, npc_name=npc_name,
                              npc_id=npc_id, driver=driver, transaction_started=True)

    def fresh(s):
        return _capture_fresh(cap, s, guard, sleep=sleep, now=now)
    guard(state)
    spent, bought = 0, []
    try:
        state = open_purchase_window(state, driver=driver, fresh=fresh)
        for offer in picks:
            if state.resources.free_bag_slots < 1 or state.resources.money_copper - offer.price < RESERVE_COPPER:
                break
            state, ok = buy_one(state, offer, driver=driver, fresh=fresh, log=log)
            if not ok:
                break
            spent += offer.price
            bought.append(offer.item)
    finally:
        observed = cap()
        guard(observed)
        if observed.merchant_open:
            driver.chat('/click MerchantFrameCloseButton')
            wait_merchant_closed(observed, capture=cap, guard=guard, sleep=sleep, now=now,
                                 npc_name=npc_name, log=log)
    return state, spent, bought


def describe(picks, worn):
    parts = []
    for o in picks:
        current = worn.get(o.slot)
        was = (f'{current.name or current.item_id} (item level {current.item_level}, score {current.score})'
               if current else 'nothing')
        parts.append(f'{o.item_name} (item level {o.item_level}, {o.armor} armor, score {o.score}, '
                     f'{o.price}c) for {was}')
    return '; '.join(parts)


def replenish_gear(*, cap, driver, nav, db, pid, log, start=False, now=monotonic, sleep=real_sleep,
                   offers=None, profile=None, radius=None):
    """Check vendors in reach for cloth upgrades and buy them. Returns copper spent."""
    state = cap()
    if (state.truncated or state.player.dead or state.player.in_combat or state.resources is None
            or not getattr(state, 'gear_scan_complete', False) or state.merchant_open
            or state.trainer_open or state.loot_open or (state.dialog and state.dialog.kind != 'none')
            or driver.emergency_stop_requested() or not driver.wow_is_foreground()):
        return 0
    if (state.resources.class_token or '').upper() != 'MAGE':
        return 0
    offers = [o for o in (load_offers() if offers is None else offers)
              if (state.player.guid, o.item) not in REFUSED]
    budget = spend_limit(state.resources.money_copper)
    if not offers or budget <= 0:
        return 0
    memory = getattr(driver, 'gear_vendor_memory', None)
    if not isinstance(memory, dict):
        memory = {}
        driver.gear_vendor_memory = memory
    owner, level = state.player.guid, state.player.level
    skip = {entry for (who, entry, lvl), until in memory.items()
            if who == owner and lvl == level and until > now()}
    from wotlkbuddy.live.world_position import verified_live_position
    who, where = verified_live_position(state, pid=pid)
    if who != pid:
        raise LiveControlError('WoW process changed before the armor vendor check')
    friendly = hostile_filter(state)
    plans = vendor_plans(offers, state, db, origin=where.position, map_id=where.map_id,
                         radius=radius or (TRIP_RADIUS if start else LOCAL_RADIUS), budget=budget,
                         skip=skip, friendly=friendly)
    from wotlkbuddy.questing import vendor_roads
    plans = vendor_roads.not_among_enemies(plans, state=state, map_id=where.map_id, log=log)
    plans = standing_or_in_sight(plans, state, where, driver=driver, db=db, log=log)
    if not plans:
        return 0
    if radius:          # shopping round a city: the biggest gain first, or he pays for two pairs of boots
        worn = {i.inventory_slot: i.score for i in state.equipped_armor}
        plans = sorted(plans, key=lambda p: -sum(o.score-worn.get(o.slot, 0) for o in p[2]))
    if start:
        plans = vendor_roads.open_only(plans, level=level, log=log)
        if not plans:
            return 0
    spawn, name, picks = plans[0]
    worn = {i.inventory_slot: i for i in state.equipped_armor}
    log(f'Armor upgrades at {name}, {where.position.distance_to(spawn.position):.0f} yards: '
        f'{describe(picks, worn)}; spending up to {budget}c of {state.resources.money_copper}c')
    result = []

    def service(arrived):
        result.append(shop(arrived, picks, npc_name=name, npc_id=spawn.entry, cap=cap,
                           driver=driver, log=log, sleep=sleep, now=now))
        if result[-1][2]:
            # Put the new pieces on here, then sell what they replaced to the
            # same vendor: live 20261219-192412 walked off with five old
            # pieces of cloth taking bag space.
            from wotlkbuddy.questing.gear import equip_mage_upgrades
            equip_mage_upgrades(capture=cap, driver=driver, log=log, sleep=sleep, now=now)
            sell_replaced(name, spawn.entry, cap=cap, driver=driver, profile=profile,
                          log=log, sleep=sleep, now=now)
        return cap()
    from wotlkbuddy.questing.npc_visit import NpcTargetUnavailable, visit_npc
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    from wotlkbuddy.questing.service_travel import visit_service_npc
    from wotlkbuddy.questing.activity_priority_hud import activity_priority
    # Any visit that ends without every pick bought is not repeated soon:
    # live 20261219-170129 walked to Andrea Boynton four times in a minute
    # while each purchase was refused.
    memory[(owner, spawn.entry, level)] = now() + RECHECK_SECONDS
    try:
        with activity_priority(driver, 'gear', where.position.distance_to(spawn.position), detail=name):
            visit_service_npc(npc_name=name, npc_id=spawn.entry, pid=pid, capture=cap, driver=driver,
                              nav=nav, spawns=db, visit=visit_npc, destination_hint=spawn.position,
                              log=log, now=now, sleep=sleep, service=service)
    except (NpcTargetUnavailable, EncounterRouteUnavailable) as exc:
        log(f'Armor vendor {name} unavailable: {exc}')
        return 0
    spent, bought = (result[0][1], result[0][2]) if result else (0, [])
    if len(bought) == len(picks):
        memory.pop((owner, spawn.entry, level), None)    # all bought: the next check may find more
    return spent


def standing_or_in_sight(plans, state, where, *, driver, db, log):
    """Leave out vendors who walk a route, unless one is passing right now.

    Live 20261224-042841: he stood waiting for Zixil, whose loop between Tarren
    Mill and Southshore is 2,000 yards, to buy a belt one item level better.
    """
    from wotlkbuddy.questing.npc_patrol import nearby_npc
    patrol = getattr(db, 'patrol', None)
    kept = []
    for plan in plans:
        spawn, name = plan[0], plan[1]
        if (callable(patrol) and patrol(spawn.entry, where.map_id, spawn.position)
                and nearby_npc(state, where, driver, spawn.entry) is None):
            log(f'Armor upgrades at {name} wait: he walks a route and is not in sight')
        else:
            kept.append(plan)
    return kept


def sell_replaced(name, entry, *, cap, driver, profile, log, sleep, now):
    """Sell the pieces the new armor replaced (and other junk) at the vendor he stands at."""
    from wotlkbuddy.questing.merchant import MerchantUnavailable, sell_at_verified_merchant
    if profile is None:
        return
    try:
        sale = sell_at_verified_merchant(npc_name=name, npc_id=entry, profile=profile, capture=cap,
                                         driver=driver, protect_mage_gear=True, sleep=sleep,
                                         now=now, log=log)
    except (MerchantUnavailable, LiveControlError) as exc:
        log(f'Selling replaced armor skipped at {name}: {exc}')
        return
    log(f'Sold replaced armor and junk at {name}: {len(sale.items_sold)} item(s), '
        f'{sale.copper_received}c, free bag slots {sale.before_free} -> {sale.after_free}')


def hostile_filter(state):
    """faction template -> True unless the realm data says it is hostile to him."""
    from wotlkbuddy.live.faction_catalog import realm_factions
    catalog = realm_factions()
    race = getattr(state.resources, 'race_token', '') or ''
    if catalog is None:
        return None
    return lambda faction: catalog.route_relation(faction, None, race) != 'hostile'
