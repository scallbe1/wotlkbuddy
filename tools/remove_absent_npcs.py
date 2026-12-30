"""Take NPCs a leveling character never meets on this realm out of CreatureSpawns.db.

Usage: python tools/remove_absent_npcs.py acore_world.sql.gz CreatureSpawns.db

The realm runs mod-individual-progression. Its scripts (CanBeSeen in the module's source) show
some NPCs only once a character has finished endgame raids, Burning Crusade or Wrath content:
to everybody else they are not there. The spawn table lists them like any other. Live
20261230-022238 and -034845: he walked to Legionnaire Teena, a merchant of the Burning Crusade
stage, into the shut Officer's Door of the Hall of Legends, for an hour.

SHUT_ROOMS are places behind a door only that module's PvP rank or a later stage opens
(gobject_ipp_pvp_closed): map and box. Whoever stands there cannot be reached.
"""
import gzip
import sqlite3
import sys

# These are seen from the start, or depend on the server's settings.
SEEN = {'npc_ipp_pre_tbc', 'npc_ipp_pre_wotlk', 'npc_ipp_tbc_pre_t3', 'npc_ipp_pre_naxx40',
        'npc_ipp_zg', 'npc_ipp_za', 'npc_ipp_ds2'}
SHUT_ROOMS = {'Hall of Legends': (1, (1636., 1682.), (-4232., -4185.), (54., 60.))}


def rows(text):
    """The value tuples of one INSERT line."""
    row, cell, quoted, i = [], [], False, 0
    while i < len(text):
        c = text[i]
        if quoted:
            if c == '\\':
                i += 1
                cell.append(text[i])
            elif c == "'":
                quoted = False
            else:
                cell.append(c)
        elif c == "'":
            quoted = True
        elif c == '(':
            row, cell = [], []
        elif c in ',)' and row is not None:
            row.append(''.join(cell))
            cell = []
            if c == ')':
                yield row
                row = None
        else:
            cell.append(c)
        i += 1


def absent(world):
    """(entry, map, x, y, z) of every NPC the module hides from a leveling character."""
    scripts, spawns = {}, []
    with gzip.open(world, 'rt', encoding='utf-8', errors='replace') as lines:
        for line in lines:
            if line.startswith('INSERT INTO `creature_template` '):
                for r in rows(line.split('VALUES', 1)[1]):
                    scripts[int(r[0])] = next((f for f in r[-6:] if f.startswith('npc_ipp')), '')
            elif line.startswith('INSERT INTO `creature` '):
                spawns += [(int(r[1]), int(r[2]), *map(float, r[8:11]), r[21])
                           for r in rows(line.split('VALUES', 1)[1])]
    for entry, map_id, x, y, z, script in spawns:
        script = script or scripts.get(entry, '')
        if script.startswith('npc_ipp') and script not in SEEN:
            yield entry, map_id, x, y, z


def main(world, database):
    with sqlite3.connect(database) as db:
        before = db.execute('SELECT count(*) FROM spawns').fetchone()[0]
        for entry, map_id, x, y, z in absent(world):
            db.execute('DELETE FROM spawns WHERE entry=? AND map_id=? AND abs(x-?)+abs(y-?)+abs(z-?)<.5',
                       (entry, map_id, x, y, z))
        for map_id, *box in SHUT_ROOMS.values():
            db.execute('DELETE FROM spawns WHERE map_id=? AND x BETWEEN ? AND ? AND y BETWEEN ? AND ? '
                       'AND z BETWEEN ? AND ?', (map_id, *(v for side in box for v in side)))
        after = db.execute('SELECT count(*) FROM spawns').fetchone()[0]
        db.execute("INSERT OR REPLACE INTO source_metadata VALUES('spawn_count',?)", (str(after),))
        db.execute("INSERT OR REPLACE INTO source_metadata VALUES('absent_npcs_removed','mod-individual-progression')")
    print(f'{before-after} spawns removed, {after} left')


if __name__ == '__main__':
    main(*sys.argv[1:])
