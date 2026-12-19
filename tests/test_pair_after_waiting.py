"""Live 20261219-192412: The Dead Fields set aside after five waits on a Mystic and a wandering Gladerunner."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.pull_windows import pair_after_waiting


def mob(guid, entry, level, x, name):
    return NS(guid=guid, entry=entry, level=level, classification='normal', name=name,
              position=Vec3(x, 0., 32.), health=250)


def run(observed, memory, level=15):
    logs = []
    state = NS(player=NS(level=level, in_combat=False, health=302, max_health=302))
    where = NS(position=Vec3(0., 0., 32.), map_id=0)
    plan = pair_after_waiting(state, observed[0], observed, where, NS(), memory, logs.append)
    return plan, logs


def test_two_ordinary_enemies_are_taken_after_the_second_wait():
    mystic = mob('m', 1773, 13, 33., 'Rot Hide Mystic')
    runner = mob('g', 1772, 12, 38., 'Rot Hide Gladerunner')
    memory = {}
    assert run((mystic, runner), memory) == (None, [])          # first wait: keep waiting
    plan, logs = run((mystic, runner), memory)
    assert plan.allowed and {m.guid for m in plan.enemies} == {'m', 'g'}
    assert 'taking Rot Hide Mystic (level 13), Rot Hide Gladerunner (level 12) together' in logs[-1]


def test_not_three_and_not_above_his_level():
    memory = {}
    trio = (mob('a', 1, 13, 33., 'A'), mob('b', 1, 13, 36., 'B'), mob('c', 1, 13, 38., 'C'))
    run(trio, memory)
    assert run(trio, memory)[0] is None
    memory = {}
    big = (mob('a', 1, 16, 33., 'A'),)
    run(big, memory)
    assert run(big, memory)[0] is None
