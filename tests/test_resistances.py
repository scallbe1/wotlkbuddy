from wotlkbuddy.combat.resistances import resistance, resisted_bolt


def test_the_realm_gives_rift_spawns_equal_fire_and_frost_resistance():
    assert (resistance(6492, 'fire'), resistance(6492, 'frost')) == (17, 17)
    assert resisted_bolt(6492, ['Fireball', 'Frostbolt']) is None


def test_a_fire_resistant_creature_gets_frostbolts():
    assert resistance(327, 'fire') > resistance(327, 'frost')
    assert resisted_bolt(327, ['Fireball', 'Frostbolt', 'Fire Blast']) == 'Fireball'


def test_nothing_is_left_out_when_the_other_bolt_is_not_ready():
    assert resisted_bolt(327, ['Fireball']) is None
    assert resisted_bolt(999999, ['Fireball', 'Frostbolt']) is None
