from dataclasses import replace
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.encounter import Enemy
from wotlkbuddy.questing.pull_windows import isolated_window, observe_isolated_pull
from wotlkbuddy.combat.crowd_control import controlled_pack_order


def enemy(guid,entry,x,y=0,hp=100):
    return Enemy(guid,entry,guid,Vec3(x,y,0),10,'normal',hp)


def test_separate_static_guard_and_departing_patrol_have_independent_window():
    origin=Vec3(0,0,0)
    guard=enemy('guard',1539,23)
    second=enemy('second',1539,40)
    patrol=enemy('patrol',1540,32,16)
    before=(guard,second,patrol)
    after=(guard,second,replace(patrol,position=Vec3(34,18,0)))
    assert isolated_window(origin,guard,before,after,())
    assert not isolated_window(origin,guard,before,(guard,second),())
    assert not isolated_window(origin,guard,before,after,(object(),))


def test_closing_patrol_and_close_bodyguards_do_not_authorize_single_pull():
    origin=Vec3(0,0,0)
    guard=enemy('guard',1539,23)
    patrol=enemy('patrol',1540,39,8)
    closing=replace(patrol,position=Vec3(36,8,0))
    assert not isolated_window(origin,guard,(guard,patrol),(guard,closing),())
    bodyguards=(guard,enemy('bodyguard1',1540,25,2),enemy('bodyguard2',1540,26,-2))
    assert not isolated_window(origin,guard,bodyguards,bodyguards,())


def test_non_caster_trio_sheeps_a_guard_and_kills_the_required_enemy_first():
    """Operator: sheep one bodyguard, Nova the others, kill Melrache first."""
    boss=enemy('required',1665,25,hp=280)
    first=enemy('guard1',1540,25,2,hp=100)
    second=enemy('guard2',1540,26,-2,hp=120)
    assert controlled_pack_order((boss,first,second),boss,(1665,))==(boss,second,(first,))


def test_healer_priority_preserved_for_three_enemy_pack():
    boss=enemy('required',1665,25,hp=280)
    healer=enemy('healer',1538,25,2,hp=100)
    guard=enemy('guard',1540,26,-2,hp=120)
    primary,control,remaining=controlled_pack_order((boss,healer,guard),boss,(1665,))
    assert control==healer
    assert {primary.guid,*(e.guid for e in remaining)}=={boss.guid,guard.guid}


def test_observation_confirms_exact_target_before_authorizing_pull():
    origin=Vec3(0,0,0)
    guard=enemy('guard',1539,23)
    other=enemy('other',1540,40)
    state=NS(player=NS(target_guid=guard.guid,dead=False,in_combat=False,
                      health=200,max_health=200,level=13),
             resources=NS(mana=300,max_mana=300),
             combat_target=NS(entry_id=guard.entry,attackable=True,dead=False,
                              health=100,reaction=2))
    where=NS(map_id=0,position=origin)
    awareness=NS(_fresh=lambda s:s,survey=lambda *a,**k:(state,(guard,other),()))
    args=dict(driver=NS(assessing_travel_corridor=True),awareness=awareness,
              player_position=lambda s:where,target_position=lambda s:guard.position,
              quest_entries=(),sleep=lambda s:None,log=lambda s:None)
    _,plan=observe_isolated_pull(state,guard,(guard,other),(),**args)
    assert plan.allowed and plan.enemies==(guard,)
    awareness.survey=lambda *a,**k:(state,(guard,),())
    _,plan=observe_isolated_pull(state,guard,(guard,other),(),**args)
    assert not plan.allowed


def test_waits_for_patrol_to_depart_instead_of_rejecting_guard_pull():
    guard=enemy('guard',1540,23)
    second=enemy('second',1540,45)
    patrol=enemy('patrol',1540,28,3)
    state=NS(player=NS(target_guid=guard.guid,dead=False,in_combat=False,
                      health=237,max_health=237,level=14),
             resources=NS(mana=650,max_mana=673),
             combat_target=NS(entry_id=guard.entry,attackable=True,dead=False,
                              health=100,reaction=2))
    where=NS(map_id=0,position=Vec3(0,0,0))
    observations=iter([(guard,second,replace(patrol,position=Vec3(32,7,0))),
                       (guard,second,replace(patrol,position=Vec3(37,12,0))),
                       (guard,second,replace(patrol,position=Vec3(40,16,0)))])
    awareness=NS(_fresh=lambda s:s,survey=lambda *a,**kw:(state,next(observations),()))
    delays=[]
    logs=[]
    _,plan=observe_isolated_pull(state,guard,(guard,second,patrol),(),
        driver=NS(assessing_travel_corridor=True),awareness=awareness,
        player_position=lambda s:where,target_position=lambda s:guard.position,
        quest_entries=(),sleep=delays.append,log=logs.append)
    assert plan.allowed and plan.enemies==(guard,)
    assert len(delays)==3
    assert any('Patrol moving' in line for line in logs)
