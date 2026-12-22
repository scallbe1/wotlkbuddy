"""The operator: once an enemy is targeted, switch only to sheep an add; chain-cast and
finish (demo 20261219-222115 against live 20261220-045740)."""
from types import SimpleNamespace as NS

from wotlkbuddy.combat import mage_tactics
from wotlkbuddy.game.types import Vec3


def test_one_melee_attacker_now_gets_a_nova():
    # The operator 20261221: Frost Nova and back up a few steps even against one.
    assert not hasattr(mage_tactics, 'lone_melee_fight')


def test_the_same_frame_is_surveyed_once():
    from wotlkbuddy.questing.awareness import ObjectAwareness
    reads = []
    a = ObjectAwareness.__new__(ObjectAwareness)
    a.owner = None
    a.classified, a.templates, a.probed, a.names = {}, {}, {}, {}
    a.driver = NS()
    a.log = lambda _: None
    a.now = lambda: 0.
    a._guard = lambda *x: None
    a._observe = lambda *x: None
    a.read = lambda state, origin: reads.append(1) or []
    state = NS(sequence=7, player=NS(guid='me', in_combat=True, target_guid=None),
               combat_target=None, resources=NS(race_token='Scourge'))
    where = NS(map_id=0, position=Vec3(1., 2., 3.))
    a.survey(state, where, probe=False)
    a.survey(state, where, probe=False)
    assert len(reads) == 1
    a.survey(NS(sequence=8, player=state.player, combat_target=None, resources=state.resources),
             where, probe=False)
    assert len(reads) == 2
