from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.emergency_disengage import escape_candidates,verified_escape_step


def enemy(guid,x,y=0):
    return NS(guid=guid,position=Vec3(x,y,0))


def test_escape_moves_away_without_running_into_another_enemy():
    where=NS(position=Vec3(0,0,0),facing_rad=0,map_id=0,z=0)
    attacker=enemy('elite',3)
    choices=escape_candidates(where,attacker,(attacker,),())
    assert choices
    assert all(c[3].distance_to(attacker.position)>3 for c in choices)
    add=enemy('add',-4)
    guarded=escape_candidates(where,attacker,(attacker,add),())
    assert all(c[1]!='backward' for c in guarded)


def test_verified_escape_moves_then_releases_and_checks_combat():
    where=NS(position=Vec3(0,0,0),facing_rad=0,map_id=0,z=0)
    attacker=enemy('elite',3)
    state=NS(player=NS(in_combat=True))
    safe=NS(player=NS(in_combat=False))
    keys=[]
    driver=NS(keyboard=NS(key_down=lambda k:keys.append(('down',k)),
                          key_up=lambda k:keys.append(('up',k))),
              direct_path_clear=lambda a,b:True,
              wow_is_foreground=lambda:True,emergency_stop_requested=lambda:False)
    result,moved=verified_escape_step(state,driver,(where,attacker,(attacker,),()),
                    fresh=lambda *_:safe,log=lambda _:None,sleep=lambda _:None)
    assert result is safe and moved
    assert len(keys)==2 and keys[0][0]=='down' and keys[1]==('up',keys[0][1])


def test_no_verified_escape_geometry_means_no_movement():
    where=NS(position=Vec3(0,0,0),facing_rad=0,map_id=0,z=0)
    attacker=enemy('elite',3)
    state=NS(player=NS(in_combat=True))
    driver=NS(keyboard=NS(),direct_path_clear=lambda a,b:False)
    assert verified_escape_step(state,driver,(where,attacker,(attacker,),()),
        fresh=lambda *_:None,log=lambda _:None,sleep=lambda _:None)==(state,False)
