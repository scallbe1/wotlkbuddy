"""Application service for live encounter and corpse recovery."""
from __future__ import annotations

import argparse
from wotlkbuddy.live.console_log import log_console
from wotlkbuddy.questing.activity_priority_hud import priority_text


LOOT_MIN_HEALTH=.25


def loot_after_settled_aggro(state,*,cap,driver,pid,log,args=None):
    """Loot the fight's corpses before another phase can change targets.

    With the navigation worker available he walks to them as after any other
    fight. Without it only corpses in reach are looted: live 20261221-010933
    left a Bloodsnout Worg 7.6 yards away and another kill unlooted, 'no
    navigation available', because this path never had a mesh.
    """
    from wotlkbuddy.questing.session_inventory import bind_encounter_loot
    from wotlkbuddy.live.world_position import verified_live_position
    from wotlkbuddy.questing.combat_awareness import with_navigation
    # Corpses in reach need no mana and no walk. Below 70% health or 45%
    # mana they were left for 'the next phase', which rested and walked on
    # (live 20261220-211022: no loot after four fights in a row).
    if (state.player.dead or state.player.in_combat or state.resources is None
            or state.player.health<LOOT_MIN_HEALTH*state.player.max_health):
        return state
    def location():
        snap=cap()
        _,where=verified_live_position(snap,pid=pid)
        return snap,where

    def loot(nav):
        bind_encounter_loot(cap=cap,location=location,driver=driver,nav=nav,pid=pid,log=log)
        log('Aggro recovery cleared; collecting '+('the fight\'s corpses' if nav is not None
                                                  else 'corpses in reach (no navigation)')
            +' before refreshing quest phase')
        return driver.loot_nearby_corpses(state)
    return with_navigation(args,loot)


def settle_live_encounter(args,first,cap):
    """Resume verified combat with the same character's learned control."""
    from wotlkbuddy.questing.interaction import KeyboardQuestInput
    from wotlkbuddy.live.world_position import verified_live_position, verified_target_position
    from wotlkbuddy.questing.ranged_pull import face_target_in_place
    from wotlkbuddy.questing.defense import defend_against_aggro
    from wotlkbuddy.questing.aggro_recovery import settle_aggro
    # The phase may have stopped before the final incoming hit. Keep
    # supervising a verified live encounter instead of exiting to shell.
    recovery_driver=KeyboardQuestInput(interact_key=args.interact_key)
    recovery_driver.native_hud_enabled=not getattr(args,'no_hud',False)
    from wotlkbuddy.questing.hunt_terrain import attach_hunt_memory
    from wotlkbuddy.questing.combat_awareness import bind_combat_awareness, validate_linked_memory, settle_with_clearance
    attach_hunt_memory(recovery_driver,first.player.guid,getattr(args,'_hunt_memory',None))
    recovery_hearth = getattr(args, '_hearth_memory', None)
    if recovery_hearth is not None:
        setattr(recovery_driver, 'hearth_memory', recovery_hearth)
    # Resolve once from the actual GUID-matched client, even when --pid
    # was omitted. Every position callback must use the same integer PID.
    recovery_pid,world=verified_live_position(first,pid=getattr(args,'pid',None))
    validate_linked_memory(recovery_driver,first,world.map_id)
    log_console(f'Aggro recovery: verified WoW PID {recovery_pid}')
    recovery_driver.face_combat_target=lambda state: face_target_in_place(
        state,capture=cap,driver=recovery_driver,
        player_position=lambda s:verified_live_position(s,pid=recovery_pid)[1],
        target_position=lambda s:verified_target_position(s,pid=recovery_pid),
        log=log_console)
    bind_combat_awareness(recovery_driver,pid=recovery_pid,cap=cap,log=log_console)
    log_console(priority_text('combat', detail='quest phase interrupted by unresolved aggro')
                + '; keeping control until combat clears or death is verified')
    def look(current):
        from wotlkbuddy.questing.ranged_pull import turn_in_place
        return turn_in_place(current,capture=cap,driver=recovery_driver,
            player_position=lambda s:verified_live_position(s,pid=recovery_pid)[1],
            log=log_console)

    def settle(state):
        return settle_aggro(initial=state,capture=cap,driver=recovery_driver,
            defend=lambda current:defend_against_aggro(initial=current,capture=cap,
                driver=recovery_driver,log=log_console),log=log_console,look=look)
    first=settle_with_clearance(args,recovery_driver,world.map_id,settle,first)
    first=loot_after_settled_aggro(first,cap=cap,driver=recovery_driver,
                                   pid=recovery_pid,log=log_console,args=args)
    if first.player.in_combat and not first.player.dead:
        first=settle_with_clearance(args,recovery_driver,world.map_id,settle,first)
    validate_linked_memory(recovery_driver,first,world.map_id)
    return first,recovery_pid


def observed_death_position(args,state,pid,position):
    resolved,where=position(state,pid=pid)
    from wotlkbuddy.questing.session_checkpoint import remember_death_checkpoint,clear_death_checkpoint
    if state.player.dead:
        remember_death_checkpoint(args,state,where,log_console)
    else:
        clear_death_checkpoint(args,state,log_console)
    record_assault_death(args,state,where)
    return resolved,where


def record_assault_death(args,state,where):
    if (state.truncated or not state.player.dead or not state.death_state
            or state.death_state.ghost):
        return
    memory=getattr(args,'_death_hazards',None)
    if memory is not None and memory.record(state.player.guid,where.map_id,where.position):
        log_console('Recorded verified death location for temporary geographic backoff')
    from wotlkbuddy.questing.lost_fights import record_death
    from wotlkbuddy.combat.mob_roles import realm_names
    record_death(state.player.guid,state.player.level,log_console,names=realm_names())
    terrain=getattr(args,'_hunt_memory',{}).get(state.player.guid,{}).get('hunt_terrain')
    if terrain is not None:
        terrain.record_assault_loss(where,log_console)


def recover_death(args: argparse.Namespace, *, original_error=None) -> dict:
    from wotlkbuddy.questing.death_recovery import recover_corpse
    from wotlkbuddy.questing.ghost_waypoints import resolve_session_ghost
    from wotlkbuddy.questing.interaction import KeyboardQuestInput
    from wotlkbuddy.live.capture import capture_monitor
    from wotlkbuddy.live.control import LiveControlError
    from wotlkbuddy.live.world_position import verified_live_position, verified_nearby_hostiles, fast_ghost_position
    from wotlkbuddy.questing.worlddata import CreatureSpawnDatabase, resolve_creature_spawns
    from wotlkbuddy.questing.resurrection_site import hazards_around, plan_rest_site
    from wotlkbuddy.questing.realm_patrols import bind_realm_patrols
    from wotlkbuddy.questing.ghost_scout import GhostScout
    from wotlkbuddy.questing.ranged_pull import face_target_in_place
    from wotlkbuddy.live.world_position import verified_target_position
    from wotlkbuddy.navigation.proxy import NavigationProxy
    from pathlib import Path
    from wotlkbuddy.questing.session_supervisor import bind_session_owner, SessionIdentityChanged
    def cap():
        state=capture_monitor(args.monitor)
        identity=getattr(args,'_session_identity',None)
        if identity and not state.truncated:
            bind_session_owner(identity,state)
        return state
    try:
        first = cap()
    except SessionIdentityChanged:
        raise
    except Exception:
        if original_error is not None:
            raise original_error
        raise
    if first.truncated:
        if original_error is not None:
            raise original_error
        raise LiveControlError('Recovery requires complete dead-character telemetry')
    from wotlkbuddy.questing.aggro_recovery import recoverable_aggro_error
    recovery_pid=getattr(args,'pid',None)
    if not first.player.dead:
        if original_error is None or not recoverable_aggro_error(original_error):
            if original_error is not None:
                raise original_error
            raise LiveControlError('Recovery requires complete dead-character telemetry')
        first,recovery_pid=settle_live_encounter(args,first,cap)
        if not first.player.dead:
            log_console('Combat cleared alive; refreshing quest and resource state')
            return {'status':'combat_cleared','character_guid':first.player.guid}
    from wotlkbuddy.questing.combat_awareness import bind_combat_awareness, bind_combat_clearance, clear_dead_encounter
    clear_dead_encounter(args,first)
    if first.death_state is not None and not first.death_state.ghost:
        args._ghost_waypoint_recovery=None
    log_console(priority_text('dead', detail='verified death; starting corpse recovery'))
    if not args.nav_dll or not args.python32:
        raise ValueError('Corpse recovery needs --nav-dll and --python32')
    dll = Path(args.nav_dll).expanduser().resolve()
    py32 = Path(args.python32).expanduser().resolve()
    if not dll.is_file() or not (dll.parent / 'mmaps').is_dir() or not py32.is_file():
        raise ValueError('Corpse recovery needs Navigation.dll, mmaps and x86 Python')
    driver = KeyboardQuestInput(interact_key=args.interact_key)
    driver.native_hud_enabled = not getattr(args, 'no_hud', False)
    pid = recovery_pid
    def sample():
        nonlocal pid
        state = cap()
        pid, pos = observed_death_position(args,state,pid,verified_live_position)
        return state, pos
    log = log_console

    from wotlkbuddy.questing.recovery_rest import recover_and_buff
    retreat_hints = []

    def prepare_retreat(state,where,breadcrumbs):
        retreat_hints.extend(breadcrumbs)
        path = plan_rest_site(nav,where.map_id,where.position,hazards(state,where.position),
                             route_hints=retreat_hints)
        if path:
            retreat_hints.extend(path)
            log(f'Pre-reclaim retreat planned: {where.position.distance_to(path[-1]):.1f}y to safer terrain')
        else:
            log('No pre-reclaim retreat confirmed; will reassess immediately after resurrection')

    def restore(state):
        args._ghost_waypoint_recovery=None
        driver.face_combat_target = lambda s: face_target_in_place(
            s,capture=cap,driver=driver,
            player_position=lambda s: verified_live_position(s,pid=pid)[1],
            target_position=lambda s: verified_target_position(s,pid=pid),log=log)
        # Without these he does not know who stands where: no Frost Nova, no
        # step back, no sheep. Live 20261225-202600 a farmer killed him so.
        bind_combat_awareness(driver,pid=pid,cap=cap,log=log)
        bind_combat_clearance(driver,nav,verified_live_position(state,pid=pid)[1].map_id)
        return recover_and_buff(initial=state,sample=sample,driver=driver,nav=nav,
                                read_hazards=hazards,route_hints=retreat_hints,log=log)

    scout = GhostScout(sample=sample,driver=driver,log=log)
    with CreatureSpawnDatabase(resolve_creature_spawns(args.spawns_db)) as db, NavigationProxy(py32, dll) as nav:
        bind_realm_patrols(driver,args.spawns_db,log)
        def hazards(state, corpse):
            return hazards_around(state,verified_live_position(state,pid=pid)[1],corpse,driver=driver,
                scan=lambda center: verified_nearby_hostiles(state,pid=pid,center=center,
                                                             ignored_guids=scout.ignored_guids()))

        def spawn_hints(state, corpse):
            _, where = verified_live_position(state,pid=pid)
            return tuple(spawn.position for spawn in db.nearby(where.map_id,corpse))

        def supervise_corpse_search():
            if driver.emergency_stop_requested() or not driver.wow_is_foreground():
                raise LiveControlError('Corpse marker search interrupted by Escape or focus loss')

        def stage(state,pos,known=None):
            return resolve_session_ghost(args,db,state,pos,known_corpse=known,pid=pid,
                nav=nav,sample=sample,driver=driver,log=log,
                supervise=supervise_corpse_search,
                fast_observe=lambda snap,radius:fast_ghost_position(snap,pid=pid))
        return recover_corpse(
            sample=sample, driver=driver, nav=nav,
            known_corpse=getattr(args, 'corpse_world', None),
            read_corpse=stage, stage_captured_corpse=stage,
            read_hazards=hazards, read_spawn_hints=spawn_hints, restore=restore,
            scout_surroundings=scout.passive_survey, prepare_retreat=prepare_retreat,
            fast_observe=lambda state,radius: fast_ghost_position(state,pid=pid), log=log)
