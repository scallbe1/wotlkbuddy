import gzip
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.realm_patrols import read_geometry, ALWAYS_AVOID
from wotlkbuddy.questing.elite_avoidance import patrol_path_clear, route_patrols, observe_dangerous_patrols
from wotlkbuddy.questing.hunt_routes import detour_around_encounters


def test_realm_archive_waypoints_and_wandering_spawn(tmp_path):
    archive=tmp_path/'realm-source'/'acore_world.sql.gz'
    archive.parent.mkdir()
    tables={
        'creature':(('guid','id1','map','position_x','position_y','position_z','wander_distance'),
                    '(3,2529,0,100,100,0,0),(4,2529,0,500,500,0,24),(5,1,0,0,0,0,0)'),
        'creature_addon':(('guid','path_id'),'(3,123)'),
        'waypoint_data':(('id','point','position_x','position_y','position_z'),
                         '(123,1,100,100,0),(123,2,200,100,0)'),
    }
    with gzip.open(archive,'wt') as stream:
        for table,(columns,rows) in tables.items():
            stream.write(f'CREATE TABLE `{table}` (\n')
            stream.write(''.join(f'  `{column}` int,\n' for column in columns))
            stream.write(f');\nINSERT INTO `{table}` VALUES {rows};\n')
    geometry,source=read_geometry(tmp_path,ALWAYS_AVOID)
    assert source==archive
    points=geometry[0]
    assert Vec3(100,100,0) in points and Vec3(200,100,0) in points
    assert Vec3(524,500,0) in points
    assert not patrol_path_clear((Vec3(150,20,30),Vec3(150,180,30)),points)
    assert not set(geometry[0]) & set(route_patrols(NS(realm_patrol_geometry=geometry),1))


def test_local_export_before_live_visibility(tmp_path):
    (tmp_path/'CreaturePatrols.local.tsv').write_text(
        '2529\t0\t1\t2\t1\t0\t0\t0\n2529\t0\t1\t2\t2\t100\t0\t0\n')
    geometry,_=read_geometry(tmp_path,ALWAYS_AVOID)
    assert not patrol_path_clear((Vec3(50,-100,0),Vec3(50,100,0)),geometry[0])


def test_distant_known_son_is_remembered_before_normal_35y_scan():
    driver=NS()
    state=NS(player=NS(level=15,max_health=250),resources=None)
    where=NS(position=Vec3(0,0,0),map_id=0)
    mob=NS(entry=2529,guid='son',position=Vec3(0,76,0),health=2097,level=24)
    assert observe_dangerous_patrols(driver,state,where,(mob,))
    # Remembered live, with his own range for a level 15 character: 30 + 6 margin.
    assert any((z.x,z.y)==(0,76) and z.radius==36 for z in route_patrols(driver,0))


def test_multiple_distant_blockers_require_connected_relay_search():
    class Mesh:
        def nearest_point(self,map_id,p):
            return p
        def find_path(self,map_id,a,b):
            return (a,b)
    start,end=Vec3(0,0,0),Vec3(360,0,0)
    points=(Vec3(120,0,0),Vec3(240,0,0))
    path=detour_around_encounters(Mesh(),0,start,end,(),patrol_hazards=points,
                                   candidate_limit=0)
    assert path and patrol_path_clear(path,points)


def test_checked_in_realm_snapshot_has_son_geometry():
    from pathlib import Path
    import pytest
    from wotlkbuddy.questing.realm_patrols import archive_routes
    archive=Path(__file__).resolve().parents[1]/'datadb'/'realm-source'/'acore_world.sql.gz'
    if not archive.is_file():
        pytest.skip('Realm archive not included in this checkout')
    routes=archive_routes(archive,ALWAYS_AVOID)
    assert routes and any(mid==0 for mid,_,_ in routes)
