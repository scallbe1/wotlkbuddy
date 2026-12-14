from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.elevator_ride import safe_rider
from wotlkbuddy.questing import ghost_staging


def test_a_released_ghost_may_ride_and_a_living_one_must_be_out_of_combat():
    ghost = NS(player=NS(dead=True, health=0, in_combat=False), death_state=NS(ghost=True))
    alive = NS(player=NS(dead=False, health=100, in_combat=False), death_state=None)
    fighting = NS(player=NS(dead=False, health=100, in_combat=True), death_state=None)
    assert safe_rider(ghost, True) and not safe_rider(ghost, False)
    assert safe_rider(alive, False) and not safe_rider(alive, True)
    assert not safe_rider(fighting, False)


def test_the_ghost_walks_to_the_elevator_stop_and_rides_it(monkeypatch):
    import wotlkbuddy.questing.elevator_ride as ride_mod
    stop = Vec3(1550, 240, 55)
    elevator = NS(entry=20652, period_ms=20000,
                  landing=lambda approach, z, margin: stop)
    crossing = NS(elevator=elevator, approach=Vec3(1552, 240, 55))
    monkeypatch.setattr(ride_mod, 'elevator_source', lambda *a, **k: crossing)
    where = NS(map_id=0, position=Vec3(1600, 240, 60))
    nav = NS(find_path=lambda m, a, b: [a, b], segment_clear=lambda *a: True)
    walked, rides = [], []

    def travel(path, **kw):
        walked.append(path[-1])
        return NS(stopped_reason='complete')

    driver = NS(keyboard=object(), emergency_stop_requested=lambda: False)
    assert ghost_staging.ghost_elevator(nav, where, Vec3(1413, 361, -66), pid=7, owner='g',
                                        driver=driver, travel=travel, checked=None,
                                        log=lambda _: None, ride=lambda **kw: rides.append(kw))
    assert walked == [stop]
    assert rides and rides[0]['ghost'] is True


def test_no_elevator_on_the_route_means_no_ride(monkeypatch):
    import wotlkbuddy.questing.elevator_ride as ride_mod
    monkeypatch.setattr(ride_mod, 'elevator_source', lambda *a, **k: None)
    where = NS(map_id=0, position=Vec3(0, 0, 0))
    nav = NS(find_path=lambda m, a, b: [a, b])
    assert not ghost_staging.ghost_elevator(nav, where, Vec3(5, 0, 0), pid=7, owner='g', driver=None,
                                            travel=None, checked=None, log=lambda _: None)
