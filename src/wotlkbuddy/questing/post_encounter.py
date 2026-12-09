"""Post-combat recovery and prompt looting of verified encounter kills."""


def _resources_sustained(state):
    return (state.resources is not None and
            state.player.health / max(1, state.player.max_health) >= .70 and
            state.resources.mana / max(1, state.resources.max_mana) >= .45)


def finish_encounter(state, *, recover, defend, driver, log):
    """Loot verified kills before any resource rest; corpses despawn, mana refills.

    The nearby-corpse pass stays restricted to safe, sustained resources and
    cannot detour. The full drain walks to remembered corpses and runs before
    eating or drinking, because a corpse cannot wait out a 20-90 second rest
    while a drank bar can. Capture/identity checks still belong to the
    recovery and loot services.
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
                log('Combat cleared at low resources; looting before any rest')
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
