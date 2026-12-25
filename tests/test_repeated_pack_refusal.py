from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.encounter import Enemy, repeated_pack_refusal


def apprentice(guid, x):
    # Realm shape of the Dalaran Crate camp: three level 13-14 casters within
    # Polymorph-aggro distance of each other (run 20261209-054412, +8m24s).
    return Enemy(guid, 1867, 'Dalaran Apprentice', Vec3(x, 1341.0, 60.0), 13, 'normal', 241)


def camp():
    primary, escort, third = apprentice('a', 0.0), apprentice('b', 8.0), apprentice('c', 4.0)
    return primary, (primary, escort, third)


def test_a_camp_that_changed_composition_is_cautious_again():
    primary, enemies = camp()
    driver = NS()
    repeated_pack_refusal(driver, enemies)
    assert repeated_pack_refusal(driver, enemies)          # same camp, second refusal
    pair = enemies[:2]
    assert not repeated_pack_refusal(driver, pair)         # a camp that shrank starts over
    assert not repeated_pack_refusal(driver, enemies)      # and so does the camp that grew back
