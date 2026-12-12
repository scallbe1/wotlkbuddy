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


def test_fire_blast_is_woven_in_and_finishes_a_likely_kill():
    # Live 20261212-215726: at 72 HP (hits of 65-72 observed) he cast a whole
    # extra Frostbolt; Fire Blast came once per fight at most.
    from types import SimpleNamespace as NS
    from wotlkbuddy.combat.runtime import fire_blast_now
    blast = NS(mana_cost=75)
    snap = NS(player=NS(level=19), fire_blast_samples=((2137, 19, 0, 5, 65, 72),))
    blast.spell_id = 2137
    def ctx(mana, hp_fraction=.5):
        return NS(mana=mana*10, mana_fraction=mana/100, is_casting=False, player_alive=True,
                  target_alive=True, target_is_hostile=True, target_health_fraction=hp_fraction)
    assert 'finish' in fire_blast_now(blast, ctx(20), 72, snap)          # likely kill, even low on mana
    assert fire_blast_now(blast, ctx(20), 90, snap) is None              # low mana: keep it for the kill
    assert 'ready' in fire_blast_now(blast, ctx(80), 200, snap)          # plenty of mana: weave it in
    assert fire_blast_now(blast, ctx(80, 1.0), 300, snap) is None        # open with a real cast
