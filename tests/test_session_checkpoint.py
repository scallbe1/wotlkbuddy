from argparse import Namespace
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.horde.entrance_model import EntranceMemory
from wotlkbuddy.horde.hunt_terrain import HuntTerrain
from wotlkbuddy.horde.session_checkpoint import (
    checkpoint_path, snapshot, write_checkpoint, read_checkpoint, restore, read_point)


def setup():
    state=NS(player=NS(guid='character',level=11),quests=())
    terrain=HuntTerrain(anchors=[(0,Vec3(1,2,3)),(1,Vec3(4,5,6))])
    terrain.entrance=EntranceMemory(0,42,'mob',Vec3(20,0,0),
        reached=[Vec3(5,0,0)],blocked_edges=[(Vec3(6,0,0),.5)],
        offered=[Vec3(7,0,0)],steps=3,pending_path=(Vec3(5,0,0),Vec3(20,0,0)),
        threat_edges=[(120.,Vec3(9,0,0),0.)],withdrawals=2)
    args=Namespace(nav_dll='nav',profiles_root='profiles',_quest_deferrals={},
                   _hunt_memory={'character':{'hunt_terrain':terrain}})
    return args,state,terrain


def test_checkpoint_retains_geometry_not_pending_actions(tmp_path):
    args,state,terrain=setup()
    path=checkpoint_path(args,'character',tmp_path)
    write_checkpoint(path,snapshot(args,state,0,clock=lambda:100.,ticks=lambda:50.))
    data=read_checkpoint(path,'character',0,clock=lambda:120.)
    fresh=HuntTerrain()
    args._hunt_memory['character']['hunt_terrain']=fresh
    restore(args,state,0,data,clock=lambda:120.,ticks=lambda:70.)
    assert fresh.anchors==[(0,Vec3(1,2,3))]
    memory=fresh.entrance_archive[(0,42,'mob')][1]
    assert memory.reached==terrain.entrance.reached
    assert memory.blocked_edges==terrain.entrance.blocked_edges
    assert not memory.pending_path and not memory.threat_edges and not memory.offered
    assert memory.steps==0 and memory.withdrawals==0
    assert fresh.entrance is None


def test_checkpoint_never_crosses_character_map_or_expiry(tmp_path):
    args,state,_=setup()
    path=checkpoint_path(args,'character',tmp_path)
    write_checkpoint(path,snapshot(args,state,0,clock=lambda:100.,ticks=lambda:50.))
    assert read_checkpoint(path,'other',0,clock=lambda:110.) is None
    assert read_checkpoint(path,'character',1,clock=lambda:110.) is None
    assert read_checkpoint(path,'character',0,clock=lambda:401.) is None
    assert read_checkpoint(path,'character',0,clock=lambda:99.) is None
    assert checkpoint_path(args,'other',tmp_path)!=path


@pytest.mark.parametrize('point',[[1,2,float('nan')],[1,2,100001],[1,2],['1',2,3]])
def test_invalid_checkpoint_coordinates_are_rejected(point):
    with pytest.raises(ValueError):
        read_point(point)
