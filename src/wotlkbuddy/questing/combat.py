"""Attended, profile-driven Mage kill-objective executor (WoW 3.3.5a).

NPC IDs/counts and hotspots come from profile XML + the spawn database, not
quest-specific logic. Live target GUID, HP, quest progression and buff state
come from the addon. This is experimental: one bounded, supervised session;
any unexpected enemy, no progress, combat state or uncertain target aborts.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from math import isfinite
from time import monotonic, sleep as real_sleep
from typing import Callable

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.profile import QuestingProfile
from wotlkbuddy.questing.worlddata import (
    CreatureSpawnDatabase, Spawn, nearest_objective_spawns, distant_objective_spawns)
from wotlkbuddy.live.codec import ClientTelemetry
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_position import (
    verified_live_position, verified_target_position)
from wotlkbuddy.live.world_travel import follow_world_path
from wotlkbuddy.live.faction_catalog import faction_of


class UnhittableMobError(LiveControlError):
    """Verified quest target remains unharmed after bounded cast/move recovery."""

    def __init__(self, target_guid: str, reason: str):
        self.target_guid = target_guid
        super().__init__(reason)


@dataclass(frozen=True)
class HuntReport:
    quest_id: int
    character: str
    targets_defeated: int
    objectives_complete: bool
    status: str
    last_target_entry: int = 0
    last_description: str = ''
    loot_attempts: int = 0
    loot_confirmed: int = 0
    loot_skipped: int = 0
    collected_items: tuple[tuple[int, int, int], ...] = ()

    def to_dict(self) -> dict:
        return asdict(self)


def creature_entry_from_guid(guid: str) -> int:
    """3.3.5a creature GUID layout: high F130 + six-digit template entry."""
    import re
    if not re.fullmatch(r'0xF130[0-9a-fA-F]{12}', guid, re.IGNORECASE):
        return 0
    return int(guid[6:12], 16)


def realm_objective_matches(spec,observed):
    name=getattr(spec,'realm_journal_name','')
    return not name or (observed.description.rpartition(':')[0].strip().casefold()==name.casefold()
                        and (objective_progress(observed.description) or (None,None))[1]==spec.count)



def profile_journal(spec, journal):
    """The journal entry with exploration rows the profile does not list left out.

    A quest's journal can carry an 'Enter the area' row (kind 'event') the
    Honorbuddy profile has no objective for: The Dead Fields shows 'Enter the
    Dead Fields' above 'Essence of Nightlash: 0/1' (live 20261213), and the
    count mismatch made the quest look unworkable. Walking to the objective
    (Nightlash is summoned in the Dead Fields) completes it on the way.
    """
    if spec is None or journal is None:
        return journal
    from wotlkbuddy.questing.kill_order import rows_in_profile_order
    return named_rows(spec, journal) or rows_in_profile_order(spec, _without_extra_events(spec, journal))


def named_rows(spec, journal):
    """The journal entry cut to the rows a plan from the realm names, in the plan's order.

    Such a plan can be one stage of the quest (quest_ways): what is left after
    it is the next plan's.
    """
    from wotlkbuddy.questing.quest_ways import row_name
    names = [getattr(o, 'realm_journal_name', '').casefold() for o in spec.objectives]
    if not names or not all(names):
        return None
    rows = [next((r for r in journal.objectives if row_name(r) == name), None) for name in names]
    if None in rows or tuple(rows) == tuple(journal.objectives):
        return None
    from dataclasses import replace
    return replace(journal, objectives=tuple(rows))


def rest_of_the_quest(snap, quest_id, rows):
    """The journal has rows beside these: with these done, his stage of the quest is."""
    quest = next((q for q in snap.quests if q.quest_id == quest_id), None)
    return quest is not None and len(quest.objectives) > len(rows)


def _without_extra_events(spec, journal):
    rows = tuple(journal.objectives)
    extra = len(rows)-len(spec.objectives)
    if extra <= 0:
        return journal
    kind = lambda r: str(getattr(r, 'kind', '')).lower()
    events = [r for r in rows if kind(r) == 'event']
    if len(events) != extra:
        return journal
    from dataclasses import replace
    return replace(journal, objectives=tuple(r for r in rows if kind(r) != 'event'))

def next_kill_objective(profile: QuestingProfile, snap: ClientTelemetry, quest_id: int):
    """Use XML objective ordering and quest journal's observed completion bits.

    If the journal and profile cannot be reconciled, do not choose a mob ID.
    """
    spec = next((q for q in profile.quests if q.quest_id == quest_id), None)
    journal = profile_journal(spec, next((q for q in snap.quests if q.quest_id == quest_id), None))
    if spec is None or journal is None:
        raise LiveControlError(f'Quest {quest_id} lacks a profile spec or journal entry')
    if journal.complete:
        return None
    if len(spec.objectives) != len(journal.objectives) or not journal.objectives:
        raise LiveControlError('Objective count/order not verified between XML and journal')
    unfinished = []
    for index,(objective, observed) in enumerate(zip(spec.objectives, journal.objectives)):
        if not realm_objective_matches(objective,observed):
            raise LiveControlError('Realm objective name or count conflicts with live journal')
        if observed.done:
            continue
        if objective.kind != 'KillMob' or objective.entry <= 0 or objective.count <= 0:
            if unfinished:
                break
            if index and objective.kind in ('CollectItem','UseObject') and any(o.kind=='KillMob' for o in spec.objectives[:index]):
                return None  # completed kill stage; live journal decides next stage
            raise LiveControlError('Next objective is not a supported KillMob objective')
        if observed.kind.lower() not in ('monster','killmob','kill',''):
            if unfinished:
                break
            raise LiveControlError(f'Journal objective type unexpected: {observed.kind}')
        unfinished.append((objective, observed))
    if unfinished:
        from wotlkbuddy.questing.kill_order import comes_later, reachable_first
        level = getattr(snap.player, 'level', None)
        now = [pair for pair in unfinished if comes_later(pair[0].entry, level) is None]
        return reachable_first(now) if now else None    # the others wait until he is higher
    if rest_of_the_quest(snap, quest_id, journal.objectives):
        return None
    raise LiveControlError('Objective flags all complete but quest not marked complete; refusing to guess')


def next_collect_objective(
    profile: QuestingProfile, snap: ClientTelemetry, quest_id: int, *,
    item_names: dict[int, str] | None = None,
):
    """Select source-profile CollectItem order, binding item to journal by name.

    Honorbuddy QuestOrder can list item IDs in a different order from <Quest>
    objective definitions and the live quest journal. Never associate an
    item ID with a journal objective merely by tuple position.
    The client-reported GetItemInfo name binds the exact ItemId to a unique
    GetQuestLogLeaderBoard description; before that name is available this
    function returns a *provisional* candidate for tracking, not combat.
    """
    quest_spec = next((q for q in profile.quests if q.quest_id == quest_id), None)
    journal = profile_journal(quest_spec, next((q for q in snap.quests if q.quest_id == quest_id), None))
    if quest_spec is None or journal is None:
        raise LiveControlError(
            f'Quest {quest_id} lacks XML Quest specs or active journal entry')
    if journal.complete:
        return None
    if (not quest_spec.objectives or
            len(quest_spec.objectives) != len(journal.objectives)):
        raise LiveControlError('CollectItem XML/journal objective count mismatch')
    from wotlkbuddy.questing.mixed_objectives import collection_stage_allowed
    item_specs = tuple(obj for obj in quest_spec.objectives if obj.kind == 'CollectItem')
    item_rows = tuple(obj for obj in journal.objectives if obj.kind.lower() == 'item')
    other_specs = tuple(obj for obj in quest_spec.objectives if obj.kind != 'CollectItem')
    other_rows = tuple(obj for obj in journal.objectives if obj.kind.lower() != 'item')
    if (not item_specs or len(item_specs) != len(item_rows)
            or len(other_specs) != len(other_rows)
            or not collection_stage_allowed(quest_spec, journal, other_specs, other_rows)):
        from wotlkbuddy.questing.mixed_objectives import UnsupportedMixedObjective
        raise UnsupportedMixedObjective(
            'Mixed non-collection quest objectives require a separate executor')
    counts = {obj.count for obj in item_specs}
    for observed in item_rows:
        parsed = objective_progress(observed.description)
        if (observed.kind.lower() != 'item' or parsed is None
                or parsed[1] not in counts or
                not 0 <= parsed[0] <= parsed[1] or parsed[1] > 200):
            raise LiveControlError(
                'Live item journal objective type/count conflicts with XML')

    by_id = {obj.entry: obj for obj in item_specs}
    if len(by_id) != len(item_specs):
        raise LiveControlError('Duplicate item IDs in XML quest spec')
    ordered = tuple(dict.fromkeys(
        step.entry for step in profile.steps
        if step.kind == 'objective' and step.quest_id == quest_id
        and step.objective_type == 'CollectItem' and step.supported))
    if not ordered or set(ordered) != set(by_id):
        raise LiveControlError(
            'Horde QuestOrder and Quest item objectives disagree')
    names = dict(item_names or {})
    if snap.tracked_item_id is not None and snap.tracked_item_name:
        names[snap.tracked_item_id] = snap.tracked_item_name
    for item_id in ordered:
        spec = by_id[item_id]
        item_name = names.get(item_id)
        if item_name:
            matched = [obj for obj in item_rows
                       if obj.description.rpartition(':')[0].strip().casefold()
                       == item_name.strip().casefold()]
            if len(matched) != 1:
                raise LiveControlError(
                    f'Item {item_id} name {item_name!r} cannot uniquely '
                    'match live quest journal objective')
            observed = matched[0]
            counts_for_item = objective_progress(observed.description)
            if counts_for_item is None or counts_for_item[1] != spec.count:
                raise LiveControlError('Named item objective count mismatch')
            if observed.done:
                continue
            return spec, observed
        # Item is not yet name-bound. This candidate only authorizes
        # /wbttrack <ItemId>; the caller must rebind before any combat.
        candidate = next((obj for obj in item_rows
                          if not obj.done and
                          objective_progress(obj.description)[1] == spec.count),
                         None)
        if candidate is not None:
            return spec, candidate
    if item_rows and all(row.done for row in item_rows) and any(not row.done for row in other_rows):
        return None  # verified collection stage complete; hand off to next executor
    if item_rows and all(row.done for row in item_rows) and rest_of_the_quest(snap, quest_id, journal.objectives):
        return None
    raise LiveControlError(
        'No pending CollectItem stage can be verified against live journal')


def objective_progress(description: str) -> tuple[int, int] | None:
    import re
    match = re.search(r'(\d+)\s*/\s*(\d+)\s*$', description)
    return (int(match.group(1)), int(match.group(2))) if match else None


def hunt_kill_objectives(
    *, profile: QuestingProfile, quest_id: int, pid: int,
    capture: Callable[[], ClientTelemetry], driver,
    nav, spawns: CreatureSpawnDatabase,
    max_seconds: float = 900, max_kills: int = 18,
    sleep: Callable[[float], None] = real_sleep,
    now: Callable[[], float] = monotonic,
    log: Callable[[str], None] = lambda _: None,
    target_xyz: Callable[[ClientTelemetry], Vec3] | None = None,
    world_position: Callable[[ClientTelemetry], tuple[int, object]] | None = None,
    travel: Callable[..., object] = follow_world_path,
    collect_items: bool = False,
    reference_search_points: tuple[Spawn, ...] = (),
) -> HuntReport:
    """Execute a single profile's remaining kill objectives until done or bounded abort.

    Does not accept/turn in quests, loot across an unverified GUID, resurrect,
    fight unrelated enemies, or continue blindly after target selection fails.
    """
    if not 60 <= max_seconds <= 3600 or not 1 <= max_kills <= 100:
        raise ValueError('Invalid hunt limits')
    # An explicitly sourced world location is *search-only*, never evidence
    # of a live spawn. Bound it to at most 4 positive creature IDs. Normal
    # objectives continue to require entries returned from CreatureSpawns.db.
    if (len(reference_search_points) > 4 or
            any(not isinstance(point, Spawn) or
                not 0 < point.entry < 2**24 or
                point.map_id != 0 or
                any(not isfinite(value)
                    for value in (point.x,point.y,point.z))
                for point in reference_search_points)):
        raise ValueError('Invalid bounded sourced reference search points')
    target_xyz = target_xyz or (lambda s: verified_target_position(s, pid=pid))
    world_position = world_position or (lambda s: verified_live_position(s, pid=pid))
    first = capture()
    guid = first.player.guid
    if (not guid or first.truncated or first.resources is None or
            first.resources.class_token.upper() != 'MAGE' or
            faction_of(first.resources.race_token) is None or
            first.mage_buffs is None or first.combat_target is None or
            first.player.dead):
        raise LiveControlError('Live Mage combat telemetry missing; update addon and /reload')
    if not nav.ping():
        raise LiveControlError('Navmesh worker is unavailable')
    started = now()
    from wotlkbuddy.questing.hunt_session import wire_hunt_services
    services = wire_hunt_services(
        capture=capture, driver=driver, guid=guid, quest_id=quest_id,
        started=started, max_seconds=max_seconds, now=now, sleep=sleep,
        log=log, pid=pid, nav=nav, target_xyz=target_xyz,
        world_position=world_position, travel=travel, collect_items=collect_items)
    from wotlkbuddy.questing.recorded_clear import clear_for_quest
    clear_for_quest(services, profile, quest_id, next_collect_objective if collect_items else next_kill_objective,
                    driver=driver, nav=nav, travel=travel, world_position=world_position)
    return _run_hunt(
        services=services, profile=profile, quest_id=quest_id, pid=pid,
        capture=capture, driver=driver, nav=nav, spawns=spawns, max_kills=max_kills,
        sleep=sleep, now=now, log=log, target_xyz=target_xyz, world_position=world_position,
        collect_items=collect_items, reference_search_points=reference_search_points)


def remember_named_objective(driver, spawns, allowed_sources, routes=None, nav=None):
    """The kill objective's only source entry, for recorded corridors that
    reach a named creature (see hunt_navigation.named_target)."""
    if routes is not None:
        from wotlkbuddy.questing.loners import hunt_loners
        hunt_loners(driver, spawns, allowed_sources, routes, nav)
    try:
        driver.named_objective = ((allowed_sources[0], spawns)
                                  if len(allowed_sources) == 1 else None)
    except AttributeError:
        pass


def _run_hunt(*, services, profile, quest_id, pid, capture, driver, nav, spawns,
              max_kills, sleep, now, log, target_xyz, world_position,
              collect_items, reference_search_points) -> HuntReport:
    """Coordinate a bounded hunt using prepared services and verified snapshots."""
    from wotlkbuddy.questing.hunt_engagement import prepare_engagement, execute_engagement
    from wotlkbuddy.questing.bag_pressure import require_pull_space
    from wotlkbuddy.questing.hunt_retry import run_spawn_route, select_spawn_goal
    from wotlkbuddy.questing.hunt_targeting import acquire_hunt_target
    from wotlkbuddy.questing.hunt_search import search_spawn_candidates
    progress, objectives, routes = services.progress, services.objectives, services.routes
    loot_stats, blocked = services.loot_stats, services.blocked
    unhittable_guids, unhittable_positions = services.unhittable_guids, services.unhittable_positions
    guard, fresh, qlog = services.telemetry.guard, services.telemetry.fresh, services.telemetry.qlog
    rest, buffs = services.telemetry.rest, services.telemetry.buffs
    navigate, clear_remaining_aggro = services.navigate, services.clear_remaining_aggro
    attack, loot, drain_travel_corpses = services.attack, services.loot, services.drain_travel_corpses
    for iteration in range(max_kills * 6):
        s = capture()
        guard(s)
        if not s.player.in_combat:
            s=drain_travel_corpses(s)
        current_objective = objectives.current(profile, s, quest_id, collect_items=collect_items)
        if current_objective is None:
            collected = objectives.finalize(s, collect_items=collect_items)
            return HuntReport(
                quest_id, s.player.name, progress.kills, True, 'objectives_complete',
                progress.last_target, objectives.last_description,
                loot_stats.attempts, loot_stats.confirmed, loot_stats.skipped,
                collected)
        require_pull_space(s)
        if progress.kills >= max_kills:
            raise LiveControlError('Kill limit reached before objective completion')
        spec, observed = current_objective
        progress.observed = observed
        prepared = objectives.prepare(
            s, current_objective, collect_items=collect_items, profile=profile,
            quest_id=quest_id, driver=driver, fresh=fresh, log=log)
        if prepared is None:
            continue
        s, spec, observed, allowed_sources = prepared
        progress.observed, expected = observed, allowed_sources[0]
        remember_named_objective(driver, spawns, allowed_sources, routes, nav)
        s = rest(s,full=bool(routes.route_replans and len(allowed_sources)==1))
        s = buffs(s)
        if (s.player.health/max(1,s.player.max_health) < .70 or
                s.resources.mana/max(1,s.resources.max_mana) < .45):
            s = rest(s)  # Buffs can consume mana.
        if s.player.in_combat:
            s = clear_remaining_aggro(s)
            continue
        elif (s.combat_target and
              s.combat_target.entry_id not in allowed_sources):
            driver.chat('/cleartarget')
            s = fresh(s)

        require_pull_space(s)
        s = acquire_hunt_target(
            s, driver=driver, spec=spec, allowed_sources=allowed_sources,
            unhittable_guids=unhittable_guids, force_spawn_search=routes.force_spawn_search,
            world_position=world_position, fresh=fresh, log=log,
            creature_entry_from_guid=creature_entry_from_guid, terrain=routes.terrain, nav=nav)
        if routes.terrain.retreat(s,routes=routes,world_position=world_position,
                navigate=navigate,nav=nav,driver=driver,now=now,log=log):
            continue

        if s.player.in_combat:
            s = clear_remaining_aggro(s)
            continue
        s, expected, corpse_xyz, decision = prepare_engagement(
            s, expected, routes=routes, allowed_sources=allowed_sources,
            unhittable_guids=unhittable_guids, unhittable_positions=unhittable_positions,
            target_xyz=target_xyz, world_position=world_position, driver=driver,
            navigate=navigate, capture=capture, guard=guard,
            clear_remaining_aggro=clear_remaining_aggro, fresh=fresh, now=now, log=log,
            nav=nav, reposition=services.approach_unhittable_target)
        if decision == 'rest':
            log('Pull resource-gated; restoring resources here and retaining the objective')
            rest(s,full=True)
            continue
        if decision == 'retry':
            continue
        if decision == 'attack':
            require_pull_space(s)
            execute_engagement(
                s, expected, corpse_xyz, blocked=blocked,
                unhittable_guids=unhittable_guids, unhittable_positions=unhittable_positions,
                objectives=objectives, collect_items=collect_items, spec=spec, observed=observed,
                qlog=qlog, attack=attack, capture=capture, guard=guard, driver=driver,
                fresh=fresh, clear_remaining_aggro=clear_remaining_aggro, loot=loot, log=log)
            continue

        # No eligible target ready. Search locations are not live target proof.
        routes.force_spawn_search=False
        _pid, world = world_position(s)
        from wotlkbuddy.questing.elite_avoidance import static_patrols
        search = search_spawn_candidates(
            spawns=spawns, world=world, spec=spec, allowed_sources=allowed_sources,
            expected=expected, refresh_rounds=routes.refresh_rounds,
            unhittable_positions=unhittable_positions, failed_navigation=routes.failed_navigation,
            reference_search_points=reference_search_points, collect_items=collect_items,
            nearest_objective_spawns=nearest_objective_spawns,
            distant_objective_spawns=distant_objective_spawns, log=log,
            patrols=static_patrols(driver, world.map_id))
        nearby, reference_only, remote_camp = (
            search.candidates, search.reference_only, search.remote_camp)
        goal = select_spawn_goal(
            s, routes=routes, nearby=nearby, spec=spec, allowed_sources=allowed_sources,
            expected=expected, collect_items=collect_items, rest=rest, sleep=sleep,
            unhittable_guids=unhittable_guids, unhittable_positions=unhittable_positions,
            log=log, driver=driver)
        if goal is None:
            continue
        run_spawn_route(
            s, routes=routes, goal=goal, nearby=nearby, world=world,
            reference_only=reference_only, remote_camp=remote_camp,
            allowed_sources=allowed_sources, driver=driver, nav=nav, now=now,
            rest=rest, fresh=fresh, clear_remaining_aggro=clear_remaining_aggro,
            navigate=navigate, capture=capture, guard=guard, world_position=world_position,
            pid=pid, drain_travel_corpses=drain_travel_corpses, log=log,spawns=spawns)
    raise LiveControlError('Bounded spawn-search iteration limit reached')
