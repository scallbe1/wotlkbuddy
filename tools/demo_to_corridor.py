"""Turn an operator demonstration into a recorded corridor.

``record-demo`` writes a trail of position samples; ``recorded_corridors`` reads a
resampled polyline. Nothing connected the two, so a demonstrated way around a
tower taught the bot nothing and it went back to the corridor that was already
known to fail. This reads the demo, drops read gaps, resamples at a fixed step
(the packaged corridors are uniform), trims standstill tails and writes the XML
that ``corridors/<map_id>/`` expects.

    python tools/demo_to_corridor.py DEMO_DIR --name "..." --out OUT.xml

DEMO_DIR may be the unpacked demo directory or a .zip written by record-demo.
"""
from __future__ import annotations

import argparse
import json
import math
import zipfile
from pathlib import Path

STEP_YARDS = 3.0      # packaged corridors are uniformly resampled
MAX_JOIN_YARDS = 5.0  # recorded_corridors rejects gaps wider than this


def samples(path: Path):
    """(map_id, [Vec3-ready tuples]) in travel order from a demo directory or zip."""
    if path.is_dir():
        lines = (path / 'samples.jsonl').read_text(encoding='utf-8').splitlines()
    else:
        with zipfile.ZipFile(path) as archive:
            lines = archive.read('samples.jsonl').decode('utf-8').splitlines()
    map_id = None
    trail = []
    for line in lines:
        if not line.strip():
            continue
        sample = json.loads(line)
        if not sample.get('dead') and not sample.get('ghost'):
            xyz = sample['xyz']
            if map_id is None:
                map_id = sample['map']
            trail.append((float(xyz[0]), float(xyz[1]), float(xyz[2])))
    return map_id, trail


def resample(trail, step=STEP_YARDS):
    """Uniform points along one continuous walk."""
    kept = []
    for segment in _segments(trail, max_join=float('inf')):
        kept.append(segment[0])
        travelled = 0.0
        target = step
        for a, b in zip(segment, segment[1:]):
            length = _distance(a, b)
            if length <= 1e-9:
                continue
            while travelled + length >= target:
                ratio = (target - travelled) / length
                kept.append(tuple(x + (y - x) * ratio for x, y in zip(a, b)))
                target += step
            travelled += length
    unique = []
    for point in kept:
        if not unique or _distance(unique[-1], point) > 0.05:
            unique.append(point)
    return unique


def corridor_parts(trail, step=STEP_YARDS, max_join=MAX_JOIN_YARDS):
    """One corridor per walkable run.

    ``recorded_corridors`` refuses a polyline with a gap wider than five yards,
    and a demo contains read gaps wherever a frame was missed: 31 yards between
    two samples is a dropped read, not a walk. Each run becomes its own
    corridor rather than one file that will not load.
    """
    return [resample(segment, step) for segment in _segments(trail, max_join)
            if len(segment) > 1]


def _segments(trail, max_join):
    """Contiguous runs of samples; a jump wider than max_join splits them."""
    segment = [trail[0]]
    for point in trail[1:]:
        if _distance(segment[-1], point) > max_join:
            if len(segment) > 1:
                yield segment
            segment = [point]
        else:
            segment.append(point)
    if len(segment) > 1:
        yield segment


def _distance(a, b):
    return math.dist(a, b)


def to_xml(name, points, precision=1.0):
    body = '\n'.join(f'    <MoveTo X="{x!r}" Y="{y!r}" Z="{z!r}" Precision="{precision}" />'
                     for x, y, z in points)
    return ("<?xml version='1.0' encoding='utf-8'?>\n"
            f'<HBProfile Name="{name}">\n  <QuestOrder>\n{body}\n'
            '  </QuestOrder>\n</HBProfile>\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('demo', type=Path, help='demo directory or zip from record-demo')
    parser.add_argument('--name', required=True, help='corridor name, e.g. "Tirisfal tower circuit"')
    parser.add_argument('--out', type=Path, help='write here; default is the corridor path on stdout')
    parser.add_argument('--step', type=float, default=STEP_YARDS)
    args = parser.parse_args()

    map_id, trail = samples(args.demo)
    parts = corridor_parts(trail, step=args.step)
    if args.out:
        names = []
        for index, points in enumerate(parts, start=1):
            target = (args.out if len(parts) == 1 else
                      args.out.with_name(f'{args.out.stem}-{index}{args.out.suffix}'))
            target.parent.mkdir(parents=True, exist_ok=True)
            label = args.name if len(parts) == 1 else f'{args.name} part {index}'
            target.write_text(to_xml(label, points), encoding='utf-8')
            names.append(f'{target.name} ({len(points)} points)')
        print(f'map {map_id}: {len(parts)} corridor(s): ' + ', '.join(names))
    else:
        print(''.join(to_xml(args.name, points) for points in parts), end='')


if __name__ == '__main__':
    main()
