"""CLI for offline bot simulation and read-only live WoW telemetry."""

from __future__ import annotations

import argparse
import sys
import json
import time
from math import inf
from dataclasses import asdict

from wotlkbuddy.live.standstill import watched
from wotlkbuddy.live.console_log import log_console, elapsed_console
from wotlkbuddy.questing.profile import bundled_questing_profiles
from wotlkbuddy.bots.grind import GrindBot
from wotlkbuddy.bots.quest import QuestBot
from wotlkbuddy.engine.runner import BotRunner
from wotlkbuddy.game.simulated import SimulatedGame
from wotlkbuddy.game.quest_simulated import SimulatedQuestGame
from wotlkbuddy.game.types import GameObject, Unit, Vec3
from wotlkbuddy.profiles.honorbuddy import read_profile
from wotlkbuddy.profiles.quest import read_quest_profile
from wotlkbuddy.quests.model import QuestDefinition, QuestObjectiveRequirement
from wotlkbuddy.questing.session_recovery import recover_death as _recover_death
from wotlkbuddy.questing.reference_cli import register_reference_command
from wotlkbuddy.questing.profile import MAGE_RACES


def _run_demo(args: argparse.Namespace) -> None:
    game = SimulatedGame()
    game.units[20] = Unit(20, Vec3(11, 0, 0), 30, hostile=True)
    hotspots = [Vec3(0, 0, 0), Vec3(25, 0, 0), Vec3(25, 25, 0)]
    if args.profile:
        profile = read_profile(args.profile)
        if not profile.hotspots:
            raise ValueError("Profile contains no Hotspot elements")
        hotspots = list(profile.hotspots)
    bot = GrindBot(game, hotspots=hotspots)
    runner = BotRunner(bot)
    runner.start()
    try:
        for _ in range(args.ticks):
            runner.tick()
    finally:
        runner.stop()
    for action in game.actions:
        print(action)
    print(f"Completed {runner.tick_count} simulation ticks; final position: {game.player.position}")
    print("SIMULATION ONLY: no WoW client was attached.")



def _quest_demo(args: argparse.Namespace) -> None:
    """Run the built-in fictional test scenario against quest profile actions."""
    profile = read_quest_profile(args.profile)
    game = SimulatedQuestGame()
    game.quest_definitions[90001] = QuestDefinition(
        90001, giver_entry=100, turnin_entry=101,
        objectives=(QuestObjectiveRequirement('KillMob', 200, 2),
                    QuestObjectiveRequirement('CollectItem', 300, 2),
                    QuestObjectiveRequirement('UseObject', 400, 1)),
    )
    game.units[1000] = Unit(1000, Vec3(0, 0, 0), 100, hostile=False, entry_id=100)
    game.units[1001] = Unit(1001, Vec3(0, 0, 0), 100, hostile=False, entry_id=101)
    game.units[2000] = Unit(2000, Vec3(15, 0, 0), 20, hostile=True,
                            entry_id=200, drops=(300,))
    game.units[2001] = Unit(2001, Vec3(20, 5, 0), 20, hostile=True,
                            entry_id=200, drops=(300,))
    game.objects[4000] = GameObject(4000, 400, Vec3(23, 5, 0))
    # This demo fixture only knows the fictional quest defined above.
    referenced = {node.quest_id for node in profile.actions
                  if getattr(node, 'quest_id', 0)}
    if referenced - {90001}:
        raise ValueError('Built-in quest simulation only knows fictional quest 90001; '
                         'use a matching simulator scenario for other quest IDs')
    bot = QuestBot(game, profile)
    runner = BotRunner(bot)
    status = None
    runner.start()
    try:
        for _ in range(args.ticks):
            status = runner.tick()
            if status.name in {'SUCCESS', 'FAILURE'}:
                break
    finally:
        failure_details = bot.error
        runner.stop()
    for action in game.actions:
        print(action)
    print(f"Quest simulation: {status.name if status else 'NOT_STARTED'}; "
          f"{runner.tick_count} ticks; turned in: {sorted(game.turned_in_quests)}")
    if failure_details:
        print(f"Blocked: {failure_details}")
    print("SIMULATION ONLY: no WoW client was attached.")
    if status is not None and status.name == 'FAILURE':
        raise RuntimeError('Quest simulation failed')


def _inspect_quest_profile(args: argparse.Namespace) -> None:
    profile = read_quest_profile(args.profile)
    print(f'Profile: {profile.name}; {len(profile.actions)} quest steps')
    for i, action in enumerate(profile.actions, 1):
        print(f'{i:02d}. {action}')


def _profile_audit(args: argparse.Namespace) -> None:
    """Read-only audit of the real CopilotBuddy leveling XML."""
    from collections import Counter
    from wotlkbuddy.questing.profile import (load_questing_profile, condition_value,
                                         select_quest_profile)
    if not 1 <= args.level <= 60:
        raise ValueError('Target level must be 1..60')
    if not 1 <= args.limit <= 100:
        raise ValueError('--limit must be 1..100')
    chosen = (args.profile or select_quest_profile(args.profiles_root,
                level=args.level, race=args.race))
    profile = load_questing_profile(chosen)
    kinds = Counter(step.kind for step in profile.steps)
    mage_trainers = [v for v in profile.vendors if v.kind.lower() == 'train'
                     and v.train_class.lower() == 'mage']
    print(f'Profile: {profile.name}')
    print(f'Quest definitions: {len(profile.quests)} | QuestOrder steps: '
          f'{len(profile.steps)} | vendors: {len(profile.vendors)} | '
          f'mage trainers: {len(mage_trainers)}')
    print('Actions:', ', '.join(f'{name}={count}' for name, count in sorted(kinds.items())))
    print('Unsupported actions:', ', '.join(profile.unsupported_tags) or 'none')
    for vendor in mage_trainers[:10]:
        pos = vendor.world_position
        print(f'  Mage trainer: {vendor.name} (NPC {vendor.entry}) '
              f'WORLD ({pos.x:g},{pos.y:g},{pos.z:g})')
    shown = 0
    for i, step in enumerate(profile.steps, 1):
        evaluated = [condition_value(c, level=args.level, race=args.race)
                     for c in step.conditions]
        if False in evaluated:
            continue
        verdict = 'CONDITION UNKNOWN' if None in evaluated else (
            'NEEDS ADAPTER' if not step.supported else 'READABLE')
        print(f'  {i:03} {verdict}: {step.kind} '
              f'quest={step.quest_id} {step.name or step.detail}')
        shown += 1
        if shown >= args.limit:
            break
    print('WORLD X/Y/Z in this source cannot be fed directly to live-follow map waypoints.')


def _mage_plan(args: argparse.Namespace) -> None:
    """Read-only plan from currently visible WoW quest and status telemetry."""
    from wotlkbuddy.questing.profile import (load_questing_profile, select_quest_profile)
    from wotlkbuddy.questing.planner import plan_mage
    from wotlkbuddy.live.capture import capture_monitor
    if not 2 <= args.countdown <= 20:
        raise ValueError('--countdown must be 2..20 seconds')
    print('Read-only Mage planner. No movement or quest/combat actions.', file=sys.stderr)
    print(f'Switch to WoW now; observing in {args.countdown:g}s.', file=sys.stderr)
    time.sleep(args.countdown)
    snapshot = capture_monitor(args.monitor)
    if not 1 <= snapshot.player.level <= 60:
        raise ValueError('Mage planner currently supports levels 1..60')
    from wotlkbuddy.questing.quest_metadata import character_tokens
    race = args.race or character_tokens(snapshot)[0]
    if not race:
        raise ValueError('Race unknown from telemetry; pass --race')
    chosen = (args.profile or select_quest_profile(args.profiles_root,
                level=snapshot.player.level, race=race))
    profile = load_questing_profile(chosen)
    print(f'Profile selected: {profile.name}')
    print(f'Observed character: {snapshot.player.name}, level {snapshot.player.level}, '
          f'zone={snapshot.player.zone_name}')
    if snapshot.resources is None:
        print('No S resources record: mana, bags, durability, talents are UNKNOWN. '
              'Install updated addon before trusting recovery planning.', file=sys.stderr)
    decision = plan_mage(snapshot, profile, race=race,
                         world_map_id=args.world_map_id)
    print(json.dumps(decision.to_dict(), indent=2, ensure_ascii=False))
    print('This is a plan only. WORLD-XYZ navigation, target interactions, '
          'combat, inventory, trainer, talent UI and loot drivers are not yet wired.',
          file=sys.stderr)


def _record_turnin_audit(report, cap, quest_profile):
    snapshot = cap()
    history = dict(snapshot.quest_completions)
    journal = {q.quest_id: q for q in snapshot.quests}
    # Distinguish a previously completed quest from a still
    # active ready quest, and from an *unknown* disappearance.
    # Never invent completion based on absence from the journal.
    quest_ids = tuple(dict.fromkeys(
        step.quest_id for step in quest_profile.steps
        if step.kind == 'turnin' and step.supported))
    report['turnin_audit'] = {
        str(qid): {
            'in_journal': qid in journal,
            'journal_complete': (
                journal[qid].complete if qid in journal else None),
            'server_history_complete': history.get(qid),
        } for qid in quest_ids
        if qid in journal or qid in history}
    report['turnin_status'] = (
        'no_ready_active_quest; unknown history is not a '
        'safe reason to retry a reward')


def _choose_live_profile(profiles_root, first, log, map_id=None):
    """Pick the quest profile for the live character's own race, class and journal, or by his leveling plan."""
    from wotlkbuddy.questing import leveling_plan
    from wotlkbuddy.questing.profile import choose_quest_profile
    from wotlkbuddy.questing.quest_metadata import character_tokens
    race, class_name = character_tokens(first)
    plan = leveling_plan.use(race, class_name)
    if plan is not None:
        return leveling_plan.first_profile(plan, first.player.level, map_id)
    return choose_quest_profile(profiles_root, level=first.player.level,
        race=race, class_name=class_name or 'Mage',
        journal_quest_ids=tuple(q.quest_id for q in first.quests), map_id=map_id, log=log)


def _training_and_town(args, *, inventory, quest_profile, profiles_root, cap, driver,
                       location, pid, nav, db, hud, set_native_status,
                       serialize_vendor_sale, report, log):
    """Trainer, then sell and restock; the run-start visit does all three.

    True when the time went to the herb trip and the cycle should end here.
    """
    from wotlkbuddy.professions.gather import profession_phase
    from wotlkbuddy.questing.quest_containers import open_quest_containers
    from wotlkbuddy.questing.quest_sets import make_quest_items
    from wotlkbuddy.questing.timed_quests import drop_failed
    open_quest_containers(cap=cap, driver=driver, log=log)
    make_quest_items(cap=cap, driver=driver, log=log)
    drop_failed(cap=cap, driver=driver, log=log)
    if profession_phase(args, profile=quest_profile, cap=cap, driver=driver, location=location,
                        pid=pid, nav=nav, db=db, log=log):
        report['hunt_slice_yield'] = {'quest_id': 0, 'reason': 'herb trip'}
        return True
    from wotlkbuddy.questing.session_training import run_training_phases
    from wotlkbuddy.questing.npc_visit import NpcTargetUnavailable
    # Kept for the flight masters he comes past before the next cycle.
    driver.sell_in_passing = lambda: inventory.sell_in_passing(
        profile=quest_profile, profiles_root=profiles_root, pid=pid, cap=cap, driver=driver, nav=nav, db=db, log=log)
    town_start = getattr(args, '_town_start', False) is True
    try:
        run_training_phases(
            args, quest_profile=quest_profile, profiles_root=profiles_root,
            cap=cap, driver=driver, location=location, pid=pid, nav=nav, db=db,
            hud=hud, set_native_status=set_native_status,
            serialize_vendor_sale=serialize_vendor_sale, report=report, log=log)
    except NpcTargetUnavailable as exc:
        # The trainer is not there: still sell and restock. A blocked road
        # (EncounterRouteUnavailable) propagates instead, so the run-start
        # loop rests and tries the trainer again.
        if not town_start:
            raise
        log(f'Run start: trainer visit skipped ({exc}); still selling and restocking')
    from wotlkbuddy.questing.town_visit import town_visit
    if town_visit(args, cap=cap, driver=driver, location=location, pid=pid, nav=nav, db=db, inventory=inventory,
                  profile=quest_profile, profiles_root=profiles_root, log=log):
        report['town_visit'] = True
    elif 'trained_spells' in report or town_start:
        inventory.liquidate_in_town(profile=quest_profile, profiles_root=profiles_root,
            pid=pid, cap=cap, driver=driver, nav=nav, db=db, log=log, start=town_start)
    else:
        driver.sell_in_passing()
    return False


def _run_progress(args: argparse.Namespace, *, _skip_countdown: bool = False,
                    _emit_report: bool = True) -> dict:
    """Attended profile-driven quest pickup, Mage training and vendor routing.

    All service identities and destinations originate from local profile XML,
    cross-checked against the local creature spawn DB. No fixed NPC catalog.
    """
    from pathlib import Path
    from wotlkbuddy.questing.gear import equip_mage_upgrades
    from wotlkbuddy.questing.return_turnin import return_and_turnin
    from wotlkbuddy.questing.quest_notes import choose_and_tell, deliver_with_deferral
    from wotlkbuddy.questing.quest_offers import accept_npc_offers
    from wotlkbuddy.questing.profile import load_questing_profile
    from wotlkbuddy.live.status_hud import GoalActionHUD
    from wotlkbuddy.questing.worlddata import CreatureSpawnDatabase, resolve_creature_spawns
    from wotlkbuddy.live.capture import capture_monitor
    from wotlkbuddy.live.world_position import verified_live_position
    from wotlkbuddy.navigation.proxy import NavigationProxy
    from wotlkbuddy.live.control import LiveControlError
    if args.only == 'continuous':
        return _run_continuous(args)
    if args.only == 'recover':
        if not args.enable_input or not 2 <= args.countdown <= 20:
            raise ValueError('Recovery requires armed input and 2..20s countdown')
        log_console(f'Switch to WoW now; death recovery starts in {args.countdown:g}s.')
        time.sleep(args.countdown)
        result = _recover_death(args)
        print(json.dumps(result, indent=2))
        return result
    if not args.enable_input:
        raise ValueError('Post-quest input requires explicit --enable-input')
    if not 2 <= args.countdown <= 20:
        raise ValueError('--countdown must be between 2 and 20 seconds')
    import atexit
    # Native WoW HUD is now the default. A desktop Tk overlay is invisible
    # in some fullscreen clients; stage text is sent by bounded fixed WoW
    # slash commands and live action state is rendered by the addon itself.
    hud = GoalActionHUD('Prepare profile progression', 'Switch to WoW',
                        enabled=False)
    atexit.register(hud.close)
    def log(line):
        log_console(line)
        hud.note(line)
    if not _skip_countdown:
        log(f'Switch to WoW now; post-quest progression begins in {args.countdown:g}s.')
        time.sleep(args.countdown)
    from wotlkbuddy.questing.session_startup import prepare_phase
    cap = watched(lambda: capture_monitor(args.monitor))
    startup = prepare_phase(args, cap=cap, log=log)
    first, driver, pid, world = startup.first, startup.driver, startup.pid, startup.world
    needs_recovery = startup.needs_recovery

    def set_native_status(phase: str, quest_id: int = 0) -> None:
        if args.no_hud:
            return
        if phase not in ('idle','hunt','turnin','quests','train','gear','vendor'):
            raise ValueError('Invalid fixed native HUD phase')
        if not 0 <= quest_id <= 999999:
            raise ValueError('Invalid native HUD quest ID')
        driver.set_phase_status(phase, quest_id)
    args._set_native_status = set_native_status
    report = {}
    from wotlkbuddy.questing.session_inventory import SessionInventory, bind_encounter_loot
    inventory = SessionInventory(report, death_hazards=getattr(args, '_death_hazards', None))
    serialize_vendor_sale = inventory.record_sale

    if args.only in ('all', 'gear'):
        hud.set(goal='Equip better Mage armor', action='Checking bags and equipment')
        set_native_status('gear')
        equipped = equip_mage_upgrades(capture=cap, driver=driver, log=log)
        report['equipped_item_ids'] = equipped
    if args.only in ('all', 'quests', 'train', 'vendor', 'objectives',
                     'collect', 'objects', 'turnin'):
        if not args.nav_dll or not args.python32:
            raise ValueError('NPC navigation requires --nav-dll and --python32')
        dll = Path(args.nav_dll).expanduser().resolve()
        py32 = Path(args.python32).expanduser().resolve()
        if not dll.is_file() or not (dll.parent / 'mmaps').is_dir() or not py32.is_file():
            raise ValueError('NPC visits need Navigation.dll, adjacent mmaps and x86 Python')
        profiles_root = str(Path(args.profiles_root or bundled_questing_profiles()).expanduser())
        chosen = _choose_live_profile(profiles_root, first, log, world.map_id)
        quest_profile = load_questing_profile(chosen)
        from wotlkbuddy.questing.realm_profile import prepare_realm_profile
        with CreatureSpawnDatabase(resolve_creature_spawns(args.spawns_db)) as db, \
                NavigationProxy(py32, dll) as nav:
            quest_profile=prepare_realm_profile(quest_profile,cap(),world,db,driver,log,profiles_root=profiles_root,args=args)
            # Detour's *walking* segment clearance is a negative cave-wall
            # signal, not proof of spell line-of-sight. Do not preemptively
            # pull enemies through non-traversable rock.
            from wotlkbuddy.questing.combat_awareness import bind_combat_clearance
            bind_combat_clearance(driver, nav, world.map_id)

            def location():
                state = cap()
                live_pid, coords = verified_live_position(state, pid=pid)
                if live_pid != pid:
                    raise LiveControlError('WoW PID changed between NPC actions')
                return state, coords

            bind_encounter_loot(
                cap=cap, location=location, driver=driver, nav=nav, pid=pid, log=log)
            if needs_recovery:
                from wotlkbuddy.questing.recovery_rest import recover_and_buff
                from wotlkbuddy.live.world_position import verified_nearby_creatures
                log('Low resources at startup; recovering at safer terrain before quest work')
                recover_and_buff(initial=cap(),sample=location,driver=driver,nav=nav,
                    read_hazards=lambda s,center: verified_nearby_creatures(s,pid=pid,center=center),log=log)

            inventory.reconcile_upgrades(args.only, cap=cap, driver=driver, log=log)

            def ensure_reward_bag_space(*,force_sale=False):
                return inventory.ensure_reward_space(
                    quest_profile=quest_profile, profiles_root=profiles_root,
                    pid=pid, cap=cap, driver=driver, nav=nav, db=db,
                    location=location, hud=hud, set_native_status=set_native_status, log=log, force_sale=force_sale)
            inventory.bind_bag_pressure_service(driver=driver, cap=cap, ensure_space=ensure_reward_bag_space, log=log)
            # A previous run may have completed a reward and left the next
            # detail open. Resume it before vendor movement or quest hunting.
            resumed_offer=()
            if args.only in ('all','objectives','collect','quests'):
                from wotlkbuddy.questing.quest_offers import matching_direct_offer
                from wotlkbuddy.questing.combat import creature_entry_from_guid
                open_state=cap()
                npc_entry=creature_entry_from_guid(open_state.player.target_guid)
                npc_name=open_state.player.target_name
                offer=matching_direct_offer(quest_profile,open_state,npc_entry,npc_name)
                if offer is not None:
                    log(f'Resuming already-open profile quest {offer.name!r} ({offer.quest_id})')
                    resumed_offer=accept_npc_offers(npc_name=npc_name,npc_id=npc_entry,
                        capture=cap,driver=driver,profile=quest_profile,max_quests=1,
                        accept_existing_detail=True,log=log)
                    report['chained_quests']=resumed_offer
                    report['resumed_open_offer']=True
            inventory.prepare_services(
                args,quest_profile=quest_profile,profiles_root=profiles_root,
                pid=pid,cap=cap,driver=driver,nav=nav,db=db,location=location,
                hud=hud,set_native_status=set_native_status,log=log)

            from wotlkbuddy.questing.local_offers import run_offer_phase
            run_offer_phase(args,profile=quest_profile,location=location,cap=cap,
                driver=driver,nav=nav,db=db,pid=pid,hud=hud,
                set_native_status=set_native_status,report=report,log=log,profiles_root=profiles_root)

            on_herb_trip = bool(report.get('crossing')) or _training_and_town(
                args, inventory=inventory, quest_profile=quest_profile, profiles_root=profiles_root,
                cap=cap, driver=driver, location=location, pid=pid, nav=nav, db=db,
                hud=hud, set_native_status=set_native_status,
                serialize_vendor_sale=serialize_vendor_sale, report=report, log=log)
            delivered_ready_quest = bool(resumed_offer) or on_herb_trip
            if args.only in ('all', 'objectives', 'collect', 'objects', 'turnin') and not delivered_ready_quest:
                state, current = location()
                quest = choose_and_tell(args,quest_profile,state,current,log=log,db=db)
                if quest is not None:
                    hud.set(goal=f'Turn in ready quest: {quest.title}',
                            action='Checking reward bag space')
                    ensure_reward_bag_space()
                    set_native_status('turnin', quest.quest_id)
                    log(f'Resuming already-complete quest {quest.title!r} '
                        f'(quest {quest.quest_id}); no additional combat')
                    result = deliver_with_deferral(args,return_and_turnin,
                        profile=quest_profile, quest_id=quest.quest_id,
                        pid=pid, capture=cap, driver=driver, nav=nav,
                        spawns=db, max_seconds=450, log=log)
                    report['quest_turnin'] = result.to_dict()
                    delivered_ready_quest = True
                    from wotlkbuddy.questing.gear_review import review_reward
                    review_reward(quest.title, capture=cap, driver=driver, log=log, hud=hud, report=report)
            if args.only == 'turnin' and not delivered_ready_quest:
                _record_turnin_audit(report, cap, quest_profile)
            if args.only in ('all', 'objectives', 'collect', 'objects') and not delivered_ready_quest:
                from wotlkbuddy.questing.session_objectives import execute_active_objective
                execute_active_objective(
                    args, quest_profile=quest_profile, location=location,
                    cap=cap, driver=driver, pid=pid, nav=nav, db=db, hud=hud,
                    set_native_status=set_native_status,
                    ensure_reward_bag_space=ensure_reward_bag_space, report=report, log=log)
            if report.get('quest_turnin',{}).get('status')=='turned_in':
                inventory.liquidate_in_town(profile=quest_profile,profiles_root=profiles_root,
                    pid=pid,cap=cap,driver=driver,nav=nav,db=db,log=log)
    final_state = cap()
    if (final_state.truncated or
            final_state.player.guid != first.player.guid):
        raise LiveControlError('Character/telemetry changed before final level check')
    report['character_level_before'] = first.player.level
    report['character_level_after'] = final_state.player.level
    report['levels_gained_this_run'] = max(
        0, final_state.player.level - first.player.level)
    set_native_status('idle')
    hud.set(action='Workflow complete')
    if _emit_report:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    return report


def _run_continuous(args: argparse.Namespace) -> dict:
    from wotlkbuddy.questing.session_controller import run_continuous
    return run_continuous(args, progress=_run_progress, recover=_recover_death)


def _nav_plan(args: argparse.Namespace) -> None:
    """Read-only NPC world-data audit, optionally query the real Recast mesh.

    This command NEVER assumes the character is at the giver NPC coordinate;
    the corridor is only a reference route from one known NPC to another.
    """
    from wotlkbuddy.questing.profile import load_questing_profile, select_quest_profile
    from wotlkbuddy.questing.worlddata import (CreatureSpawnDatabase, distance_world,
                                            prepare_quest_corridor,
                                            resolve_creature_spawns)
    from wotlkbuddy.navigation.proxy import NavigationProxy
    from pathlib import Path
    import sys as _sys
    if bool(args.nav_dll) != bool(args.python32):
        raise ValueError('Supply BOTH --nav-dll and --python32 for the 32-bit nav helper')
    chosen = select_quest_profile(args.profiles_root,
                                        level=args.level, race=args.race)
    profile = load_questing_profile(chosen)
    db_path = resolve_creature_spawns(args.spawns_db)
    print(f'Creature spawn data: {db_path}', file=_sys.stderr)
    with CreatureSpawnDatabase(db_path) as db:
        corridor = prepare_quest_corridor(profile, db, args.quest_id, args.map_id)
    output = corridor.to_dict()
    output['source_profile'] = str(chosen)
    output['route_kind'] = 'NPC_WORLD_XYZ_REFERENCE_ONLY_NOT_PLAYER_NAVIGATION'
    output['straight_world_distance_yards'] = round(distance_world(
        corridor.giver_xyz, corridor.turnin_xyz), 2)
    # A real live position is required for planning a player-to-NPC path.
    # The existing NPC-to-NPC route remains a reference until this is verified.
    path_start = corridor.giver_xyz
    if args.live_player:
        from wotlkbuddy.live.capture import capture_monitor
        from wotlkbuddy.live.world_position import verified_live_position
        if not 0 <= args.countdown <= 20:
            raise ValueError('--countdown must be between 0 and 20 seconds')
        if args.countdown:
            print(f'Switch to WoW now; observing in {args.countdown:g}s.',
                  file=sys.stderr, flush=True)
            time.sleep(args.countdown)
        snapshot = capture_monitor(args.monitor)
        if snapshot.resources is None or snapshot.resources.class_token.upper() != 'MAGE':
            raise ValueError('Live Mage telemetry required for --live-player')
        if not any(q.quest_id == args.quest_id for q in snapshot.quests):
            raise ValueError('Requested quest not active in the live player quest journal')
        pid, world = verified_live_position(snapshot, pid=args.pid)
        if world.map_id != args.map_id:
            raise ValueError(f'Live world map ID {world.map_id} differs from '
                             f'--map-id {args.map_id}; cannot mix maps')
        path_start = world.position
        output['live_player'] = {'name': snapshot.player.name,
                                 'guid': world.player_guid, 'pid': pid,
                                 'world_xyz': [world.x, world.y, world.z]}
        output['route_kind'] = 'PLAYER_WORLD_XYZ_TO_QUEST_TURNIN_READ_ONLY'
        output['straight_player_to_turnin_yards'] = round(distance_world(
            path_start, corridor.turnin_xyz), 2)
    output['ready_to_walk'] = False
    output['reason'] = ('No executable navmesh waypoint follower or aggro/combat handling is integrated'
                        if args.live_player else
                        'Real player world XYZ, navmesh waypoint follower and combat/aggro '
                        'handling not yet integrated')
    if args.nav_dll:
        dll = Path(args.nav_dll).expanduser().resolve()
        # 32-bit subprocess protects the main 64-bit Python process from
        # DLL bitness mismatch. Native calls still require matching WotLK meshes.
        with NavigationProxy(args.python32, dll) as nav:
            if not nav.ping():
                raise RuntimeError('Navigation worker did not respond')
            points = nav.find_path(args.map_id, path_start,
                                   corridor.turnin_xyz)
        if len(points) < 2:
            output['path_status'] = 'NO_NAVMESH_PATH'
            output['path_points'] = []
        else:
            # Guard against a partial path presented as success.
            if distance_world(points[0], path_start) > 10 or \
                    distance_world(points[-1], corridor.turnin_xyz) > 10:
                output['path_status'] = 'PARTIAL_OR_UNMATCHED_PATH'
            else:
                output['path_status'] = ('PLAYER_PATH_GENERATED_READ_ONLY' if args.live_player
                                         else 'REFERENCE_PATH_GENERATED')
            output['path_points'] = [[v.x, v.y, v.z] for v in points]
            output['path_distance_yards'] = round(sum(
                distance_world(a, b) for a, b in zip(points, points[1:])), 2)
    else:
        output['path_status'] = 'NAVMESH_NOT_QUERIED'
        output['path_points'] = []
    print(json.dumps(output, indent=2, ensure_ascii=False))
    print('No movement, combat or quest interaction was attempted. '
          'Spawn locations are not a traversable path.', file=_sys.stderr)

def _world_position(args: argparse.Namespace) -> None:
    """Read player world XYZ from memory with a live addon GUID cross-check.

    Diagnostic only: nothing is clicked, cast, or moved.
    """
    from wotlkbuddy.live.capture import capture_monitor
    from wotlkbuddy.live.world_position import verified_live_position
    if not 0 <= args.countdown <= 20:
        raise ValueError('--countdown must be between 0 and 20 seconds')
    if args.countdown:
        print(f'Switch to WoW now; reading live world position in {args.countdown:g}s.',
              file=sys.stderr, flush=True)
        time.sleep(args.countdown)
    observed = capture_monitor(args.monitor)
    pid, world = verified_live_position(observed, pid=args.pid)
    print(json.dumps({
        'status': 'WORLD_XYZ_OBSERVED_READ_ONLY',
        'character': observed.player.name,
        'level': observed.player.level,
        'zone': observed.player.zone_name,
        'pid': pid,
        'guid_matched': True,
        'world': world.to_dict(),
        'map_ui': {'x': observed.player.map_x, 'y': observed.player.map_y,
                   'continent': observed.player.continent, 'map_zone': observed.player.map_zone},
        'ready_to_walk': False,
        'reason': 'No navmesh follower, obstacle avoidance or combat interruption is enabled',
    }, indent=2, ensure_ascii=False))


def _list_wow(_args: argparse.Namespace) -> None:
    from wotlkbuddy.game.win32 import list_processes

    processes = list_processes()
    if not processes:
        print("No Wow.exe processes found.")
    for process in processes:
        print(f"{process.name}: PID {process.pid}")


def _inspect_profile(args: argparse.Namespace) -> None:
    p = read_profile(args.profile)
    print(f"Name: {p.name}")
    print(f"Level range: {p.minimum_level} – {p.maximum_level}")
    print(f"Hotspots: {len(p.hotspots)}")
    print(f"Quest-order actions (listed, not executed): {len(p.quest_actions)}")


def _check_nav(args: argparse.Namespace) -> None:
    from wotlkbuddy.navigation.detour import DetourNavigator

    navigator = DetourNavigator(args.dll)
    print("Navigation.dll loaded and C API exports resolved.")
    print("Pathfinding not verified until a map and matching mmaps are provided.")
    del navigator



def _install_telemetry(args: argparse.Namespace) -> None:
    from wotlkbuddy.live.install import install_addon
    destination = install_addon(args.wow_dir)
    print(f'Installed WoW 3.3.5a read-only addon: {destination}')
    print('Restart WoW (or enable addon at character-select and /reload).')
    print('Then use /wbt show in the in-game chat.')


def _live_watch(args: argparse.Namespace) -> None:
    from wotlkbuddy.live.capture import capture_monitor
    from wotlkbuddy.live.codec import TelemetryError
    if args.seconds <= 0 or args.interval <= 0:
        raise ValueError('--seconds and --interval must be positive')
    deadline = time.monotonic() + args.seconds
    last_sequence = None
    last_error = None
    count = 0
    while time.monotonic() < deadline:
        try:
            result = capture_monitor(args.monitor)
            if result.sequence != last_sequence:
                last_sequence = result.sequence
                count += 1
                print(json.dumps(asdict(result), ensure_ascii=False), flush=True)
                if result.truncated:
                    print('WARNING: Quest list truncated by addon payload cap', file=sys.stderr)
                last_error = None
        except TelemetryError as exc:
            if str(exc) != last_error:
                print(f'Waiting for addon: {exc}', file=sys.stderr, flush=True)
                last_error = str(exc)
        time.sleep(args.interval)
    if count == 0:
        raise RuntimeError('No valid WoW addon telemetry received. See docs/LIVE_CLIENT.md')
    print(f'Received {count} unique real-client telemetry frames (read-only).', file=sys.stderr)

def _register_live_status(sub):
    status = sub.add_parser('live-status', help='Read one live player/quest summary (no input)')
    status.add_argument('--monitor', type=int, default=0,
                        help='0 = all displays; 1 = primary')
    status.add_argument('--countdown', type=float, default=5,
                        help='Seconds to bring WoW to foreground before capture')
    status.set_defaults(func=_live_status)
    status.add_argument('--quest-audit',action='store_true',
                        help='Compare selected profile against observed quest history')
    status.add_argument('--profiles-root',default=str(bundled_questing_profiles()))


def _live_status(args: argparse.Namespace) -> None:
    """One readable quest-journal observation, no actions taken."""
    from wotlkbuddy.live.capture import capture_monitor
    from wotlkbuddy.live.observe import summarize_telemetry
    if not 0 <= args.countdown <= 20:
        raise ValueError('--countdown must be 0..20 seconds')
    if args.countdown:
        print(f'Switch to WoW now: reading in {args.countdown:g} seconds.', file=sys.stderr)
        time.sleep(args.countdown)
    snapshot = capture_monitor(args.monitor)
    print(summarize_telemetry(snapshot))
    if getattr(args, 'quest_audit', False):
        from wotlkbuddy.questing.profile import load_questing_profile, select_quest_profile
        from wotlkbuddy.questing.quest_audit import audit_profile_quests, print_profile_audit
        if snapshot.resources is None or snapshot.truncated:
            raise ValueError('Complete live telemetry required for quest audit')
        from wotlkbuddy.questing.quest_metadata import character_tokens
        race,class_name=character_tokens(snapshot)
        chosen=select_quest_profile(args.profiles_root,level=snapshot.player.level,
                                    race=race,class_name=class_name)
        profile = load_questing_profile(chosen)
        print_profile_audit(audit_profile_quests(profile,snapshot))
        from wotlkbuddy.questing.reference_audit import print_reference_differences
        print_reference_differences(profile, {q.quest_id for q in snapshot.quests})


def _register_world_observation_commands(sub):
    """Register read-only world and transport observation commands."""
    from wotlkbuddy.live.demonstration import register_demo
    register_demo(sub)
    wp = sub.add_parser('world-position',
                        help='Read-only live player world XYZ with addon GUID cross-check')
    wp.add_argument('--countdown', type=float, default=5)
    wp.add_argument('--monitor', type=int, default=0)
    wp.add_argument('--pid', type=int, help='Wow.exe PID; only needed with multiple clients')
    wp.set_defaults(func=_world_position)
    from wotlkbuddy.live.transport_trace import record_transport_trace
    transport = sub.add_parser('transport-watch',
                               help='Record manually ridden elevator XYZ, without input')
    transport.add_argument('--seconds', type=float, default=120)
    transport.add_argument('--interval', type=float, default=.25)
    transport.add_argument('--countdown', type=float, default=5)
    transport.add_argument('--monitor', type=int, default=0)
    transport.add_argument('--pid', type=int)
    transport.add_argument('--platforms', action='store_true',
                           help='Include the live pose of nearby elevators from the game data')
    transport.set_defaults(func=record_transport_trace)


def _add_run_parser(sub):
    """Register continuous and one-shot progression options."""
    progression = sub.add_parser('run',
                       help='Level the live character: quests, travel, combat, vendors and trainers')
    progression.add_argument('--only', choices=['all','gear','quests','train','vendor',
                                                'objectives','collect','objects','turnin','continuous','recover'],
                             default='all')
    progression.add_argument('--profiles-root',
                             help='Quest profile root for either faction (defaults to the copy in this repository)')
    progression.add_argument('--nav-dll', help='Navigation.dll + adjacent mmaps')
    progression.add_argument('--python32', help='Python 32-bit for nav worker')
    progression.add_argument('--corpse-world', nargs=4, type=float,
                             metavar=('MAP', 'X', 'Y', 'Z'),
                             help='Optional explicit corpse world override; defaults to Lua corpse marker')
    progression.add_argument('--spawns-db')
    progression.add_argument('--check-data', action='store_true',
                             help='Run full data preflight only; no game input')
    progression.add_argument('--interact-key', choices=['f','g'], default='f')
    progression.add_argument('--enable-input', action='store_true')
    progression.add_argument('--countdown', type=float, default=5)
    progression.add_argument('--monitor', type=int, default=0)
    progression.add_argument('--pid', type=int)
    progression.add_argument('--max-kills', type=int, default=18,
                             help='Bound the objective hunt kill count')
    progression.add_argument('--collect-max-kills', type=int, default=40,
                             help='Bound kills while collecting quest item drops')
    progression.add_argument('--max-seconds', type=float, default=900,
                             help='Bound the objective hunt duration')
    progression.add_argument('--scan-yards', type=float, default=35.,
                             help='Proactive ranged pull radius (12..35 yd); object awareness scans 50 yd')
    progression.add_argument('--max-cycles', type=int, default=80,
                             help='Stop after this many cycles in a row that got nothing done (1..250)')
    progression.add_argument('--no-town-start', dest='town_start', action='store_false',
                             help='Skip the run-start town visit (sell, restock potions, train)')
    progression.add_argument('--no-update', dest='self_update', action='store_false',
                             help='Run the version in this folder; do not fetch newer ones')
    # Live 20261228-074748: it ended his run at eight in the morning.
    progression.add_argument('--auto-minutes', type=lambda _: inf, default=inf,
                             help='No longer used: he runs until you stop him')
    progression.add_argument('--no-hud', action='store_true',
                             help='Disable click-through Goal/Action overlay')
    progression.add_argument('--fight-gray', action='store_true',
                             help='Fight gray (far lower level) creatures met on the way instead of '
                                  'running past them; gray creatures the current quest needs are '
                                  'always fought')
    progression.set_defaults(func=_run_progress)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wotlkbuddy")
    sub = register_reference_command(parser.add_subparsers(dest="command", required=True))
    demo = sub.add_parser("simulate", help="Run offline grinding simulation")
    demo.add_argument("--ticks", type=int, default=20)
    demo.add_argument("--profile", help="Optional XML hotspots profile")
    demo.set_defaults(func=_run_demo)
    quest = sub.add_parser('quest-simulate', help='Simulate a quest chain (offline only)')
    quest.add_argument('--profile', default='examples/example_quest.xml')
    quest.add_argument('--ticks', type=int, default=100)
    quest.set_defaults(func=_quest_demo)
    qprofile = sub.add_parser('quest-profile', help='Parse and validate quest actions')
    qprofile.add_argument('profile')
    qprofile.set_defaults(func=_inspect_quest_profile)
    audit = sub.add_parser('profile-audit',
                           help='Inspect real CopilotBuddy quest XML (offline)')
    auditor = audit.add_mutually_exclusive_group(required=True)
    auditor.add_argument('--profile')
    auditor.add_argument('--profiles-root')
    audit.add_argument('--race', choices=MAGE_RACES, required=True)
    audit.add_argument('--level', type=int, default=8)
    audit.add_argument('--limit', type=int, default=15)
    audit.set_defaults(func=_profile_audit)
    mageplan = sub.add_parser('mage-plan',
                             help='Read-only next-action plan for a live Mage')
    mp_source = mageplan.add_mutually_exclusive_group(required=True)
    mp_source.add_argument('--profile')
    mp_source.add_argument('--profiles-root')
    mageplan.add_argument('--race', choices=MAGE_RACES,
                          help='Override the race read from the live character')
    mageplan.add_argument('--world-map-id', type=int,
                          help='Optional verified world map ID (NOT zone UI map index)')
    mageplan.add_argument('--countdown', type=float, default=5)
    mageplan.add_argument('--monitor', type=int, default=0)
    mageplan.set_defaults(func=_mage_plan)
    _add_run_parser(sub)
    np = sub.add_parser('nav-plan',
                        help='Read-only NPC world XYZ/spawn audit and optional Detour reference path')
    np.add_argument('--profiles-root', required=True)
    np.add_argument('--spawns-db',
                    help='Optional local DB override. Default: WotLKBuddy datadb snapshot '
                         'or pinned verified native cache download')
    np.add_argument('--race', choices=MAGE_RACES, required=True)
    np.add_argument('--level', type=int, default=1)
    np.add_argument('--quest-id', type=int, default=363)
    np.add_argument('--map-id', type=int, default=0,
                    help='Real world map id (Eastern Kingdoms = 0), NOT map_zone telemetry')
    np.add_argument('--nav-dll', help='x86 Navigation.dll with mmaps folder beside it')
    np.add_argument('--python32', help='Full path to Python x86, with wotlkbuddy installed')
    np.add_argument('--live-player', action='store_true',
                    help='Read current character world XYZ (read-only; no movement)')
    np.add_argument('--countdown', type=float, default=5)
    np.add_argument('--monitor', type=int, default=0)
    np.add_argument('--pid', type=int, help='Wow.exe PID if multiple instances run')
    np.set_defaults(func=_nav_plan)
    _register_world_observation_commands(sub)
    procs = sub.add_parser("processes", help="List local Wow.exe processes (Windows)")
    procs.set_defaults(func=_list_wow)
    profile = sub.add_parser("profile", help="Read and inspect a profile")
    profile.add_argument("profile")
    profile.set_defaults(func=_inspect_profile)
    nav = sub.add_parser("navcheck", help="Load native Navigation.dll (Windows)")
    nav.add_argument("dll")
    nav.set_defaults(func=_check_nav)
    install = sub.add_parser('install-addon', help='Install bundled read-only WoW addon')
    install.add_argument('--wow-dir', required=True,
                         help='WoW 3.3.5a client directory containing Wow.exe')
    install.set_defaults(func=_install_telemetry)
    watch = sub.add_parser('live-watch', help='Read real-client player/quest state from addon screen')
    watch.add_argument('--seconds', type=float, default=30.0)
    watch.add_argument('--interval', type=float, default=0.7)
    watch.add_argument('--monitor', type=int, default=0,
                       help='0 = all displays; 1 = primary display')
    watch.set_defaults(func=_live_watch)
    _register_live_status(sub)
    args = parser.parse_args(argv)
    if getattr(args, "ticks", 0) < 0:
        parser.error("--ticks must be nonnegative")
    from wotlkbuddy.live import self_update
    if self_update.keeper_wanted(args):
        return self_update.keep_running(sys.argv[1:] if argv is None else argv,
                                        root=self_update.checkout())
    return execute_cli_command(args)


def execute_cli_command(args):
    if hasattr(args, 'profiles_root') and not args.profiles_root and args.func is _run_progress:
        args.profiles_root = str(bundled_questing_profiles())
    from wotlkbuddy.live.console_log import mirror_output, start_run_log
    if args.func is _run_progress:
        # Open the run log first, so the startup data check is in it too.
        from pathlib import Path
        from wotlkbuddy import __version__
        start_run_log(Path.cwd() / 'logs', version=__version__)
    with elapsed_console(enabled=args.func is _run_progress), mirror_output():
        try:
            if args.func is _run_progress and (args.only == 'continuous' or
                    getattr(args, 'check_data', False)):
                from wotlkbuddy.questing.data_preflight import preflight
                preflight(args, log_console)
                if getattr(args, 'check_data', False):
                    return 0
            args.func(args)
        except (OSError, ValueError, RuntimeError, ImportError) as exc:
            log_console(f"Error: {exc}")
            import traceback
            from wotlkbuddy.live import console_log
            console_log.write_details(''.join(traceback.format_exception(exc)))
            from wotlkbuddy.live import self_update
            his_doing = any(word in str(exc).casefold() for word in ('escape', 'focus', 'foreground'))
            return self_update.REFUSED if self_update.kept() and not his_doing else 1
        except Exception as exc:        # not one of the bot's own refusals: a fault in its code
            from wotlkbuddy.live import console_log, self_update
            if not self_update.kept():
                raise
            console_log.log_fault(exc)
            self_update.let_go_of_keys()
            return self_update.FAULT
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
