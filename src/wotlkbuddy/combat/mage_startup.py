"""Mage-specific pre-quest readiness and travel resource preparation."""
from wotlkbuddy.combat.mage_profile import MAGE

def prepare_travel_resources(*,cap,driver,log):
    """Revisit deferred learned buffs after drinking, before leaving."""
    from wotlkbuddy.combat.mage_supplies import maintain_mage_supplies
    from wotlkbuddy.combat.mage_buffs import maintain_travel_buffs
    state=maintain_mage_supplies(capture=cap,driver=driver,log=log)
    for attempt in range(2):
        if state.player.in_combat:
            return driver.on_aggro(state)
        state=maintain_travel_buffs(state=state,capture=cap,driver=driver,log=log)
        if state.player.in_combat:
            return driver.on_aggro(state)
        if state.resources.mana/max(1,state.resources.max_mana)<.90:
            log('Restoring mana after buff maintenance before travel')
            state=maintain_mage_supplies(capture=cap,driver=driver,log=log,
                health_goal=.90,mana_goal=.95,restock=False)
        buffs=state.mage_buffs
        missing=buffs and any(getattr(buffs,r.known_field) and not getattr(buffs,r.active_field)
                              for r in MAGE.buffs)
        if not missing or state.resources.mana/max(1,state.resources.max_mana)<.45:
            break
        if attempt==0:
            log('Rechecking deferred learned buffs after mana recovery')
    from wotlkbuddy.questing.first_aid import craft_at_safe_stop
    return craft_at_safe_stop(state, capture=cap, driver=driver, log=log)


def prepare_character(*,cap,driver,log):
    from wotlkbuddy.combat.character import progress_dps_talents
    from wotlkbuddy.combat.mage_hotbar import reconcile_mage_hotbar
    from wotlkbuddy.questing.activity_priority_hud import activity_priority
    points=getattr(getattr(cap(),'resources',None),'unspent_talent_points',0)
    if type(points) is int and points>0:
        with activity_priority(driver,'talents',detail=f'{points} unspent'):
            progress_dps_talents(capture=cap,driver=driver,log=log,max_points=1)
    else:
        progress_dps_talents(capture=cap,driver=driver,log=log,max_points=1)
    reconcile_mage_hotbar(capture=cap,driver=driver,log=log)
    return cap()


def needs_resource_recovery(state):
    return (state.player.health/max(1,state.player.max_health)<.70 or
            state.resources.mana/max(1,state.resources.max_mana)<.45)


def tactics():
    from wotlkbuddy.combat import mage_tactics
    return mage_tactics


def supplies():
    from wotlkbuddy.combat import mage_supplies
    return mage_supplies


def finish_exchange(state,**kwargs):
    from wotlkbuddy.combat.mage_control_rest import finish_defensive_exchange
    return finish_defensive_exchange(state,**kwargs)
