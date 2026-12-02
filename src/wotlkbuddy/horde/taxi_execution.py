"""Guarded flight booking and observation; no keyboard movement while riding."""
from time import monotonic,sleep as real_sleep

from wotlkbuddy.live.control import LiveControlError


def guard(state,owner,driver):
    if (state.truncated or state.player.guid!=owner or state.player.dead
            or state.player.in_combat or driver.emergency_stop_requested()
            or not driver.wow_is_foreground()):
        raise LiveControlError('Unsafe identity, combat or focus during taxi travel')
    if getattr(state,'taxi',None) is None:
        raise LiveControlError('Live taxi telemetry missing; reinstall addon')


def verified_offer(state,source,destination,*,reserve=0):
    view=getattr(state,'taxi',None)
    if view is None or not view.complete or view.riding or source.name==destination.name:
        return None
    current=[r for r in view.rows if r.kind=='CURRENT']
    matches=[r for r in view.rows if r.name==destination.name]
    if len(current)!=1 or current[0].name!=source.name or len(matches)!=1:
        return None
    row=matches[0]
    cash=getattr(state.resources,'money_copper',None)
    if (row.kind!='REACHABLE' or not 1<=row.index<=256 or row.cost<=0
            or cash is None or row.cost>cash-reserve):
        return None
    return row


def await_grounded(state,*,capture,driver,owner,log,timeout=900,now=monotonic,sleep=real_sleep):
    """Observe only while riding, including after a restarted quest phase."""
    deadline=now()+timeout
    guard(state,owner,driver)
    if state.taxi.riding:
        log('Taxi travel active; suppressing all movement and interaction')
    while state.taxi.riding:
        if now()>=deadline:
            raise LiveControlError('Taxi observation time budget exhausted; flight still active')
        sleep(.5)
        state=capture()
        guard(state,owner,driver)
    return state


def book_and_ride(*,source,destination,expected_guid,capture,driver,world_position,
                  log,reserve=0,timeout=900,now=monotonic,sleep=real_sleep):
    """Requires an already verified flightmaster visit and exact live map offer.

    The caller must correlate the source NPC with the taxi node. A failed or
    ambiguous purchase is never retried automatically.
    """
    state=capture()
    guard(state,expected_guid,driver)
    _,where=world_position(state)
    if (where.map_id!=source.map_id or destination.map_id!=source.map_id
            or where.position.distance_to(source.position)>60):
        raise LiveControlError('Taxi source world position not verified')
    row=verified_offer(state,source,destination,reserve=reserve)
    if row is None:
        raise LiveControlError('Exact affordable taxi offer not verified')
    fresh=capture()
    guard(fresh,expected_guid,driver)
    if fresh.sequence==state.sequence or verified_offer(fresh,source,destination,reserve=reserve)!=row:
        raise LiveControlError('Taxi offer changed before booking')
    log(f'Taxi booking: {source.name} to {destination.name}, live fare {row.cost}c')
    driver.chat(f'/run TakeTaxiNode({row.index})')
    deadline=now()+12
    while now()<deadline:
        sleep(.25)
        state=capture()
        guard(state,expected_guid,driver)
        if state.taxi.riding:
            break
    else:
        raise LiveControlError('Taxi boarding not verified; no repeat purchase sent')
    state=await_grounded(state,capture=capture,driver=driver,owner=expected_guid,
                          log=log,timeout=timeout,now=now,sleep=sleep)
    _,where=world_position(state)
    if where.map_id!=destination.map_id or where.position.distance_to(destination.position)>80:
        raise LiveControlError('Taxi ended but destination landing not verified')
    log(f'Taxi landing verified at {destination.name}; original destination may resume')
    return state,where
