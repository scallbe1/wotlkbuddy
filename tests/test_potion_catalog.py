import sqlite3
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.potion_catalog import load_catalog,local_suppliers
from wotlkbuddy.questing.worlddata import CreatureSpawnDatabase, Spawn


def test_local_catalog_only_usable_local_suppliers(tmp_path):
    path=tmp_path/'PotionVendors.local.tsv'
    assert load_catalog(path)==()
    path.write_text('entry\tname\titem\trequired_level\tprice\tstock\n'
                    '10\tVendor\t858\t3\t50\t2\n'
                    '10\tVendor\t3385\t14\t100\t0\n'
                    '20\tDistant\t858\t3\t50\t0\n',encoding='utf-8')
    rows=load_catalog(path)
    db=NS(nearby=lambda *a,**k:[Spawn(10,0,10,0,0),Spawn(20,0,200,0,0)])
    result=local_suppliers(rows,db,map_id=0,origin=Vec3(0,0,0),
                           level=13,wanted={858,3385})
    assert len(result)==1 and result[0][1]=='Vendor'
    assert [r.item for r in result[0][2]]==[858]


def test_the_real_spawn_database_answers_a_service_radius_search(tmp_path):
    """The wide search a depleted reserve triggers must work on the production class.

    The stubs above accept any radius, which is how the real bound went
    unnoticed: an empty potion reserve asks for the service radius and the
    spawn database refused it, ending the run.
    """
    spawns=tmp_path/'CreatureSpawns.db'
    with sqlite3.connect(spawns) as conn:
        conn.execute('CREATE TABLE spawns(entry, map_id, x, y, z)')
        conn.execute('INSERT INTO spawns VALUES (10,0,100,0,0)')
        conn.execute('INSERT INTO spawns VALUES (30,0,0,1500,0)')
        conn.execute('INSERT INTO spawns VALUES (40,0,0,600,-60)')
    path=tmp_path/'PotionVendors.local.tsv'
    path.write_text('entry\tname\titem\trequired_level\tprice\tstock\n'
                    '10\tVendor\t858\t3\t50\t2\n'
                    '30\tFarther\t929\t12\t300\t2\n'
                    '40\tCellar\t929\t12\t300\t2\n',encoding='utf-8')
    rows=load_catalog(path)
    args=dict(map_id=0,origin=Vec3(0,0,0),level=15,wanted={858,929})
    with CreatureSpawnDatabase(spawns) as db:
        assert [n for _,n,_ in local_suppliers(rows,db,radius=120,**args)]==['Vendor']
        assert sorted(n for _,n,_ in local_suppliers(rows,db,radius=1800,**args))==[
            'Cellar','Farther','Vendor']
        # A vendor 60 yards below is a floor of the same world, not another place,
        # so the journey looks for him; a density check still does not.
        assert sorted(s.entry for s in db.nearby(0,Vec3(0,0,0),1800))==[10,30]
        assert sorted(s.entry for s in db.nearby(0,Vec3(0,0,0),1800,z_band=150.))==[10,30,40]
        try:
            db.nearby(0,Vec3(0,0,0),1801)
        except ValueError:
            return
        raise AssertionError('a spawn search beyond the service radius was accepted')


def test_a_depleted_reserve_may_search_the_service_radius(tmp_path):
    path=tmp_path/'PotionVendors.local.tsv'
    path.write_text('entry\tname\titem\trequired_level\tprice\tstock\n'
                    '10\tVendor\t858\t3\t50\t2\n'
                    '30\tFarther\t929\t12\t300\t2\n',encoding='utf-8')
    rows=load_catalog(path)
    db=NS(nearby=lambda *a,**k:[Spawn(10,0,10,0,0),Spawn(30,0,600,0,0)])
    args=dict(map_id=0,origin=Vec3(0,0,0),level=15,wanted={858,929})
    assert [n for _,n,_ in local_suppliers(rows,db,radius=120,**args)]==['Vendor']
    assert sorted(n for _,n,_ in local_suppliers(rows,db,radius=1800,**args))==['Farther','Vendor']
    try:
        local_suppliers(rows,db,radius=1801,**args)
    except ValueError:
        return
    raise AssertionError('a supplier search beyond the service radius was accepted')
