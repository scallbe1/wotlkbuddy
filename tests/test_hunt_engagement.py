"""Engagement decisions and post-combat looting preserve original boundaries."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.questing.hunt_engagement import (
    BlockedEngagements, prepare_engagement, execute_engagement, loot_after_fight)
from wotlkbuddy.questing.hunt_retry import HuntRouteState
from wotlkbuddy.questing.combat import UnhittableMobError
from wotlkbuddy.live.control import LiveControlError


def state(guid='mob', *, combat=False, entry=123, in_range=True):
    return NS(player=NS(target_guid=guid, in_combat=combat),
              combat_target=NS(entry_id=entry, attackable=True,
                               dead=False, fireball_in_range=in_range))


def prepare_args(**changes):
    args = dict(routes=HuntRouteState(), allowed_sources=(123,),
                unhittable_guids=set(), unhittable_positions=[], target_xyz=Mock(return_value=None),
                world_position=Mock(), driver=NS(assess_pull=None), navigate=Mock(),
                capture=Mock(), guard=Mock(), clear_remaining_aggro=Mock(),
                fresh=Mock(), now=lambda: 0, log=Mock())
    args.update(changes)
    return args


def test_matching_in_range_target_can_be_engaged():
    s = state()
    assert prepare_engagement(s, 123, **prepare_args()) == (s, 123, None, 'attack')


def test_blocked_target_falls_back_to_search():
    s = state()
    args = prepare_args(unhittable_guids={'mob'})
    assert prepare_engagement(s, 123, **args) == (s, 123, None, 'search')
    args['target_xyz'].assert_not_called()


def test_rejected_pull_requests_route_replan_for_required_target():
    s = state()
    driver = NS(assess_pull=Mock(return_value=(s, None)), chat=Mock())
    cleared = state('')
    args = prepare_args(driver=driver, fresh=Mock(return_value=cleared),
                        world_position=Mock(return_value=(42, NS(position='staging'))))
    assert prepare_engagement(s, 123, **args) == (cleared, 123, None, 'retry')
    assert args['routes'].force_spawn_search
    assert args['routes'].route_replans == 1
    assert args['routes'].staging_visited == ['staging']


def test_post_fight_defense_precedes_unified_loot():
    s, recovered, looted = state(combat=True), state(), state('')
    defense = Mock(return_value=recovered)
    driver = NS(drain_encounter_loot=Mock(return_value=looted), remember_defeated=Mock())
    fallback = Mock()
    refreshed = state('')
    fresh = Mock(side_effect=[s, refreshed])
    assert loot_after_fight(s, driver=driver, fresh=fresh,
                            clear_remaining_aggro=defense, loot=fallback,
                            dead_guid='mob', expected=123, corpse_xyz=None, log=Mock()) is refreshed
    fresh.assert_called_with(looted)
    defense.assert_called_once_with(s)
    driver.remember_defeated.assert_called_once_with(recovered)
    driver.drain_encounter_loot.assert_called_once_with(recovered)
    fallback.assert_not_called()


def test_unhittable_active_attacker_cannot_be_abandoned():
    s = state()
    blocked = BlockedEngagements()
    with pytest.raises(LiveControlError, match='cannot safely abandon'):
        execute_engagement(s, 123, None, blocked=blocked, unhittable_guids=set(),
                           unhittable_positions=[], objectives=Mock(), collect_items=False,
                           spec=NS(entry=123), observed=NS(index=1, description='Mob: 0/8'),
                           qlog=lambda _: NS(objectives=()), attack=Mock(
                               side_effect=UnhittableMobError('mob', 'LOS')),
                           capture=Mock(return_value=state(combat=True)), guard=Mock(),
                           driver=Mock(), fresh=Mock(), clear_remaining_aggro=Mock(),
                           loot=Mock(), log=Mock())
    assert blocked.count == 0


def test_required_manageable_pair_retries_locally_before_rejection():
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing.encounter import Enemy, PullPlan
    from wotlkbuddy.questing.hunt_engagement import retry_local_pair
    s=state()
    s.player.health=s.player.max_health=177
    s.player.level=10
    s.player.dead=False
    s.resources=NS(mana=486,max_mana=486)
    s.combat_target.health=176
    s.combat_target.reaction=2
    s.combat_target.classification='normal'
    chosen=Enemy('mob',123,'Captain',Vec3(27.5,0,0),9,'normal',176)
    escort=Enemy('escort',124,'Escort',Vec3(28,2,0),8,'normal',156)
    plan=PullPlan(False,(chosen,escort),'prefer isolated enemy; nearby linked group')
    reposition=Mock(return_value=(s,True))
    routes=HuntRouteState()
    kwargs=dict(routes=routes,driver=NS(awareness=None),guard=Mock(),
        reposition=reposition,world_position=lambda _:(42,NS(position=Vec3(0,0,0))),
        clear_remaining_aggro=Mock(),capture=Mock(),log=Mock())
    assert retry_local_pair(s,plan,'mob',123,**kwargs)==(s,True)
    assert retry_local_pair(s,plan,'mob',123,**kwargs)==(s,True)
    assert retry_local_pair(s,plan,'mob',123,**kwargs)==(s,False)
    assert [call.args[-1] for call in reposition.call_args_list]==[0,1]
    assert all(call.kwargs=={'prefer_close':True} for call in reposition.call_args_list)
    assert not routes.force_spawn_search and not routes.staging_visited


def test_required_healer_pack_gets_local_approach_before_deferral(monkeypatch):
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing.encounter import Enemy, PullPlan
    from wotlkbuddy.questing.hunt_engagement import retry_local_pair
    from wotlkbuddy.combat import crowd_control
    monkeypatch.setattr(crowd_control,'is_healer',lambda m:m.entry==124)
    s=state()
    s.player.health=s.player.max_health=200
    s.player.level=11
    s.player.dead=False
    s.resources=NS(mana=500,max_mana=500)
    s.action_spells=(NS(name='Polymorph',usable=True,cooldown_ms=0),)
    s.combat_target.health=200
    s.combat_target.reaction=2
    s.combat_target.classification='normal'
    chosen=Enemy('mob',123,'Captain',Vec3(32,0,0),11,'normal',200)
    healer=Enemy('healer',124,'Healer',Vec3(34,1,0),10,'unknown',160)
    add=Enemy('add',125,'Guard',Vec3(33,2,0),10,'normal',160)
    plan=PullPlan(False,(chosen,healer,add),'healer pack requires verified control')
    routes=HuntRouteState()
    reposition=Mock(return_value=(s,True))
    kwargs=dict(routes=routes,driver=NS(awareness=None),guard=Mock(),
        reposition=reposition,world_position=lambda _:(42,NS(position=Vec3(0,0,0))),
        clear_remaining_aggro=Mock(),capture=Mock(),log=Mock())
    assert retry_local_pair(s,plan,'mob',123,**kwargs)==(s,True)
    assert retry_local_pair(s,plan,'mob',123,**kwargs)==(s,True)
    assert retry_local_pair(s,plan,'mob',123,**kwargs)==(s,False)
    assert reposition.call_count==2
    assert not routes.force_spawn_search
    routes.local_pull_attempts.clear()
    s.resources.mana=100
    assert retry_local_pair(s,plan,'mob',123,**kwargs)==(s,False)


def test_required_melee_trio_can_try_local_approach_before_geographic_rejection():
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing.encounter import Enemy, PullPlan
    from wotlkbuddy.questing.hunt_engagement import retry_local_pair
    s=state()
    s.player.health=s.player.max_health=237
    s.player.level=14
    s.player.dead=False
    s.resources=NS(mana=673,max_mana=673)
    s.combat_target.health=247
    s.combat_target.reaction=2
    s.combat_target.classification='normal'
    chosen=Enemy('mob',123,'Captain',Vec3(25.3,0,0),12,'normal',247)
    guards=(Enemy('g1',1660,'Guard',Vec3(26,2,0),8,'unknown',156),
            Enemy('g2',1660,'Guard',Vec3(26,-2,0),8,'unknown',156))
    plan=PullPlan(False,(chosen,*guards),'three-enemy pack requires verified control')
    routes=HuntRouteState()
    reposition=Mock(return_value=(s,True))
    kwargs=dict(routes=routes,driver=NS(awareness=None),guard=Mock(),
        reposition=reposition,world_position=lambda _:(42,NS(position=Vec3(0,0,0))),
        clear_remaining_aggro=Mock(),capture=Mock(),log=Mock())
    assert retry_local_pair(s,plan,'mob',123,**kwargs)==(s,True)
    assert retry_local_pair(s,plan,'mob',123,**kwargs)==(s,True)
    assert retry_local_pair(s,plan,'mob',123,**kwargs)==(s,False)
    assert all(call.kwargs=={'prefer_close':True} for call in reposition.call_args_list)
    assert not routes.force_spawn_search


def test_changed_pull_window_retries_locally_without_geographic_exclusion():
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing.encounter import Enemy,PullPlan
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    s=state()
    s.player.health=s.player.max_health=237
    s.player.level=14
    s.player.dead=False
    s.resources=NS(mana=673,max_mana=673)
    s.combat_target.health=198
    s.combat_target.reaction=2
    s.combat_target.classification='normal'
    chosen=Enemy('mob',123,'Wailing Ancestor',Vec3(31,0,0),10,'normal',198)
    add=Enemy('add',124,'Ancestor',Vec3(40,2,0),10,'normal',198)
    plan=PullPlan(False,(chosen,add),'independent pull window changed; reobserve')
    driver=NS(assess_pull=Mock(return_value=(s,plan)),chat=Mock())
    reposition=Mock(return_value=(s,True))
    args=prepare_args(driver=driver,reposition=reposition,
        world_position=lambda _:(42,NS(map_id=0,position=Vec3(0,0,0))))
    for _ in range(2):
        assert prepare_engagement(s,123,**args)==(s,123,None,'retry')
    with pytest.raises(EncounterRouteUnavailable,match='pull window changed'):
        prepare_engagement(s,123,**args)
    assert reposition.call_count==2
    assert not args['routes'].force_spawn_search
    assert not args['unhittable_guids'] and not args['unhittable_positions']
    assert not hasattr(driver,'rejected_encounters')
    assert not hasattr(driver,'dangerous_hunt_positions')


def test_rejection_memory_ignores_transient_pull_window():
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing.encounter import Enemy,PullPlan
    from wotlkbuddy.questing.rejected_encounters import remember_rejection
    pack=(Enemy('a',1534,'Ancestor',Vec3(31,0,0),10,'normal',198),
          Enemy('b',1534,'Ancestor',Vec3(40,0,0),10,'normal',198))
    driver=NS()
    where=NS(map_id=0)
    remember_rejection(driver,where,PullPlan(False,pack,
        'independent pull window changed; reobserve'),100.)
    assert not hasattr(driver,'rejected_encounters')
    remember_rejection(driver,where,PullPlan(False,pack,'actual unsafe group'),100.)
    assert len(driver.rejected_encounters)==2


@pytest.mark.parametrize('reason,mana',[
    ('health or mana too low for a fresh pull',356),
    ('prefer isolated enemy; nearby linked group',494),
])
def test_resource_gate_retains_target_and_never_creates_route_hazard(reason,mana):
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing.encounter import Enemy,PullPlan
    s=state()
    s.player.health=s.player.max_health=237
    s.player.level=14
    s.player.dead=False
    s.resources=NS(mana=mana,max_mana=673)
    chosen=Enemy('mob',123,'Ancestor',Vec3(30,0,0),10,'normal',198)
    plan=PullPlan(False,(chosen,),reason)
    driver=NS(assess_pull=Mock(return_value=(s,plan)),chat=Mock())
    args=prepare_args(driver=driver,world_position=Mock(),reposition=Mock())
    assert prepare_engagement(s,123,**args)==(s,123,None,'rest')
    assert not args['routes'].force_spawn_search
    assert not args['routes'].staging_visited
    assert not args['unhittable_guids'] and not args['unhittable_positions']
    driver.chat.assert_not_called()
    args['reposition'].assert_not_called()
    assert not hasattr(driver,'dangerous_hunt_positions')
    s.resources.mana=673
    driver.assess_pull.return_value=(s,PullPlan(True,(chosen,),'isolated target'))
    assert prepare_engagement(s,123,**args)==(s,123,None,'attack')
