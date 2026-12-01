"""Prepare a verified character and its live interaction callbacks for a quest phase."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from wotlkbuddy.horde.interaction import KeyboardQuestInput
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


def prepare_travel_resources(*,cap,driver,log):
    """Revisit deferred learned buffs after drinking, before leaving."""
    from wotlkbuddy.horde.sustain import maintain_mage_supplies
    from wotlkbuddy.horde.recovery_rest import maintain_travel_buffs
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
        missing=buffs and ((buffs.knows_intellect and not buffs.intellect_active)
                           or (buffs.knows_frost_armor and not buffs.armor_active))
        if not missing or state.resources.mana/max(1,state.resources.max_mana)<.45:
            break
        if attempt==0:
            log('Rechecking deferred learned buffs after mana recovery')
    from wotlkbuddy.horde.first_aid import craft_at_safe_stop
    return craft_at_safe_stop(state, capture=cap, driver=driver, log=log)


def prepare_phase(args, *, cap: Callable[[], ClientTelemetry], log: Callable[[str], None]) -> PhaseStartup:
    """Initialize the driver and verify readiness, preserving startup order."""
    first = cap()
    if (not first.truncated and first.resources is not None and
            first.resources.class_token.upper()=='MAGE' and
            first.resources.race_token.lower() in ('scourge','undead')):
        from wotlkbuddy.horde.session_supervisor import bind_session_owner
        bind_session_owner(getattr(args,'_session_identity',None),first)
    if (first.truncated or first.player.dead or
            first.resources is None or
            first.resources.class_token.upper() != 'MAGE' or
            first.resources.race_token.lower() not in ('scourge', 'undead')):
        raise LiveControlError('Only a verified living Undead Mage is supported')
    driver = KeyboardQuestInput(interact_key=args.interact_key)
    driver.native_hud_enabled = not args.no_hud
    from wotlkbuddy.horde.hunt_terrain import attach_hunt_memory
    attach_hunt_memory(driver,first.player.guid,getattr(args,'_hunt_memory',None))
    # Shared hearth bind record: survives phase switches for this character.
    hearth_memory = getattr(args, '_hearth_memory', None)
    if hearth_memory is not None:
        hearth_memory.setdefault('bind_entry', None)
        hearth_memory.setdefault('bind_map', None)
        setattr(driver, 'hearth_memory', hearth_memory)
    from wotlkbuddy.horde.defense import defend_against_aggro
    from time import monotonic
    def resolve_aggro(snapshot):
        from wotlkbuddy.horde.post_encounter import finish_encounter
        from wotlkbuddy.horde.sustain import recover_after_encounter
        def defend(current):
            return defend_against_aggro(initial=current, capture=cap, driver=driver, log=log)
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
                    from wotlkbuddy.horde.sustain import _no_hostile_threat
                    still_clear=_no_hostile_threat(probe)
            return recover_after_encounter(initial=current,capture=cap,driver=driver,
                defend=defend, log=log, quick_clear=still_clear)
        return finish_encounter(state, recover=recover, defend=defend, driver=driver, log=log)
    driver.on_aggro = resolve_aggro
    # Configure facing before startup defense, not only after hotbar setup.
    from wotlkbuddy.live.world_position import verified_target_position
    from wotlkbuddy.horde.ranged_pull import face_target_in_place
    pid, world = verified_live_position(first, pid=args.pid)
    from wotlkbuddy.horde.session_checkpoint import checkpoint_phase_start
    checkpoint_phase_start(args,first,world,log)
    driver.face_combat_target = lambda state: face_target_in_place(
        state, capture=cap, driver=driver,
        player_position=lambda s: verified_live_position(s, pid=pid)[1],
        target_position=lambda s: verified_target_position(s, pid=pid), log=log)
    from wotlkbuddy.horde.combat_awareness import bind_combat_awareness, validate_linked_memory
    validate_linked_memory(driver,first,world.map_id)
    bind_combat_awareness(driver,pid=pid,cap=cap,log=log)
    if first.player.in_combat:
        first = driver.on_aggro(first)
    if first.player.in_combat:
        raise LiveControlError('Aggro unresolved before starting quest phase')
    # CopilotBuddy-style character management runs before quest actions:
    # refresh learned spells and populate only verified empty bound bar slots.
    from wotlkbuddy.combat.character import progress_dps_talents
    from wotlkbuddy.combat.mage_hotbar import reconcile_mage_hotbar
    progress_dps_talents(capture=cap, driver=driver, log=log, max_points=1)
    reconcile_mage_hotbar(capture=cap,driver=driver,log=log)
    first = cap()
    from wotlkbuddy.horde.knowledge_audit import startup_audit
    startup_audit(first, log=log)
    from wotlkbuddy.horde.rejected_encounters import refresh_encounter_capabilities
    refresh_encounter_capabilities(driver,first)
    if args.only in ('all', 'objectives', 'collect', 'continuous'):
        from wotlkbuddy.combat.runtime import require_verified_combat_key
        require_verified_combat_key(first)
        log('Combat ready: verified damage action key')
    pid, world = verified_live_position(first, pid=pid)
    from wotlkbuddy.horde.threat_scan import scan_and_clear_hostiles, scan_with_tactical_status
    from wotlkbuddy.horde.encounter import survey_pull
    from wotlkbuddy.live.world_position import fast_travel_observation
    from wotlkbuddy.horde.vendor_egress import remember_travel_observer
    driver.fast_travel_observe=remember_travel_observer(driver,lambda state,radius:fast_travel_observation(state,pid=pid,radius=radius))
    driver.assess_pull = lambda snapshot, entries=(): survey_pull(
        initial=snapshot,capture=cap,driver=driver,
        player_position=lambda s: verified_live_position(s,pid=pid)[1],
        target_position=lambda s: verified_target_position(s,pid=pid),
        quest_entries=entries,log=log)
    driver.scan_hostiles = lambda snapshot, where, ahead: scan_with_tactical_status(driver,lambda:scan_and_clear_hostiles(
        initial=snapshot, player_position=where, path_ahead=ahead,
        capture=cap, driver=driver,
        target_position=lambda s: verified_target_position(s, pid=pid),
        log=log, detection_yards=args.scan_yards,corridor_yards=18.,
        direct_path_clear=getattr(driver, 'direct_path_clear', None)))
    needs_recovery = (first.player.health/max(1,first.player.max_health)<.70 or
                      first.resources.mana/max(1,first.resources.max_mana)<.45)
    if not needs_recovery or args.only not in ('all','quests','train','vendor','objectives','collect','objects','turnin'):
        first=prepare_travel_resources(cap=cap,driver=driver,log=log)
    from wotlkbuddy.live.console_log import set_run_log_identity
    if first.player.name:
        set_run_log_identity(first.player.name,
            (first.resources.class_token if first.resources else '') or 'class',
            first.player.level)
    return PhaseStartup(first, driver, pid, world, needs_recovery)
