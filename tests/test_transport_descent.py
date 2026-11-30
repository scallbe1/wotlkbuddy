from types import SimpleNamespace

from wotlkbuddy.live import transport_descent as ride
from wotlkbuddy.live.transport_collision import FORWARD, LEFT, RIGHT


def pos(x, y, z, facing):
    fields = dict(x=x, y=y, z=z, facing_rad=facing, map_id=0)
    return SimpleNamespace(**fields, to_dict=lambda: fields)


def upper(y, x=1596.15):
    return pos(x, y, 55.242, 1.577979)


def deck(x, y=0.):
    return pos(x, y, -.464, 3.157498)


def test_open_on_arrival_is_not_a_phase_reference():
    state = ride.Descent()
    assert state.source_key(upper(281.5), 1., FORWARD) == ride.BACK
    assert state.phase_at is None
    assert state.source_key(upper(280.5), 1.2, ride.BACK) == ride.BACK
    assert state.source_key(upper(279.4), 1.4, ride.BACK) == FORWARD


def test_blocked_door_then_release_synchronizes_descent():
    state = ride.Descent()
    for now in (0.1, .2, .3, .4, .5):
        assert state.source_key(upper(281.08), now, FORWARD) == FORWARD
    assert state.phase_at is None
    assert state.source_key(upper(281.28), .55, FORWARD) == FORWARD
    assert .5 <= state.phase_at <= .55
    assert state.phase(.55) is not None


def test_alignment_change_does_not_count_as_opening():
    state = ride.Descent()
    for now in (.1, .2, .3, .4, .5):
        state.source_key(upper(281.08), now, FORWARD)
    assert state.source_key(upper(281.28, 1594.4), .55, FORWARD) == RIGHT
    assert state.phase_at is None


def test_unsynchronized_deck_centers_but_never_walks_off():
    state = ride.Descent()
    assert state.deck_key(deck(7.61), 1., FORWARD) == (FORWARD, None)
    assert state.deck_key(deck(-1.5), 2., FORWARD) == (ride.BACK, None)
    assert state.deck_key(deck(0.), 3., ride.BACK) == (None, 'ride_phase_unavailable')
    assert not state.exiting


def test_centered_rider_waits_then_exits_in_predicted_lower_window():
    state = ride.Descent(phase_at=0., uncertainty_ms=675.)
    assert state.deck_key(deck(3.76, -.145), 1., FORWARD) == (FORWARD, None)
    assert state.deck_key(deck(.1, -.145), 2., FORWARD) == (None, None)
    assert state.deck_key(deck(.1), 7., None) == (None, None)
    assert state.deck_key(deck(.1), 9.35, None) == (FORWARD, 'exit_window_ready')
    assert state.exiting
    assert state.deck_key(deck(-5), state.exit_until+.01, FORWARD) == (
        None, 'exit_window_expired')


def test_descent_releases_w_at_center_until_timed_exit(monkeypatch):
    samples = iter([
        (0., upper(277.1)), (.1, upper(279.5)),
        (.2, upper(281.08)), (.35, upper(281.08)),
        (.50, upper(281.08)), (.65, upper(281.08)),
        (.70, upper(281.30)), (1., deck(7.61, -.084)),
        (1.6, deck(3.76, -.145)), (2.1, deck(.1, -.145)),
        (4., deck(.1)), (9., deck(.1)), (10.025, deck(.1)),
        (10.8, deck(-4.5)), (11.4, pos(1596.15, 301.3, -41.424, 1.578)),
        (11.8, pos(1596.15, 305.2, -41.424, 1.578)),
    ])
    clock, keys, events = [0.], [], []

    def read():
        clock[0], sample = next(samples)
        return sample

    monkeypatch.setattr(ride, 'time', SimpleNamespace(
        monotonic=lambda: clock[0], sleep=lambda dt: None))
    keyboard = SimpleNamespace(
        emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True,
        key_down=lambda k: keys.append((clock[0], 'down', k)),
        key_up=lambda k: keys.append((clock[0], 'up', k)))
    ride.traverse_descent(keyboard=keyboard, read_position=read,
                          grab=lambda: (None, None, None, None), guard=lambda *_: None,
                          owner='test', emit=lambda event, **_: events.append(event),
                          seconds=60)
    assert 'upper_door_release' in events
    assert 'boarded_transport' in events
    assert 'deck_centered' in events
    assert 'exit_window_ready' in events
    assert events[-1] == 'exited_lower'
    assert keys == [(.1, 'down', FORWARD), (2.1, 'up', FORWARD),
                    (10.025, 'down', FORWARD), (11.8, 'up', FORWARD)]


def test_reported_fall_is_not_a_lower_landing():
    sample = pos(1595.32434, 299.38547, -30.9277, 1.577979)
    state = ride.Descent(phase_at=0., exiting=True)
    observed = ride.route_region(sample, 'upper')
    assert observed == 'unknown'
    assert ride.descent_step(state, sample, 'deck', observed, 8., FORWARD,
                             lambda *_a, **_k: None) == (
        None, 'collision_route_unexpected_position')


def lower(y, x=1596.15):
    return pos(x, y, -41.424, 4.774545)


def lower_deck(x, y=0.):
    return pos(x, y, -.464, .06)


def test_lower_gate_and_mirrored_steering():
    state = ride.Descent(source_floor='lower')
    assert state.source_key(lower(310.546, 1595.650), 0., None) == FORWARD
    assert state.source_key(lower(304.09, 1595.0), .1, FORWARD) == LEFT
    assert state.source_key(lower(304.09, 1597.0), .2, FORWARD) == RIGHT
    for now in (.3, .4, .5, .6, .7):
        assert state.source_key(lower(304.09), now, FORWARD) == FORWARD
    assert state.phase_at is None
    assert state.source_key(lower(303.89), .75, FORWARD) == FORWARD
    assert .7 <= state.phase_at <= .75
    assert state.source_key(lower(299.766), 1.2, FORWARD) == FORWARD
    assert state.deck_key(lower_deck(-7.6, 0.), 2., FORWARD) == (FORWARD, None)
    assert state.deck_key(lower_deck(-2., 1.), 2.5, FORWARD) == (RIGHT, None)
    assert state.deck_key(lower_deck(-2., -1.), 2.5, FORWARD) == (LEFT, None)
    assert state.deck_key(lower_deck(1.5), 3., FORWARD) == (ride.BACK, None)
    assert state.deck_key(lower_deck(.1), 4., ride.BACK) == (None, None)


def test_lower_open_on_arrival_retreats_without_guessing_phase():
    state = ride.Descent(source_floor='lower')
    assert state.source_key(lower(303.7), 1., FORWARD) == ride.BACK
    assert state.source_key(lower(305.), 1.2, ride.BACK) == ride.BACK
    assert state.source_key(lower(306.1), 1.4, ride.BACK) == FORWARD
    assert state.phase_at is None


def test_ascent_boards_centers_waits_and_exits_without_camera(monkeypatch):
    samples = iter([
        (0., lower(310.55)), (.1, lower(308.5)),
        (.2, lower(304.09)), (.35, lower(304.09)),
        (.50, lower(304.09)), (.65, lower(304.09)),
        (.70, lower(303.89)), (1.2, lower(299.766)),
        (1.4, lower_deck(-7.61)), (2., lower_deck(-3.76)),
        (2.6, lower_deck(.1)), (4., lower_deck(.1)),
        (9., lower_deck(.1)), (10.325, lower_deck(.1)),
        (11., lower_deck(4.5)), (11.6, pos(1596.15, 284., 55.24, 4.774545)),
        (12., pos(1596.15, 280.7, 55.24, 4.774545)),
    ])
    clock, keys, events = [0.], [], []

    def read():
        clock[0], sample = next(samples)
        return sample

    monkeypatch.setattr(ride, 'time', SimpleNamespace(
        monotonic=lambda: clock[0], sleep=lambda dt: None))
    keyboard = SimpleNamespace(
        emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True,
        key_down=lambda k: keys.append((clock[0], 'down', k)),
        key_up=lambda k: keys.append((clock[0], 'up', k)))
    ride.traverse_descent(keyboard=keyboard, read_position=read,
                          grab=lambda: (None, None, None, None), guard=lambda *_: None,
                          owner='test', emit=lambda event, **_: events.append(event),
                          seconds=60, source_floor='lower')
    assert 'lower_door_release' in events
    assert 'boarded_transport' in events
    assert 'deck_centered' in events
    assert 'exit_window_ready' in events
    assert events[-1] == 'exited_upper'
    assert keys == [(.1, 'down', FORWARD), (2.6, 'up', FORWARD),
                    (10.325, 'down', FORWARD), (12., 'up', FORWARD)]
