from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.flightmasters import flightmaster_rows, nearby_flightmasters
from wotlkbuddy.questing.worlddata import Spawn
from wotlkbuddy.navigation.taxi_network import TaxiNetwork,TaxiNode,TaxiEdge


def test_flagged_spawn_association_and_ambiguity():
    masters=flightmaster_rows([
        dict(entry='10',name='Master',npcflag='8193'),
        dict(entry='11',name='Merchant',npcflag='128'),
        dict(entry='12',name='Other',npcflag='8192')])
    assert set(masters)=={10,12}
    node=TaxiNode(100,0,Vec3(0,0,0),'Town',(10,0))
    other=TaxiNode(200,0,Vec3(900,0,0),'Remote',(10,0))
    network=TaxiNetwork({100:node,200:other},(TaxiEdge(1,100,200,50,900),))
    spawns=[Spawn(10,0,3,4,0),Spawn(11,0,2,1,0)]
    db=NS(nearby=lambda *a,**k:tuple(spawns))
    found=nearby_flightmasters(network,masters,db,0,Vec3(0,0,0),'horde')
    assert len(found)==1 and found[0].master.entry==10
    assert found[0].approach_yards==5
    assert not nearby_flightmasters(network,masters,db,0,Vec3(0,0,0),'alliance')
    spawns.append(Spawn(12,0,10,10,0))
    assert not nearby_flightmasters(network,masters,db,0,Vec3(0,0,0),'horde')
