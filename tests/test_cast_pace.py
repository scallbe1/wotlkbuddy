"""The operator: compare how fast I cast (demo 20261219-222115: 0.2-0.5 s between casts)."""
from types import SimpleNamespace as NS

from wotlkbuddy.questing import defense


def test_a_long_gap_between_casts_is_named_and_a_short_one_is_not():
    defense._cast_ended.clear()
    state = NS(player=NS(guid='me'))
    bolt = NS(name='Frostbolt')
    logs = []
    defense._cast_ended['me'] = 10.
    defense.note_cast_pace(state, bolt, logs.append, now=lambda: 10.3)
    assert logs == []
    defense.note_cast_pace(state, bolt, logs.append, now=lambda: 10.9)
    assert logs == ['Cast pace: 0.9s from the last cast ending to this Frostbolt (the operator takes 0.2-0.5s)']
    defense.note_cast_pace(state, bolt, logs.append, now=lambda: 30.)   # a new fight, not a gap
    assert len(logs) == 1


def test_the_pace_line_names_the_slow_steps():
    defense._cast_ended.clear()
    defense._beat_steps.clear()
    state = NS(player=NS(guid='me'))
    defense._cast_ended['me'] = 10.
    clock = iter([0., .6, 1., 1.1])
    slow = defense.timed('facing', lambda: None)
    import wotlkbuddy.questing.defense as d
    real = d.monotonic
    d.monotonic = lambda: next(clock)
    try:
        slow()
        defense.timed('sheep check', lambda: None)()
    finally:
        d.monotonic = real
    logs = []
    defense.note_cast_pace(state, NS(name='Frostbolt'), logs.append, now=lambda: 11.)
    assert logs[-1].endswith(': facing 0.6s, sheep check 0.1s')
