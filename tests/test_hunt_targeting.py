"""Independent tests of authorized live target selection."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.hunt_targeting import acquire_hunt_target


def snapshot(guid='', entry=123, *, combat=False, attackable=True, dead=False):
    return NS(player=NS(target_guid=guid, in_combat=combat),
              combat_target=NS(entry_id=entry, attackable=attackable, dead=dead)
              if guid else None)


def context(**overrides):
    driver = NS(awareness=None, chat=Mock())
    args = dict(driver=driver, spec=NS(sources=()), allowed_sources=(123,),
                unhittable_guids=set(), force_spawn_search=False,
                world_position=Mock(return_value=(42, NS(position=Vec3(0, 0, 0), z=0))),
                fresh=Mock(), log=Mock(), creature_entry_from_guid=lambda _: 123)
    args.update(overrides)
    return args


@pytest.mark.parametrize('combat,force', [(True, False), (False, True)])
def test_no_targeting_during_combat_or_forced_spawn_search(combat, force):
    state = snapshot(combat=combat)
    args = context(force_spawn_search=force)
    assert acquire_hunt_target(state, **args) is state
    args['driver'].chat.assert_not_called()
    args['fresh'].assert_not_called()


def test_existing_authorized_target_preserved():
    state = snapshot('mob')
    args = context()
    assert acquire_hunt_target(state, **args) is state
    args['driver'].chat.assert_not_called()


def test_blocked_guid_is_cleared_and_not_reused():
    blocked, available = snapshot('blocked'), snapshot('available')
    args = context(unhittable_guids={'blocked'},
                   fresh=Mock(side_effect=[snapshot(), available]))
    assert acquire_hunt_target(blocked, **args) is available
    assert [call.args[0] for call in args['driver'].chat.call_args_list] == [
        '/cleartarget', '/targetenemy']


def test_the_exposed_mob_of_a_clump_is_taken_before_the_deep_one():
    # Crowd count ties across a tight clump, so distance used to decide it and
    # picked the mob furthest in. Live 20261214-202406: that was the deepest
    # Ravenclaw Drudger, behind two others on a terrace 9.4y up.
    def mob(guid, x):
        return NS(guid=guid, entry=123, position=Vec3(x, 0, 0))
    awareness = NS(read=Mock(return_value=[mob('deep', 30), mob('middle', 32),
                                           mob('edge', 40)]),
                   acquire=Mock(side_effect=lambda state, guid, entry: snapshot(guid)))
    args = context(driver=NS(awareness=awareness, chat=Mock()))
    acquire_hunt_target(snapshot(), **args)
    assert awareness.acquire.call_count == 1
    assert awareness.acquire.call_args.args[1] == 'edge'


def reachable_nav():
    """A navmesh that connects any two points in a straight line, so height
    alone never blocks the shot and only the ranking decides which mob he walks
    toward -- the situation the live run was in, where the terrace had a
    connected route and he took it."""
    def find_path(map_id, origin, target):
        span = (target.x - origin.x, target.y - origin.y, target.z - origin.z)
        steps = int((span[0] ** 2 + span[1] ** 2 + span[2] ** 2) ** .5 // 3) + 1
        return [Vec3(origin.x + span[0] * i / steps, origin.y + span[1] * i / steps,
                     origin.z + span[2] * i / steps) for i in range(steps + 1)]
    return NS(find_path=find_path)


def test_a_mob_on_his_own_level_outranks_one_that_has_to_be_climbed_to():
    # Both shots are legal here, so this is the periphery choice and not a
    # connectivity failure: the terrace mob is two yards nearer, which used to
    # be enough to win, and walking into the camp for its angle cost a death.
    def mob(guid, x, z):
        return NS(guid=guid, entry=123, position=Vec3(x, 0, z))
    awareness = NS(read=Mock(return_value=[mob('terrace', 28, 9), mob('level', 30, 0)]),
                   acquire=Mock(side_effect=lambda state, guid, entry: snapshot(guid)))
    where = NS(map_id=0, position=Vec3(0, 0, 0), z=0)
    args = context(driver=NS(awareness=awareness, chat=Mock()), nav=reachable_nav(),
                   world_position=Mock(return_value=(42, where)))
    acquire_hunt_target(snapshot(), **args)
    assert awareness.acquire.call_count == 1
    assert awareness.acquire.call_args.args[1] == 'level'


def test_awareness_excludes_wrong_entry_floor_and_blocked_guid():
    def mob(guid, entry, z=0):
        return NS(guid=guid, entry=entry, position=Vec3(32, 0, z))
    awareness = NS(read=Mock(return_value=[
        mob('wrong-entry', 456), mob('wrong-floor', 123, 9),
        mob('blocked', 123), mob('valid', 123)]),
        acquire=Mock(return_value=snapshot('valid')))
    driver = NS(awareness=awareness, chat=Mock())
    args = context(driver=driver, unhittable_guids={'blocked'})
    before = snapshot()
    assert acquire_hunt_target(before, **args).player.target_guid == 'valid'
    awareness.acquire.assert_called_once_with(before, 'valid', 123)


def test_awareness_rejects_wrong_guid_even_with_matching_entry():
    awareness = NS(read=Mock(return_value=[
        NS(guid='expected', entry=123, position=Vec3(32, 0, 0))]),
        acquire=Mock(return_value=snapshot('wrong-guid')))
    driver = NS(awareness=awareness, chat=Mock())
    cleared = snapshot()
    args = context(driver=driver, fresh=Mock(return_value=cleared))
    assert acquire_hunt_target(snapshot(), **args) is cleared
    driver.chat.assert_called_once_with('/cleartarget')


def test_legacy_search_stops_on_repeated_target():
    wrong = snapshot('other', entry=456)
    args = context(fresh=Mock(return_value=wrong))
    assert acquire_hunt_target(snapshot(), **args) is wrong
    assert args['driver'].chat.call_count == 2


def test_live_target_selection_prefers_isolated_over_near_pack():
    def mob(guid,x,entry=123):
        return NS(guid=guid,entry=entry,position=Vec3(x,0,0),health=80,faction=14)
    rows=[mob('near',15),mob('escort',17,456),mob('isolated',30+10)]
    awareness=NS(read=Mock(return_value=rows),
                 acquire=Mock(return_value=snapshot('isolated')))
    driver=NS(awareness=awareness,chat=Mock())
    args=context(driver=driver)
    result=acquire_hunt_target(snapshot(),**args)
    assert result.player.target_guid=='isolated'
    awareness.acquire.assert_called_once_with(__import__('unittest.mock',fromlist=['ANY']).ANY,'isolated',123)


@pytest.mark.parametrize('connected', [True,False])
def test_ramp_target_requires_connected_walkable_route(connected):
    origin=Vec3(0,0,0)
    target=Vec3(25,0,9)
    nav=Mock()
    nav.find_path.return_value=(origin,target if connected else Vec3(20,0,0))
    nav.segment_clear.return_value=True
    awareness=NS(read=Mock(return_value=[NS(guid='ramp',entry=123,position=target)]),
                 acquire=Mock(return_value=snapshot('ramp')))
    args=context(driver=NS(awareness=awareness,chat=Mock()),nav=nav,
                 world_position=Mock(return_value=(42,NS(position=origin,z=0,map_id=7))))
    result=acquire_hunt_target(snapshot(),**args)
    assert result.player.target_guid==('ramp' if connected else '')
    assert awareness.acquire.call_count==int(connected)


@pytest.mark.parametrize('height',[9.,-9.])
def test_complete_ramp_route_not_rejected_by_sidestep_raycast_limit(height):
    from wotlkbuddy.questing.hunt_height_staging import target_height_reachable
    origin=Vec3(0,0,0)
    target=Vec3(25,0,height)
    nav=Mock()
    nav.find_path.return_value=(origin,target)
    nav.segment_clear.return_value=False
    assert target_height_reachable(nav,NS(map_id=0,position=origin),target)
    nav.segment_clear.assert_not_called()
    nav.find_path.return_value=(origin,Vec3(20,0,0))
    assert not target_height_reachable(nav,NS(map_id=0,position=origin),target)


def test_tracked_lower_floor_objective_is_not_repeatedly_selected():
    boss=NS(guid='boss',entry=123,position=Vec3(14,0,-22),health=120)
    awareness=NS(read=Mock(return_value=[boss]),acquire=Mock())
    driver=NS(awareness=awareness,chat=Mock())
    where=NS(map_id=0,position=Vec3(0,0,0),z=0)
    cleared=snapshot()
    args=context(driver=driver,terrain=NS(anchors=[where],
                 entrance=NS(map_id=0,guid='boss')),
                 world_position=Mock(return_value=(42,where)),
                 fresh=Mock(return_value=cleared))
    assert acquire_hunt_target(snapshot('boss'),**args) is cleared
    driver.chat.assert_called_once_with('/cleartarget')
    awareness.acquire.assert_not_called()
