"""Live wiring for capture quests (see capture_quests.py)."""
from time import monotonic, sleep as real_sleep

from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.capture_quests import (CAPTURE_TRIES, CaptureFailed, ObjectMissing, pending_capture,
                                                run_capture)

OBJECT_REACH = 5.


def spawn_points_from(db):
    def points(entry, map_id):
        try:
            return tuple(s.position for s in db.find(entry, map_id, 100))
        except (OSError, ValueError, RuntimeError):
            return ()
    return points


def plan_capture(args, state, current, db):
    from wotlkbuddy.questing.quest_metadata import metadata_for
    from wotlkbuddy.questing.quest_priority import active_deferrals
    memory = getattr(args, '_capture_memory', None)
    deferred = active_deferrals(state, getattr(args, '_quest_deferrals', None))
    return pending_capture(state, current, metadata_for(db), spawn_points_from(db),
                           memory if isinstance(memory, dict) else {}, deferred=deferred)


def capture_defender(defend, stop_check, log):
    """The defensive fight, handing control back when it cannot go on.

    Live 20261214-013113: once the Rift Spawn stunned itself at 1 HP the
    defence could no longer name a living attacker and raised; the session's
    aggro recovery then held control for the whole 30-second stun, and the
    Chest of Containment Coffers was never used. The capture loop decides
    what comes next instead.
    """
    def guarded(state):
        try:
            defend(state)
        except LiveControlError as exc:
            stop_check()
            log(f'Capture quest: the defence stopped ({exc}); looking for a worn-down creature')
            return False
        return True
    return guarded


def face_unselected(state, target, *, cap, driver, live, log):
    """Turn toward a creature that Tab targeting cannot select from here.

    Tab only picks what is in front of the camera; a Rift Spawn biting from
    behind stayed unselected until he died (live 20261214-023035).
    """
    from wotlkbuddy.live.face_point import face_point
    keyboard = getattr(driver, 'keyboard', None)
    if keyboard is None or not hasattr(keyboard, 'key_down'):
        return state
    log(f'Capture quest: cannot select the creature at {target.position.distance_to(live["position"](state).position):.0f} '
        'yards; turning to face it')
    try:
        return face_point(target.position, capture=cap, keyboard=keyboard,
                          position=live['position'],
                          stop_requested=driver.emergency_stop_requested)
    except (LiveControlError, KeyError, ValueError) as exc:
        log(f'Capture quest: could not turn to face it ({exc})')
        return state


def looker(*, cap, driver, live, log):
    def look(state):
        from wotlkbuddy.questing.ranged_pull import turn_in_place
        return turn_in_place(state, capture=cap, driver=driver,
                             player_position=lambda s: live['position'](s), log=log)
    return look


# A creature that has not been hurt gives up once its target is past the
# threat radius from its home (AzerothCore CONFIG_THREAT_RADIUS, 60 yards by
# default). Running 40 yards from where he stood left him inside that ring
# (live 20261214-031718), so the flight goes past it from the spawn spots.
LEASH_YARDS = 60.
FLEE_MARGIN = 15.
FLEE_WAIT = 12.            # seconds he waits there for combat to drop


def flee_points(centre, *, radius=LEASH_YARDS + FLEE_MARGIN, directions=8):
    """Points beyond the leash ring around the spawn spots, all the way round."""
    from math import cos, pi, sin
    from wotlkbuddy.game.types import Vec3
    for i in range(directions):
        angle = 2 * pi * i / directions
        yield Vec3(centre.x + radius * cos(angle), centre.y + radius * sin(angle), centre.z)


def path_length(path):
    return sum(a.distance_to(b) for a, b in zip(path, path[1:]))


def flee_route(nav, where, centre):
    """The shortest navmesh route to ground beyond the leash ring, or None."""
    from wotlkbuddy.live.world_travel import validate_nav_path
    best = None
    for point in flee_points(centre):
        try:
            snapped = nav.nearest_point(where.map_id, point) if hasattr(nav, 'nearest_point') else point
            goal = snapped or point
            if goal.distance_to(centre) < LEASH_YARDS + 5:
                continue
            raw = nav.find_path(where.map_id, where.position, goal)
            if not raw or raw[-1].distance_to(goal) > 3:
                continue
            path = validate_nav_path(raw, where.position, goal, max_step=9)
        except (LiveControlError, OSError, ValueError, RuntimeError, TimeoutError):
            continue
        if best is None or path_length(path) < path_length(best):
            best = path
    return best


def escape_sample(cap, live):
    """Telemetry for the walker with combat masked: this walk IS the escape.

    The normal walker stops for every fight; death, identity and map checks
    stay as they are.
    """
    from dataclasses import replace

    def sample():
        snap = cap()
        if snap.player.in_combat and not snap.player.dead:
            snap = replace(snap, player=replace(snap.player, in_combat=False))
        return snap, live['position'](snap)
    return sample


INSTANT_HITS = ('Fire Blast',)


def instant_hit(state, target, *, entry, cap, driver, log):
    """Select the revealed creature and hit it with an instant spell; True when it landed.

    By its memory record when the census saw it; otherwise by Tab, which
    found revealed Rift Spawns in the fights where the census saw nothing
    (live 20261214-041748: one showed on screen, memory listed none).
    """
    if target is not None:
        state = driver.awareness.acquire(state, target.guid, target.entry)
    for _ in range(3):
        t = state.combat_target
        if t is not None and t.entry_id == entry and not t.dead and t.health > 0:
            break
        driver.chat('/targetenemy')
        real_sleep(.35)
        state = cap()
    else:
        log('Capture quest: could not select the revealed creature for an opening hit')
        return state, False
    spell = next((a for a in state.action_spells if a.name in INSTANT_HITS and a.usable
                  and a.cooldown_ms == 0 and a.in_range is True), None)
    if spell is None:
        log('Capture quest: no instant spell ready (or out of range) for an opening hit')
        return state, False
    driver.cast_action_spell(state, spell.spell_id)
    log(f'Capture quest: {spell.name} on it so it keeps chasing')
    real_sleep(.3)
    return state, True


AREA_SPELLS = ('Arcane Explosion',)


_READ_POINTS = {}


def reading_planner(*, nav, cap, live, log):
    def plan(spawns):
        """edge_read_points for these spawns on this map, worked out once per session."""
        from wotlkbuddy.questing.capture_quests import edge_read_points
        where = live['position'](cap())
        map_id = where.map_id
        # Only this town's spots: the realm also has Rift Spawns in Stormwind.
        # The town is the one around the nearest spot, not 150 yards around
        # him: live 20261220-223658 planned from the Magic Quarter, 500 yards
        # off, found '0 of 0' spots, read the Cantation standing on a spawn
        # spot and all six came.
        if spawns:
            nearest = min(spawns, key=lambda p: p.distance_to(where.position))
            spawns = tuple(p for p in spawns if p.distance_to(nearest) <= 150)
        key = (map_id, spawns)
        if key not in _READ_POINTS:
            _READ_POINTS[key] = edge_read_points(nav, map_id, spawns)
            log(f'Capture quest: reading beside each of the {len(spawns)} spawn spots, '
                'on its outer side, least crowded spot first')
        return _READ_POINTS[key]
    return plan


def area_spell(*, driver, log):
    def aoe(state):
        """Cast a ready area spell around him (no target needed); True when cast."""
        spell = next((a for a in state.action_spells if a.name in AREA_SPELLS and a.usable
                      and a.cooldown_ms == 0 and a.key and a.key in '1234567890'), None)
        if spell is None or not hasattr(driver, '_tap'):
            return False
        from wotlkbuddy.questing.interaction import _DIGITS
        driver._tap(_DIGITS[spell.key])
        log(f'Capture quest: {spell.name} on what he cannot target (HP {state.player.health}/'
            f'{state.player.max_health})')
        return True
    return aoe


def rester(*, cap, driver, log):
    def rest(state):
        """Eat and drink to the usual recovery goals (no shopping)."""
        from wotlkbuddy.combat.mage_supplies import maintain_mage_supplies
        from wotlkbuddy.questing.recovery_rest import HEALTH_GOAL, MANA_GOAL
        try:
            maintain_mage_supplies(capture=cap, driver=driver, log=log, sleep=real_sleep,
                                   health_goal=HEALTH_GOAL, mana_goal=MANA_GOAL, restock=False)
        except LiveControlError as exc:
            log(f'Capture quest: rest interrupted ({exc})')
            real_sleep(2.)
    return rest


def fleer(*, cap, driver, nav, live, log):
    def flee(state, spawns=(), *, nova=True, opener=None, draw_entry=None):
        """Run past the leash ring by the navmesh, then wait for combat to drop.

        Escaping: Frost Nova first. Drawing one out: an instant hit on
        `opener` instead, and no Nova, which would hurt (and so unleash)
        every creature around him.
        """
        from wotlkbuddy.live.world_travel import follow_world_path
        if draw_entry is not None:
            state, hit = instant_hit(state, opener, entry=draw_entry, cap=cap, driver=driver, log=log)
            if not hit:
                # Running with nothing hurt only makes every one give up.
                log('Capture quest: nothing hit, so not drawing it out; fighting here')
                return False
        ready = [a for a in state.action_spells if a.name == 'Frost Nova' and a.usable
                 and a.cooldown_ms == 0 and a.key and a.key in '1234567890'] if nova else []
        if ready and hasattr(driver, '_tap'):
            from wotlkbuddy.questing.interaction import _DIGITS
            driver._tap(_DIGITS[ready[0].key])
            log('Capture quest: Frost Nova to root the unseen attacker')
            real_sleep(.4)
        where = live['position'](cap())
        near = [p for p in spawns if p.distance_to(where.position) <= 100] or [where.position]
        from wotlkbuddy.game.types import Vec3
        centre = Vec3(sum(p.x for p in near) / len(near), sum(p.y for p in near) / len(near),
                      sum(p.z for p in near) / len(near))
        path = flee_route(nav, where, centre)
        if not path:
            raise CaptureFailed('An attacker he cannot see and no route out of its reach')
        log(f'Capture quest: running {path_length(path):.0f} yards, beyond {LEASH_YARDS:.0f} yards '
            'from the spawn spots, so it gives up the chase')
        report = follow_world_path(path, sample=escape_sample(cap, live), keyboard=driver.keyboard,
                                   stop_requested=driver.emergency_stop_requested, expected_quest_id=None,
                                   expected_map_id=where.map_id, max_seconds=60, progress=None,
                                   on_aggro=None, on_threat=None,
                                   can_traverse=lambda a, b: nav.segment_clear(where.map_id, a, b))
        reason = getattr(report, 'stopped_reason', 'complete')
        if reason != 'complete':
            log(f'Capture quest: the escape run stopped: {reason}')
        if draw_entry is not None:
            log('Capture quest: out past the leash ring; fighting what followed')
            return True
        snap = cap()
        for _ in range(int(FLEE_WAIT / .5)):
            if snap.player.dead or not snap.player.in_combat:
                break
            real_sleep(.5)
            snap = cap()
        log('Capture quest: ' + ('out of combat; going back to the spawn spots'
                                 if not snap.player.in_combat else 'still in combat after running'))
    return flee


def smooth_walk(*, driver, nav, map_id, log):
    """Walker settings quest travel uses: continuous W, threat scans, progress lines.

    Live 20261214-151106: the capture walk from Brill used the plain walker,
    stopping at every 9-yard waypoint with no console output.
    """
    return dict(keyboard=driver.keyboard, stop_requested=driver.emergency_stop_requested,
                expected_quest_id=None, expected_map_id=map_id, progress=log,
                on_aggro=getattr(driver, 'on_aggro', None), max_aggro_fights=3,
                on_threat=getattr(driver, 'scan_hostiles', None), threat_check_yards=14.,
                waypoint_spacing=18., continuous_forward=True, passive_route_scan=True,
                fast_observe=getattr(driver, 'fast_travel_observe', None),
                replan_path=lambda a, b: nav.find_path(map_id, a, b),
                can_traverse=lambda a, b: nav.segment_clear(map_id, a, b))


def ride_on_the_way(raw, where, point, *, sample, cap, driver, nav, pid, log):
    """Walk to and ride the elevator the route crosses first; True when ridden.

    Live 20261214-045837: after buying potions in Brill he stood at the top of
    the Undercity lift for eighty cycles, each refused with 'Route requires
    unverified vertical transport'; the capture walker never used the lift
    ride that NPC visits and corpse runs use.
    """
    from wotlkbuddy.live.world_travel import follow_world_path, validate_nav_path
    from wotlkbuddy.questing.elevator_ride import RIDE_TRIES, WAIT_MARGIN, elevator_source, ride_elevator
    crossing = elevator_source(raw, where.position, point, where.map_id, log=log)
    if crossing is None or not pid:
        return False
    elevator = crossing.elevator
    wait_at = elevator.landing(crossing.approach, crossing.approach.z, WAIT_MARGIN)
    log(f'The route rides elevator {elevator.entry}; walking to its stop')
    if where.position.distance_to(wait_at) > 1.5:
        path = validate_nav_path(nav.find_path(where.map_id, where.position, wait_at),
                                 where.position, wait_at, max_step=18)
        report = follow_world_path(path, sample=sample, max_seconds=600,
                                   **smooth_walk(driver=driver, nav=nav, map_id=where.map_id, log=log))
        if getattr(report, 'stopped_reason', 'complete') != 'complete':
            log(f'Walk to the elevator stopped: {report.stopped_reason}')
            return True
    ride_elevator(crossing=crossing, keyboard=driver.keyboard, pid=pid, owner=cap().player.guid,
                  seconds=elevator.period_ms / 1000 * RIDE_TRIES * 2 + 20, log=log)
    return True


def capture_walker(*, cap, driver, nav, live, stop_check, log, pid=None):
    stuck = [0]

    def walk(state, where, point):
        """A full navmesh trip, or short steps beside the creature; never a silent stall.

        Live 20261213-233626: after resurrecting 19 yards below the shop the
        short-step walker found no path each time and returned without a
        word; the capture loop asked again and again and he stood still.
        """
        from wotlkbuddy.live.world_travel import follow_world_path, validate_nav_path
        stop_check()
        before = where.position
        if before.distance_to(point) <= 8:
            live['walk'](state, where, point)
        else:
            def sample():
                snap = cap()
                return snap, live['position'](snap)
            try:
                raw = nav.find_path(where.map_id, before, point)
                if ride_on_the_way(raw, where, point, sample=sample, cap=cap, driver=driver,
                                   nav=nav, pid=pid, log=log):
                    stuck[0] = 0
                    return
                path = validate_nav_path(raw, before, point, max_step=18)
            except (LiveControlError, OSError, ValueError, RuntimeError, TimeoutError) as exc:
                raise CaptureFailed(f'No route to the capture spot from here: {exc}') from exc
            log(f'Capture quest: walking {before.distance_to(point):.0f} yards to '
                f'({point.x:.0f}, {point.y:.0f}, {point.z:.0f})')
            report = follow_world_path(path, sample=sample, max_seconds=600,
                                       **smooth_walk(driver=driver, nav=nav, map_id=where.map_id, log=log))
            reason = getattr(report, 'stopped_reason', 'complete')
            if reason != 'complete':
                log(f'Capture quest: walk stopped: {reason}')
        moved = live['position'](cap()).position.distance_to(before)
        stuck[0] = 0 if moved >= .5 else stuck[0] + 1
        if stuck[0] >= 3:
            raise CaptureFailed(f'Stuck {before.distance_to(point):.0f} yards from the capture spot; '
                                'three walks made no progress')
    return walk


LOOT_OPEN_SECONDS = 3.      # a chest's 1-second Opening cast, plus the server's reply


def object_clicker(*, cap, driver, live, pid, fresh, stop_check, mouse, log):
    """click_object for run_capture: find, face, point at and right-click an object."""
    from wotlkbuddy.live.gameobjects import verified_visible_gameobjects
    from wotlkbuddy.live.world_position import WorldPositionError
    from wotlkbuddy.live.world_mouse import world_mouse_probe_points
    from wotlkbuddy.questing.gameobject_quests import collect_object_loot, face_object

    def wait_for(entry, name, near, appear_seconds):
        state, deadline = cap(), monotonic() + appear_seconds
        while True:
            try:
                seen = verified_visible_gameobjects(state, pid=pid, entry=entry, allow_combat=True)
            except WorldPositionError as exc:
                raise CaptureFailed(f'Could not read the {name}: {exc}') from exc
            found = [o for o in seen if o.position.distance_to(near) <= 8]
            if found:
                return state, found
            if monotonic() > deadline:
                raise ObjectMissing(f'The {name} did not appear')
            state = fresh(state, .3)

    def opened(state, name):
        """Live 20261221-005353: the Filled Containment Coffer takes a 1 s
        Opening cast; 0.9 s after the click the loot window was not open yet,
        nothing was looted and the capture was given up."""
        deadline = monotonic() + LOOT_OPEN_SECONDS
        while state.loot_open is not True and monotonic() < deadline:
            state = fresh(state, .2)
        if state.loot_open is not True:
            log(f'Capture quest: the {name} did not open within {LOOT_OPEN_SECONDS:.0f} s')
            return False
        collect_object_loot(state, driver=driver, fresh=fresh)
        return True

    def click_object(entry, name, near, *, appear_seconds=3., loot=False):
        """Right-click the object of this entry beside `near`, tooltip-confirmed;
        with loot, wait for its loot window and take everything."""
        state, found = wait_for(entry, name, near, appear_seconds)
        obj = min(found, key=lambda o: o.position.distance_to(live['position'](state).position))
        where = live['position'](state)
        if obj.position.distance_to(where.position) > OBJECT_REACH:
            live['walk'](state, where, obj.position)
            state = cap()
        state = face_object(state, obj, capture=cap, driver=driver,
                            world_position=lambda s: (pid, live['position'](s)),
                            guard=lambda s: stop_check(), log=log)
        for x, y in world_mouse_probe_points():
            stop_check()
            mouse.move(x, y)
            first = fresh(state, .15)
            if (first.mouse_world_name or '').casefold() != name.casefold():
                state = first
                continue
            again = fresh(first, .15)
            if (again.mouse_world_name or '').casefold() == name.casefold():
                if again.spell_targeting is True:
                    raise CaptureFailed(f'A targeting cursor is up; not clicking the {name}')
                log(f'Capture quest: clicking the {name}')
                mouse.right_click()
                state = fresh(again, .3)
                return opened(state, name) if loot else True
            state = again
        raise CaptureFailed(f'Could not point at the {name} to click it')
    return click_object


def live_primitives(*, cap, driver, nav, pid, log):
    """Item use, fighting and object clicks for run_capture."""
    from wotlkbuddy.combat.runtime import selected_action
    from wotlkbuddy.live.world_mouse import WorldObjectMouse
    from wotlkbuddy.questing.escort_session import live_follow_kwargs
    from wotlkbuddy.questing.summon_quests import item_count
    live = live_follow_kwargs(cap=cap, driver=driver, nav=nav, pid=pid, log=log)
    mouse = WorldObjectMouse(pid=pid)

    def stop_check():
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            raise LiveControlError('Escape pressed or WoW lost focus during the capture')

    def fresh(state, delay=.4):
        stop_check()
        real_sleep(delay)
        for _ in range(8):
            nxt = cap()
            if nxt.sequence != state.sequence:
                return nxt
            real_sleep(.15)
        raise LiveControlError('Telemetry stalled during the capture')

    def have(item):
        return item_count(item, cap=cap, driver=driver)

    def use_item(item):
        stop_check()
        driver.chat(f'/wbttrack {item}')
        for _ in range(10):
            state = cap()
            if state.tracked_item_id == item and state.tracked_item_slot:
                bag, slot = state.tracked_item_slot
                driver.chat(f'/use {bag} {slot}')
                return
            real_sleep(.3)
        raise CaptureFailed(f'Item {item} is not in the bags (or the addon needs reinstalling)')

    def strike(state, target):
        # Unlike the escort's opener this also fights back once combat has
        # started: the revealed creature attacks first.
        state = driver.awareness.acquire(state, target.guid, target.entry)
        if state.player.target_guid != target.guid:
            state = face_unselected(state, target, cap=cap, driver=driver, live=live, log=log)
            state = driver.awareness.acquire(state, target.guid, target.entry)
        if state.player.target_guid != target.guid:
            real_sleep(.3)
            return
        ability = selected_action(state, opening=not state.player.in_combat, quest_entry=target.entry)
        if ability is None:
            live['walk'](state, live['position'](state), target.position)
            return
        driver.cast_action_spell(state, ability.spell_id)
        real_sleep(.6)

    click_object = object_clicker(cap=cap, driver=driver, live=live, pid=pid, fresh=fresh,
                                  stop_check=stop_check, mouse=mouse, log=log)

    walk = capture_walker(cap=cap, driver=driver, nav=nav, live=live, stop_check=stop_check, log=log, pid=pid)

    return dict(position=live['position'], census=live['census'], walk=walk,
                defend=capture_defender(live['defend'], stop_check, log), strike=strike, have=have, use_item=use_item,
                click_object=click_object, look=looker(cap=cap, driver=driver, live=live, log=log),
                flee=fleer(cap=cap, driver=driver, nav=nav, live=live, log=log),
                rest=rester(cap=cap, driver=driver, log=log),
                aoe=area_spell(driver=driver, log=log),
                read_points=reading_planner(nav=nav, cap=cap, live=live, log=log))


def maybe_run_capture(args, *, state, current, cap, driver, nav, db, pid, report, log):
    """Run a pending capture quest; True when this cycle was spent on it."""
    if getattr(args, 'only', 'objectives') not in ('all', 'objectives'):
        return False
    plan = plan_capture(args, state, current, db)
    if plan is None:
        return False
    memory = getattr(args, '_capture_memory', None)
    if not isinstance(memory, dict):
        memory = {}
        try:
            args._capture_memory = memory
        except AttributeError:
            pass
    from wotlkbuddy.questing.goal_commitment import remember_goal
    remember_goal(args, state, plan.quest_id, 'capture', log)
    try:
        count = run_capture(plan, cap=cap, log=log,
                            **live_primitives(cap=cap, driver=driver, nav=nav, pid=pid, log=log))
        report['capture_quest'] = {'status': 'complete', 'quest_id': plan.quest_id, 'count': count}
    except CaptureFailed as exc:
        key = (state.player.guid, plan.quest_id)
        memory[key] = memory.get(key, 0) + 1
        report['capture_quest'] = {'status': 'failed', 'quest_id': plan.quest_id, 'reason': str(exc)}
        log(f'Capture quest {plan.title!r}: {exc}; '
            + ('trying again next cycle' if memory[key] < CAPTURE_TRIES else 'giving up on it this run'))
        latest = cap()
        if latest.player.dead:
            raise LiveControlError(str(exc)) from exc
    return True
