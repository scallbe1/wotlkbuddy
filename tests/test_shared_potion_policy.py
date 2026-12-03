from types import SimpleNamespace as NS

from wotlkbuddy.combat.consumables import emergency_heal,potion_choice,mark_potion_combat_end
from wotlkbuddy.live.potion_telemetry import PotionStack


def frame(hp=80,mana=10,*,combat=True,ready=True,uses_mana=True,level=13):
    return NS(truncated=False,player=NS(guid='owner',dead=False,in_combat=combat,
                  health=hp,max_health=100,level=level),
              resources=NS(mana=mana,max_mana=100),
              potion_inventory=NS(bag_complete=True,uses_mana=uses_mana,
                  stacks=(PotionStack(0,1,858,3,3,ready),
                          PotionStack(0,2,2455,3,5,ready),
                          PotionStack(0,3,3385,3,14,ready))))


def test_health_priority_mana_threshold_and_cooldown():
    assert potion_choice(frame(hp=35))[0]=='health'
    assert potion_choice(frame(hp=50)) is None
    assert potion_choice(frame())[1][2]==2455
    assert potion_choice(frame(ready=False)) is None
    assert potion_choice(frame(uses_mana=False)) is None
    assert potion_choice(frame(level=14))[1][2]==3385
    assert potion_choice(frame(combat=False)) is None


def test_potions_share_one_encounter_allowance_across_recovery_drivers():
    memory={}
    commands=[]
    def driver():
        return NS(linked_combat_memory=memory,chat=commands.append,
            emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True)
    d=driver()
    start=frame()
    end=frame(mana=70)
    samples=iter([start,end])
    assert emergency_heal(start,driver=d,fresh=lambda *_:next(samples),
        log=lambda _:None,now=lambda:100) is end
    assert commands==['/use 0 2']
    emergency_heal(frame(hp=20),driver=driver(),fresh=lambda *_:None,
        log=lambda _:None,now=lambda:300)
    assert len(commands)==1
    mark_potion_combat_end(frame(combat=False),driver())
    hurt=frame(hp=20)
    samples=iter([hurt,frame(hp=70)])
    emergency_heal(hurt,driver=driver(),fresh=lambda *_:next(samples),
        log=lambda _:None,now=lambda:400)
    assert commands==['/use 0 2','/use 0 1']
