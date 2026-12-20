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


def rested_run(observed, memory, level=16, mana=885):
    logs = []
    state = NS(player=NS(level=level, in_combat=False, health=317, max_health=317),
               resources=NS(mana=mana, max_mana=885))
    where = NS(position=Vec3(0., 0., 32.), map_id=0)
    return pair_after_waiting(state, observed[0], observed, where, NS(), memory, logs.append), logs


def test_ivar_and_two_slaves_three_levels_below_are_taken_when_rested():
    """Live 20261219-234134: Ivar the Foul (13) and two Ravenclaw Slaves (11, 12)
    at level 16; three watches, then he walked away from the cleared camp."""
    group = (mob('i', 1971, 13, 30., 'Ivar the Foul'), mob('s1', 1866, 12, 33., 'Ravenclaw Slave'),
             mob('s2', 1866, 11, 36., 'Ravenclaw Slave'))
    memory = {}
    plan, logs = rested_run(group, memory)          # no waiting: they never leave him
    assert plan.allowed and len(plan.enemies) == 3
    assert 'taking Ivar the Foul (level 13)' in logs[-1] and 'instead of waiting' in logs[-1]


def test_a_tired_mage_or_a_closer_level_trio_still_waits_and_says_why():
    group = (mob('i', 1971, 13, 30., 'Ivar the Foul'), mob('s1', 1866, 12, 33., 'Ravenclaw Slave'),
             mob('s2', 1866, 11, 36., 'Ravenclaw Slave'))
    memory = {}
    rested_run(group, memory, mana=500)
    plan, logs = rested_run(group, memory, mana=500)
    assert plan is None and '3 would come' in logs[-1]
    close = (mob('a', 1, 14, 30., 'A'), mob('b', 1, 12, 33., 'B'), mob('c', 1, 12, 36., 'C'))
    memory = {}
    rested_run(close, memory)
    assert rested_run(close, memory)[0] is None


def test_patrol_waits_do_not_walk_him_away_from_the_objective():
    import inspect
    from wotlkbuddy.questing import session_controller
    source = inspect.getsource(session_controller.QuestSession.handle_objectives)
    assert "'pull window changed' not in reason" in source
