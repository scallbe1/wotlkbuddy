"""Prepare a verified character and its live interaction callbacks for a quest phase."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from wotlkbuddy.questing.interaction import KeyboardQuestInput
from wotlkbuddy.questing.activity_priority_hud import show_activity_priority
from wotlkbuddy.live.codec import ClientTelemetry
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_position import WorldPosition, verified_live_position


@dataclass
class PhaseStartup:
    first: ClientTelemetry
    driver: KeyboardQuestInput
    pid: int
    world: WorldPosition
    needs_recovery: bool


# Compatibility for callers of the previous Mage-only startup helper.
from wotlkbuddy.combat.mage_startup import prepare_travel_resources  # noqa: F401 - re-exported
from wotlkbuddy.combat.class_runtime import live_class_runtime
from wotlkbuddy.live.faction_catalog import faction_of


def prepare_phase(args, *, cap: Callable[[], ClientTelemetry], log: Callable[[str], None]) -> PhaseStartup:
    """Initialize the driver and verify readiness, preserving startup order."""
    first = cap()
    runtime=live_class_runtime(getattr(first.resources,'class_token',None))
    if (not first.truncated and first.resources is not None and
            runtime is not None and
            faction_of(first.resources.race_token) is not None):
        from wotlkbuddy.questing.session_supervisor import bind_session_owner
        bind_session_owner(getattr(args,'_session_identity',None),first)
    if (first.truncated or first.player.dead or
            first.resources is None or
            runtime is None or
            faction_of(first.resources.race_token) is None):
        raise LiveControlError('Only a verified living Mage of a known race is supported')
    driver = KeyboardQuestInput(interact_key=args.interact_key)
    driver.native_hud_enabled = not args.no_hud
    if getattr(getattr(first,'taxi',None),'riding',False):
        from wotlkbuddy.questing.taxi_execution import await_grounded
        first=await_grounded(first,capture=cap,driver=driver,owner=first.player.guid,log=log)
    from wotlkbuddy.questing.hunt_terrain import attach_hunt_memory
    attach_hunt_memory(driver,first.player.guid,getattr(args,'_hunt_memory',None))
    # Shared hearth bind record: survives phase switches for this character.
    hearth_memory = getattr(args, '_hearth_memory', None)
    if hearth_memory is not None:
        hearth_memory.setdefault('bind_entry', None)
        hearth_memory.setdefault('bind_map', None)
        setattr(driver, 'hearth_memory', hearth_memory)
    from wotlkbuddy.questing.defense import defend_against_aggro
    from time import monotonic
    def resolve_aggro(snapshot):
        from wotlkbuddy.questing.post_encounter import finish_encounter
        supplies=runtime.supplies()
        def defend(current):
            from wotlkbuddy.combat.encounter_reserve import record_completed
            from wotlkbuddy.live.resume_pace import fight_over_if_clear
            observed=set()
            engaged=getattr(driver,'engaged_target_guid',None)
            if engaged:
                observed.add(engaged)
            driver._encounter_attackers=observed
            try:
                result=defend_against_aggro(initial=current,capture=cap,driver=driver,log=log)
                record_completed(driver,current,result,observed,log)
                return fight_over_if_clear(result)
            finally:
                driver._encounter_attackers=None
        started=monotonic()
        state = defend(snapshot)
        # A fight resolved inside 15 s with nothing hostile left in range is a
        # quick single kill: skip the water sit, mana refills while travelling.
        quick_clear=(monotonic()-started)<=15.0 and not state.player.in_combat
        if state.player.level>snapshot.player.level:
            log(f'Level gained in combat: {snapshot.player.level} -> {state.player.level}; trainer priority will be refreshed on next phase')
        def recover(current):
            still_clear=quick_clear
            if still_clear:
                probe=cap()
                if not (probe.truncated or probe.player.in_combat or
                        probe.player.guid!=state.player.guid):
                    still_clear=supplies._no_hostile_threat(probe)
            return supplies.recover_after_encounter(initial=current,capture=cap,driver=driver,
                defend=defend, log=log, quick_clear=still_clear)
        return finish_encounter(state, recover=recover, defend=defend, driver=driver, log=log)
    driver.on_aggro = resolve_aggro
    from wotlkbuddy.live.world_position import verified_target_position
    from wotlkbuddy.questing.ranged_pull import face_target_in_place
    pid, world = verified_live_position(first, pid=args.pid)
    from wotlkbuddy.questing.session_checkpoint import checkpoint_phase_start
    checkpoint_phase_start(args,first,world,log)
    driver.face_combat_target = lambda state: face_target_in_place(
        state, capture=cap, driver=driver,
        player_position=lambda s: verified_live_position(s, pid=pid)[1],
        target_position=lambda s: verified_target_position(s, pid=pid), log=log)
    from wotlkbuddy.questing.combat_awareness import bind_combat_awareness, settle_with_clearance, validate_linked_memory
    validate_linked_memory(driver,first,world.map_id)
    bind_combat_awareness(driver,pid=pid,cap=cap,log=log)
    from wotlkbuddy.questing.realm_patrols import bind_realm_patrols
    bind_realm_patrols(driver,getattr(args,'spawns_db',None),log)
    if first.player.in_combat:
        first = settle_with_clearance(args,driver,world.map_id,driver.on_aggro,first)  # so he can back away
    if first.player.in_combat:
        raise LiveControlError('Aggro unresolved before starting quest phase')
    # Refresh learned spells and verified empty bound bar slots before quest actions.
    show_activity_priority(driver, 'preparation')
    first=prepare_character_if_changed(args,first,runtime,cap=cap,driver=driver,log=log)
    from wotlkbuddy.questing.rejected_encounters import refresh_encounter_capabilities
    refresh_encounter_capabilities(driver,first)
    if args.only in ('all', 'objectives', 'collect', 'continuous'):
        from wotlkbuddy.combat.runtime import require_verified_combat_key
        require_verified_combat_key(first)
        log('Combat ready: verified damage action key')
    pid, world = verified_live_position(first, pid=pid)
    from wotlkbuddy.questing.threat_scan import runs_past, scan_and_clear_hostiles, scan_with_tactical_status
    from wotlkbuddy.questing.encounter import survey_pull
    from wotlkbuddy.live.world_position import fast_travel_observation
    from wotlkbuddy.questing.vendor_egress import remember_travel_observer
    from wotlkbuddy.questing.elite_avoidance import observe_dangerous_patrols
    driver.fast_travel_observe=remember_travel_observer(driver,lambda state,radius:fast_travel_observation(
        state,pid=pid,radius=radius,patrol_observer=lambda where,mobs:
        observe_dangerous_patrols(driver,state,where,mobs),
        walk_past=lambda mob,yards:runs_past(state.player,mob,yards,getattr(driver,'active_quest_entries',()))))
    from wotlkbuddy.questing.isolation import gated_assess
    driver.assess_pull = gated_assess(survey_pull,driver=driver,capture=cap,log=log,
        player_position=lambda s: verified_live_position(s,pid=pid)[1],
        target_position=lambda s: verified_target_position(s,pid=pid))
    driver.scan_hostiles = lambda snapshot, where, ahead: scan_with_tactical_status(driver,lambda:scan_and_clear_hostiles(
        initial=snapshot, player_position=where, path_ahead=ahead,
        capture=cap, driver=driver,
        target_position=lambda s: verified_target_position(s, pid=pid),
        log=log, detection_yards=args.scan_yards,corridor_yards=18.,
        direct_path_clear=getattr(driver, 'direct_path_clear', None)))
    needs_recovery=(getattr(first,'swimming',None) is True or runtime.needs_resource_recovery(first))
    if not needs_recovery or args.only not in ('all','quests','train','vendor','objectives','collect','objects','turnin'):
        first=runtime.prepare_travel_resources(cap=cap,driver=driver,log=log)
    show_activity_priority(driver, 'clear')
    from wotlkbuddy.live.console_log import set_run_log_identity
    if first.player.name:
        set_run_log_identity(first.player.name,
            (first.resources.class_token if first.resources else '') or 'class',
            first.player.level)
    return PhaseStartup(first, driver, pid, world, needs_recovery)


def character_setup_signature(state):
    """Only stable spell bindings and level, never cooldown or current mana."""
    return (state.player.guid,state.player.level,
            tuple(sorted((s.spell_id,s.key,s.name) for s in state.action_spells)))


def prepare_character_if_changed(args,state,runtime,*,cap,driver,log):
    """Reinspect the spellbook only when the character or bindings change."""
    identity=getattr(args,'_session_identity',None)
    signature=character_setup_signature(state)
    saved=identity.get('character_setup') if isinstance(identity,dict) else None
    if signature[2] and saved is not None and saved[0]==signature:
        driver.missing_essential_spells=set(saved[1])
        driver.missing_frost_spells=set(saved[2])
        return state
    state=runtime.prepare_character(cap=cap,driver=driver,log=log)
    from wotlkbuddy.questing.knowledge_audit import startup_audit
    startup_audit(state,log=log)
    if isinstance(identity,dict) and not state.truncated and not state.player.dead:
        identity['character_setup']=(character_setup_signature(state),
            tuple(getattr(driver,'missing_essential_spells',())),
            tuple(getattr(driver,'missing_frost_spells',())))
    return state
