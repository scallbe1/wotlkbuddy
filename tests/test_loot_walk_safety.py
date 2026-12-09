"""Walking to a corpse must not pull the next camp before the character recovers."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import encounter_loot as loot

HERE = NS(position=Vec3(0, 0, 0))
CORPSE = Vec3(30, 0, 0)


def state(health=100, mana=100):
    return NS(player=NS(health=health, max_health=100),
              resources=NS(mana=mana, max_mana=100))


def test_healthy_character_with_clear_path_may_walk():
    assert loot.loot_walk_risk(state(), HERE, CORPSE, lambda *_: ()) is None


def test_low_health_or_mana_waits_for_recovery():
    assert 'health 40%' in loot.loot_walk_risk(state(health=40), HERE, CORPSE, lambda *_: ())
    assert 'mana 20%' in loot.loot_walk_risk(state(mana=20), HERE, CORPSE, lambda *_: ())


def test_hostile_near_the_path_or_corpse_blocks_the_walk():
    beside_path = (Vec3(15, 12, 0),)
    beyond_corpse = (Vec3(50, 0, 2),)
    far_away = (Vec3(15, 60, 0),)
    other_floor = (Vec3(15, 5, 30),)
    assert 'hostile 12y' in loot.loot_walk_risk(state(), HERE, CORPSE, lambda *_: beside_path)
    assert 'hostile 20y' in loot.loot_walk_risk(state(), HERE, CORPSE, lambda *_: beyond_corpse)
    assert loot.loot_walk_risk(state(), HERE, CORPSE, lambda *_: far_away) is None
    assert loot.loot_walk_risk(state(), HERE, CORPSE, lambda *_: other_floor) is None


def test_census_failure_is_treated_as_unsafe():
    def broken(*_):
        raise OSError('memory read failed')
    assert 'census unavailable' in loot.loot_walk_risk(state(), HERE, CORPSE, broken)


def test_census_is_centred_on_the_walk_and_bounded():
    seen = []
    def census(_state, center, radius):
        seen.append((center, radius))
        return ()
    loot.loot_walk_risk(state(), HERE, CORPSE, census)
    assert seen == [(Vec3(15, 0, 0), 15 + loot.LOOT_THREAT_CLEARANCE)]
