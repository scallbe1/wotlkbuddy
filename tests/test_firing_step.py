from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.threat_scan import short_firing_step


def test_a_few_yards_toward_the_named_objective_skip_the_pack_hold():
    here = Vec3(2147.5, -555.1, 80.6)
    driver = NS(firing_step_objective=('vachon', Vec3(2146.5, -528.4, 81.7)))
    calm = NS(player=NS(in_combat=False))
    assert short_firing_step(driver, here, (Vec3(2152.0, -555.1, 80.6),), calm)
    assert not short_firing_step(driver, here, (Vec3(2147.5, -530.0, 80.6),), calm)  # 25 yards
    assert not short_firing_step(NS(firing_step_objective=None), here, (here,), calm)
