"""Live 20261230-022238: an hour at the shut Hall of Legends for a merchant this realm hides from him."""
import runpy
from pathlib import Path

from wotlkbuddy.questing.worlddata import CreatureSpawnDatabase, repository_spawn_path

TOOL = runpy.run_path(str(Path(__file__).parents[1] / 'tools' / 'remove_absent_npcs.py'))


def test_nobody_behind_the_officers_door_is_in_the_spawn_data():
    db = CreatureSpawnDatabase(repository_spawn_path())
    map_id, (x0, x1), (y0, y1), _ = TOOL['SHUT_ROOMS']['Hall of Legends']
    inside = db._conn.execute('SELECT entry FROM spawns WHERE map_id=? AND x BETWEEN ? AND ? AND y BETWEEN ? AND ? '
                              'AND z BETWEEN 54 AND 60', (map_id, x0, x1, y0, y1)).fetchall()
    gone = db._conn.execute('SELECT count(*) FROM spawns WHERE entry IN (12788, 12793, 12794, 20278)').fetchone()[0]
    here = db._conn.execute('SELECT count(*) FROM spawns WHERE entry IN (3342, 5640)').fetchone()[0]
    db.close()
    assert inside == [] and gone == 0 and here == 2


def test_rows_of_a_dump_line():
    assert list(TOOL['rows']("(1,'a, (b)','it\\'s',NULL),(2,'','x',-1.5);")) == [
        ['1', 'a, (b)', "it's", 'NULL'], ['2', '', 'x', '-1.5']]
