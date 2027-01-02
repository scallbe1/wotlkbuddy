"""Live class dispatch, separate from pure policy and shared engine services.

A registered static profile is not proof of implemented live class support.
"""
def live_class_runtime(token):
    if (token or '').upper() == 'MAGE':
        from wotlkbuddy.combat import mage_startup
        return mage_startup
    return None


def combat_tactics(state):
    runtime=live_class_runtime(getattr(getattr(state,'resources',None),'class_token',None))
    return runtime.tactics() if runtime is not None else None


def apply_tactics(state,*,reactive=False,**kwargs):
    """Class tactics for one beat; at critical health every fight uses the full escape ladder."""
    tactics=combat_tactics(state)
    if tactics is None:
        return state
    from wotlkbuddy.combat import survival
    from wotlkbuddy.combat.break_off import break_off
    driver=kwargs.get('driver')
    state=break_off(state,**kwargs)     # before anything that costs a global cooldown
    first=getattr(tactics,'before_beat',None)
    if first is not None:
        state=first(state,**kwargs)
    if survival.critical(state):
        survival.announce(state,driver,kwargs.get('log'))
        reactive=True
    else:
        survival.reset(driver)
    return (tactics.reactive_control_and_kite if reactive else tactics.frost_kite)(state,**kwargs)


def heals_without_potion(state,driver,log):
    """True when the class can heal itself safely right now with what is ready."""
    instead=getattr(combat_tactics(state),'bandage_instead',None)
    return bool(instead is not None and instead(state,driver,log))


def finish_exchange(state,**kwargs):
    from wotlkbuddy.combat.consumables import mark_potion_combat_end
    driver=kwargs.get('driver')
    if driver is not None:
        mark_potion_combat_end(state,driver)
        # A crowd-control cage cannot outlive the fight it was cast in. A
        # stale one made the next fight look like a caged pack, which held
        # Frost Nova and refused Polymorph against two fresh attackers.
        if (not getattr(state,'truncated',True) and not state.player.in_combat
                and getattr(driver,'linked_fight',None) is not None):
            driver.linked_fight=None
        if (not getattr(state,'truncated',True) and not state.player.in_combat
                and getattr(driver,'_seen_attackers',None)):
            driver._seen_attackers=None
        if not getattr(state,'truncated',True) and not state.player.in_combat:
            driver._reactive_said=None
    runtime=live_class_runtime(getattr(getattr(state,'resources',None),'class_token',None))
    return runtime.finish_exchange(state,**kwargs) if runtime is not None else state
