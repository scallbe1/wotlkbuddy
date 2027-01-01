"""Session-local hunt service wiring and progress accounting."""
from __future__ import annotations

from functools import partial
from dataclasses import dataclass
from typing import Callable

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.codec import ClientTelemetry
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.hunt_objective_state import HuntObjectiveState
from wotlkbuddy.questing.hunt_retry import HuntRouteState, share_retreat_budget
from wotlkbuddy.questing.hunt_loot import LootStats
from wotlkbuddy.questing.hunt_engagement import BlockedEngagements
from wotlkbuddy.questing.hunt_telemetry import HuntTelemetry


@dataclass
class HuntProgress:
    kills: int = 0
    last_target: int = 0
    observed: object | None = None

    def record_kill(self, expected: int) -> None:
        self.kills += 1
        self.last_target = expected

    def objective_index(self) -> int:
        if self.observed is None:
            raise LiveControlError('No observed hunt objective for loot verification')
        return self.observed.index


@dataclass
class HuntServices:
    progress: HuntProgress
    objectives: HuntObjectiveState
    routes: HuntRouteState
    loot_stats: LootStats
    blocked: BlockedEngagements
    unhittable_guids: set[str]
    unhittable_positions: list[Vec3]
    telemetry: HuntTelemetry
    navigate: Callable
    approach_unhittable_target: Callable
    clear_remaining_aggro: Callable
    attack: Callable
    loot: Callable
    drain_travel_corpses: Callable


def wire_hunt_navigation(telemetry, routes, *, pid, nav, world_position, travel):
    """Bind navigation, patrol evacuation and measured terrain history."""
    from wotlkbuddy.questing.hunt_navigation import navigate_hunt
    from wotlkbuddy.questing.elite_evacuation import hunt_move_with_evacuation
    driver=telemetry.driver
    def recover_corridor_resources(state):
        # A camp that only blocked current mana is cleared by drinking, not by
        # sitting.  Conjured water heals while standing and the corridor gate
        # re-checks hostiles on the next pass; in the level 17 run
        # 20261209-132051 the Dalaran crate route was refused 13 times at mana
        # 477/850 and water was consumed 15 seconds after the objective was
        # abandoned.  A full rest stays the fallback for the case where
        # consumables genuinely cannot close the gap.
        from time import sleep
        from wotlkbuddy.questing.recovery_rest import (HEALTH_GOAL, MANA_GOAL,
                                                      round_of_supplies)
        state, _, _ = round_of_supplies(state, 0, short=True,
            capture=telemetry.capture, driver=driver, log=telemetry.log,
            sleep=sleep, defend=lambda current: current)
        current = telemetry.capture()
        low_health = current.player.health < HEALTH_GOAL * max(1, current.player.max_health)
        low_mana = current.resources.mana < MANA_GOAL * max(1, current.resources.max_mana)
        return telemetry.rest(state, full=True) if (low_health or low_mana) else state
    driver.recover_corridor_resources = recover_corridor_resources

    def run(current,dest,**options):
        return navigate_hunt(current,dest,pid=pid,guid=telemetry.guid,quest_id=telemetry.quest_id,
            capture=telemetry.capture,driver=driver,nav=nav,world_position=world_position,
            guard=telemetry.guard,fresh=telemetry.fresh,travel=travel,
            max_seconds=telemetry.max_seconds,now=telemetry.now,started=telemetry.started,
            log=telemetry.log,**options)

    def navigate(s: ClientTelemetry, dest: Vec3, *, camp_transit=False, approach_path=None, preserve_approach=False) -> ClientTelemetry:
        result=hunt_move_with_evacuation(s,driver=driver,nav=nav,capture=telemetry.capture,
            guard=telemetry.guard,world_position=world_position,log=telemetry.log,
            anchors=routes.terrain.anchors,
            move=lambda current:run(current,dest,camp_transit=camp_transit,
                approach_path=approach_path,preserve_approach=preserve_approach),
            escape_move=lambda current,path:run(current,path[-1],approach_path=path))
        if (getattr(driver,'awareness',None) is not None and not result.player.in_combat
                and not result.player.dead and routes.terrain.failures==0):
            routes.terrain.remember(world_position(result)[1])
        return result
    return navigate


def wire_hunt_services(*, capture, driver, guid, quest_id, started, max_seconds,
                       now, sleep, log, pid, nav, target_xyz, world_position,
                       travel, collect_items) -> HuntServices:
    """Create the original hunt services and shared state exactly once per hunt."""
    objectives = HuntObjectiveState()
    progress = HuntProgress()
    routes = HuntRouteState()
    # Retreats are paid for by the objective: the second attempt at the same
    # camp must not start with a fresh allowance.
    share_retreat_budget(driver, routes, quest_id)
    if getattr(driver,'hunt_terrain',None) is not None:
        routes.terrain=driver.hunt_terrain
    from wotlkbuddy.questing.hunt_loot import LootStats, loot_corpse
    loot_stats = LootStats()
    # Share exact GUID exclusions with proactive path scanning.
    unhittable_guids = getattr(driver, 'blocked_combat_guids', None)
    if unhittable_guids is None:
        unhittable_guids = set()
        driver.blocked_combat_guids = unhittable_guids
    unhittable_positions: list[Vec3] = []
    blocked = BlockedEngagements()
    telemetry = HuntTelemetry(
        capture=capture, driver=driver, guid=guid, quest_id=quest_id,
        started=started, max_seconds=max_seconds, now=now, sleep=sleep, log=log)
    guard, fresh, qlog = telemetry.guard, telemetry.fresh, telemetry.qlog

    navigate=wire_hunt_navigation(telemetry,routes,pid=pid,nav=nav,
        world_position=world_position,travel=travel)

    from wotlkbuddy.questing.hunt_firing import recover_firing_position
    from wotlkbuddy.questing.perimeter_search import into_view, perimeter_reposition, MAX_PERIMETER_STEPS
    perimeter_enabled=getattr(driver,'awareness',None) is not None

    reposition = partial(perimeter_reposition,driver=driver,nav=nav,navigate=navigate,world_position=world_position,
        target_xyz=target_xyz,capture=capture,guard=guard,searches=routes.terrain.perimeter_searches,log=log)

    def approach_unhittable_target(
        s: ClientTelemetry, target_guid: str, entry: int, attempt: int, *, prefer_close=False,
    ) -> tuple[ClientTelemetry, bool]:
        if attempt == 0 and not prefer_close and perimeter_enabled:
            # Live 20261219-021955: Captain Dargol 30 yards off and 4 yards
            # down the crypt stairs; the Frostbolt had no line of sight and the
            # sideways perimeter search found no new sector. The first try now
            # walks down the actual path toward him, then searches sideways.
            log('No damage from here; first stepping closer along the path to the target')
            s, moved = approach_unhittable_target(s, target_guid, entry, attempt, prefer_close=True)
            if moved or s.player.in_combat:
                return s, moved
        if not prefer_close and perimeter_enabled:
            return reposition(s,target_guid,entry,attempt)
        return recover_firing_position(
            s, target_guid, entry, attempt, nav=nav, driver=driver, capture=capture,
            world_position=world_position, target_xyz=target_xyz, pid=pid,
            quest_id=quest_id, travel=travel, guard=guard, fresh=fresh,
            max_seconds=max_seconds, started=started, now=now, sleep=sleep, log=log,
            prefer_close=prefer_close)

    def clear_remaining_aggro(s: ClientTelemetry) -> ClientTelemetry:
        if not s.player.in_combat:
            return s
        log('Active encounter: suspending quest work until verified attackers are cleared')
        callback = getattr(driver, 'on_aggro', None)
        if callable(callback):
            callback(s)
            s = capture()  # retain this hunt's journal/inventory view
        else:
            from wotlkbuddy.questing.defense import defend_against_aggro
            s = defend_against_aggro(initial=s, capture=capture, driver=driver,
                                     log=log, sleep=sleep)
        guard(s)
        if s.player.in_combat:
            raise LiveControlError('Defensive encounter did not clear combat')
        return s

    from wotlkbuddy.questing.hunt_attack import attack_target

    def attack(s: ClientTelemetry, expected: int, objective_index: int,
               previous_credit: tuple[int, int] | None) -> ClientTelemetry:
        if perimeter_enabled:
            s = into_view(s, expected, world_position, target_xyz, clear_remaining_aggro, log, reposition)
        return attack_target(
            s, expected, objective_index, previous_credit, driver=driver,
            guard=guard, fresh=fresh, qlog=qlog,
            clear_remaining_aggro=clear_remaining_aggro,
            approach_unhittable_target=approach_unhittable_target,
            collect_items=collect_items, record_kill=progress.record_kill, log=log,
            max_firing_approaches=MAX_PERIMETER_STEPS if perimeter_enabled else 2)

    def loot(s: ClientTelemetry, corpse: Vec3 | None,
             dead_guid: str, expected_entry: int) -> ClientTelemetry:
        return loot_corpse(
            s, corpse, dead_guid, expected_entry, driver=driver,
            capture=capture, guard=guard, fresh=fresh, world_position=world_position,
            target_xyz=target_xyz, pid=pid, nav=nav, travel=travel, quest_id=quest_id,
            max_seconds=max_seconds, now=now, started=started, sleep=sleep,
            collect_items=collect_items, tracked_item_id=lambda: objectives.active_tracked_item,
            objective_index=progress.objective_index, qlog=qlog, stats=loot_stats, log=log)

    def drain_travel_corpses(s):
        drain=getattr(driver,'drain_encounter_loot',None)
        if callable(drain):
            drain(s)
            return capture()  # shared loot callback may return unadapted journal
        pending=getattr(driver,'defeated_corpses',None)
        if not isinstance(pending,dict) or s.player.in_combat:
            return s
        for corpse_guid,(entry,name) in list(pending.items())[:8]:
            if s.player.in_combat:
                break
            if s.player.target_guid!=corpse_guid and name:
                select=getattr(driver,'target_objective_name',None)
                if callable(select) and select(name):
                    s=fresh(s)
            s=loot(s,None,corpse_guid,entry)
            pending.pop(corpse_guid,None)
        return s
    return HuntServices(progress, objectives, routes, loot_stats, blocked,
                        unhittable_guids, unhittable_positions, telemetry,
                        navigate, approach_unhittable_target, clear_remaining_aggro,
                        attack, loot, drain_travel_corpses)
