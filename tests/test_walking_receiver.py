"""Live 20261228-074748: 28 minutes for one hand-in to Gann Stonespire, who walks a road; three trips ended by a clock."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import npc_visit, return_turnin
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable


def at(x):
    return NS(position=Vec3(x, 0., 0.))


def test_the_time_for_a_walk_starts_again_with_new_ground_and_with_a_fight_won():
    clock = [0.]
    until = npc_visit.time_for_the_walk(lambda: clock[0], 450)
    quiet, won = NS(recent_kills=()), NS(recent_kills=((1, 'a', 'Foreman'),))
    assert until(quiet, at(0.)) == 450
    clock[0] = 300.
    assert until(quiet, at(10.)) == 450             # stood about
    assert until(quiet, at(60.)) == 750
    clock[0] = 600.
    assert until(won, at(60.)) == 1050
    clock[0] = 700.
    assert until(won, at(62.)) == 1050


def deliver(monkeypatch, moves):
    """patrol_delivery with a search that captures once for every (seconds, x, in combat)."""
    clock, me, finished = [0.], [at(0.), False], {}
    monkeypatch.setattr(return_turnin, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(return_turnin, 'active_receiver_candidate', lambda *a: True)
    monkeypatch.setattr(return_turnin, 'finish_delivery', lambda **k: finished.update(k) or 'done')

    def search(capture, **_):
        for seconds, x, fighting in moves:
            clock[0] += seconds
            me[:] = [at(x), fighting]
            capture()
        return True
    monkeypatch.setattr(npc_visit, 'visit_known_patrol', search)
    capture = lambda: NS(truncated=False, player=NS(guid='me', dead=False, in_combat=me[1]))
    driver = NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True)
    result = return_turnin.patrol_delivery(
        profile=None, step=NS(npc_name='Gann Stonespire', entry=3341), quest_id=843, pid=1, capture=capture,
        driver=driver, nav=None, spawns=None, world=NS(map_id=1), world_position=lambda s: (1, me[0]),
        player=NS(guid='me'), destination=Vec3(3000., 0., 0.), start_time=0., max_seconds=450, travel=None,
        turnin=None, log=print)
    return result, finished['start_time']


def test_a_long_way_with_fights_does_not_use_up_the_time_to_look_for_him(monkeypatch):
    walk = [(60, 300.*i, i % 4 == 0) for i in range(1, 12)]
    result, began = deliver(monkeypatch, walk)
    assert result == 'done' and began == 660.


def test_standing_about_still_ends_it(monkeypatch):
    with pytest.raises(EncounterRouteUnavailable, match='time budget'):
        deliver(monkeypatch, [(200, 5., False)]*4)


def test_one_that_throws_torches_beside_the_sheep_is_seen(monkeypatch):
    from wotlkbuddy.combat.crowd_control import free_attacker
    row = lambda guid, on: NS(guid=guid, position=Vec3(20., 0., 0.), health=618, on_him=on)
    rows = (row('sheep', True), row('foreman', True), row('bystander', False))
    driver = NS(awareness=NS(read=lambda s, p: rows, survey=lambda s, w, probe: (s, rows, ())),
                combat_position=lambda s: at(0.))
    fight = NS(primary=NS(guid='first'), secondary=NS(guid='sheep'))
    assert free_attacker(NS(recent_kills=()), fight, driver).guid == 'foreman'
