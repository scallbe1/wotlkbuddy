"""Fire Blast only when it is sure to kill; otherwise another Frostbolt."""
from types import SimpleNamespace as NS

from wotlkbuddy.combat.runtime import fire_blast_limit


def _state(samples=()):
    return NS(player=NS(level=17), fire_blast_samples=samples)


def test_without_samples_only_the_rank_minimum_is_a_sure_kill():
    assert fire_blast_limit(_state(), 2137)[0] == 57


def test_spell_power_raises_the_floor():
    # 57 + 0.43 * 14 fire spell power = 63
    assert fire_blast_limit(_state(((2137, 17, 14, 4, 66, 78),)), 2137)[0] == 63


def test_a_low_observed_hit_lowers_the_floor():
    assert fire_blast_limit(_state(((2137, 17, 0, 1, 55, 55),)), 2137)[0] == 55


def test_lucky_hits_never_raise_the_floor_without_spell_power():
    assert fire_blast_limit(_state(((2137, 17, 0, 5, 64, 67),)), 2137)[0] == 57


def test_unknown_rank_needs_three_real_hits():
    assert fire_blast_limit(_state(), 8412)[0] is None
    assert fire_blast_limit(_state(((8412, 17, 0, 2, 99, 110),)), 8412)[0] is None
    assert fire_blast_limit(_state(((8412, 17, 0, 3, 99, 110),)), 8412)[0] == 99
