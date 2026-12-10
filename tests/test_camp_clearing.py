from types import SimpleNamespace

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import camp_clearing as cc
from wotlkbuddy.questing.encounter import Enemy

CRATE = Vec3(-22.5, 1354.5, 59.65)
# The Dalaran Apprentices around the Border Crossings crate (level 13-14 casters).
CAMP = [(-20.1, 1357.4), (-21.1, 1343.4), (-6.2, 1351.1), (-34.2, 1369.1), (-7.3, 1341.2),
        (-55.0, 1350.0), (10.0, 1380.0), (-40.0, 1395.0)]


def apprentices():
    return [Enemy(f'0xA{i}', 1867, 'Dalaran Apprentice', Vec3(x, y, 59.6), 13 + i % 2, 'normal', 300)
            for i, (x, y) in enumerate(CAMP)]


class OpenMesh:
    """Flat, open ground; straight-line paths."""
    def nearest_point(self, map_id, pos):
        return Vec3(pos.x, pos.y, pos.z + (2. if pos.y < 1335 else 0.))

    def find_path(self, map_id, start, end):
        mid = Vec3((start.x + end.x) / 2, (start.y + end.y) / 2, start.z)
        return [start, mid, end]


def test_notice_range_follows_level_difference():
    assert cc.notice_range(17, 17) == 20
    assert cc.notice_range(17, 13) == 16
    assert cc.notice_range(17, 1) == 5


def test_guards_are_the_mobs_that_would_notice_the_crate():
    guards = cc.camp_guards(apprentices(), CRATE, 17)
    assert {g.guid for g in guards} == {'0xA0', '0xA1', '0xA2', '0xA3'}


def test_firing_spots_are_outside_every_other_apprentice_and_prefer_high_ground():
    camp = apprentices()
    target = next(e for e in camp if e.guid == '0xA4')
    spots = cc.firing_spots(OpenMesh(), 0, target, camp, 17)
    assert spots
    for spot in spots:
        assert 22 <= cc._flat(spot, target.position) <= 30
        assert cc.outside_everyone(spot, camp, 17, cc.SPOT_MARGIN, except_guid=target.guid)
    assert spots[0].z > target.position.z


def test_plan_picks_an_outer_guard_with_a_route_that_never_enters_the_camp(monkeypatch):
    monkeypatch.setattr(cc, 'sight_line', lambda *a: True)
    camp = apprentices()
    start = Vec3(-10., 1290., 59.6)
    guards = cc.camp_guards(camp, CRATE, 17)
    plan, why = cc.plan_next_pull(OpenMesh(), 0, start, guards, camp, 17)
    assert plan, why
    guard, spot, route = plan
    assert cc.neighbours(guard, camp) == min(cc.neighbours(g, camp) for g in guards)
    for point in route:
        assert cc.outside_everyone(point, camp, 17, cc.PATH_MARGIN)


def test_no_pull_from_inside_the_camp(monkeypatch):
    monkeypatch.setattr(cc, 'sight_line', lambda *a: True)
    camp = apprentices()
    plan, why = cc.plan_next_pull(OpenMesh(), 0, CRATE, cc.camp_guards(camp, CRATE, 17), camp, 17)
    assert plan is None and 'no safe route' in why


def _state(level=17, combat=False):
    return SimpleNamespace(player=SimpleNamespace(level=level, dead=False, in_combat=combat, target_guid=None),
                           combat_target=None)


def test_clear_camp_pulls_one_guard_at_a_time_until_the_crate_is_free(monkeypatch):
    monkeypatch.setattr(cc, 'sight_line', lambda *a: True)
    alive = apprentices()
    pulled = []
    where = SimpleNamespace(position=Vec3(-10., 1290., 59.6), map_id=0)

    def survey(state, w, probe=False):
        return state, tuple(alive), ()

    def pull(state, enemy, **_):
        pulled.append(enemy.guid)
        alive[:] = [e for e in alive if e.guid != enemy.guid]
        return state, True

    monkeypatch.setattr(cc, 'pull_exact', pull)
    rested = []
    driver = SimpleNamespace(awareness=SimpleNamespace(survey=survey))
    ok = cc.clear_camp(_state(), CRATE, map_id=0, sample=lambda: (_state(), where), driver=driver,
                       nav=OpenMesh(), capture=None, fresh=None,
                       rest=lambda s: rested.append(1) or s, walk=lambda route, spot: _state(),
                       log=lambda m: None)
    assert ok
    assert len(pulled) == 4 and len(set(pulled)) == 4
    assert len(rested) >= 4


def test_clear_camp_stops_when_no_safe_pull_exists(monkeypatch):
    monkeypatch.setattr(cc, 'plan_next_pull', lambda *a: (None, 'nothing safe'))
    where = SimpleNamespace(position=CRATE, map_id=0)
    driver = SimpleNamespace(awareness=SimpleNamespace(survey=lambda s, w, probe=False: (s, tuple(apprentices()), ())))
    logs = []
    ok = cc.clear_camp(_state(), CRATE, map_id=0, sample=lambda: (_state(), where), driver=driver,
                       nav=OpenMesh(), capture=None, fresh=None, rest=lambda s: s,
                       walk=lambda r, s: _state(), log=logs.append)
    assert ok is None and any('no safe pull' in m for m in logs)


def test_a_refused_firing_spot_is_never_retried_and_clearing_gives_up(monkeypatch):
    """Live: one unreachable spot +9y up a slope was retried 579 times."""
    from wotlkbuddy.live.control import LiveControlError
    monkeypatch.setattr(cc, 'sight_line', lambda *a: True)
    where = SimpleNamespace(position=Vec3(-10., 1290., 59.6), map_id=0)
    driver = SimpleNamespace(awareness=SimpleNamespace(survey=lambda s, w, probe=False: (s, tuple(apprentices()), ())))
    spots, logs = [], []

    def walk(route, spot):
        spots.append(spot)
        raise LiveControlError('Short GameObject route blocked by navmesh geometry')
    ok = cc.clear_camp(_state(), CRATE, map_id=0, sample=lambda: (_state(), where), driver=driver,
                       nav=OpenMesh(), capture=None, fresh=None, rest=lambda s: s, walk=walk,
                       log=logs.append)
    assert ok is None
    assert len(spots) == cc.MAX_WALK_FAILURES
    assert all(cc._flat(a, b) > 3 for i, a in enumerate(spots) for b in spots[i + 1:])


def test_a_route_the_walker_would_refuse_is_not_planned(monkeypatch):
    monkeypatch.setattr(cc, 'sight_line', lambda *a: True)

    class Ledge(OpenMesh):
        def segment_clear(self, map_id, a, b):
            return False
    camp = apprentices()
    plan, why = cc.plan_next_pull(Ledge(), 0, Vec3(-10., 1290., 59.6), cc.camp_guards(camp, CRATE, 17), camp, 17)
    assert plan is None


def test_a_lone_guard_in_spell_range_is_pulled_from_where_we_stand(monkeypatch):
    """Live: one apprentice 19.6y away, no firing spot found; the bot gave up on
    the crate and hearthed away instead of pulling it."""
    monkeypatch.setattr(cc, 'plan_next_pull', lambda *a: (None, 'no safe route'))
    guard = Enemy('0xG', 1867, 'Dalaran Apprentice', Vec3(-20.1, 1357.4, 59.6), 13, 'normal', 241)
    alive = [guard]
    where = SimpleNamespace(position=Vec3(-1.8, 1350.2, 60.2), map_id=0)
    driver = SimpleNamespace(awareness=SimpleNamespace(survey=lambda s, w, probe=False: (s, tuple(alive), ())))
    pulled = []

    def pull(state, enemy, **_):
        pulled.append(enemy.guid)
        alive.clear()
        return state, True
    monkeypatch.setattr(cc, 'pull_exact', pull)
    ok = cc.clear_camp(_state(), CRATE, map_id=0, sample=lambda: (_state(), where), driver=driver,
                       nav=OpenMesh(), capture=None, fresh=None, rest=lambda s: s,
                       walk=lambda r, s: _state(), log=lambda m: None)
    assert ok is True and pulled == ['0xG']


def test_a_lone_guard_with_a_neighbour_close_by_is_not_pulled(monkeypatch):
    monkeypatch.setattr(cc, 'plan_next_pull', lambda *a: (None, 'no safe route'))
    guard = Enemy('0xG', 1867, 'Dalaran Apprentice', Vec3(-20.1, 1357.4, 59.6), 13, 'normal', 241)
    other = Enemy('0xH', 1867, 'Dalaran Apprentice', Vec3(5.0, 1352.0, 60.0), 13, 'normal', 241)
    assert not cc.lone_guard_in_reach(guard, Vec3(-1.8, 1350.2, 60.2), [guard, other], 17)


def test_a_route_may_start_inside_a_margin_if_it_moves_away(monkeypatch):
    """Live: standing 18 y from an apprentice, every route was refused at its
    first sample, so camp clearing never moved."""
    monkeypatch.setattr(cc, 'sight_line', lambda *a: True)
    camp = apprentices()
    near = next(e for e in camp if e.guid == '0xA4')        # (-7.3, 1341.2)
    start = Vec3(near.position.x + 17.5, near.position.y - 5, 59.6)
    assert not cc.outside_everyone(start, camp, 17, cc.PATH_MARGIN)
    away = Vec3(start.x + 30, start.y - 20, 59.6)
    assert cc.safe_route(OpenMesh(), 0, start, away, camp, 17) is not None
    closer = Vec3(near.position.x + 6, near.position.y, 59.6)
    assert cc.safe_route(OpenMesh(), 0, start, closer, camp, 17) is None


def test_camp_retry_needs_a_real_awareness():
    from wotlkbuddy.questing.awareness import ObjectAwareness
    from wotlkbuddy.questing.gameobject_quests import CAMP_REACH, can_clear
    assert CAMP_REACH >= 86  # live: the crate approach started 86 y out
    assert not can_clear(SimpleNamespace())
    assert can_clear(SimpleNamespace(awareness=ObjectAwareness.__new__(ObjectAwareness)))
