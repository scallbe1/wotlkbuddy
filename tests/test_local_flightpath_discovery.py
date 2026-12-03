from types import SimpleNamespace as NS
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.horde.flightpath_discovery import select_local_node


def candidate(n,x,z=0):
    return NS(node=NS(node_id=n),spawn=NS(position=Vec3(x,0,z)))


def test_local_discovery_selects_unknown_same_floor_node_with_bounded_path():
    where=NS(map_id=0,position=Vec3(0,0,0))
    nodes=(candidate(1,10),candidate(2,15,9),candidate(3,20),candidate(4,30))
    nav=NS(find_path=lambda m,a,b:[a,b])
    assert select_local_node(nodes,{1},{3:100},where,nav,lambda:0)==nodes[3]


def test_remote_route_not_selected_even_if_near_in_straight_line():
    where=NS(map_id=0,position=Vec3(0,0,0))
    nav=NS(find_path=lambda m,a,b:[a,Vec3(0,100,0),b])
    assert select_local_node((candidate(1,30),),set(),{},where,nav,lambda:0) is None
