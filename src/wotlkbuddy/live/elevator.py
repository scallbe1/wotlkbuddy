"""Elevators from game data, read live the way CopilotBuddy does.

Every elevator comes from elevators.tsv (tools/extract_elevators.py: the
AzerothCore gameobject spawns plus TransportAnimation.dbc stops and the
GameObjectDisplayInfo.dbc footprint). Nothing here names a city or a shaft.

Live position: the GameObject's spawn pose at +0xE8 does not move while an
elevator runs (measured in the Undercity traces), so, like CopilotBuddy's
WoWGameObject.GetWorldMatrix (and Honorbuddy before it), the platform's live
position is read from the world matrix the client keeps at +0x1A8.
While the player stands on a platform the client reports the player's
position in the platform's own frame; to_world turns it back into world XYZ.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from math import atan2, cos, hypot, isfinite, sin

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.world_position import (
    FIRST_OBJECT_OFFSET, IN_WORLD_ADDRESS, MANAGER_POINTER_OFFSET, MANAGER_ROOT,
    MAX_OBJECTS, NEXT_OBJECT_OFFSET, WORLD_MAP_ID_ADDRESS, WorldPositionError)

MATRIX_OFFSET = 0x1A8       # CopilotBuddy WoWGameObject.GetWorldMatrix
MATCH_YARDS = 15.0          # route edge to shaft centre, horizontally
STOP_MATCH_Z = 4.0          # route floor to a data stop height
LOCAL_FRAME_LIMIT = 40.0    # platform-frame coordinates are this small
DOOR_MARGIN = 2.5           # stand this far past a shaft door
DOOR_FLOOR_Z = 10.0         # a door belongs to a floor within this height
DOOR_REACH = 8.0            # a shaft door sits this close to the footprint


@dataclass(frozen=True)
class Stop:
    z: float
    hold_ms: int


@dataclass(frozen=True)
class Elevator:
    entry: int
    map_id: int
    x: float
    y: float
    z: float
    orientation: float
    half_x: float
    half_y: float
    period_ms: int
    stops: tuple[Stop, ...]

    @property
    def low(self):
        return min(s.z for s in self.stops)

    @property
    def high(self):
        return max(s.z for s in self.stops)

    def stop_near(self, z, limit=STOP_MATCH_Z):
        best = min(self.stops, key=lambda s: abs(s.z-z))
        return best if abs(best.z-z) <= limit else None

    def edge_distance(self, toward):
        """Yards from the shaft centre to the footprint edge, toward a point."""
        return _box_reach(self, toward.x-self.x, toward.y-self.y)

    def landing(self, toward, z, margin, doors=None):
        """Point on the floor at z, outside the footprint and any shaft door."""
        dx, dy = toward.x-self.x, toward.y-self.y
        length = hypot(dx, dy) or 1.0
        ux, uy = dx/length, dy/length
        edge = self.edge_distance(toward)
        reach = edge+margin
        for door in load_doors() if doors is None else doors:
            if door.map_id != self.map_id or abs(door.z-z) > DOOR_FLOOR_Z:
                continue
            ox, oy = door.x-self.x, door.y-self.y
            along, across = ox*ux+oy*uy, abs(-ox*uy+oy*ux)
            if 0 < along <= edge+DOOR_REACH and across <= max(door.half_x, door.half_y)+1:
                reach = max(reach, along+_box_reach(door, ux, uy)+DOOR_MARGIN)
        return Vec3(self.x+ux*reach, self.y+uy*reach, z)


@dataclass(frozen=True)
class Door:
    entry: int
    map_id: int
    x: float
    y: float
    z: float
    orientation: float
    half_x: float
    half_y: float


def _box_reach(box, dx, dy):
    """Distance from a box's centre to its edge along a direction."""
    length = hypot(dx, dy)
    if length < 1e-6:
        return max(box.half_x, box.half_y)
    c, s = cos(box.orientation), sin(box.orientation)
    lx, ly = (dx*c+dy*s)/length, (-dx*s+dy*c)/length
    reach = [half/abs(v) for half, v in ((box.half_x, lx), (box.half_y, ly)) if abs(v) > 1e-6]
    return min(reach) if reach else max(box.half_x, box.half_y)


@dataclass(frozen=True)
class Crossing:
    """One ride: board at the start stop, leave at the end stop."""
    elevator: Elevator
    start: Stop
    end: Stop
    edge_index: int
    approach: Vec3
    destination: Vec3


@dataclass(frozen=True)
class PlatformPose:
    x: float
    y: float
    z: float
    yaw: float

    @property
    def position(self):
        return Vec3(self.x, self.y, self.z)


def _rows(name):
    text = resources.files('wotlkbuddy.navigation').joinpath(name).read_text('utf-8')
    return [line.split('\t') for line in text.splitlines() if line and not line.startswith('#')]


@lru_cache(maxsize=1)
def load_doors():
    return tuple(Door(int(c[0]), int(c[1]), *(float(v) for v in c[2:8])) for c in _rows('doors.tsv'))


@lru_cache(maxsize=1)
def load_elevators():
    rows = []
    for cols in _rows('elevators.tsv'):
        stops = tuple(Stop(float(z), int(ms)) for z, ms in
                      (part.split(':') for part in cols[9].split(',') if part))
        if len(stops) >= 2:
            rows.append(Elevator(int(cols[0]), int(cols[1]), *(float(v) for v in cols[2:8]),
                                 int(cols[8]), stops))
    return tuple(rows)


def elevator_crossings(path, map_id, elevators=None):
    """Match each steep route edge to the elevator that carries it."""
    from wotlkbuddy.live.transport_route import transport_edges
    runs = []
    for edge in transport_edges(path):
        # The mesh can put vertices mid-shaft; consecutive steep legs are one ride.
        if runs and runs[-1][-1].index+1 == edge.index:
            runs[-1].append(edge)
        else:
            runs.append([edge])
    found = []
    for run in runs:
        edge = run[0]
        a, b = run[0].approach, run[-1].destination
        mid = Vec3((a.x+b.x)/2, (a.y+b.y)/2, (a.z+b.z)/2)
        best = None
        for elevator in elevators if elevators is not None else load_elevators():
            if elevator.map_id != map_id:
                continue
            gap = hypot(mid.x-elevator.x, mid.y-elevator.y)
            start, end = elevator.stop_near(a.z), elevator.stop_near(b.z)
            if gap <= MATCH_YARDS and start and end and start != end and (
                    best is None or gap < best[0]):
                best = (gap, Crossing(elevator, start, end, edge.index, a, b))
        found.append(best[1] if best else None)
    return found


def first_crossing(path, map_id, elevators=None):
    """The first elevator ride, or None when every steep edge is unknown."""
    crossings = elevator_crossings(path, map_id, elevators)
    return crossings[0] if crossings and crossings[0] is not None else None


def pose_from_matrix(values, elevator):
    """Accept the matrix layout whose translation fits the elevator's data.

    Row-major (Direct3D, translation in floats 12-14) is what CopilotBuddy
    reads; the column-major reading is a guard, not a guess at the shaft.
    """
    for (ix, iy, iz), yaw in (((12, 13, 14), atan2(values[1], values[0])),
                              ((3, 7, 11), atan2(values[4], values[0]))):
        x, y, z = values[ix], values[iy], values[iz]
        if (all(isfinite(v) for v in (x, y, z, yaw))
                and hypot(x-elevator.x, y-elevator.y) <= 3
                and elevator.low-5 <= z <= elevator.high+5):
            return PlatformPose(x, y, z, yaw)
    return None


def transport_readings(memory, entry):
    """(world matrix, stored position) of every GameObject of this entry in sight."""
    import struct
    if not memory.read(IN_WORLD_ADDRESS, 1)[0]:
        raise WorldPositionError('Not in the world')
    root = memory.read_u32(MANAGER_ROOT)
    manager = memory.read_u32(root+MANAGER_POINTER_OFFSET) if 0x10000 <= root < 0xFFFF0000 else 0
    if not 0x10000 <= manager < 0xFFFF0000:
        raise WorldPositionError('Object manager unavailable during elevator read')
    current, seen = memory.read_u32(manager+FIRST_OBJECT_OFFSET), 0
    while current and not current & 1 and 0x10000 <= current < 0xFFFF0000 and seen < MAX_OBJECTS:
        seen += 1
        if memory.read_u32(current+0x14) == 5:
            descriptor = memory.read_u32(current+0x08)
            if (0x10000 <= descriptor < 0xFFFF0000
                    and memory.read_u32(descriptor+4*0x3) == entry):
                yield (struct.unpack('<16f', memory.read(current+MATRIX_OFFSET, 64)),
                       tuple(memory.read_f32(current+0xE8+4*i) for i in range(3)))
        current = memory.read_u32(current+NEXT_OBJECT_OFFSET)


def read_platform(memory, elevator):
    """Live pose of this elevator's GameObject, or None when unseen/unreadable."""
    if not memory.read(IN_WORLD_ADDRESS, 1)[0] or memory.read_u32(WORLD_MAP_ID_ADDRESS) != elevator.map_id:
        raise WorldPositionError('Not in the elevator map')
    for values, spawn in transport_readings(memory, elevator.entry):
        if hypot(spawn[0]-elevator.x, spawn[1]-elevator.y) <= 3:
            return pose_from_matrix(values, elevator)
    return None


def attached(position, pose):
    """True when the reported position is in the platform's own frame."""
    return (all(abs(v) <= LOCAL_FRAME_LIMIT for v in (position.x, position.y, position.z))
            and hypot(position.x-pose.x, position.y-pose.y) > 2*LOCAL_FRAME_LIMIT)


def to_world(position, facing, pose):
    """Platform-frame position and facing to world XYZ and facing."""
    c, s = cos(pose.yaw), sin(pose.yaw)
    return (Vec3(pose.x+position.x*c-position.y*s, pose.y+position.x*s+position.y*c,
                 pose.z+position.z), facing+pose.yaw)
