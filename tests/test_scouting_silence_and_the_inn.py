"""Live 20261227-002339: a gazebo not scouted, a silence stood through, a hollow not left."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.combat import wards
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live import codec
from wotlkbuddy.questing import lost_fights, scout_quests, session_objectives, stuck_exit, teleport
from wotlkbuddy.questing.hearth import bind_matches_inn
from wotlkbuddy.questing.scout_quests import (comes_first, maybe_run_scout, only_the_place_left,
                                               pending_scouts, scout_places)

LAST_KILL = NS(map_id=1, position=Vec3(2068.7, -1190.6, 90.7))


def standstill(kills=True, seen=False, complete=False, level=25):
    return NS(quest_id=25, title='Stonetalon Standstill', level=level, complete=complete, objectives=(
        NS(kind='monster', description='Befouled Water Elemental slain: 12/12', done=kills),
        NS(kind='event', description='Scout the gazebo on Mystral Lake', done=seen)))


def me(*quests):
    return NS(quests=quests, player=NS(guid='me', level=26, dead=False, in_combat=False))


def test_the_place_counts_once_it_is_all_that_is_left():
    assert scout_places()[25].position.distance_to(LAST_KILL.position) < 120
    assert only_the_place_left(standstill()) and not only_the_place_left(standstill(kills=False))
    assert not only_the_place_left(standstill(seen=True, complete=True))
    assert [q.quest_id for _, q, _ in pending_scouts(me(standstill()), LAST_KILL)] == [25]
    assert not pending_scouts(me(standstill()), NS(map_id=0, position=LAST_KILL.position))


@pytest.mark.parametrize('level,nearest,goes', [(26, 10., True), (24, 10., False), (24, 500., True)])
def test_lower_level_or_nearer_goes_first(monkeypatch, level, nearest, goes):
    from wotlkbuddy.questing import quest_batching
    other = NS(quest_id=9, level=level, complete=False, objectives=())
    monkeypatch.setattr(quest_batching, 'nearest_objective', lambda *_: (other, nearest))
    s = me(standstill(), other)
    assert (comes_first(NS(), NS(), s, LAST_KILL, pending_scouts(s, LAST_KILL)) is not None) is goes


@pytest.mark.parametrize('credited', [True, False])
def test_he_walks_there_and_stops_after_three_goes_without_credit(monkeypatch, credited):
    from wotlkbuddy.questing import quest_batching
    monkeypatch.setattr(quest_batching, 'nearest_objective', lambda *_: (None, float('inf')))
    args, went, logs = NS(), [], []
    after = me(standstill(seen=credited, complete=credited))

    def run():
        return maybe_run_scout(args, profile=NS(), state=me(standstill()), current=LAST_KILL, cap=lambda: after,
                               driver=NS(), nav=NS(), pid=1, report={}, log=logs.append,
                               walk=lambda point, **_: went.append(point))
    assert run() is True and went == [scout_places()[25].position]
    assert ('complete' in logs[-1]) is credited
    if not credited:
        assert run() and run() and not run()
        assert len(went) == scout_quests.TRIES
        assert ('me', 25) in args._quest_deferrals       # the plan goes on to his other quests


def fighter(error, wand=True):
    return NS(player=NS(in_combat=True, dead=False, target_guid='0xF130000EAE0033E9'), truncated=False,
              ui_error=error, combat_target=NS(dead=False), target_ward=None,
              equipped_armor=(NS(inventory_slot=18),) if wand else ())


def test_silenced_he_shoots_the_wand_once_and_waits_it_out():
    clock, shots, r = [0.], [], wards.WardResponse()
    driver = NS(shoot_wand=lambda: shots.append(1))

    def beat(error):
        clock[0] += 1.
        return r.shoot_while_silenced(fighter(error), driver=driver, fresh=lambda s, _: s, log=Mock(),
                                      now=lambda: clock[0])[1]
    old, new = (4, '', "Can't do that while silenced"), (5, '', "Can't do that while silenced")
    assert not beat(old)                        # from an earlier fight
    assert [beat(new) for _ in range(5)] == [True]*5 and len(shots) == 1
    assert not beat(new)                        # his spells are back
    assert beat((6, '', "Can't do that while silenced")) and len(shots) == 2
    assert not wards.WardResponse().respond(fighter((9, '', 'Out of range.')), driver=driver,
                                            fresh=lambda s, _: s, log=Mock())[1]


def test_two_of_a_kind_did_not_beat_him_one_on_one():
    lost_fights._LOST.clear()
    lost_fights._RECENT.clear()
    for guid in ('a', 'b'):
        lost_fights.note_attacker('me', 3758, 26, now=lambda: 0., guid=guid)
    assert lost_fights.record_death('me', 26, now=lambda: 5.) is None
    lost_fights.note_attacker('me', 3758, 26, now=lambda: 10., guid='a')
    lost_fights.note_attacker('me', 3758, 26, now=lambda: 11., guid='a')
    assert lost_fights.record_death('me', 26, now=lambda: 15.) == 3758
    lost_fights._LOST.clear()
    lost_fights._RECENT.clear()


def test_splintertree_is_known_as_home_and_a_global_cooldown_is_not_the_stones():
    assert bind_matches_inn(NS(bind_name='Splintertree Post'), 12196)
    stone = lambda seconds: codec._parse_hearth_row(['HS', '-1', str(seconds), 'Splintertree Post', '0', '3'], None)
    assert stone(1).cooldown_remaining == 0 and stone(900).cooldown_remaining == 900


@pytest.mark.parametrize('stone,rune,left', [(True, False, True), (False, True, True), (False, False, False)])
def test_with_nothing_left_to_do_here_he_goes_home(monkeypatch, stone, rune, left):
    monkeypatch.setattr(stuck_exit, 'start_over_from_the_inn', lambda *_, **__: stone)
    monkeypatch.setattr(teleport, 'leave_stuck_place', lambda *_, **__: (1, 2) if rune else None)
    from wotlkbuddy.questing import clear_nearby
    monkeypatch.setattr(clear_nearby, 'clear_nearby', lambda **_: 0)
    from wotlkbuddy.questing import quest_priority
    monkeypatch.setattr(quest_priority, 'active_deferrals', lambda *_: {6441: 1e6})
    memory = {('me', 6441): 'set aside'}
    s = me()
    waits = session_objectives.wait_for_deferred_objective(
        NS(_session_identity='x', _quest_deferrals=memory), s, NS(quest_id=6441), {}, Mock(),
        location=lambda: (s, LAST_KILL), driver=NS(), cap=lambda: s, pid=1, spawns=NS())
    assert waits is left and (('me', 6441) in memory) is left


def test_a_wide_place_is_entered_no_farther_than_it_takes():
    """The operator 20270102: does he know where he needs to walk to get quest credit for exploration?"""
    cave = scout_places()[6421]
    here = NS(map_id=1, position=Vec3(2., 302.7, 101.))
    nav = NS(find_path=lambda m, a, b: (a, b))
    goal = scout_quests.first_inside(cave, here, nav)
    assert 33 < goal.distance_to(cave.position) <= 37
    assert scout_quests.first_inside(scout_places()[25], here, nav) == scout_places()[25].position     # 9 yards: the middle
    lost = NS(find_path=Mock(side_effect=RuntimeError))
    assert scout_quests.first_inside(cave, here, lost) == cave.position
