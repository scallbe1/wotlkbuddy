from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.combat.crowd_control import (
    CONTROL_RULES, LinkedFight, control_action, cast_control,
    linked_focus, protected_control_target, fleeing_target, is_caster)
from wotlkbuddy.combat.mage_hotbar import cleanup_plan
from wotlkbuddy.questing.encounter import PullPlan
from wotlkbuddy.live.codec import _parse_combat_target


PRIMARY=NS(guid='primary',entry=1662,name='Captain Perrine')
ESCORT=NS(guid='escort',entry=1537,name='Scarlet Zealot')
RULE=CONTROL_RULES['MAGE'][0]


def state(enemy=ESCORT, *, aura=(), hp=100, dead=False, creature='Humanoid', combat=False,
          attacks=True):
    return NS(player=NS(target_guid=enemy.guid,dead=False,in_combat=combat,level=8),
              combat_target=NS(entry_id=enemy.entry,attackable=True,dead=dead,
                  health=hp,max_health=100,reaction=2,classification='normal',
                  level=8,creature_type=creature,attacks_player=attacks),
              target_auras=aura,action_spells=(NS(name='Polymorph',spell_id=118,
                  usable=True,in_range=True,cooldown_ms=0),),recent_kills=())


def test_hotbar_preserves_polymorph_and_frost_nova():
    assert cleanup_plan([(6,'spell',118,'Polymorph'),(7,'spell',122,'Frost Nova')],{6,7})==[]


def test_creature_type_is_verified_and_old_telemetry_still_decodes():
    parts=['T','1537','100','100','0','1','1','0','2','8','normal']
    assert _parse_combat_target(parts,None).creature_type==''
    assert _parse_combat_target(parts+['Humanoid'],None).creature_type=='Humanoid'


def test_control_requires_exact_living_eligible_creature():
    assert control_action(state(),ESCORT,RULE).spell_id==118
    assert control_action(state(creature='Undead'),ESCORT,RULE) is None
    assert control_action(state(PRIMARY),ESCORT,RULE) is None


def test_controlled_pull_verifies_aura_then_selects_primary():
    events=[]
    frames=iter([state(),state(aura=('Polymorph',),combat=True),state(PRIMARY,combat=True)])
    driver=NS(chat=events.append,cast_action_spell=lambda s,i:events.append(i),
              target_objective_name=lambda n:events.append(n) or True)
    plan=PullPlan(False,(PRIMARY,ESCORT),'linked')
    s,result=cast_control(state(),PRIMARY,ESCORT,RULE,plan,plan,
        driver=driver,fresh=lambda _:next(frames),log=lambda _:None)
    assert result.allowed and s.player.target_guid=='primary'
    assert events==['/stopattack',118,'Captain Perrine']
    assert protected_control_target(state(aura=('Polymorph',)),driver)


def test_unconfirmed_control_never_authorizes_pull():
    driver=NS(chat=lambda _:None,cast_action_spell=lambda *_:None)
    plan=PullPlan(False,(PRIMARY,ESCORT),'linked')
    s,result=cast_control(state(),PRIMARY,ESCORT,RULE,plan,plan,
        driver=driver,fresh=lambda _:state(),log=lambda _:None)
    assert not result.allowed
    assert not hasattr(driver,'linked_fight')


def test_controlled_escort_released_after_verified_primary_death():
    from time import monotonic
    driver=NS(linked_fight=LinkedFight(PRIMARY,ESCORT,RULE,monotonic()+20),
        target_objective_name=lambda _:True)
    sheep=state(aura=('Polymorph',),combat=True,attacks=False)
    assert protected_control_target(sheep,driver)
    assert linked_focus(sheep,driver=driver,fresh=lambda _:state(PRIMARY,combat=True),
                        log=lambda _:None)[1]
    result,authorized=linked_focus(state(PRIMARY,dead=True,hp=0,combat=True),
        driver=driver,fresh=lambda _:sheep,log=lambda _:None)
    assert authorized and result.player.target_guid=='escort'
    assert not protected_control_target(result,driver)


def test_a_wounded_player_does_not_clean_up_a_live_escort():
    # The 19 HP death at the camp: the primary died, the escort was still alive
    # at 227 of 241, too wounded to re-sheep, and the answer was to walk into
    # it. A fresh mob is a second pull, not a cleanup.
    from time import monotonic
    def wired():
        # linked_focus clears the fight once it resolves, so each call needs its own.
        return NS(linked_fight=LinkedFight(PRIMARY,ESCORT,RULE,monotonic()+20),
                  target_objective_name=lambda _:True)
    def player(state, health):
        state.player.health, state.player.max_health = health, 332
        return state
    # The cage had broken and the escort was swinging: 85 of 100 is too
    # wounded to re-sheep, which is why no control was offered.  recovery_needed
    # reads the live frame, so the refreshed frame carries the same health.
    def escort(health):
        return player(state(ESCORT, hp=85, combat=True, attacks=True), health)
    notes=[]
    result, authorized = linked_focus(
        player(state(PRIMARY, dead=True, hp=0, combat=True), 19),
        driver=wired(), fresh=lambda _: escort(19), log=notes.append)
    assert not authorized
    assert any('holding damage to recover' in note for note in notes)
    # With health to spend, the cleanup is still the ordinary answer.
    assert linked_focus(
        player(state(PRIMARY, dead=True, hp=0, combat=True), 332),
        driver=wired(), fresh=lambda _: escort(332), log=lambda _:None)[1]


def test_fleeing_enemy_must_be_exact_low_health_target():
    s=state(PRIMARY,hp=10,attacks=False,combat=True)
    assert fleeing_target(s,'primary',1662)
    assert not fleeing_target(s,'escort',1537)


def travel_pair():
    from wotlkbuddy.game.types import Vec3
    primary=NS(guid=PRIMARY.guid,entry=1536,name='Scarlet Missionary',
               level=8,classification='normal',position=Vec3(20,0,0),health=100)
    escort=NS(guid=ESCORT.guid,entry=1537,name=ESCORT.name,
              level=8,classification='normal',position=Vec3(22,0,0),health=100)
    return primary,escort


def test_turnin_corridor_can_control_pair_without_active_kill_objective():
    from wotlkbuddy.combat.crowd_control import prepare_linked_pull
    from wotlkbuddy.questing.threat_scan import assess_corridor_pull
    primary,escort=travel_pair()
    opening=state(primary)
    opening.player.health=opening.player.max_health=162
    opening.resources=NS(class_token='MAGE',mana=453,max_mana=453)
    frames=iter([state(escort),state(escort),state(escort,aura=('Polymorph',),combat=True),
                 state(primary,combat=True)])
    actions=[]
    awareness=NS(_fresh=lambda _:next(frames))
    driver=NS(chat=actions.append,cast_action_spell=lambda s,i:actions.append(i),
              target_objective_name=lambda name:actions.append(name) or True,
              active_quest_entries=())
    plan=PullPlan(False,(primary,escort),'linked')
    result,allowed=assess_corridor_pull(driver,
        lambda s,entries:prepare_linked_pull(s,plan,primary,driver=driver,
            awareness=awareness,quest_entries=entries,log=lambda _:None),opening)
    assert allowed.allowed and result.player.target_guid==primary.guid
    assert actions==[escort.name,'/stopattack',118,primary.name]
    assert driver.assessing_travel_corridor is False


def test_unrelated_pair_without_corridor_context_is_not_authorized():
    from wotlkbuddy.combat.crowd_control import prepare_linked_pull
    primary,escort=travel_pair()
    opening=state(primary)
    plan=PullPlan(False,(primary,escort),'linked')
    result,allowed=prepare_linked_pull(opening,plan,primary,driver=NS(),
        awareness=NS(),quest_entries=(),log=lambda _:None)
    assert result is opening and not allowed.allowed


def test_control_rejection_explains_ineligible_creature_and_range():
    from wotlkbuddy.combat.crowd_control import control_rejection
    assert 'Undead' in control_rejection(state(creature='Undead'),ESCORT,(RULE,),NS())
    s=state()
    s.action_spells=()
    s.resources=NS(mana=453)
    assert '28.0y' in control_rejection(s,ESCORT,(RULE,),NS(control_range=lambda _:28))


def test_corridor_context_is_restored_after_assessment_error():
    import pytest
    from wotlkbuddy.questing.threat_scan import assess_corridor_pull
    driver=NS(assessing_travel_corridor=False)
    def fail(*_):
        assert driver.assessing_travel_corridor is True
        raise RuntimeError('assessment interrupted')
    with pytest.raises(RuntimeError,match='assessment interrupted'):
        assess_corridor_pull(driver,fail,object())
    assert driver.assessing_travel_corridor is False


def test_collection_objective_can_use_opening_control():
    from wotlkbuddy.combat.crowd_control import prepare_linked_pull
    primary,escort=travel_pair()
    opening=state(primary)
    opening.player.health=opening.player.max_health=162
    opening.resources=NS(class_token='MAGE',mana=453,max_mana=453)
    frames=iter([state(escort),state(escort),state(escort,aura=('Polymorph',),combat=True),
                 state(primary,combat=True)])
    actions=[]
    driver=NS(chat=actions.append,cast_action_spell=lambda s,i:actions.append(i),
              target_objective_name=lambda name:actions.append(name) or True)
    plan=PullPlan(False,(primary,escort),'linked')
    result,allowed=prepare_linked_pull(opening,plan,primary,driver=driver,
        awareness=NS(_fresh=lambda _:next(frames)),
        quest_entries=(1535,1536,1537,1538,1539,1540),log=lambda _:None)
    assert allowed.allowed and result.player.target_guid==primary.guid
    assert actions==[escort.name,'/stopattack',118,primary.name]


def test_approved_weaker_undead_pair_can_be_fought_without_polymorph():
    from wotlkbuddy.questing.encounter import assess_linked_pull
    primary,escort=travel_pair()
    opening=state(primary,creature='Undead')
    opening.player.level=9
    opening.player.health=opening.player.max_health=162
    opening.resources=NS(class_token='MAGE',mana=453,max_mana=453)
    selected=state(escort,creature='Undead')
    restored=state(primary,creature='Undead')
    restored.player.level=9
    restored.player.health=restored.player.max_health=162
    restored.resources=opening.resources
    frames=iter([selected,restored])
    driver=NS(assessing_travel_corridor=True,target_objective_name=lambda _:True,
              chat=lambda _:None)
    plan=PullPlan(True,(primary,escort),'two weaker enemies including escorts; high resources')
    result,allowed=assess_linked_pull(opening,plan,primary,driver,
        NS(_fresh=lambda _:next(frames)),(),lambda _:None)
    assert result is restored and allowed is plan


def test_level_ten_commits_to_two_level_six_undead_without_target_cycling():
    from wotlkbuddy.questing.encounter import assess_encounter, assess_linked_pull
    primary, escort = travel_pair()
    primary.entry = escort.entry = 1526
    primary.name = escort.name = 'Ravaged Corpse'
    primary.level = escort.level = 6
    primary.health = escort.health = 120
    opening = state(primary, creature='Undead', hp=120)
    opening.player.level = 10
    opening.player.health = opening.player.max_health = 177
    opening.resources = NS(class_token='MAGE', mana=486, max_mana=486)
    opening.combat_target.level = 6
    opening.combat_target.max_health = 120
    from wotlkbuddy.game.types import Vec3
    plan = assess_encounter(opening.player, opening.resources, Vec3(0,0,0),
                            primary, (primary, escort))
    assert plan.allowed
    def unexpected(*_):
        raise AssertionError('Clearly weaker pair must not cycle targets')
    driver = NS(assessing_travel_corridor=True, chat=unexpected,
                target_objective_name=unexpected)
    result, approved = assess_linked_pull(opening, plan, primary, driver,
        NS(_fresh=unexpected), (), lambda _: None)
    assert result is opening and approved is plan


def test_decisive_weaker_pull_retains_resource_identity_and_encounter_guards():
    from wotlkbuddy.questing.encounter import decisive_weaker_pull
    primary, escort = travel_pair()
    primary.level = escort.level = 6
    opening = state(primary, creature='Undead')
    opening.player.level = 10
    opening.player.health = opening.player.max_health = 177
    opening.resources = NS(class_token='MAGE', mana=486, max_mana=486)
    plan = PullPlan(True, (primary, escort), 'approved weaker pair')
    driver = NS(assessing_travel_corridor=True)
    assert decisive_weaker_pull(opening, plan, primary, driver, ())
    assert not decisive_weaker_pull(opening, plan, primary, NS(), ())
    assert not decisive_weaker_pull(opening, PullPlan(False, plan.enemies, 'unknown risk'),
                                     primary, driver, ())
    opening.resources.mana = 300
    assert not decisive_weaker_pull(opening, plan, primary, driver, ())
    opening.resources.mana = 486
    escort.classification = 'elite'
    assert not decisive_weaker_pull(opening, plan, primary, driver, ())
    escort.classification = 'normal'
    opening.player.target_guid = escort.guid
    assert not decisive_weaker_pull(opening, plan, primary, driver, ())


def test_a_known_caster_is_controlled_instead_of_traded_blows_with():
    """Darkeye Bonecaster 1522 casts Frostbolt on the player.

    Before the roster covered Tirisfal that read as an unknown melee mob, this
    pair counted as a clearly weaker pack, and the bot traded blows with a
    caster at full mana.  Knowing the cast is what opens the control path.
    """
    from wotlkbuddy.questing.encounter import assess_encounter, assess_linked_pull
    from wotlkbuddy.game.types import Vec3
    primary,escort=travel_pair()
    primary.entry,primary.level,primary.health=1522,8,143
    escort.entry,escort.level,escort.health,escort.classification=1531,7,137,'unknown'
    opening=state(primary,hp=143,creature='Undead')
    opening.player.level=11
    opening.player.health=opening.player.max_health=192
    opening.resources=NS(class_token='MAGE',mana=520,max_mana=520)
    plan=assess_encounter(opening.player,opening.resources,Vec3(0,0,0),primary,(primary,escort))
    assert plan.allowed
    assert any(is_caster(enemy) for enemy in plan.enemies)
    def attempted(*_):
        raise AssertionError('control attempted')
    driver=NS(assessing_travel_corridor=True,chat=attempted,target_objective_name=attempted)
    with pytest.raises(AssertionError, match='control attempted'):
        assess_linked_pull(opening,plan,primary,driver,
                           NS(_fresh=attempted),(),lambda _:None)


def test_descriptor_only_escort_needs_extra_level_advantage_and_known_primary():
    from wotlkbuddy.questing.encounter import decisive_weaker_pull
    primary,escort=travel_pair()
    primary.level,escort.level=8,7
    primary.health,escort.health=143,137
    escort.classification='unknown'
    opening=state(primary,hp=143)
    opening.player.level=11
    opening.player.health=opening.player.max_health=192
    opening.resources=NS(class_token='MAGE',mana=520,max_mana=520)
    driver=NS(assessing_travel_corridor=True)
    plan=PullPlan(True,(primary,escort),'approved weaker pair')
    assert decisive_weaker_pull(opening,plan,primary,driver,())
    escort.level=8
    assert not decisive_weaker_pull(opening,plan,primary,driver,())
    escort.level=7
    opening.combat_target.classification='elite'
    assert not decisive_weaker_pull(opening,plan,primary,driver,())
    opening.combat_target.classification='normal'
    escort.level=None
    assert not decisive_weaker_pull(opening,plan,primary,driver,())


def full_state(enemy=ESCORT, **kw):
    s=state(enemy,**kw)
    s.player.health=s.player.max_health=162
    s.resources=NS(class_token='MAGE',mana=453,max_mana=453)
    return s


def friar_pack():
    from wotlkbuddy.game.types import Vec3
    primary=NS(guid='p',entry=1539,name='Scarlet Neophyte',level=10,
               classification='normal',position=Vec3(0,0,0),health=100)
    friar=NS(guid='f',entry=1538,name='Scarlet Friar',level=9,
             classification='normal',position=Vec3(16,0,0),health=90)
    return primary,friar


def test_arriving_escort_prefers_the_healer_within_the_arrival_window():
    from wotlkbuddy.questing.encounter import arriving_escort
    from wotlkbuddy.game.types import Vec3
    primary,friar=friar_pack()
    zealot=NS(guid='z',entry=1537,name='Scarlet Zealot',level=10,
              classification='normal',position=Vec3(5,0,0),health=100)
    distant=NS(guid='q',entry=1537,name='Scarlet Zealot',level=10,
               classification='normal',position=Vec3(40,0,0),health=100)
    assert arriving_escort(primary,(primary,zealot,friar,distant)).guid=='f'
    assert arriving_escort(primary,(primary,distant)) is None


def test_sheep_first_pull_controls_the_arriving_healer_before_damage():
    from wotlkbuddy.questing.encounter import PullPlan, sheep_first_pull
    primary,friar=friar_pack()
    opening=state(primary)
    opening.player.level=10
    opening.player.health=opening.player.max_health=162
    opening.resources=NS(class_token='MAGE',mana=453,max_mana=453)
    frames=iter([full_state(friar),full_state(friar),
                 full_state(friar,aura=('Polymorph',)),full_state(primary)])
    actions=[]
    driver=NS(chat=actions.append,cast_action_spell=lambda s,i:actions.append(i),
              target_objective_name=lambda name:actions.append(name) or True,
              assessing_travel_corridor=True)
    logs=[]
    isolated=PullPlan(True,(primary,),'isolated target')
    result,plan=sheep_first_pull(opening,isolated,primary,(primary,friar),
        driver,NS(_fresh=lambda _:next(frames)),(),logs.append)
    assert plan.allowed and plan.reason=='verified crowd-controlled escort'
    assert result.player.target_guid==primary.guid
    assert actions==[friar.name,'/stopattack',118,primary.name]
    assert logs[0].startswith('Sheep-first pull: escort 1538')
    assert driver.linked_fight.primary.guid==primary.guid
    assert driver.linked_fight.secondary.guid==friar.guid


def test_healer_pair_never_falls_back_to_isolated_damage_when_sheep_fails():
    from wotlkbuddy.questing.encounter import PullPlan, sheep_first_pull
    primary,friar=friar_pack()
    opening=state(primary)
    opening.player.level=10
    opening.player.health=opening.player.max_health=162
    opening.resources=NS(class_token='MAGE',mana=453,max_mana=453)
    frames=iter([full_state(friar,creature='Undead'),full_state(primary)])
    actions=[]
    driver=NS(chat=actions.append,cast_action_spell=lambda s,i:actions.append(i),
              target_objective_name=lambda name:actions.append(name) or True,
              assessing_travel_corridor=True)
    logs=[]
    isolated=PullPlan(True,(primary,),'isolated target')
    result,plan=sheep_first_pull(opening,isolated,primary,(primary,friar),
        driver,NS(_fresh=lambda _:next(frames)),(),logs.append)
    assert not plan.allowed and result.player.target_guid==friar.guid
    assert 118 not in actions
    assert any('control not confirmed' in line for line in logs)


def test_healer_pair_is_resource_gated_at_low_mana_without_touching_target():
    from wotlkbuddy.questing.encounter import PullPlan, sheep_first_pull
    primary,friar=friar_pack()
    opening=state(primary)
    opening.player.health=opening.player.max_health=162
    opening.resources=NS(class_token='MAGE',mana=200,max_mana=453)
    actions=[]
    driver=NS(chat=actions.append,assessing_travel_corridor=True)
    logs=[]
    isolated=PullPlan(True,(primary,),'isolated target')
    result,plan=sheep_first_pull(opening,isolated,primary,(primary,friar),
        driver,NS(_fresh=lambda _:state(primary)),(),logs.append)
    assert result is opening and not plan.allowed and actions==[]
    assert any('control not confirmed' in line for line in logs)


def test_healer_selected_first_changes_to_verified_dps_and_continues_corridor():
    from time import monotonic
    from wotlkbuddy.questing.threat_scan import assessed_damage_target
    from wotlkbuddy.combat.mage_tactics import healer_pair
    primary,friar=friar_pack()
    assert healer_pair((friar,primary))==(primary,friar)
    opening=full_state(primary)
    driver=NS(linked_fight=LinkedFight(primary,friar,RULE,monotonic()+20))
    plan=PullPlan(True,(friar,primary),'verified crowd-controlled escort')
    assert assessed_damage_target(opening,driver,plan,friar.guid,friar.entry,
                                  lambda _:None)==(primary.guid,primary.entry)
    # A changed GUID is only accepted for the exact verified controlled plan.
    assert assessed_damage_target(opening,driver,PullPlan(True,(friar,primary),'isolated'),
                                  friar.guid,friar.entry,lambda _:None)==(friar.guid,friar.entry)
    assert assessed_damage_target(full_state(friar),driver,plan,friar.guid,friar.entry,
                                  lambda _:None)==(friar.guid,friar.entry)


def test_quest_healer_uses_shared_dps_opener_without_assuming_credit(monkeypatch):
    from time import monotonic
    from unittest.mock import Mock
    from wotlkbuddy.questing.hunt_engagement import controlled_quest_escort
    from wotlkbuddy.questing import threat_scan
    primary,friar=friar_pack()
    opening=full_state(primary)
    opening.combat_target.fireball_in_range=True
    driver=NS(linked_fight=LinkedFight(primary,friar,RULE,monotonic()+20))
    plan=PullPlan(True,(friar,primary),'verified crowd-controlled escort')
    execute=Mock(return_value=opening)
    monkeypatch.setattr(threat_scan,'execute_preemptive_pull',execute)
    assert controlled_quest_escort(opening,driver,plan,friar.guid,Mock(),Mock(),set(),
                                   lambda _:None) is opening
    assert execute.call_args.args==(opening,primary.guid,primary.entry)
    assert controlled_quest_escort(opening,driver,plan,primary.guid,Mock(),Mock(),set(),
                                   lambda _:None) is None
    assert execute.call_count==1
    opening.combat_target.fireball_in_range=False
    assert controlled_quest_escort(opening,driver,plan,friar.guid,Mock(),Mock(),set(),
                                   lambda _:None) is opening
    assert execute.call_count==1


def melrache_strength_fixture():
    """Exact primary plus descriptor-only bodyguards from run 20261204-050329."""
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing.encounter import Enemy, assess_encounter
    primary=Enemy('captain',1665,'Captain Melrache',Vec3(25.3,0,0),12,'normal',247)
    guards=(Enemy('guard1',1660,'Scarlet Bodyguard',Vec3(26,2,0),8,'unknown',156),
            Enemy('guard2',1660,'Scarlet Bodyguard',Vec3(26,-2,0),8,'unknown',156))
    opening=state(primary,hp=247)
    opening.player.level=14
    opening.player.health=opening.player.max_health=237
    opening.resources=NS(class_token='MAGE',mana=673,max_mana=673)
    opening.combat_target.level=12
    opening.combat_target.max_health=247
    plan=assess_encounter(opening.player,opening.resources,Vec3(0,0,0),
                         primary,(primary,*guards),(1665,))
    return opening,primary,plan


def test_required_weaker_melee_trio_engages_without_mandatory_sheep():
    from wotlkbuddy.questing.encounter import assess_linked_pull
    opening,primary,plan=melrache_strength_fixture()
    assert plan.allowed
    def unexpected(*_):
        raise AssertionError('Approved weaker melee trio must not require target cycling or sheep')
    driver=NS(chat=unexpected,target_objective_name=unexpected)
    logs=[]
    result,approved=assess_linked_pull(opening,plan,primary,driver,
        NS(_fresh=unexpected),(1665,),logs.append)
    assert result is opening and approved is plan
    assert any('control optional' in line for line in logs)


def test_decisive_melee_trio_requires_strength_role_identity_and_resources():
    from dataclasses import replace
    from wotlkbuddy.questing.encounter import decisive_weaker_pull
    opening,primary,plan=melrache_strength_fixture()
    driver=NS()
    def approved(candidate=plan,entries=(1665,)):
        return decisive_weaker_pull(opening,candidate,primary,driver,entries)
    assert approved()
    assert not approved(entries=())
    assert not approved(replace(plan,allowed=False))
    for changes in ({'classification':'elite'}, {'level':11}, {'level':None},
                    {'health':500}, {'entry':1538}, {'entry':999999}):
        changed=replace(plan.enemies[2],**changes)
        assert not approved(replace(plan,enemies=(*plan.enemies[:2],changed)))
    opening.player.target_guid='guard1'
    assert not approved()
    opening.player.target_guid=primary.guid
    opening.combat_target.classification='elite'
    assert not approved()
    opening.combat_target.classification='normal'
    opening.resources.mana=300
    assert not approved()


def test_undead_same_template_escort_does_not_trigger_sheep_first():
    from wotlkbuddy.questing.encounter import sheep_first_pull
    primary,escort=travel_pair()
    escort.entry=primary.entry
    opening=full_state(primary,creature='Undead')
    def unexpected(*_):
        raise AssertionError('Immune escort must not be selected')
    plan=PullPlan(True,(primary,),'isolated target')
    driver=NS(assessing_travel_corridor=True,chat=unexpected,
              target_objective_name=unexpected)
    result,approved=sheep_first_pull(opening,plan,primary,(primary,escort),
        driver,NS(_fresh=unexpected),(),lambda _:None)
    assert result is opening and approved is plan


def test_reactive_undead_melee_does_not_cycle_for_polymorph():
    from wotlkbuddy.combat.crowd_control import reactive_control
    primary,escort=travel_pair()
    escort.entry=primary.entry
    opening=state(primary,creature='Undead',combat=True,attacks=True)
    def unexpected(*_):
        raise AssertionError('No Polymorph target cycling on undead')
    driver=NS(chat=unexpected,target_objective_name=unexpected,
        awareness=NS(survey=lambda *a,**k:(opening,(primary,escort),())),
        combat_position=lambda _:NS(position=primary.position))
    assert reactive_control(opening,driver=driver,fresh=unexpected,log=lambda _:None) is opening


def test_reactive_control_leaves_idle_neighbours_alone_and_says_why():
    """An idle enemy 20 yards off in a single-target fight is not tab-selected
    every few seconds; the log says why nothing was controlled, once."""
    from wotlkbuddy.combat.crowd_control import reactive_control
    from wotlkbuddy.game.types import Vec3
    primary,escort=travel_pair()
    escort.position=Vec3(40,0,0)
    opening=state(primary,combat=True,attacks=True)
    opening.resources=NS(class_token='MAGE',mana=400,max_mana=400)
    opening.player.health=opening.player.max_health=200
    def unexpected(*_):
        raise AssertionError('No selection of an idle neighbour')
    logs=[]
    driver=NS(chat=unexpected,target_objective_name=unexpected,
        awareness=NS(survey=lambda *a,**k:(opening,(primary,escort),())),
        combat_position=lambda _:NS(position=primary.position))
    assert reactive_control(opening,driver=driver,fresh=unexpected,log=logs.append) is opening
    assert logs==['Reactive control: 1 other enemies seen, none at his side (or casting) that Polymorph can hold']
    driver.last_reactive_control_scan=None
    reactive_control(opening,driver=driver,fresh=unexpected,log=logs.append)
    assert len(logs)==1


def test_the_hunt_attack_loop_runs_reactive_control():
    """Live 20261219-170129: 'Opening ... with reactive control', then no Polymorph at all."""
    import inspect
    from wotlkbuddy.questing import hunt_attack
    assert 'apply_tactics(s,reactive=True' in inspect.getsource(hunt_attack)


def test_reactive_control_waits_out_a_cast_or_global_cooldown():
    """Live 20261219-200007: every scan found him mid-cast or in the global
    cooldown, so Polymorph never went off against three Moonrage melee."""
    from wotlkbuddy.combat.crowd_control import control_when_ready
    busy=state(combat=True)
    busy.player.dead=False
    busy.action_spells=(NS(name='Polymorph',spell_id=118,usable=True,in_range=True,cooldown_ms=1200),)
    ready=state(combat=True)
    frames=iter([busy,ready])
    result,action=control_when_ready(busy,ESCORT,RULE,None,lambda s,_=None:next(frames))
    assert result is ready and action.spell_id==118
    casting=state(combat=True)
    casting.current_cast_remaining_ms=900
    result,action=control_when_ready(casting,ESCORT,RULE,None,lambda s,_=None:ready)
    assert action.spell_id==118


def test_reactive_control_does_not_wait_for_a_real_blocker():
    from wotlkbuddy.combat.crowd_control import control_when_ready
    far=state(combat=True)
    far.action_spells=(NS(name='Polymorph',spell_id=118,usable=True,in_range=False,cooldown_ms=0),)
    def unexpected(*_):
        raise AssertionError('Out of range is not worth waiting for')
    assert control_when_ready(far,ESCORT,RULE,None,unexpected)==(far,None)
    long=state(combat=True)
    long.action_spells=(NS(name='Polymorph',spell_id=118,usable=True,in_range=True,cooldown_ms=8000),)
    assert control_when_ready(long,ESCORT,RULE,None,unexpected)==(long,None)
