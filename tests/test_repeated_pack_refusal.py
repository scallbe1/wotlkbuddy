from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.encounter import (Enemy, PullPlan, pack_is_winnable,
                                        repeated_pack_refusal, sheep_first_pull)


def apprentice(guid, x):
    # Realm shape of the Dalaran Crate camp: three level 13-14 casters within
    # Polymorph-aggro distance of each other (run 20261209-054412, +8m24s).
    return Enemy(guid, 1867, 'Dalaran Apprentice', Vec3(x, 1341.0, 60.0), 13, 'normal', 241)


def camp():
    primary, escort, third = apprentice('a', 0.0), apprentice('b', 8.0), apprentice('c', 4.0)
    return primary, (primary, escort, third)


def state(health=332, mana=825):
    return NS(player=NS(level=16, health=health, max_health=332),
              resources=NS(mana=mana, max_mana=825, class_token='MAGE'))


def logs():
    collected = []
    return collected, collected.append


def test_the_first_refusal_at_a_three_apprentice_camp_still_holds():
    primary, enemies = camp()
    plan = PullPlan(True, (primary,), 'isolated target with arriving escort')
    messages, log = logs()
    decision = sheep_first_pull(state(), plan, primary, enemies, NS(), None, (), log)[1]
    assert decision is not None and not decision.allowed
    assert decision.reason == 'escort control would expand the linked group'
    assert any('Sheep-first rejected' in line for line in messages)


def test_refusing_the_same_caster_camp_twice_still_refuses():
    # Live (20261210-011948): forcing this camp open at 74% mana drew two
    # more Apprentices and killed the mage. Frost Nova cannot hold casters.
    primary, enemies = camp()
    plan = PullPlan(True, (primary,), 'isolated target with arriving escort')
    driver = NS()
    first = sheep_first_pull(state(), plan, primary, enemies, driver, None, (), lambda *_: None)[1]
    second = sheep_first_pull(state(), plan, primary, enemies, driver, None, (), lambda *_: None)[1]
    assert first is not None and not first.allowed
    assert second is not None and not second.allowed


def bear(guid, x):
    return Enemy(guid, 1797, 'Giant Grizzled Bear', Vec3(x, 1341.0, 60.0), 12, 'normal', 297)


def test_a_camp_that_changed_composition_is_cautious_again():
    primary, enemies = camp()
    driver = NS()
    repeated_pack_refusal(driver, enemies)
    assert repeated_pack_refusal(driver, enemies)          # same camp, second refusal
    pair = enemies[:2]
    assert not repeated_pack_refusal(driver, pair)         # a camp that shrank starts over
    assert not repeated_pack_refusal(driver, enemies)      # and so does the camp that grew back


def test_a_repeated_refusal_still_holds_when_the_mage_is_hurt_or_out_of_mana():
    melee = (bear('a', 0.0), bear('b', 8.0), bear('c', 4.0))
    full = state(health=332, mana=825)
    full.player.level = 16
    assert not pack_is_winnable(full, camp()[1])            # casters: never forced
    full.player.level = 15 + 3                              # three levels above the bears
    assert pack_is_winnable(full, melee)
    assert not pack_is_winnable(state(health=200), melee)
    assert not pack_is_winnable(state(mana=400), melee)
