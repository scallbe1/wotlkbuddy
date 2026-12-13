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


def test_fire_blast_finishes_and_chains_behind_a_bolt_in_flight():
    # Live 20261213-001917: woven in at 168 and 125 HP it left targets alive.
    # The operator: if Frostbolt hits properly, chain Fire Blast instantly.
    from types import SimpleNamespace as NS
    from wotlkbuddy.combat.runtime import fire_blast_now
    blast = NS(mana_cost=75, spell_id=2137)
    snap = NS(player=NS(level=19), fire_blast_samples=((2137, 19, 0, 5, 65, 72),))
    ctx = NS(mana=800, mana_fraction=.8, is_casting=False, player_alive=True,
             target_alive=True, target_is_hostile=True, target_health_fraction=.5)
    assert fire_blast_now(blast, ctx, 125, snap) is None                 # no filler casts
    assert 'finish' in fire_blast_now(blast, ctx, 72, snap)              # likely kill
    assert 'chained' in fire_blast_now(blast, ctx, 108, snap, incoming=51, sure=57)
    assert fire_blast_now(blast, ctx, 125, snap, incoming=51, sure=57) is None


def test_the_last_bolt_counts_only_until_it_lands():
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing.defense import bolt_in_flight
    state = NS(combat_target=NS(health=108))
    assert bolt_in_flight(('g', 108, 837), state, 'g') == 51             # Frostbolt rank 3 in the air
    assert bolt_in_flight(('g', 160, 837), state, 'g') == 0              # it landed (HP dropped)
    assert bolt_in_flight(('g', 108, 2137), state, 'g') == 0             # Fire Blast is no bolt
    assert bolt_in_flight(('other', 108, 837), state, 'g') == 0
