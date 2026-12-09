from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.encounter import Enemy
from wotlkbuddy.questing.objective_clearance import objective_pair_budget,objective_clearance_scope
from wotlkbuddy.questing.threat_scan import entrance_scan_scope,weaker_corridor,corridor_pack_gate


def enemy(guid,x,level=11,classification='unknown'):
    return Enemy(guid,1769,'guard',Vec3(x,0,0),level,classification,180)


def state(hp=222,mana=600):
    return NS(player=NS(level=13,health=hp,max_health=222,dead=False,in_combat=False),
              resources=NS(mana=mana,max_mana=636))


def test_close_object_scope_excludes_remote_threats_and_restores_driver():
    driver=NS()
    origin=Vec3(0,0,0)
    goal=Vec3(38,0,0)
    @objective_clearance_scope
    def travel(path,**kw):
        assert driver.objective_clearance_active
        ahead,scan,clearance=entrance_scan_scope(driver,path,35,12)
        assert ahead==path[:1] and scan==20 and clearance==10
    travel([Vec3(6,0,0),goal],driver=driver,world=NS(position=origin),destination=goal)
    assert not driver.objective_clearance_active


def test_two_inferred_guards_behind_doorway_allow_closer_acquisition():
    enemies=(enemy('a',8.3),enemy('b',19.5),enemy('c',21.2))
    positions=[m.position for m in enemies[:2]]
    driver=NS(objective_clearance_active=True)
    assert not weaker_corridor(state(),enemies,(),positions)
    weak=weaker_corridor(state(),enemies,(),positions,driver)
    assert weak
    rows,count=corridor_pack_gate([],[(8.3,'a'),(19.5,'b')],awareness=NS(),
        assess=lambda _:None,enemies=enemies,unknown=(),origin=Vec3(0,0,0),
        crowd_limit=2,weak=weak,driver=driver,pack_positions=positions,detection_yards=20)
    assert rows==[] and count==1
    assert not getattr(driver,'dangerous_hunt_positions',[])


def test_doorway_budget_does_not_authorize_large_unknown_or_elite_packs():
    pair=(enemy('a',8),enemy('b',15))
    assert objective_pair_budget(state(),pair,())
    assert not objective_pair_budget(state(),(*pair,enemy('c',18)),())
    assert not objective_pair_budget(state(hp=100),pair,())
    assert not objective_pair_budget(state(),pair,(NS(),))
    assert not objective_pair_budget(state(),(enemy('a',8,classification='elite'),),())
