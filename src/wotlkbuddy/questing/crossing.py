"""Go to the other continent when the quests for his level are there.

The operator 20261226: 'find him other solo quests he can do at 25'. Every one
his level that is left lies in Kalimdor, and the profile the loader picks says
so (its order starts with 'Me.MapId != 1'). The docks are data (crossings.tsv);
boarding and stepping off work as they do on an elevator (elevator_ride).
"""
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from math import hypot
from pathlib import Path
from types import SimpleNamespace as NS
import re

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.elevator import LOCAL_FRAME_LIMIT
from wotlkbuddy.questing.elevator_ride import RideIO, step_to

WAIT_SECONDS = 1500.     # a round trip takes about five minutes
STILL_YARDS = .05
FELL_YARDS = 6.


class CrossingFailed(LiveControlError):
    """The zeppelin or ship could not be boarded or left."""


@dataclass(frozen=True)
class Crossing:
    team: str
    from_map: int
    to_map: int
    transport: int
    npc: int
    npc_name: str
    wait: Vec3
    stand: Vec3
    dock: Vec3
    far_dock: Vec3
    get_off: Vec3


@lru_cache(maxsize=1)
def crossings():
    text = resources.files('wotlkbuddy.navigation').joinpath('crossings.tsv').read_text('utf-8')
    rows = [line.split('\t') for line in text.splitlines() if line and not line.startswith('#')]
    return tuple(Crossing(c[0], *map(int, c[1:5]), c[5],
                          *(Vec3(*map(float, c[i:i+3])) for i in range(6, 21, 3))) for c in rows)


@lru_cache(maxsize=256)
def profile_map(path):
    """The continent a quest profile is for, from the travel step it opens with; None when it has none."""
    found = re.search(r'Me\.MapId != (\d+)', Path(path).read_text('utf-8', errors='replace'))
    return int(found[1]) if found else None


def workable(profile, state, waiting=()):
    """Some quest in his journal can be worked on or handed in at his level, here. waiting: those set aside."""
    from wotlkbuddy.questing.group_quests import not_for_him
    from wotlkbuddy.questing.kill_order import quest_comes_later
    definitions = {q.quest_id: q for q in profile.quests}
    ends = {s.quest_id for s in profile.steps if s.kind == 'turnin'}
    level = state.player.level
    return any(q.quest_id in ends if q.complete else
               q.quest_id in definitions and not not_for_him(q.quest_id, level)
               and quest_comes_later(definitions[q.quest_id], q, level, alone=True) is None
               for q in state.quests if q.quest_id not in waiting)


def release_goal(args, profile, state):
    """A quest that waits for a higher level is no goal to finish first."""
    from wotlkbuddy.questing.goal_commitment import goal_memory
    memory = goal_memory(args)
    if memory and not workable(profile, state):
        memory.pop(state.player.guid, None)


def due(profile, state, map_id, profiles_root, db=None, waiting=()):
    """The crossing to take now, or None: no work here, and the loader's profile, or his plan's next zone, is over there."""
    from wotlkbuddy.live.faction_catalog import faction_of
    from wotlkbuddy.questing.profile import ProfileError, select_quest_profile
    from wotlkbuddy.questing.quest_metadata import character_tokens
    from wotlkbuddy.questing import leveling_plan
    if state.player.dead or state.player.in_combat or workable(profile, state, waiting):
        return None
    race, class_name = character_tokens(state)
    team = faction_of(race)
    ships = [c for c in crossings() if c.team == team and c.from_map == map_id]
    if leveling_plan.active() is not None:
        wanted = leveling_plan.wanted_map(state, map_id, db)
        return next((c for c in ships if c.to_map == wanted), None)
    try:
        path = select_quest_profile(profiles_root, level=state.player.level, race=race, class_name=class_name or 'Mage')
    except ProfileError:
        return None
    wanted = profile_map(path)
    return next((c for c in ships if c.to_map == wanted), None)


def aboard(io):
    """On board the client gives his place on the deck, a few yards; ashore the world's."""
    point, _ = io.position()
    return max(abs(point.x), abs(point.y), abs(point.z)) <= LOCAL_FRAME_LIMIT


def _docked(io, dock, previous):
    """(level with the dock and still, pose)"""
    pose = io.pose(dock)
    return pose is not None and previous is not None and hypot(
        pose.x-previous.x, pose.y-previous.y) < STILL_YARDS, pose


def ride(io, crossing, *, log, seconds=WAIT_SECONDS):
    """Wait at the dock, step on, stay until it stops at the far dock, step off."""
    deadline = io.now()+seconds
    here = lambda dock: NS(pose=lambda: io.pose(dock), position=io.position, guard=io.guard,
                           keyboard=io.keyboard, now=io.now, sleep=io.sleep)
    board(io, here(crossing.dock), crossing, deadline, log)
    log('Aboard; standing still until it stops at the other dock')
    previous = told = None
    while io.now() < deadline:
        io.sleep(.5)
        io.stop_check()
        try:                      # the loading screen: nothing to read for a while
            across = io.map_id() == crossing.to_map
            if not aboard(io):
                if not across:
                    raise CrossingFailed('No longer on board')
                point, _ = io.position()
                log(f'Ashore on map {crossing.to_map} at XYZ ({point.x:.1f}, {point.y:.1f}, {point.z:.1f})')
                return
            if not across:
                continue
            stopped, previous = _docked(io, crossing.far_dock, previous)
            if not stopped:
                continue
            if told is None:
                log('Stopped at the other dock; stepping off')
                told = True
            step_to(here(crossing.far_dock), crossing.get_off, arrive=1.2, deadline=min(deadline, io.now()+20),
                    stop_when=lambda pose, on: pose is None, log=log)
        except (OSError, RuntimeError, ValueError) as exc:
            io.stop_check()
            if isinstance(exc, CrossingFailed):
                raise
            previous = None
    raise CrossingFailed(f'Transport {crossing.transport}: not across in {seconds/60:.0f} minutes')


def board(io, dockside, crossing, deadline, log):
    """Step on just after it comes in: it stays a minute, but only an arrival he saw says how much is left."""
    previous, away, told = None, False, io.now()
    log(f'Waiting for transport {crossing.transport} at the dock')
    while io.now() < deadline:
        io.guard()
        docked, previous = _docked(io, crossing.dock, previous)
        if previous is None:
            away = True
        if io.now()-told >= 60:
            told = io.now()
            log('Still waiting for it: '+(io.seen() if previous is None else 'it was here already; taking the next one'))
        if not (docked and away):
            io.sleep(.5)
            continue
        log('It has stopped at the dock; stepping on')
        step_to(dockside, crossing.stand, arrive=1., deadline=min(deadline, io.now()+20),
                stop_when=lambda pose, on: pose is None, log=log)
        if aboard(io):
            return
        point, _ = io.position()
        if crossing.wait.z-point.z > FELL_YARDS:
            raise CrossingFailed(f'Fell from the dock while boarding (now at height {point.z:.0f})')
        log('Not on board; going back to the waiting place for the next one')
        step_to(dockside, crossing.wait, arrive=.8, deadline=min(deadline, io.now()+20), log=log)
        previous, away = None, False
    raise CrossingFailed(f'Transport {crossing.transport} did not come')


def live_io(memory, screen, keyboard, owner, transport):
    """The hooks `ride` needs, read from the running client."""
    from wotlkbuddy.live.capture import look_at
    from wotlkbuddy.live.elevator import pose_from_matrix, transport_readings
    from wotlkbuddy.live.world_position import WORLD_MAP_ID_ADDRESS, observe_world_position
    region = screen.monitors[1]

    def stop_check():
        if keyboard.emergency_stop_requested() or not keyboard.wow_is_foreground():
            raise CrossingFailed('Escape or focus loss during the crossing')

    def guard():
        stop_check()
        snap = look_at(screen, region)
        if snap.truncated or snap.player.guid != owner or snap.player.dead or snap.player.in_combat:
            raise LiveControlError('Unsafe character state during the crossing')

    def pose(dock):
        for matrix, _ in transport_readings(memory, transport):
            found = pose_from_matrix(matrix, NS(x=dock.x, y=dock.y, low=dock.z, high=dock.z))
            if found is not None:
                return found
        return None

    def seen():
        return '; '.join(f'matrix ({m[12]:.0f}, {m[13]:.0f}, {m[14]:.0f}), position ({p[0]:.0f}, {p[1]:.0f}, {p[2]:.0f})'
                         for m, p in transport_readings(memory, transport)) or 'not in sight'

    def position():
        world = observe_world_position(memory, expected_guid=owner)
        return Vec3(world.x, world.y, world.z), world.facing_rad

    io = RideIO(pose=pose, position=position, guard=guard, keyboard=keyboard)
    io.stop_check, io.seen, io.map_id = stop_check, seen, lambda: memory.read_u32(WORLD_MAP_ID_ADDRESS)
    return io


def ride_live(crossing, *, nav, keyboard, pid, owner, log):
    import mss
    from wotlkbuddy.game.win32 import ProcessMemory
    with mss.mss() as screen, ProcessMemory(pid, writable=False) as memory:
        io = live_io(memory, screen, keyboard, owner, crossing.transport)
        here, _ = io.position()
        for point in (*tuple(nav.find_path(crossing.from_map, here, crossing.wait))[1:], crossing.wait):
            step_to(io_without_platform(io), point, arrive=.8, deadline=io.now()+20, log=log)
        ride(io, crossing, log=log)


def io_without_platform(io):
    return NS(pose=lambda: None, position=io.position, guard=io.guard, keyboard=io.keyboard, now=io.now, sleep=io.sleep)


def change_continent(*, profile, profiles_root, location, cap, driver, nav, db, pid, report, log, riding=ride_live,
                     waiting=()):
    """Take the crossing that is due. True when he went."""
    state, current = location()
    crossing = due(profile, state, current.map_id, profiles_root, db, waiting)
    if crossing is None:
        return False
    from wotlkbuddy.live.control import WindowsKeyboard
    from wotlkbuddy.questing.npc_visit import visit_npc
    from wotlkbuddy.questing.service_travel import visit_service_npc
    log(f'No quest left here that he can do at level {state.player.level}; the ones for his level are on map '
        f'{crossing.to_map}')
    from wotlkbuddy.live.world_position import verified_live_position
    from wotlkbuddy.questing.teleport import to_map
    if to_map(state, crossing.to_map, capture=cap, driver=driver, log=log,
              position=lambda s: verified_live_position(s, pid=pid)):
        report['crossing'] = {'from_map': crossing.from_map, 'to_map': crossing.to_map}
        return True
    log(f'Going to {crossing.npc_name}, who sees the zeppelin off')
    from wotlkbuddy.questing.elevator_exit import ride_out_transport
    with ride_out_transport(location=location, cap=cap, driver=driver, nav=nav, pid=pid, report=report, log=log):
        visit_service_npc(npc_name=crossing.npc_name, npc_id=crossing.npc, pid=pid, capture=cap, driver=driver,
                          nav=nav, spawns=db, destination_hint=crossing.wait, visit=visit_npc, log=log)
    if report.get('elevator_ride'):
        return True             # out of the Undercity; the next cycle goes on from there
    riding(crossing, nav=nav, keyboard=WindowsKeyboard(), pid=pid, owner=state.player.guid, log=log)
    _, arrived = location()
    if arrived.map_id != crossing.to_map:
        raise CrossingFailed(f'Still on map {arrived.map_id} after the crossing')
    report['crossing'] = {'from_map': crossing.from_map, 'to_map': arrived.map_id}
    return True
