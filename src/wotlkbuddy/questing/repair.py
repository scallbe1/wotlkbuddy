"""Repair equipped gear before continued questing using verified merchant UI."""
from time import monotonic, sleep as real_sleep

from wotlkbuddy.navigation.lift_links import on_this_level
from wotlkbuddy.questing.merchant import (
    _capture_fresh, verify_merchant_state, wait_merchant_closed)
from wotlkbuddy.questing.quest_vendor import open_purchase_window
from wotlkbuddy.questing.npc_catalog import nearby_service_npcs
from wotlkbuddy.questing.service_travel import service_candidates, visit_service_npc
from wotlkbuddy.questing.npc_visit import visit_npc, NpcTargetUnavailable
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.activity_priority_hud import show_activity_priority


IN_TOWN_YARDS=200      # a repair vendor this near is part of being in town
WORN=90                # a death takes a tenth off every piece he wears


def trip_threshold(profile):
    """At or below this he goes to town for it: one or two deaths before a piece breaks."""
    return max(20,round(100*profile.min_durability))


def repair_at_merchant(*,npc_name,npc_id,capture,driver,log,
                       sleep=real_sleep,now=monotonic):
    """Send one bounded repair command; confirm durability and wallet change."""
    state=capture()
    guid,merchant_guid=state.player.guid,state.player.target_guid
    def guard(s):
        verify_merchant_state(s,guid=guid,merchant_guid=merchant_guid,
            npc_name=npc_name,npc_id=npc_id,driver=driver,transaction_started=True)
    def fresh(s):
        return _capture_fresh(capture,s,guard,sleep=sleep,now=now)
    guard(state)
    if not guid:
        raise LiveControlError('Missing player identity before repair')
    try:
        state=open_purchase_window(state,driver=driver,fresh=fresh)
        state=fresh(state)
        before=state.resources.durability_percent
        cash=state.resources.money_copper
        if before==100:
            return dict(status='already_repaired',before=100,after=100,copper=0,npc_id=npc_id)
        if not state.merchant_open or not 0<=before<100 or cash<=0:
            return dict(status='deferred',reason='repair readiness or funds unavailable')
        budget=min(cash,1000000)
        driver.chat(f'/wbtrepair {npc_id} {budget}')
        for _ in range(16):
            state=fresh(state)
            after=state.resources.durability_percent
            spent=cash-state.resources.money_copper
            if after==100 and 0<spent<=budget:
                log(f'Equipment repair confirmed: {before}% -> 100%, {spent}c at {npc_name}')
                return dict(status='repaired',before=before,after=after,copper=spent,npc_id=npc_id)
        if (state.resources.durability_percent==before and
                state.resources.money_copper==cash):
            return dict(status='deferred',reason='no repair observed; merchant quote or funds may be insufficient')
        raise LiveControlError('Repair transaction changed state without full confirmation; no repeat sent')
    finally:
        observed=capture()
        guard(observed)
        if observed.merchant_open:
            driver.chat('/click MerchantFrameCloseButton')
            wait_merchant_closed(observed,capture=capture,guard=guard,sleep=sleep,
                                 now=now,npc_name=npc_name,log=log)


def note_durability(state,memory,profile,log):
    """Say how worn he is whenever that changed."""
    durability=state.resources.durability_percent
    said=('said',state.player.guid)
    if memory is None or memory.get(said)==durability:
        return
    memory[said]=durability
    if durability<0:
        log('Equipment durability: the addon does not report it; repairs cannot be planned')
    elif durability<100:
        log(f'Equipment durability: the most worn piece is at {durability}%'
            +(' and gives nothing until it is repaired' if durability==0 else '')
            +f'; repaired in the next town he passes, or by a trip there from {trip_threshold(profile)}% down')


def maintain_equipment(*,profile,profiles_root,location,cap,driver,pid,nav,db,
                       hud,set_native_status,log,memory=None,now=monotonic):
    """Repair whenever he is in town, and go to town for it before a piece breaks.

    Live 20261225-203901: repairs waited for the quest in hand and only looked
    40 yards around. He passed Tarren Mill twice, 170 yards from its smith, and
    died until a piece broke and 180 mana was gone with it.
    """
    state,current=location()
    if state.resources is None:
        raise LiveControlError('Resource telemetry unavailable before equipment maintenance')
    durability=state.resources.durability_percent
    note_durability(state,memory,profile,log)
    if durability<0 or durability>WORN or state.player.dead or state.player.in_combat:
        return None
    if (state.truncated or not state.player.guid or driver.emergency_stop_requested() or
            not driver.wow_is_foreground()):
        raise LiveControlError('Unsafe state before equipment repair')
    key=(state.player.guid,state.resources.money_copper,durability)
    if memory is not None and memory.get(key,0)>now():
        return None
    if state.resources.money_copper<=0:
        return deferred_repair('no copper available for repairs',log)
    options=service_candidates(profile=profile,profiles_root=profiles_root,
        spawns=db,origin=current.position,map_id=current.map_id,role='repair',catalog=nearby_service_npcs)
    if durability>trip_threshold(profile):
        # Live 20261229-013356: back to life under Freewind Post, and up the lift to its smith at 80%.
        options=tuple(npc for npc in options if npc.position.distance_to(current.position)<=IN_TOWN_YARDS
                      and on_this_level(npc.position,current.position))
        if not options:
            return None
    reason='no verified repair vendor within 1800 yards'
    for npc in options[:3]:
        set_native_status('vendor')
        show_activity_priority(driver,'repair',detail=f'{npc.name}, durability {durability}%')
        hud.set(goal='Repair damaged equipment',action=f'Navigating to {npc.name}')
        log(f'Equipment durability {durability}%: visiting repair vendor {npc.name} ({npc.entry})')
        try:
            visit_service_npc(npc_name=npc.name,npc_id=npc.entry,pid=pid,capture=cap,
                driver=driver,nav=nav,spawns=db,visit=visit_npc,destination_hint=npc.position,log=log)
        except (NpcTargetUnavailable,EncounterRouteUnavailable) as exc:
            observed=cap()
            if (observed.truncated or observed.player.guid!=state.player.guid or
                    observed.player.dead or observed.player.in_combat or
                    observed.merchant_open or (observed.dialog and observed.dialog.kind!='none')
                    or driver.emergency_stop_requested() or not driver.wow_is_foreground()):
                raise
            reason=str(exc)
            continue
        result=repair_at_merchant(npc_name=npc.name,npc_id=npc.entry,capture=cap,
                                  driver=driver,log=log)
        if result['status']!='deferred':
            return result
        reason=result['reason']
        break  # do not retry an unconfirmed transaction at a different vendor
    if memory is not None:
        memory[key]=now()+300
    return deferred_repair(reason,log)


def deferred_repair(reason,log):
    log(f'Equipment repair deferred: {reason}; retry when funds change or after five minutes')
    return dict(status='deferred',reason=reason)
