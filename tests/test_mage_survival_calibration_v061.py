from types import SimpleNamespace as NS

from wotlkbuddy.combat.controlled_recovery import recovery_needed
from wotlkbuddy.combat.runtime import fire_blast_limit, finishing_action
from wotlkbuddy.combat.rotation import Ability, CombatContext
from wotlkbuddy.live.codec import parse_payload


def test_proactive_heal_window_only_when_bandage_verified_ready():
    state=NS(player=NS(health=170,max_health=317),recently_bandaged=False,
             mage_supplies=NS(bandage_bag=0,bandage_slot=1,bandage_item_id=2581,bandage_quantity=5))
    assert recovery_needed(state)
    state.recently_bandaged=True
    assert not recovery_needed(state)
    state.player.health=100
    assert recovery_needed(state)


def test_fire_blast_learning_uses_absolute_hp_not_percentage():
    state=NS(player=NS(level=15),fire_blast_samples=((2137,15,8,4,66,78),))
    limit,note=fire_blast_limit(state,2137)
    # Typical observed hit, not the lowest roll: (66+78)//2.
    assert limit==72 and 'power 8' in note
    blast=Ability(2137,'Fire Blast','8',in_range=True)
    ctx=CombatContext('MAGE',.5,400,.5,.3,True,True,True,False)
    assert finishing_action((blast,),ctx,72,blast_limit=limit)==blast
    assert finishing_action((blast,),ctx,73,blast_limit=limit) is None
    state.player.level=16
    # No sample at this level: the rank's typical hit, (57+67)//2.
    assert fire_blast_limit(state,2137)[0]==62


def test_low_sample_does_not_raise_known_execute_threshold():
    state=NS(player=NS(level=15),fire_blast_samples=((2137,15,0,1,75,75),))
    assert fire_blast_limit(state,2137)[0]==62
    state.fire_blast_samples=((2137,15,0,1,56,56),)
    assert fire_blast_limit(state,2137)[0]==56


def test_fire_blast_telemetry_sample_round_trip():
    # Minimal player frame plus the optional combat observation.
    payload=b'P\tTras\t0x0000000000000001\t15\t170\t317\t1\t0\t0.5\t0.5\t1\t2\tSilverpine\t\t\nFB\t2137\t15\t8\t4\t66\t78\n'
    state=parse_payload(payload,1)
    assert state.fire_blast_samples==((2137,15,8,4,66,78),)


def test_nova_can_target_actual_remaining_pack_attacker():
    from wotlkbuddy.combat.mage_tactics import nova_ready
    from wotlkbuddy.combat.crowd_control import LinkedFight
    from wotlkbuddy.combat.mage_profile import POLYMORPH_RULE
    primary,secondary,actual=(NS(guid=g) for g in ('planned','sheep','actual'))
    state=NS(truncated=False,player=NS(dead=False,in_combat=True,target_guid='actual',max_health=317),
        resources=NS(class_token='MAGE'),combat_target=NS(dead=False,attackable=True,
            attacks_player=True,max_health=247,reaction=2),target_auras=(),
        current_cast_remaining_ms=0,fireball_cast_remaining_ms=0,
        action_spells=(NS(name='Frost Nova',usable=True,cooldown_ms=0,in_range=True,key='0'),))
    driver=NS(linked_fight=LinkedFight(primary,secondary,POLYMORPH_RULE,100,remaining=(actual,)))
    assert nova_ready(state,driver)==state.action_spells[0]
    state.player.target_guid='sheep'
    assert nova_ready(state,driver) is None
