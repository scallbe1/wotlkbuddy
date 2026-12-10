"""Fire Blast as an execute at a typical hit, and as an instant when a cast is wasteful."""
from types import SimpleNamespace as NS

from wotlkbuddy.combat.runtime import fire_blast_limit, fire_blast_window


def _state(*, auras=(), health=300, in_combat=True):
    return NS(player=NS(level=17, health=health, max_health=347, dead=False,
                        in_combat=in_combat),
              target_auras=auras, fire_blast_samples=(), recently_bandaged=False,
              mage_supplies=None)


def test_execute_at_a_typical_hit_not_the_lowest_roll():
    # Live: mobs at 62-65 HP got another Frostbolt/Fireball instead.
    assert fire_blast_limit(_state(), 2137)[0] == 62


def test_instant_while_frost_nova_holds_the_target():
    assert fire_blast_window(_state(auras=('Frost Nova',))) == 'target rooted by Frost Nova'


def test_instant_at_critical_health():
    assert 'critical' in fire_blast_window(_state(health=100))


def test_no_instant_window_in_an_ordinary_beat():
    assert fire_blast_window(_state()) is None


def test_unknown_rank_has_no_guessed_threshold():
    assert fire_blast_limit(_state(), 8412)[0] is None
