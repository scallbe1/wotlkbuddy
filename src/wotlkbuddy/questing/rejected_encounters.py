"""Session-persistent, map-scoped advisory memory of rejected linked pulls."""
from time import monotonic

REJECTION_TTL=300.
RELOCATION_YARDS=15.
MAX_RECORDS=256


def remember_rejection(driver,where,plan,stamp):
    # A low-resource failure or absent assessment is not lasting evidence
    # of an unsafe encounter. Restrict to observed rejected multi-pulls.
    if plan.allowed or len(plan.enemies)<2 or getattr(where,'map_id',None) is None:
        return
    from wotlkbuddy.questing.hunt_routes import transient_pull_interruption
    if ('health or mana too low' in plan.reason.lower() or transient_pull_interruption(plan.reason)
            or plan.reason=='prefer isolated enemy; nearby linked group'):
        return
    memo=getattr(driver,'rejected_encounters',None)
    if not isinstance(memo,dict):
        memo={}
        driver.rejected_encounters=memo
    for key,(_,expires) in list(memo.items()):
        if stamp>=expires:
            memo.pop(key,None)
    for mob in plan.enemies:
        if mob.guid:
            memo[(where.map_id,mob.guid)]=(mob.position,stamp+REJECTION_TTL)
    while len(memo)>MAX_RECORDS:
        memo.pop(min(memo,key=lambda k:memo[k][1]))


def recent_rejection(driver,where,mob,*,now=monotonic):
    """Deprioritize only; never permanently exclude a required quest target."""
    memo=getattr(driver,'rejected_encounters',None)
    if not isinstance(memo,dict):
        return False
    key=(getattr(where,'map_id',None),mob.guid)
    record=memo.get(key)
    if record is None:
        return False
    position,expires=record
    if now()>=expires or position.distance_to(mob.position)>RELOCATION_YARDS:
        memo.pop(key,None)
        return False
    return True


def rejected_route_hazards(driver,map_id,*,now=monotonic):
    """Map-scoped, unexpired observed positions for conservative entrance checks."""
    memo=getattr(driver,'rejected_encounters',None)
    if not isinstance(memo,dict):
        return ()
    stamp=now()
    return tuple(pos for (mid,_),(pos,expires) in memo.items()
                 if mid==map_id and stamp<expires)


def refresh_encounter_capabilities(driver,state):
    """Discard stale rejection estimates on level or verified ability changes."""
    from wotlkbuddy.questing.encounter_readiness import capability_signature
    memo=getattr(driver,'encounter_capabilities',None)
    if not isinstance(memo,dict):
        return
    current=(state.player.level,capability_signature(state))
    if memo.get('signature')!=current:
        if 'signature' in memo:
            getattr(driver,'rejected_encounters',{}).clear()
            getattr(driver,'dangerous_hunt_positions',[]).clear()
        memo['signature']=current
