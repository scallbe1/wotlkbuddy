"""Extract C++ escort routes (script_waypoint) from an AzerothCore world dump.

Usage: python tools/extract_escort_routes.py acore_world.sql.gz out.tsv
Output columns: entry, point, x, y, z, wait_ms.
"""
import gzip
import re
import sys

ROW = re.compile(r"\((\d+),(\d+),(-?[\d.]+),(-?[\d.]+),(-?[\d.]+),(\d+),'(?:[^'\\]|\\.)*'\)")


def main(source, target):
    rows = []
    with gzip.open(source, 'rt', encoding='utf-8', errors='replace') as dump:
        for line in dump:
            if line.startswith('INSERT INTO `script_waypoint`'):
                rows.extend(m.groups()[:6] for m in ROW.finditer(line))
    rows.sort(key=lambda r: (int(r[0]), int(r[1])))
    with open(target, 'w', encoding='utf-8', newline='\n') as out:
        out.write('# entry\tpoint\tx\ty\tz\twait_ms  (AzerothCore script_waypoint)\n')
        for r in rows:
            out.write('\t'.join(r) + '\n')
    print(f'{len(rows)} waypoints for {len({r[0] for r in rows})} escorts')


if __name__ == '__main__':
    main(*sys.argv[1:3])
