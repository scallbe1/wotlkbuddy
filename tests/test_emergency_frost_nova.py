"""Live: two Moonrage Gluttons in melee, a third arriving, a sheep 10 y away,
Frost Nova ready at full mana -- never cast, and the mage died."""
from types import SimpleNamespace as NS

from wotlkbuddy.combat import mage_tactics as mt
from wotlkbuddy.combat.crowd_control import LinkedFight
from wotlkbuddy.game.types import Vec3


def mob(guid, x, y, entry=1779):
    return NS(guid=guid, entry=entry, position=Vec3(x, y, 0))


def setup(enemies, health=164, sheep=None):
    state = NS(player=NS(health=health, max_health=362, target_guid='g1'),
               combat_target=NS(entry_id=1779))
    driver = NS(combat_position=lambda s: NS(position=Vec3(0, 0, 0), facing_rad=0.),
                awareness=NS(survey=lambda s, w, probe=False: (s, tuple(enemies), ())))
    if sheep is not None:
        driver.linked_fight = LinkedFight(enemies[0], sheep, NS(), 1e12)
    return state, driver


def test_two_melee_attackers_in_reach_get_rooted():
    gluttons = [mob('g1', 3, 0), mob('g2', -2, 3), mob('g3', 14, 0)]
    state, driver = setup(gluttons)
    assert mt.emergency_nova(state, driver) is not None


def test_a_sheep_outside_the_blast_does_not_hold_it():
    sheep = mob('s', 10, 0)
    gluttons = [mob('g1', 3, 0), mob('g2', -2, 3), sheep]
    state, driver = setup(gluttons, sheep=sheep)
    assert mt.emergency_nova(state, driver) is not None


def test_a_sheep_inside_the_blast_holds_it():
    sheep = mob('s', 4, 4)
    gluttons = [mob('g1', 3, 0), mob('g2', -2, 3), sheep]
    state, driver = setup(gluttons, sheep=sheep)
    assert mt.emergency_nova(state, driver) is None


def test_one_attacker_at_good_health_is_not_an_emergency():
    state, driver = setup([mob('g1', 3, 0)], health=300)
    assert mt.emergency_nova(state, driver) is None
    state, driver = setup([mob('g1', 3, 0)], health=150)
    assert mt.emergency_nova(state, driver) is not None


def test_the_driver_casts_an_emergency_nova_instead_of_refusing_it(monkeypatch):
    """Live: the cast guard re-checked only the planned geometry, raised, and
    the defence aborted every two seconds until the mage died."""
    from wotlkbuddy.combat import frost_kite
    from wotlkbuddy.questing.interaction import KeyboardQuestInput
    driver = KeyboardQuestInput.__new__(KeyboardQuestInput)
    taps = []
    driver._tap = lambda code, **k: taps.append(code)
    monkeypatch.setattr(frost_kite, 'nova_ready', lambda s, d: NS(spell_id=122, key='0'))
    monkeypatch.setattr(frost_kite, 'nova_geometry', lambda s, d: None)
    monkeypatch.setattr(frost_kite, 'emergency_nova', lambda s, d: ('where', 'target'))
    driver.cast_frost_nova(NS(), 122)
    assert taps
