from types import SimpleNamespace as NS
from unittest.mock import Mock

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.camp_access import staging_needs_recovery
from wotlkbuddy.questing.encounter import Enemy, PullPlan, sheep_first_pull
from wotlkbuddy.questing.patrol_route_policy import patrol_aware_bypass
from wotlkbuddy.combat.crowd_control import (LinkedFight, cast_control,
                                             linked_focus, linked_target_authorized)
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


def test_polymorph_that_starts_combat_opens_on_the_exact_planned_primary():
    """Live, Dalaran camp: the sheep started combat, the planned primary had not
    noticed yet, and refusing to damage it left 20 s of Tab cycling with no
    attacker to answer while the sheep ran down. The primary is selected by
    exact GUID and hostile, so the plan goes ahead."""
    primary,escort=mob('primary',0),mob('escort',20)
    rule=POLYMORPH_RULE
    action=NS(name=rule.spell,spell_id=118,usable=True,in_range=True,cooldown_ms=0)
    player=NS(target_guid=escort.guid,in_combat=False,dead=False,level=15)
    target=NS(entry_id=escort.entry,attackable=True,dead=False,health=100,max_health=100,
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
    assert out is primary_frame and result is not None and result.allowed
    assert driver.chat.call_count==1  # /stopattack only
    driver.cast_action_spell.assert_called_once_with(state,118)
    assert linked_target_authorized(out,driver)


def escort_frames(escort, rule, *, health=100, sheepped=False, selected=True):
    target = NS(entry_id=escort.entry, max_health=100, health=health, attackable=True,
                dead=False, reaction=2, creature_type='Humanoid',
                classification='normal', level=12, attacks_player=True)
    return NS(player=NS(guid='tras', target_guid=(escort.guid if selected else None),
                        in_combat=True, dead=False, level=15,
                        health=300, max_health=400),
              combat_target=target, resources=NS(mana=300),
              current_cast_remaining_ms=0,
              target_auras=(rule.aura,) if sheepped else (),
              action_spells=(NS(name=rule.spell, spell_id=118, usable=True,
                                in_range=True, cooldown_ms=0),))


def opening_fight(primary, escort, rule, *, health=100):
    from collections import deque
    from time import monotonic
    commands = []
    fight = LinkedFight(primary, escort, rule, monotonic() + 20, opening_aggro=True)
    frames = deque([escort_frames(escort, rule, health=health),
                    escort_frames(escort, rule, health=health, sheepped=True)])
    driver = NS(linked_fight=fight, chat=commands.append,
                cast_action_spell=lambda s, sid: commands.append(f'cast{sid}'),
                target_objective_name=lambda *a, **k: True,
                emergency_stop_requested=lambda: False,
                wow_is_foreground=lambda: True)
    fresh = lambda *a: (frames.popleft() if frames else
                        escort_frames(escort, rule, health=health, sheepped=True))
    return driver, commands, fresh


def test_an_attacking_escort_is_sheeped_before_the_mage_is_hurt():
    primary, escort, rule = mob('primary', 0), mob('escort', 6), POLYMORPH_RULE
    driver, commands, fresh = opening_fight(primary, escort, rule)
    _, authorized = linked_focus(escort_frames(escort, rule), driver=driver,
                                fresh=fresh, log=lambda _: None)
    assert 'cast118' in commands and not authorized
    assert not driver.linked_fight.opening_aggro  # control moved to the escort


def test_a_wounded_escort_is_finished_instead_of_sheeped_again():
    # A sheep regenerates its target, so re-caging a wounded mob returns the
    # damage just dealt; only a full-health escort is worth a new sheep.
    primary, escort, rule = mob('primary', 0), mob('escort', 6), POLYMORPH_RULE
    driver, commands, fresh = opening_fight(primary, escort, rule, health=50)
    linked_focus(escort_frames(escort, rule, health=50), driver=driver,
                 fresh=fresh, log=lambda _: None)
    assert 'cast118' not in commands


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
    with patch('wotlkbuddy.questing.patrol_route_policy.detour_around_encounters',return_value=None) as relay, \
         patch('wotlkbuddy.questing.patrol_route_policy.contour_route',return_value=None) as contour:
        assert patrol_aware_bypass(NS(),world,dest,driver,lambda:NS(),lambda _:None,
                                  lambda _:None,max_distance=800) is None
    # A patrol 420 yards away is outside the trip's reach: no contour search at all.
    relay.assert_called_once()
    contour.assert_not_called()
