"""Waiting for one enemy to separate is not the only legal pull.

Sean: two enemies at or below the Mage are usually fine, healer sheeped first.
Live 20261217-141734 in front of Captain Vachon: thirteen 'independent pull
window changed; reobserve' stops in seven minutes, no advance on the objective,
because a group the encounter assessment already allows was never considered --
the whole-pack question was only ever asked after a lone window opened.
"""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.encounter import Enemy
from wotlkbuddy.questing.pull_windows import group_instead_of_waiting

PLAYER = NS(dead=False, in_combat=False, level=11, health=192, max_health=192)
FULL = NS(mana=520, max_mana=520)


def mob(guid, entry, x, level=11, health=150):
    return Enemy(guid=guid, entry=entry, name=guid, position=Vec3(x, 0.0, 34.0),
                 level=level, classification='normal', health=health)


def test_two_enemies_at_his_level_are_a_pull_not_a_wait():
    friar, zealot = mob('f', 1538, 0.0), mob('z', 1537, 6.0)
    plan = group_instead_of_waiting(PLAYER, FULL, Vec3(0.0, 8.0, 34.0), friar, (friar, zealot))
    assert plan is not None and plan.allowed and len(plan.enemies) == 2
    assert plan.reason


def test_a_group_over_the_budget_still_waits():
    trio = tuple(mob(str(i), 1537, float(i) * 3, level=11, health=190) for i in range(3))
    plan = group_instead_of_waiting(PLAYER, FULL, Vec3(0.0, 6.0, 34.0), trio[0], trio)
    assert plan is None


def test_a_solo_target_is_left_to_the_normal_opener():
    lone = mob('a', 1537, 0.0)
    assert group_instead_of_waiting(PLAYER, FULL, Vec3(0.0, 6.0, 34.0), lone, (lone,)) is None


def test_low_resources_do_not_volunteer_a_group():
    hurt = NS(dead=False, in_combat=False, level=11, health=120, max_health=192)
    pair = (mob('f', 1538, 0.0), mob('z', 1537, 6.0))
    assert group_instead_of_waiting(hurt, FULL, Vec3(0.0, 8.0, 34.0), pair[0], pair) is None
