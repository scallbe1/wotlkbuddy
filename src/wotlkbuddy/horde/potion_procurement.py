"""Opportunistic potion replenishment from live verified merchant offers."""
from dataclasses import dataclass
from time import monotonic,sleep as real_sleep

from wotlkbuddy.horde.potion_catalog import HEALTH_RANKS,MANA_RANKS,catalog_path,load_catalog,local_suppliers
from wotlkbuddy.live.control import LiveControlError


@dataclass(frozen=True)
class PotionPolicy:
    minimum_level: int = 10
    target: int = 3
    replenish_below: int = 2
    cash_percent: int = 10
    reserve_copper: int = 1000
    visit_cooldown: int = 600


DEFAULT=PotionPolicy()


def inventory_counts(state):
    obs=getattr(state,'potion_inventory',None)
    if state.truncated or obs is None or not obs.bag_complete:
        return None
    return {kind:sum(s.quantity for s in obs.stacks if s.item in ranks and s.level<=state.player.level)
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


def visit_potion_supplier(target,*,cap,driver,nav,db,pid,log,budget,kinds,policy=DEFAULT,
                          now=monotonic,sleep=real_sleep):
    from wotlkbuddy.horde.npc_visit import visit_npc
    from wotlkbuddy.horde.quest_vendor import open_purchase_window
    from wotlkbuddy.horde.merchant import _capture_fresh,verify_merchant_state,wait_merchant_closed
    spawn,name,_offers=target
    visit_npc(npc_name=name,npc_id=spawn.entry,pid=pid,capture=cap,driver=driver,
              nav=nav,spawns=db,radius=120,destination_hint=spawn.position,log=log)
    state=cap()
    owner=state.player.guid
    target_guid=state.player.target_guid
    def guard(s):
        verify_merchant_state(s,guid=owner,merchant_guid=target_guid,npc_name=name,
                              npc_id=spawn.entry,driver=driver,transaction_started=True)
    def fresh(s):
        return _capture_fresh(cap,s,guard,sleep=sleep,now=now)
    guard(state)
    try:
        state=open_purchase_window(state,driver=driver,fresh=fresh)
        for _ in range(5):
            obs=getattr(state,'potion_inventory',None)
            if obs is not None and obs.bag_complete and obs.shop_complete:
                break
            state=fresh(state)
        _,spent=refill_open_shop(state,driver=driver,fresh=fresh,log=log,
                               budget=budget,kinds=kinds,policy=policy)
        return spent
    finally:
        observed=cap()
        guard(observed)
        if observed.merchant_open:
            driver.chat('/click MerchantFrameCloseButton')
            wait_merchant_closed(observed,capture=cap,guard=guard,sleep=sleep,
                                 now=now,npc_name=name,log=log)


def replenish_local_potions(*,cap,driver,nav,db,pid,log,town=False,policy=DEFAULT,now=monotonic):
    """Local visits only: routine town errand or genuinely depleted reserve."""
    state=cap()
    kinds=refill_kinds(state,policy)
    if (not kinds or state.resources is None or state.player.dead or state.player.in_combat
            or state.merchant_open or state.trainer_open or state.loot_open
            or (state.dialog and state.dialog.kind!='none')
            or driver.emergency_stop_requested() or not driver.wow_is_foreground()):
        return 0
    if not town and all(inventory_counts(state)[k]>0 for k in kinds):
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
    if memory.get(owner,0)>now():
        return 0
    from wotlkbuddy.live.world_position import verified_live_position
    from wotlkbuddy.horde.hunt_routes import EncounterRouteUnavailable
    from wotlkbuddy.horde.npc_visit import NpcTargetUnavailable
    rows=load_catalog(catalog_path(db))
    if not rows:
        return 0
    who,where=verified_live_position(state,pid=pid)
    if who!=pid:
        raise LiveControlError('WoW process changed before potion supplier visit')
    wanted=set((HEALTH_RANKS if 'health' in kinds else ())+(MANA_RANKS if 'mana' in kinds else ()))
    options=local_suppliers(rows,db,map_id=where.map_id,origin=where.position,
                            level=state.player.level,wanted=wanted)
    if not options:
        return 0
    memory[owner]=now()+policy.visit_cooldown
    spent=0
    for target in options[:3]:
        if spent>=budget:
            break
        try:
            spent+=visit_potion_supplier(target,cap=cap,driver=driver,nav=nav,db=db,pid=pid,
                        log=log,budget=budget-spent,kinds=kinds,policy=policy)
        except (NpcTargetUnavailable,EncounterRouteUnavailable) as exc:
            log(f'Potion supplier unavailable: {exc}')
            break
        counts=inventory_counts(cap())
        if counts is None or all(counts.get(k,policy.target)>=policy.target for k in kinds):
            break
    return spent
