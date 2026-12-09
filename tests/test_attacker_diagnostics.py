from types import SimpleNamespace as NS
from unittest.mock import Mock

from wotlkbuddy.questing.attacker_diagnostics import observe_attacker_frames


def frame(entry,level,hp,maximum,rank,name,*,attacks=True,serial=1):
    guid=f'0xF130{entry:06X}{serial:06X}'
    return NS(truncated=False,player=NS(guid='mage',target_guid=guid,target_name=name,
        dead=False,in_combat=True,level=14,health=237,max_health=237),
        resources=NS(mana=500,max_mana=673),
        combat_target=NS(entry_id=entry,attackable=True,dead=False,attacks_player=attacks,
                         level=level,health=hp,max_health=maximum,classification=rank,
                         creature_type='Humanoid'))


def test_attacker_diagnostics_reports_new_verified_attackers_and_realm_abilities():
    initial=frame(1538,9,186,186,'normal','Scarlet Friar')
    same=frame(1538,9,100,186,'normal','Scarlet Friar')
    unrelated=frame(2529,24,1953,1953,'elite','Son of Arugal',attacks=False)
    elite=frame(2529,24,1953,1953,'elite','Son of Arugal')
    log=[]
    fresh=Mock(side_effect=[same,unrelated,elite,elite])
    observe=observe_attacker_frames(fresh,initial,log.append)
    for _ in range(4):
        observe(initial)
    assert len(log)==2
    assert 'Scarlet Friar' in log[0] and 'level=9' in log[0] and 'HP=186/186' in log[0]
    assert 'role=healer' in log[0] and 'Lesser Heal' in log[0]
    assert 'Son of Arugal' in log[1] and 'level=24' in log[1] and 'HP=1953/1953' in log[1]
    assert 'rank=elite' in log[1] and 'OVERMATCHED' in log[1]
    assert 'player level=14' in log[1]
    assert fresh.call_count==4


def test_an_unrostered_mob_reports_the_assumption_being_made():
    log=[]
    observe_attacker_frames(Mock(),frame(999999,None,100,100,'','Unknown'),log.append)
    assert 'role=melee (assumed)' in log[0] and 'realm abilities=unknown' in log[0]
