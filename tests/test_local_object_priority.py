from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.local_object_priority import finish_local_object_first


def scene(*,distance=18,z=0,missing=(),hp=237,slots=5,mode='objectives',entry=1571):
    state=NS(truncated=False,player=NS(guid='owner',dead=False,in_combat=False,
        health=hp,max_health=237),resources=NS(free_bag_slots=slots,mana=673,max_mana=673))
    driver=NS(missing_essential_spells=set(missing),wow_is_foreground=lambda:True,
              emergency_stop_requested=lambda:False)
    args=NS(only=mode,_continuous_training_check=True)
    where=NS(position=Vec3(0,0,0),map_id=0)
    goal=NS(quest_id=422,object_id=1571,object_name='Dusty Spellbooks')
    logs=[]
    result=finish_local_object_first(args,None,lambda:(state,where),driver,77,logs.append,
        observe=lambda *a,**k:[NS(entry=entry,position=Vec3(distance,0,z))],
        select=lambda:('gameobject',goal,None,None))
    return result,logs


def test_level_up_inside_cleared_building_defers_optional_training():
    result,logs=scene()
    assert result and '18.0y away' in logs[0]


def test_distant_wrong_floor_wrong_object_essential_spell_or_explicit_training():
    for options in ({'distance':60},{'z':5},{'entry':999},{'missing':('Frostbolt',)},
                    {'hp':100},{'slots':2},{'mode':'train'}):
        assert not scene(**options)[0]
