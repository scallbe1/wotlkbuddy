"""Sean: 'i dont know where only 1 appears' -- every read is a measurement, kept."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import capture_reads
from wotlkbuddy.questing.capture_reads import (ReadLearning, load_outcomes, merge_reading,
                                               reported_spots, verdict)

RULE = NS(item=7292, target=6492, target_name='Rift Spawn', reveal_item=7308)
SPAWNS = [Vec3(1412.97, 343.78, -65.9), Vec3(1401.55, 365.92, -66.0), Vec3(1420.45, 355.25, -66.0)]


def test_players_reported_spots_are_the_bridge_edge_by_the_shop():
    spots = reported_spots(7292, 0)
    assert len(spots) == 2 and all(25 < min(s.distance_to(p) for p in SPAWNS) < 60 for s in spots)


def test_a_read_is_counted_and_remembered(tmp_path):
    clock = [0.]
    logs = []
    learn = ReadLearning(RULE, 0, logs.append, root=tmp_path, now=lambda: clock[0])
    here = Vec3(1449, 336, -62)
    use = learn.use_item(lambda item: None, lambda s: NS(position=here), lambda: None)
    use(7308)
    mobs = [NS(entry=6492, health=380, position=Vec3(1420, 350, -66))]
    census = learn.census(lambda s, w: mobs)
    census(None, NS(position=here))
    assert load_outcomes(7292, 0, tmp_path) == [(here, 1)]
    assert 'remembered as a good one' in logs[-1]
    mobs += [NS(entry=6492, health=380, position=Vec3(1415, 350, -66))] * 2
    census(None, NS(position=here))
    assert verdict(here, load_outcomes(7292, 0, tmp_path)) == 'bad'
    assert 'one to avoid' in logs[-1]
    clock[0] = 20.                               # long after the read: not counted
    mobs.append(NS(entry=6492, health=380, position=Vec3(1415, 350, -66)))
    census(None, NS(position=here))
    assert len(load_outcomes(7292, 0, tmp_path)) == 1


def test_proven_points_first_and_bad_points_never():
    good, bad, guess = Vec3(1449, 336, -62), Vec3(1413, 343, -66), Vec3(1430, 380, -66)
    outcomes = [(good, 1), (bad, 6)]
    merged = merge_reading({SPAWNS[0]: bad, SPAWNS[1]: guess}, SPAWNS, [], outcomes)
    assert bad not in merged.values() and good in merged.values() and guess in merged.values()


def test_the_planner_adds_reported_spots_it_can_stand_on(tmp_path, monkeypatch):
    monkeypatch.setattr(capture_reads, 'store_path', lambda item, m, root=None: tmp_path / 'x.json')
    logs = []
    learn = ReadLearning(RULE, 0, logs.append)
    nav = NS(nearest_point=lambda m, p: Vec3(p.x, p.y, -63.))
    merged = learn.planner(lambda spawns: {}, nav)(SPAWNS)
    assert len(merged) >= 1 and '2 reported by players' in logs[-1]
