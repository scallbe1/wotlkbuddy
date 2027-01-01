"""Opportunistic potion replenishment from live verified merchant offers."""
from dataclasses import dataclass
from time import monotonic,sleep as real_sleep

from wotlkbuddy.questing.potion_catalog import HEALTH_RANKS,MANA_RANKS,catalog_path,load_catalog,local_suppliers
from wotlkbuddy.questing import vendor_roads
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.activity_priority_hud import activity_priority


@dataclass(frozen=True)
class PotionPolicy:
    minimum_level: int = 10
    # A potion has a two-minute cooldown, so a long run burns through a few
    # per hour of hard fights. Any town visit tops the stack up to the target;
    # away from town only an empty stack is worth a special trip.
    target: int = 6
    replenish_below: int = 6
    cash_percent: int = 25
    reserve_copper: int = 1000
    visit_cooldown: int = 600
    # A failed errand is not a stocked bag. The long cooldown pays for a
    # completed trip; anything else retries soon enough that an empty potion
    # reserve is not carried for the rest of the run.
    retry_cooldown: int = 60
    local_radius: int = 120
    trip_radius: int = 1800
    trip_min_health_percent: int = 60
    # A merchant's offer list arrives with the container dump, which competes
    # for the shared frame budget. Wait for it by time; a frame count is too
    # few on a slow stream and wasted on a stalled one.
    shop_wait_seconds: int = 3
    shop_wait_passes: int = 24


DEFAULT=PotionPolicy()


def inventory_counts(state):
    obs=getattr(state,'potion_inventory',None)
    if state.truncated or obs is None or not obs.bag_complete:
        return None
    from wotlkbuddy.professions.catalog import heals_enough
    return {kind:sum(s.quantity for s in obs.stacks if s.item in ranks and s.level<=state.player.level
                     and heals_enough(s.item,state.player))
            for kind,ranks in (('health',HEALTH_RANKS),('mana',MANA_RANKS))
            if kind=='health' or obs.uses_mana}


def refill_kinds(state,policy=DEFAULT):
    counts=inventory_counts(state)
    if counts is None or state.player.level<policy.minimum_level:
        return ()
    return tuple(k for k,n in counts.items() if n<policy.replenish_below)


def choose_offer(state,kinds,budget,policy=DEFAULT):
    obs=getattr(state,'potion_inventory',None)
    counts=inventory_counts(state)
    if (counts is None or not obs.shop_complete or not state.merchant_open
            or state.player.level<policy.minimum_level or state.resources is None):
        return None
    affordable=min(budget,state.resources.money_copper-policy.reserve_copper)
    for kind in kinds:
        ranks=HEALTH_RANKS if kind=='health' else MANA_RANKS
        if counts.get(kind,policy.target)>=policy.target:
            continue
        options=[o for o in obs.offers if o.item in ranks and o.level<=state.player.level
                 and o.usable and o.stock!=0 and 0<o.price<=affordable
                 and state.resources.free_bag_slots>=2]
        if options:
            return max(options,key=lambda o:(ranks.index(o.item),-o.price,-o.index))
    return None


def decline_reason(state,kinds,budget,policy=DEFAULT):
    """Why the open shop produced no offer, or '' when it produced one.

    A vendor visit that buys nothing has to say so. The alternative is a
    closed window in the log with no way to tell an empty purse from a shop
    list that never arrived.
    """
    if choose_offer(state,kinds,budget,policy) is not None:
        return ''
    obs=getattr(state,'potion_inventory',None)
    counts=inventory_counts(state)
    if obs is None or counts is None:
        return 'bag contents not observed yet'
    if not obs.shop_complete:
        return 'merchant contents not observed yet'
    if not state.merchant_open:
        return 'merchant window is not open'
    if state.resources is None:
        return 'character resources not observed yet'
    if state.player.level<policy.minimum_level:
        return f'potions start at level {policy.minimum_level}'
    free=state.resources.free_bag_slots
    if free<2:
        return f'only {free} free bag slots'
    affordable=min(budget,state.resources.money_copper-policy.reserve_copper)
    if affordable<1:
        return 'the purse is at its reserve'
    wanted=[k for k in kinds if counts.get(k,policy.target)<policy.target]
    if not wanted:
        return 'already carrying enough potions'
    names={'health':'healing potion','mana':'mana potion'}
    blockers=[]
    for offer in obs.offers:
        for kind in wanted:
            ranks=HEALTH_RANKS if kind=='health' else MANA_RANKS
            if offer.item not in ranks:
                continue
            title=f'{names[kind]} {offer.item}'
            if offer.level>state.player.level:
                blockers.append(f'{title} requires level {offer.level}')
            elif not offer.usable:
                blockers.append(f'{title} cannot be used by this character')
            elif offer.stock==0:
                blockers.append(f'{title} is out of stock')
            elif not 0<offer.price<=affordable:
                blockers.append(f'{title} costs {offer.price}c above the '
                                f'{affordable}c spend limit')
    return '; '.join(dict.fromkeys(blockers)) or 'no potion of that kind on the shelf'


def item_count(state,item):
    obs=getattr(state,'potion_inventory',None)
    if state.truncated or obs is None or not obs.bag_complete:
        return None
    return sum(s.quantity for s in obs.stacks if s.item==item)


def purchase_one(state,offer,*,fresh,driver,log,policy=DEFAULT):
    """Send exactly one purchase, then verify actual stock and copper."""
    before=item_count(state,offer.item)
    cash=state.resources.money_copper
    driver.chat(f'/wbtbuypotion {offer.index} {offer.item} {offer.price} '
                f'{state.player.target_guid} {policy.reserve_copper}')
    for _ in range(12):
        state=fresh(state)
        current=item_count(state,offer.item)
        spent=cash-state.resources.money_copper
        if current==before+1 and spent==offer.price:
            log(f'Potion purchase verified: item {offer.item}, {spent}c')
            return state,spent
        if current is not None and (current>before+1 or spent>offer.price):
            break
    raise LiveControlError('Potion purchase not confirmed; no repeat transaction sent')


def refill_open_shop(state,*,driver,fresh,log,budget,kinds,policy=DEFAULT):
    spent=0
    for _ in range(policy.target*len(kinds)):
        offer=choose_offer(state,kinds,budget-spent,policy)
        if offer is None:
            break
        stable=fresh(state)
        if (stable.player.guid!=state.player.guid
                or stable.player.target_guid!=state.player.target_guid
                or choose_offer(stable,kinds,budget-spent,policy)!=offer
                or item_count(stable,offer.item)!=item_count(state,offer.item)):
            break
        state,price=purchase_one(stable,offer,fresh=fresh,driver=driver,log=log,policy=policy)
        spent+=price
    return state,spent


def buy_from_potion_vendor(state,*,npc_name,npc_id,cap,driver,log,budget,kinds,
                           policy=DEFAULT,sleep=real_sleep,now=monotonic):
    """Buy from a vendor already in reach; return (state, copper spent)."""
    from wotlkbuddy.questing.quest_vendor import open_purchase_window
    from wotlkbuddy.questing.merchant import _capture_fresh,verify_merchant_state,wait_merchant_closed
    state=cap()
    owner=state.player.guid
    target_guid=state.player.target_guid
    def guard(s):
        verify_merchant_state(s,guid=owner,merchant_guid=target_guid,npc_name=npc_name,
                              npc_id=npc_id,driver=driver,transaction_started=True)
    def fresh(s):
        return _capture_fresh(cap,s,guard,sleep=sleep,now=now)
    guard(state)
    spent=0
    try:
        state=open_purchase_window(state,driver=driver,fresh=fresh)
        deadline=now()+policy.shop_wait_seconds
        for _ in range(policy.shop_wait_passes):
            obs=getattr(state,'potion_inventory',None)
            if obs is not None and obs.bag_complete and obs.shop_complete:
                break
            if now()>=deadline:
                break
            state=fresh(state)
        state,spent=refill_open_shop(state,driver=driver,fresh=fresh,log=log,
                               budget=budget,kinds=kinds,policy=policy)
        if spent==0:
            reason=decline_reason(state,kinds,budget,policy)
            if reason:
                log(f'Potion purchase declined at {npc_name}: {reason}')
                if reason=='no potion of that kind on the shelf':
                    # Vendor stock is limited and restocks slowly: walking back
                    # to the same empty shelf is a wasted trip.
                    empty_shelves(driver)[npc_id]=now()+EMPTY_SHELF_SECONDS
    finally:
        observed=cap()
        guard(observed)
        if observed.merchant_open:
            driver.chat('/click MerchantFrameCloseButton')
            wait_merchant_closed(observed,capture=cap,guard=guard,sleep=sleep,
                                 now=now,npc_name=npc_name,log=log)
    return state,spent


def visit_potion_supplier(target,*,cap,driver,nav,db,pid,log,budget,kinds,policy=DEFAULT,
    now=monotonic,sleep=real_sleep,profile=None):
    """Travel to a known supplier, buy, then bind at the inn beside it.

    An empty reserve can mean a real journey, so this uses the same staged
    town-service travel as repairs and trainers: the hearthstone is considered,
    approach happens in verified legs, and the nearest verified innkeeper is
    bound afterwards when one is close enough.
    """
    from wotlkbuddy.questing.npc_visit import visit_npc
    from wotlkbuddy.questing.service_travel import visit_service_npc
    spawn,name,_offers=target
    purchase=[]
    def service(state):
        result=buy_from_potion_vendor(state,npc_name=name,npc_id=spawn.entry,cap=cap,
                                      driver=driver,log=log,budget=budget,kinds=kinds,
                                      policy=policy,sleep=sleep,now=now)
        purchase.append(result)
        # A trip that bought potions reached a merchant on purpose. The junk we
        # are carrying is worth selling at the same window, and a later empty-
        # bag emergency is a worse time to be standing at a vendor.
        return sell_at_the_vendor_we_came_to(state,name,spawn.entry) if result[1] else result[0]
    def sell_at_the_vendor_we_came_to(state,name,entry):
        from wotlkbuddy.questing.merchant import MerchantUnavailable,sell_at_verified_merchant
        if profile is None:
            return state
        try:
            sale=sell_at_verified_merchant(npc_name=name,npc_id=entry,profile=profile,
                                           capture=cap,driver=driver,sleep=sleep,now=now,log=log)
        except (MerchantUnavailable,LiveControlError) as exc:
            log(f'Vendor sale skipped at {name}: {exc}')
            return cap()
        log(f'Vendor sale at {name}: {len(sale.items_sold)} item(s), '
            f'{sale.copper_received}c gained, free bag slots '
            f'{sale.before_free} -> {sale.after_free}')
        return cap()
    visit_service_npc(npc_name=name,npc_id=spawn.entry,pid=pid,capture=cap,driver=driver,
                      nav=nav,spawns=db,visit=visit_npc,destination_hint=spawn.position,
                      log=log,now=now,sleep=sleep,service=service)
    return purchase[0][1] if purchase else 0


EMPTY_SHELF_SECONDS=1800.
# Kept for the whole process, not on one driver: live 20261212-035834 found
# Edwin Harly's shelf empty during the run-start town visit, then the quest
# loop (a different driver object) walked 236y back to him two minutes later.
_EMPTY_SHELVES={}


def empty_shelves(driver):
    """Vendor entry -> time the empty-shelf memory expires."""
    own=getattr(driver,'empty_potion_shelves',None)
    if isinstance(own,dict) and own is not _EMPTY_SHELVES:
        _EMPTY_SHELVES.update(own)
    try:
        driver.empty_potion_shelves=_EMPTY_SHELVES
    except AttributeError:
        pass
    return _EMPTY_SHELVES
BANDAGES_INSTEAD=5


def bandages_on_hand(state):
    supplies=getattr(state,'mage_supplies',None)
    return sum(getattr(supplies,'bandage_totals',()) or ())


def supply_radius(counts,kinds,*,town,policy,start=False):
    """An empty reserve justifies a journey; a low one only a nearby errand.

    The run-start town visit is the one time a stack that is merely short
    is worth walking to the supplier for.
    """
    if start:
        return policy.trip_radius
    if town or counts is None or all(counts.get(k,0)>0 for k in kinds):
        return policy.local_radius
    return policy.trip_radius


def healthy_enough_for_trip(state,policy):
    """Never cross the zone on an empty reserve while badly hurt: heal first."""
    player=state.player
    return player.health*100>=policy.trip_min_health_percent*max(1,player.max_health)


def best_rank_first(options):
    """Prefer the vendor stocking the biggest potion, then the nearer one.

    Healing Potion restores 280-360 health where Lesser restores 140-180, so a
    longer walk buys more life per trip and per bag slot.
    """
    def best(target):
        ranks=[HEALTH_RANKS.index(row.item) for row in target[2] if row.item in HEALTH_RANKS]
        ranks+=[MANA_RANKS.index(row.item) for row in target[2] if row.item in MANA_RANKS]
        return max(ranks,default=-1)
    return tuple(sorted(options,key=lambda t:(-best(t),t[0].entry)))


def replenish_local_potions(*,cap,driver,nav,db,pid,log,town=False,policy=DEFAULT,now=monotonic,
                            profile=None,start=False,death_hazards=None):
    """Refill on a town errand, or travel to a supplier when a reserve is empty."""
    state=cap()
    kinds=refill_kinds(state,policy)
    if (not kinds or state.resources is None or state.player.dead or state.player.in_combat
            or state.merchant_open or state.trainer_open or state.loot_open
            or (state.dialog and state.dialog.kind!='none')
            or driver.emergency_stop_requested() or not driver.wow_is_foreground()):
        return 0
    counts=inventory_counts(state)
    if not town and counts is not None and all(counts[k]>0 for k in kinds):
        return 0
    money=state.resources.money_copper
    budget=min(money*policy.cash_percent//100,max(0,money-policy.reserve_copper))
    if budget<=0:
        return 0
    memory=getattr(driver,'potion_procurement_memory',None)
    if not isinstance(memory,dict):
        memory={}
        driver.potion_procurement_memory=memory
    owner=state.player.guid
    if not start and memory.get(owner,0)>now():
        return 0
    from wotlkbuddy.live.world_position import verified_live_position
    rows=load_catalog(catalog_path(db))
    if not rows:
        return 0
    who,where=verified_live_position(state,pid=pid)
    if who!=pid:
        raise LiveControlError('WoW process changed before potion supplier visit')
    wanted=set((HEALTH_RANKS if 'health' in kinds else ())+(MANA_RANKS if 'mana' in kinds else ()))
    radius=supply_radius(counts,kinds,town=town,policy=policy,start=start)
    if radius>policy.local_radius and not start and bandages_on_hand(state)>=BANDAGES_INSTEAD:
        # Live: an empty potion reserve turned the mage around halfway through
        # the Arugal's Folly cave for a 579 y walk. Bandages cover the gap;
        # potions are bought nearby or on the next town visit.
        radius=policy.local_radius
    if radius>policy.local_radius and not healthy_enough_for_trip(state,policy):
        log(f'Potion supply trip deferred: health below {policy.trip_min_health_percent} percent')
        return 0
    from wotlkbuddy.questing.gear_procurement import hostile_filter
    sells_to_him=hostile_filter(state)
    if sells_to_him is not None:
        # Live 20261223-215429: Nandar Branson of Southshore serves the Alliance.
        rows=tuple(r for r in rows if not r.faction or sells_to_him(r.faction))
    options=local_suppliers(rows,db,map_id=where.map_id,origin=where.position,
                            level=state.player.level,wanted=wanted,radius=radius)
    options=vendor_roads.not_among_enemies(options,state=state,map_id=where.map_id,log=log)
    if death_hazards is not None and options:
        from wotlkbuddy.questing.death_hazards import errand_crosses_death
        safe=[]
        for option in options:
            site=errand_crosses_death(death_hazards,owner,where.map_id,where.position,option[0].position)
            if site is None:
                safe.append(option)
            else:
                log(f'Potion supplier {option[1]} skipped: the way there passes '
                    f'{site.x:.0f},{site.y:.0f}, where this character just died')
        options=safe
    shelves=empty_shelves(driver)
    if options:
        empty=[o for o in options if shelves.get(o[0].entry,0)>now()]
        for o in empty:
            log(f'Potion supplier {o[1]} skipped: shelf was empty on the last visit')
        options=[o for o in options if o not in empty]
    if not options:
        return 0
    if radius>policy.local_radius:
        options=vendor_roads.open_only(best_rank_first(options),
                                        level=state.player.level, log=log)
        if not options:
            return 0
        held=', '.join(f'{k} potions: {(counts or {}).get(k,0)}' for k in kinds)
        log(f'Potion supply trip: {options[0][1]} at '
            f'{where.position.distance_to(options[0][0].position):.0f} yards ({held})')
    spent=0
    with activity_priority(driver,'potions',where.position.distance_to(options[0][0].position),
                           detail=', '.join(kinds)):
        spent=_visit_suppliers(options,spent,budget,cap=cap,driver=driver,nav=nav,db=db,
                               pid=pid,log=log,kinds=kinds,policy=policy,profile=profile,start=start)
    # The long cooldown pays for a completed errand. It used to be stamped
    # before the walk started, so dying on the road or finding a shelf empty
    # silenced the next attempt for ten minutes -- and a mage with no healing
    # potions that is about to die again is exactly when the trip matters. A
    # trip cut short by combat never reaches this line at all, so it is retried
    # on the next safe pass.
    memory[owner]=now()+(policy.visit_cooldown if spent else policy.retry_cooldown)
    return spent


def onward_supplier_close(target,*,cap,pid,policy,log,start=False):
    """A second supplier is a short walk from here, or not worth it.

    Live 20261212-042019: Edwin Harly's shelf was empty, so the errand walked
    on toward Selina Weston, 2244y away, carrying Ivar's Head past its
    receiver. One supplier is the trip; the next is only an errand nearby.
    """
    from wotlkbuddy.live.world_position import verified_live_position
    try:
        who,where=verified_live_position(cap(),pid=pid)
    except (LiveControlError,OSError,ValueError):
        return False
    distance=where.position.distance_to(target[0].position)
    # The run-start town visit carries no quest item yet: there the trip may
    # go on to the next supplier, as far as the first one could have been.
    if who!=pid or distance>(policy.trip_radius if start else policy.local_radius):
        log(f'Potion supplier {target[1]} is {distance:.0f} yards away; not walking on for potions')
        return False
    return True


def at_their_stalls(options,*,cap,driver,db,pid,log):
    """Without the sellers who walk about, unless one is in sight.

    Live 20270101-023137: 38 minutes on Lizzarik's round, which goes from Ratchet to the Crossroads and back,
    for a few mana potions.
    """
    from wotlkbuddy.live.world_position import verified_live_position
    from wotlkbuddy.questing.npc_patrol import nearby_npc
    route=getattr(db,'patrol',None)
    walks=[t for t in options if callable(route) and route(t[0].entry,t[0].map_id,t[0].position)]
    if not walks:
        return options
    state=cap()
    _,where=verified_live_position(state,pid=pid)
    away=[t for t in walks if nearby_npc(state,where,driver,t[0].entry) is None]
    if away:
        log('Potions: not waiting for '+', '.join(t[1] for t in away)+', who walks about and is not in sight')
    return [t for t in options if t not in away]


def _visit_suppliers(options,spent,budget,*,cap,driver,nav,db,pid,log,kinds,policy,profile,start=False):
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    from wotlkbuddy.questing.npc_visit import NpcTargetUnavailable
    for index,target in enumerate(at_their_stalls(options,cap=cap,driver=driver,db=db,pid=pid,log=log)[:3]):
        if spent>=budget:
            break
        if index and not onward_supplier_close(target,cap=cap,pid=pid,policy=policy,log=log,start=start):
            break
        try:
            spent+=visit_potion_supplier(target,cap=cap,driver=driver,nav=nav,db=db,pid=pid,
                        log=log,budget=budget-spent,kinds=kinds,policy=policy,profile=profile)
        except (NpcTargetUnavailable,EncounterRouteUnavailable) as exc:
            # An empty reserve is a priority, not an errand to abandon: a blocked
            # route to the best vendor means the next usable rank, not a walk
            # home with nothing. The loop still stops when the reserve is full.
            log(f'Potion supplier unavailable, trying the next: {exc}')
            continue
        counts=inventory_counts(cap())
        # Away from town only an empty stack justifies walking on. At run
        # start a stack below half the target does: live 20261219-170129,
        # Edwin Harly had one Lesser Healing Potion left (vendors hold two or
        # three, restocking every two hours), he left town with one, used it
        # in the first hard fight and died twice with none.
        enough=policy.target//2 if start else 1
        if counts is None or all(counts.get(k,policy.target)>=enough for k in kinds):
            break
        if start:
            log(f'Potion stock after {target[1]}: '
                + ', '.join(f'{k} {counts.get(k,0)}' for k in kinds)
                + f'; below {enough}, trying the next supplier')
    return spent
