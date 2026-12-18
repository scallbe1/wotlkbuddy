"""Live 20261218-045852: Captain Melrache 33y away, 4.6y up, past the mesh end."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.entrance_model import select_for_firing


class Awareness:
    def __init__(self, ok=True):
        self.ok, self.calls = ok, []

    def acquire(self, state, guid, entry):
        self.calls.append((guid, entry))
        target = NS(entry_id=entry, attackable=True, dead=False, reaction=1,
                    fireball_in_range=self.ok)
        return NS(player=NS(in_combat=False, target_guid=guid), combat_target=target)


def setup():
    where = NS(position=Vec3(3050.85, -546.13, 122.13), z=122.13)
    memory = NS(guid='melrache', entry=1665, target=Vec3(3079.98, -560.10, 126.72), offered=[])
    state = NS(player=NS(in_combat=False, target_guid=None))
    return state, where, memory


def test_mesh_end_in_range_selects_the_objective():
    state, where, memory = setup()
    awareness, logs = Awareness(), []
    assert select_for_firing(state, where, memory, awareness, logs.append)
    assert awareness.calls == [('melrache', 1665)]
    assert 'pulling from here' in logs[-1]


def test_out_of_spell_range_is_reported_not_forced():
    state, where, memory = setup()
    logs = []
    assert not select_for_firing(state, where, memory, Awareness(ok=False), logs.append)
    assert 'could not select it' in logs[-1]


def test_too_far_never_targets():
    state, where, memory = setup()
    memory.target = Vec3(3100., -560., 126.)
    awareness = Awareness()
    assert not select_for_firing(state, where, memory, awareness, lambda _: None)
    assert not awareness.calls


def test_platform_above_the_old_height_rule_still_tries():
    """Live 20261218-171326: 35.1y away and 6.4y up; he never tried."""
    state, where, memory = setup()
    memory.target = Vec3(3083.5, -555.0, 128.5)
    awareness = Awareness()
    assert select_for_firing(state, where, memory, awareness, lambda _: None)
    assert awareness.calls
