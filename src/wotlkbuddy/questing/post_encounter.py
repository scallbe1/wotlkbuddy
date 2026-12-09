"""Post-combat recovery and prompt looting of verified encounter kills."""


def _resources_sustained(state):
    return (state.resources is not None and
            state.player.health / max(1, state.player.max_health) >= .70 and
            state.resources.mana / max(1, state.resources.max_mana) >= .45)


def finish_encounter(state, *, recover, defend, driver, log):
    """Loot what is safe now, recover, then loot what had to wait.

    Corpses underfoot are always looted first. The drain walks to remembered
    corpses before resting only when the walk is safe (encounter_loot's
    loot_walk_risk: health/mana floors and no living hostile near the path);
    anything deferred is drained again after the rest if it is still there.
    Capture/identity checks still belong to the recovery and loot services.
    """
    drain = getattr(driver, 'drain_encounter_loot', None)
    can_drain = callable(drain) and not getattr(driver, 'looting_encounter', False)
    immediate = getattr(driver, 'loot_nearby_corpses', None)

    def safe(current):
        return (not current.truncated and not current.player.dead and
                not current.player.in_combat)

    if can_drain and safe(state):
        if callable(immediate) and _resources_sustained(state):
            log('Combat cleared; collecting nearby corpses before resource rest')
            state = immediate(state)
            if state.player.in_combat:
                state = defend(state)
        if safe(state):
            if not (callable(immediate) and _resources_sustained(state)):
                log('Combat cleared at low resources; looting only what is safe before resting')
            state = drain(state)
            if state.player.in_combat:
                state = defend(state)
    state = recover(state)
    if can_drain and not state.player.in_combat:
        state = drain(state)
        if state.player.in_combat:
            state = defend(state)
        state = recover(state)
    service = getattr(driver, 'service_bag_pressure', None)
    if (callable(service) and getattr(driver,'vendor_trip_active',False) is not True
            and getattr(driver, 'loot_no_space', 0) > 0
            and not getattr(driver, 'looting_encounter', False)
            and not state.player.dead and not state.player.in_combat):
        state = service(state)
    return state
