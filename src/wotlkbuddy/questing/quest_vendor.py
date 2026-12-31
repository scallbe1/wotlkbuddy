"""Verified purchase of a quest item the profile says a merchant sells."""
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from time import monotonic, sleep as real_sleep

from wotlkbuddy.questing.merchant import (
    _capture_fresh, verify_merchant_state, wait_merchant_closed)
from wotlkbuddy.questing.npc_visit import visit_npc
from wotlkbuddy.live.control import LiveControlError



_SHOPS={}


@lru_cache(maxsize=1)
def goods():
    """{item: (copper apiece, the entries of those who sell it)} (tools/extract_quest_goods.py)."""
    text=Path(__file__).with_name('quest_goods.tsv').read_text(encoding='utf-8')
    rows=(line.split('\t') for line in text.splitlines() if line and line[0]!='#')
    return {int(item):(int(copper),frozenset(map(int,sellers.split(',')))) for item,_,copper,sellers in rows}


def bought(objective):
    """This item comes from a shop, and from no creature."""
    kinds={s.kind for s in getattr(objective,'sources',())}
    return 'vendor' in kinds and 'mob' not in kinds


def with_sellers(profile,state,current,db,log=lambda _:None):
    """What his quests ask for and somebody near sells is bought, when he has the money.

    Live 20261231-033905: Coarse Thread is 10 copper in Brill. The realm lets duskbats drop it too,
    now and then, and with all five pelts in his bags he hunted on for it for eight minutes.
    """
    journal={q.quest_id for q in state.quests if not q.complete}
    money=getattr(getattr(state,'resources',None),'money_copper',None) or 0
    vendors,quests=list(profile.vendors),[]
    for quest in profile.quests:
        objectives=[]
        for o in quest.objectives:
            copper,sellers=goods().get(o.entry,(0,())) if o.kind=='CollectItem' and quest.quest_id in journal else (0,())
            shop=(nearest_shop(sellers,state,current,db)
                  if copper and not any(s.kind=='vendor' for s in o.sources) and copper*o.count<=money else None)
            if shop is not None:
                from wotlkbuddy.questing.profile import Source
                o=replace(o,sources=(Source('vendor',shop.entry,shop.name),),hotspots=(shop.world_position,))
                vendors=[shop,*(v for v in vendors if v.entry!=shop.entry)]
                log(f'{quest.name}: {shop.name} sells item {o.entry} for {copper} copper; buying it there')
            objectives.append(o)
        quests.append(replace(quest,objectives=tuple(objectives)))
    return replace(profile,quests=tuple(quests),vendors=tuple(vendors))


def nearest_shop(sellers,state,current,db):
    from wotlkbuddy.questing.npc_catalog import realm_vendors
    key=getattr(getattr(state,'resources',None),'race_token',''),current.map_id,sellers,id(db)
    if key not in _SHOPS:
        _SHOPS.clear()
        _SHOPS[key]=[replace(v,world_position=spawn.position) for v in realm_vendors(key[0]) if v.entry in sellers
                     for spawn in db.find(v.entry,current.map_id,100)]
    return min(_SHOPS[key],key=lambda v:(v.world_position.distance_to(current.position),v.entry),default=None)


def thread_vendor(profile, objective):
    """The profile merchant that sells this CollectItem objective, or None.

    Any quest whose XML lists a <Vendor> under CollectFrom qualifies; the
    merchant must also appear in the profile's vendor list with a location.
    """
    if objective is None:
        return None
    spec=next((o for q in profile.quests if q.quest_id==objective.quest_id
               for o in q.objectives if o.kind=='CollectItem'
               and o.entry==objective.item_id),None)
    if spec is None:
        return None
    sellers={s.entry for s in spec.sources if s.kind=='vendor'}
    return next((v for v in profile.vendors if v.entry in sellers),None)


def item_row(state, quest_id, name):
    """The journal row for this item, bound by the client's item name."""
    quest=next((q for q in state.quests if q.quest_id==quest_id),None)
    if quest is None or not name:
        return None
    rows=[o for o in quest.objectives if o.kind.lower()=='item'
          and o.description.rpartition(':')[0].strip().casefold()==name.strip().casefold()]
    return rows[0] if len(rows)==1 else None


def open_purchase_window(state,*,driver,fresh):
    if state.merchant_open:
        return state
    if not state.dialog or state.dialog.kind=='none':
        driver.interact()
        for _ in range(10):
            state=fresh(state)
            if state.merchant_open or (state.dialog and state.dialog.kind!='none'):
                break
    if not state.merchant_open and state.dialog and state.dialog.kind=='gossip':
        choices=[o for o in state.gossip_services if o.kind.casefold() in ('vendor','merchant')]
        if len(choices)!=1 or not state.gossip_services_complete:
            raise LiveControlError('Quest vendor gossip service not verified')
        observed=fresh(state)
        if (not observed.dialog or observed.dialog.kind!='gossip' or
                not observed.gossip_services_complete or
                observed.gossip_services!=state.gossip_services):
            raise LiveControlError('Quest vendor gossip changed before interaction')
        driver.chat(f'/run SelectGossipOption({choices[0].index})')
        state=observed
        for _ in range(10):
            state=fresh(state)
            if state.merchant_open:
                break
    if not state.merchant_open:
        raise LiveControlError('Quest vendor merchant window not verified')
    return state


def buy_thread_at_vendor(*,capture,driver,log,vendor=None,quest_id=375,item_id=2320,
                         sleep=real_sleep,now=monotonic):
    """Buy what the journal still needs, one verified unit at a time."""
    from wotlkbuddy.questing.combat import objective_progress
    npc_id=getattr(vendor,'entry',2118)
    npc_name=getattr(vendor,'name','Abigail Shiel')
    state=capture()
    guid=state.player.guid
    merchant_guid=state.player.target_guid
    def guard(s):
        verify_merchant_state(s,guid=guid,merchant_guid=merchant_guid,
                              npc_name=npc_name,npc_id=npc_id,
                              driver=driver,transaction_started=True)
    def fresh(s):
        return _capture_fresh(capture,s,guard,sleep=sleep,now=now)
    guard(state)
    driver.chat(f'/wbttrack {item_id}')
    state=fresh(state)
    for _ in range(5):
        if state.tracked_item_id==item_id and state.tracked_item_name:
            break
        state=fresh(state)
    name=state.tracked_item_name if state.tracked_item_id==item_id else None
    row=item_row(state,quest_id,name)
    if row is None or row.done or state.resources.money_copper<=0:
        raise LiveControlError(f'Pending {name or item_id} objective and funds not verified')
    have,need=objective_progress(row.description)
    try:
        state=open_purchase_window(state,driver=driver,fresh=fresh)
        spent_total=0
        for _ in range(max(0,need-have)):
            state=fresh(state)
            row=item_row(state,quest_id,name)
            if row is None or row.done:
                break
            before=state.resources.money_copper
            count=state.tracked_item_count
            if not state.merchant_open or count is None or before<=0:
                raise LiveControlError('Quest purchase preconditions changed')
            log(f'Purchasing one {name} from verified {npc_name} '
                f'(journal {row.description}, purse {before}c)')
            driver.chat(f'/wbtbuythread {item_id} {npc_id} {before}')
            for _ in range(16):
                state=fresh(state)
                spent=before-state.resources.money_copper
                if state.tracked_item_count==count+1 and spent>0:
                    spent_total+=spent
                    log(f'{name} purchase confirmed: {spent}c')
                    break
            else:
                raise LiveControlError(f'{name} purchase not confirmed; no repeat purchase sent')
        row=item_row(state,quest_id,name)
        if row is None or not row.done:
            raise LiveControlError(f'{name} purchase not confirmed in the quest journal')
        log(f'{name}: journal {row.description}')
        return dict(quest_id=quest_id,item_id=item_id,npc_id=npc_id,copper=spent_total)
    finally:
        observed=capture()
        guard(observed)
        if observed.merchant_open:
            driver.chat('/click MerchantFrameCloseButton')
            wait_merchant_closed(observed,capture=capture,guard=guard,sleep=sleep,
                                 now=now,npc_name=npc_name,log=log)


def execute_thread_purchase(vendor,*,pid,cap,driver,nav,db,hud,set_native_status,log,
                            quest_id=375,item_id=2320,title='quest item'):
    hud.set(goal=f'{title}: buy from {vendor.name}',
            action=f'Navigating to {vendor.name}')
    set_native_status('vendor')
    from wotlkbuddy.questing.service_travel import visit_service_npc
    visit_service_npc(npc_name=vendor.name,npc_id=vendor.entry,pid=pid,capture=cap,
                      driver=driver,nav=nav,spawns=db,visit=visit_npc,
                      destination_hint=vendor.world_position,log=log)
    return buy_thread_at_vendor(capture=cap,driver=driver,log=log,vendor=vendor,
                                quest_id=quest_id,item_id=item_id)
