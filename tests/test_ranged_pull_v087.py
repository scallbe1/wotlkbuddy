from dataclasses import replace
from unittest.mock import Mock

from test_postquest_v021 import snap
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.ranged_pull import ranged_approach_clear
from wotlkbuddy.questing.defense import defend_against_aggro
from wotlkbuddy.live.codec import CombatTarget, MageBuffState


def test_long_ranged_clearance_does_not_call_short_sidestep_check():
    nav = Mock()
    a, b = Vec3(0,0,0), Vec3(20,0,0)
    nav.find_path.return_value = [a,b]
    assert ranged_approach_clear(nav,0,a,b)
    nav.segment_clear.assert_not_called()
    nav.find_path.return_value = [a,Vec3(10,8,0),b]
    assert not ranged_approach_clear(nav,0,a,b)


def test_defense_continues_at_10_percent_hp():
    base = snap()
    player = replace(base.player, health=7, max_health=70, in_combat=True,
                     target_guid='0xF1300005E2000001')
    alive = replace(base, player=player, sequence=1,
                    combat_target=CombatTarget(1506,10,10,False,True,True,True,3),
                    mage_buffs=MageBuffState(True,True,True,True,True))
    dead = replace(alive, sequence=2, player=replace(player,in_combat=False),
                   combat_target=replace(alive.combat_target,health=0,dead=True))
    driver = Mock(spec=['wow_is_foreground','emergency_stop_requested','chat'])
    driver.wow_is_foreground.return_value = True
    driver.emergency_stop_requested.return_value = False
    frames = iter([dead, replace(dead,sequence=3)])
    result = defend_against_aggro(initial=alive,capture=lambda:next(frames),
                                 driver=driver,sleep=lambda _:None)
    assert not result.player.in_combat
    driver.chat.assert_called_once_with('/cast Fireball')


def test_a_combat_step_up_stairs_is_checked_on_the_stair_surface():
    # Live 20261221-005353: the Frost Nova backstep on the Undercity shop
    # stairs was refused every time; the spot behind him was a step higher.
    from wotlkbuddy.questing.ranged_pull import combat_step_clear
    a = Vec3(1413, 341, -66)
    flat_end = Vec3(1413, 336, -66)
    stair = Vec3(1413, 336, -64)

    def find_path(m, s, e):
        if abs(e.z - stair.z) < .1:
            return [s, e]
        return []                         # nothing reaches the point inside the stairs
    nav = Mock()
    nav.find_path.side_effect = find_path
    nav.nearest_point.return_value = stair
    assert combat_step_clear(nav, 0, a, flat_end)
    nav.nearest_point.return_value = Vec3(1413, 336, -56)   # a ledge 10 yards up: not a step
    assert not combat_step_clear(nav, 0, a, flat_end)


def test_a_refused_retreat_says_why():
    from types import SimpleNamespace as NS
    from wotlkbuddy.combat.mage_tactics import retreat_geometry
    me = NS(position=Vec3(0, 0, 0), facing_rad=0.)
    target = NS(guid='t', entry=6492, position=Vec3(3, 0, 6))     # a floor above him
    driver = NS(combat_position=lambda s: me, direct_path_clear=lambda a, b: True,
                awareness=NS(survey=lambda s, w, probe: (None, [target], [])))
    state = NS(player=NS(target_guid='t', health=100, max_health=300), target_auras=('Frost Nova',),
               combat_target=NS(entry_id=6492, health=300, max_health=386))
    assert retreat_geometry(state, driver) is None
    assert 'above or below' in driver.retreat_refusal
    target.position = Vec3(3, 0, 2.5)                              # a few stairs up: fine
    assert retreat_geometry(state, driver) is not None
