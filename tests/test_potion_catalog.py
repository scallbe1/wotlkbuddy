from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.horde.worlddata import Spawn
from wotlkbuddy.horde.potion_catalog import load_catalog,local_suppliers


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
