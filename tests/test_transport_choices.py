from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.taxi_network import TaxiNetwork,TaxiNode,TaxiEdge
from wotlkbuddy.questing.transport_choices import travel_choices,choose_transport


def test_flight_wins_when_available_and_hearth_can_win():
    nodes={1:TaxiNode(1,0,Vec3(50,0,0),'Here',(1,0)),
           2:TaxiNode(2,0,Vec3(1950,0,0),'There',(1,0))}
    network=TaxiNetwork(nodes,(TaxiEdge(1,1,2,100,1900),))
    nav=NS(find_path=lambda mid,a,b:[a,b])
    kwargs=dict(map_id=0,origin=Vec3(0,0,0),destination=Vec3(2000,0,0),
                known={1,2},team='horde',cash=500)
    assert choose_transport(travel_choices(nav,network,**kwargs)).mode=='flight'
    assert choose_transport(travel_choices(nav,network,**dict(kwargs,cash=100))).mode=='walk'
    assert choose_transport(travel_choices(nav,network,**dict(kwargs,known={1}))).mode=='walk'
    assert choose_transport(travel_choices(nav,network,**dict(kwargs,hearth_anchor=Vec3(1980,0,0)))).mode=='hearth'
    assert choose_transport(travel_choices(nav,network,**dict(kwargs,team='alliance'))).mode=='walk'


def test_shortcut_needs_verified_ground_access():
    network=TaxiNetwork({1:TaxiNode(1,0,Vec3(50,0,0),'Here',(1,0)),
                         2:TaxiNode(2,0,Vec3(1950,0,0),'There',(1,0))},
                        (TaxiEdge(1,1,2,100,1900),))
    nav=NS(find_path=lambda mid,a,b:[] if b.x==50 else [a,b])
    choices=travel_choices(nav,network,map_id=0,origin=Vec3(0,0,0),
                           destination=Vec3(2000,0,0),known={1,2},team='horde',cash=500)
    assert all(c.mode!='flight' for c in choices)
