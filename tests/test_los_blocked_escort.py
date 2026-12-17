from types import SimpleNamespace as NS

from wotlkbuddy.combat.crowd_control import escort_out_of_sight_and_apart
from wotlkbuddy.game.types import Vec3

FRIAR = NS(guid='f', position=Vec3(2143.3, -554.6, 81.4))
ZEALOT = NS(guid='z', position=Vec3(2137.5, -579.1, 81.2))


def test_a_friar_behind_the_ring_wall_23_yards_away_does_not_hold_back_the_zealot():
    state = NS(ui_error=(7, 'f', 'Target not in line of sight'))
    assert escort_out_of_sight_and_apart(state, (6, 'x', 'old'), ZEALOT, FRIAR, ())


def test_a_close_escort_or_a_stale_error_keeps_the_pair_refused():
    near = NS(guid='f', position=Vec3(2140, -575, 81))
    state = NS(ui_error=(7, 'f', 'Target not in line of sight'))
    assert not escort_out_of_sight_and_apart(state, (6, 'x', 'old'), ZEALOT, near, ())
    assert not escort_out_of_sight_and_apart(state, (7, 'f', 'Target not in line of sight'), ZEALOT, FRIAR, ())
    other = NS(ui_error=(7, 'f', 'Out of range'))
    assert not escort_out_of_sight_and_apart(other, None, ZEALOT, FRIAR, ())
