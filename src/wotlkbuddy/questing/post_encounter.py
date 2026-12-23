"""Post-combat recovery and prompt looting of verified encounter kills."""


def _resources_sustained(state):
    return (state.resources is not None and
            state.player.health / max(1, state.player.max_health) >= .70 and
            state.resources.mana / max(1, state.resources.max_mana) >= .45)


def corpses_pending(driver):
    """Remembered corpses still to loot (a driver that does not say: assume some)."""
    corpses = getattr(driver, 'defeated_corpses', None)
    if not isinstance(corpses, dict):
        return True
    done = getattr(driver, 'finished_corpses', None) or set()
    return any(guid not in done for guid in corpses)


def finish_encounter(state, *, recover, defend, driver, log):
    """Loot what is safe now, recover, then loot what had to wait.

    Corpses underfoot are always looted first. The drain walks to remembered
    corpses before resting only when the walk is safe (encounter_loot's
    loot_walk_risk: health/mana floors and no living hostile near the path);
    anything deferred is drained again after the rest if it is still there.
    Capture/identity checks still belong to the recovery and loot services.
    """
    from wotlkbuddy.live.resume_pace import timed
    drain = getattr(driver, 'drain_encounter_loot', None)
    can_drain = callable(drain) and not getattr(driver, 'looting_encounter', False)
    immediate = getattr(driver, 'loot_nearby_corpses', None)
    drain = timed('corpse check', drain) if callable(drain) else drain
    immediate = timed('looting', immediate) if callable(immediate) else immediate
    recover = timed('rest check', recover)
    if getattr(driver, 'rests_for_himself', False):
        recover = lambda current: current   # recorded_clear picks the place and the time to eat

    def safe(current):
        return (not current.truncated and not current.player.dead and
                not current.player.in_combat)

    if can_drain and safe(state):
        if callable(immediate) and _resources_sustained(state):
            log('Combat cleared; collecting nearby corpses before resource rest')
            state = immediate(state)
            if state.player.in_combat:
                state = defend(state)
        if safe(state) and corpses_pending(driver):
            if not (callable(immediate) and _resources_sustained(state)):
                log('Combat cleared at low resources; looting only what is safe before resting')
            state = drain(state)
            if state.player.in_combat:
                state = defend(state)
    state = recover(state)
    # Again only for corpses that had to wait: after a quick kill with all
    # corpses looted, the second corpse check and rest check found nothing
    # and cost about a second (live 20261220-223658).
    if can_drain and not state.player.in_combat and corpses_pending(driver):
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
