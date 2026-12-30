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


def test_no_way_is_worked_out_for_a_flight_that_cannot_win():
    """Live 20261230-170903: 15 seconds over eight flight masters for a walk of 297 yards."""
    nodes={i:TaxiNode(i,0,Vec3(x,0,0),str(i),(1,0)) for i,x in ((1,900),(2,1950),(3,60))}
    network=TaxiNetwork(nodes,(TaxiEdge(1,1,2,100,1050),TaxiEdge(2,3,2,100,1890)))
    asked=[]
    nav=NS(find_path=lambda mid,a,b:asked.append((a.x,b.x)) or [a,b])
    go=dict(map_id=0,origin=Vec3(0,0,0),known={1,2,3},team='horde',cash=500)
    assert [c.mode for c in travel_choices(nav,network,destination=Vec3(300,0,0),**go)]==['walk']
    assert asked==[(0,300)]
    asked.clear()
    best=choose_transport(travel_choices(nav,network,destination=Vec3(2000,0,0),**go))
    assert (best.source_id,best.destination_id)==(3,2) and asked==[(0,2000),(0,60),(1950,2000)]


def test_the_inn_is_not_looked_at_when_even_a_straight_way_from_it_is_slower():
    from wotlkbuddy.questing.hearth_travel import travel_saving
    asked=[]
    nav=NS(find_path=lambda mid,a,b:asked.append(a.x) or [a,b])
    assert travel_saving(nav,0,Vec3(0,0,0),Vec3(5000,0,0),Vec3(300,0,0))<=0 and set(asked)=={0}
