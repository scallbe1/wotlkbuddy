"""Extract every elevator (GAMEOBJECT_TYPE_TRANSPORT with vertical travel).

Usage: python tools/extract_elevators.py acore_world.sql.gz dbc.tar.gz elevators.tsv doors.tsv

The client animates type-11 transports from TransportAnimation.dbc: keyframes
of (time ms, x, y, z offset from the spawn). An entry whose z offsets span at
least MIN_TRAVEL yards is an elevator; smaller spans are doors and gates.
Stops are keyframe runs that hold the same height.

The platform footprint comes from GameObjectDisplayInfo.dbc's bounding box
(scaled by gameobject_template.size), so boarding points sit outside it.

Output columns: entry, map, x, y, z (spawn), orientation, half_x, half_y
(footprint half extents in the platform frame), period_ms, stops (world z
and hold time in ms, as z:ms, comma separated, in cycle order).

Animated transports with less travel than that, within DOOR_RADIUS of an
elevator, are its shaft doors; doors.tsv lists them (entry, map, x, y, z,
orientation, half_x, half_y) so waiting points stay clear of them.
"""
import gzip
import re
import struct
import sys
import tarfile

MIN_TRAVEL = 15.0
DOOR_RADIUS = 25.0
NUMBER = r"(-?[\d.e]+)"
SPAWN = re.compile(r"\((\d+),(\d+),(\d+),\d+,\d+,\d+,\d+," + ",".join([NUMBER]*4) + ",")
TEMPLATE = re.compile(r"\((\d+),11,(\d+),'(?:[^'\\]|\\.)*','(?:[^'\\]|\\.)*',"
                      r"'(?:[^'\\]|\\.)*','(?:[^'\\]|\\.)*'," + NUMBER + ",")


def _dbc(dbc_archive, name):
    with tarfile.open(dbc_archive) as tar:
        return tar.extractfile(f'dbc/{name}').read()


def display_boxes(dbc_archive):
    """GameObjectDisplayInfo: ID, model, 10 sounds, then min/max x, y, z."""
    data = _dbc(dbc_archive, 'GameObjectDisplayInfo.dbc')
    _, count, fields, size, _ = struct.unpack('<4s4I', data[:20])
    boxes = {}
    for i in range(count):
        raw = data[20+i*size:20+(i+1)*size]
        ident = struct.unpack('<I', raw[:4])[0]
        box = struct.unpack('<6f', raw[48:72])
        boxes[ident] = (max(abs(box[0]), abs(box[3])), max(abs(box[1]), abs(box[4])))
    return boxes


def animations(dbc_archive):
    data = _dbc(dbc_archive, 'TransportAnimation.dbc')
    _, count, fields, size, _ = struct.unpack('<4s4I', data[:20])
    frames = {}
    for i in range(count):
        raw = data[20+i*size:20+(i+1)*size]
        ints = struct.unpack('<'+'I'*fields, raw)
        floats = struct.unpack('<'+'f'*fields, raw)
        frames.setdefault(ints[1], []).append((ints[2], floats[5]))
    return {entry: sorted(rows) for entry, rows in frames.items()}


def stops(frames):
    """(height, hold ms) where consecutive keyframes stay level, in cycle order.

    The cycle wraps, so a hold at the end joins the hold at the start.
    """
    held = []
    for (t0, a), (t1, b) in zip(frames, frames[1:]):
        if abs(a-b) >= .05:
            continue
        if held and abs(held[-1][0]-a) <= .5 and held[-1][2] == t0:
            held[-1][1] += t1-t0
            held[-1][2] = t1
        else:
            held.append([a, t1-t0, t1])
    if len(held) > 1 and abs(held[0][0]-held[-1][0]) <= .5 and held[-1][2] == frames[-1][0]:
        held[0][1] += held.pop()[1]
    return [(z, ms) for z, ms, _ in held]


def main(source, dbc_archive, target, door_target):
    animated = animations(dbc_archive)
    elevators = {entry: rows for entry, rows in animated.items()
                 if max(z for _, z in rows)-min(z for _, z in rows) >= MIN_TRAVEL}
    boxes = display_boxes(dbc_archive)
    templates, out = {}, []
    with gzip.open(source, 'rt', encoding='utf-8', errors='replace') as dump:
        for line in dump:
            if line.startswith('INSERT INTO `gameobject_template` VALUES'):
                for m in TEMPLATE.finditer(line):
                    templates[int(m.group(1))] = (int(m.group(2)), float(m.group(3)))
            if not line.startswith('INSERT INTO `gameobject` VALUES'):
                continue
            for m in SPAWN.finditer(line):
                entry = int(m.group(2))
                if entry in animated:
                    out.append((entry, int(m.group(3)), *(float(v) for v in m.group(4, 5, 6, 7))))
    def footprint(entry):
        display, scale = templates.get(entry, (0, 1.0))
        return tuple(v*scale for v in boxes.get(display, (0.0, 0.0)))

    rows, doors = [], []
    lifts = [spawn for spawn in out if spawn[0] in elevators]
    for entry, map_id, x, y, z, facing in sorted(out):
        half_x, half_y = footprint(entry)
        if entry not in elevators:
            if any(m == map_id and ((x-lx)**2+(y-ly)**2)**.5 <= DOOR_RADIUS
                   for _, m, lx, ly, *_ in lifts):
                doors.append((entry, map_id, x, y, z, facing, half_x, half_y))
            continue
        frames = elevators[entry]
        heights = ','.join(f'{z+dz:.2f}:{ms}' for dz, ms in stops(frames))
        rows.append((entry, map_id, x, y, z, facing, half_x, half_y, frames[-1][0], heights))
    with open(target, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write('# entry\tmap\tx\ty\tz\torientation\thalf_x\thalf_y\tperiod_ms\tstops  '
                     '(AzerothCore gameobject + TransportAnimation/GameObjectDisplayInfo.dbc)\n')
        for entry, map_id, x, y, z, facing, half_x, half_y, period, heights in rows:
            handle.write(f'{entry}\t{map_id}\t{x:.3f}\t{y:.3f}\t{z:.3f}\t{facing:.4f}\t'
                         f'{half_x:.2f}\t{half_y:.2f}\t{period}\t{heights}\n')
    with open(door_target, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write('# entry\tmap\tx\ty\tz\torientation\thalf_x\thalf_y  (elevator shaft doors)\n')
        for entry, map_id, x, y, z, facing, half_x, half_y in doors:
            handle.write(f'{entry}\t{map_id}\t{x:.3f}\t{y:.3f}\t{z:.3f}\t{facing:.4f}\t'
                         f'{half_x:.2f}\t{half_y:.2f}\n')
    print(f'{len(rows)} elevator spawns from {len(elevators)} animated transports; {len(doors)} doors')


if __name__ == '__main__':
    main(*sys.argv[1:5])
