from types import SimpleNamespace as NS
from unittest.mock import Mock

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.horde.camp_access import staging_needs_recovery
from wotlkbuddy.horde.encounter import Enemy, PullPlan, sheep_first_pull
from wotlkbuddy.horde.patrol_route_policy import patrol_aware_bypass
from wotlkbuddy.combat.crowd_control import cast_control, linked_focus, linked_target_authorized
from wotlkbuddy.combat.mage_profile import POLYMORPH_RULE


def mob(guid,x):
    return Enemy(guid,100,'mob',Vec3(x,0,0),12,'normal',100,'Humanoid')


def test_sheep_first_rejects_escort_with_its_own_linked_trio():
    primary,escort,a,b=(mob('primary',0),mob('escort',20),mob('a',29),mob('b',37))
    state=NS(player=NS(level=15,max_health=400),resources=NS())
    driver=NS(chat=Mock(),cast_action_spell=Mock())
    result,plan=sheep_first_pull(state,PullPlan(True,(primary,),'isolated'),primary,
        (primary,escort,a,b),driver,None,(100,),lambda _:None)
    assert result is state and not plan.allowed
    assert {e.guid for e in plan.enemies}=={'primary','escort','a','b'}
    driver.chat.assert_not_called()
    driver.cast_action_spell.assert_not_called()


def test_polymorph_that_starts_combat_does_not_authorize_unengaged_primary():
    primary,escort=mob('primary',0),mob('escort',20)
    rule=POLYMORPH_RULE
    action=NS(name=rule.spell,spell_id=118,usable=True,in_range=True,cooldown_ms=0)
    player=NS(target_guid=escort.guid,in_combat=False,dead=False,level=15)
    target=NS(entry_id=escort.entry,attackable=True,dead=False,health=100,
              reaction=2,creature_type='Humanoid',classification='normal',level=12,
              attacks_player=False)
    state=NS(player=player,combat_target=target,target_auras=(),action_spells=(action,))
    combat=NS(player=NS(**{**vars(player),'in_combat':True}),combat_target=target,
              target_auras=(rule.aura,),action_spells=(action,))
    primary_frame=NS(player=NS(**{**vars(player),'in_combat':True,'target_guid':primary.guid}),
        combat_target=target,target_auras=(),action_spells=(action,))
    driver=NS(chat=Mock(),cast_action_spell=Mock(),target_objective_name=Mock(return_value=True))
    snapshots=iter((state,combat,primary_frame))
    plan=PullPlan(True,(primary,escort),'pair')
    out,result=cast_control(state,primary,escort,rule,plan,plan,
        driver=driver,fresh=lambda *_:next(snapshots),log=lambda _:None)
    assert out is primary_frame and result is None and driver.linked_fight.opening_aggro
    assert driver.chat.call_count==1  # /stopattack only
    driver.cast_action_spell.assert_called_once_with(state,118)
    assert not linked_target_authorized(out,driver)
    _,authorized=linked_focus(out,driver=driver,fresh=Mock(),log=lambda _:None)
    assert not authorized
    target.attacks_player=True
    assert linked_target_authorized(out,driver)


def test_standoff_preflight_detects_incomplete_endpoint():
    origin=Vec3(839.6,1591,39.7)
    staging=Vec3(843.8,1569.4,36.1)
    where=NS(map_id=0,position=origin)
    nav=NS(find_path=lambda *_:(origin,Vec3(840,1588,39.7)))
    assert staging_needs_recovery(nav,where,staging)
    nav.find_path=lambda *_:(origin,staging)
    assert not staging_needs_recovery(nav,where,staging)


def test_distant_patrol_does_not_trigger_two_expensive_contour_searches():
    from unittest.mock import patch
    origin,dest=Vec3(0,0,0),Vec3(22,0,0)
    driver=NS(realm_patrol_geometry={0:(Vec3(420,0,0),)},
              patrol_observe=lambda *_:())
    world=NS(map_id=0,position=origin)
    with patch('wotlkbuddy.horde.patrol_route_policy.detour_around_encounters',return_value=None) as relay, \
         patch('wotlkbuddy.horde.patrol_route_policy.contour_route',return_value=None) as contour:
        assert patrol_aware_bypass(NS(),world,dest,driver,lambda:NS(),lambda _:None,
                                  lambda _:None,max_distance=800) is None
    relay.assert_called_once()
    contour.assert_called_once()
    assert contour.call_args.kwargs['query_limit']==160
