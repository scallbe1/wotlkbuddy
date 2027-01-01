from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import activity_priority as aph
from wotlkbuddy.questing.activity_priority import objective_estimate


def test_objective_distance_excludes_giver_and_other_mob_camps():
    profile = NS(steps=(NS(objective_type='KillMob', entry=1501),),
                 quests=(NS(quest_id=364, objectives=(
                     NS(kind='KillMob', entry=1501, hotspots=(Vec3(42, 0, 0),)),
                     NS(kind='KillMob', entry=1502, hotspots=(Vec3(2, 0, 0),)),
                 )),))
    selected = NS(quest_id=364, profile_step=1)
    assert objective_estimate(profile, selected, NS(position=Vec3(0, 0, 0))) == 42


def test_he_logs_that_he_restores_himself_only_when_he_has_to(monkeypatch):
    lines = []
    monkeypatch.setattr(aph, 'log_priority', lines.append)
    state = NS(player=NS(health=100, max_health=100), resources=NS(mana=70, max_mana=100), mage_supplies=NS())
    aph.show_resource_priority(NS(), state, .70, .45, False, 4)
    assert not lines
    state.player.health = 20
    aph.show_resource_priority(NS(), state, .70, .45, False, 4)
    assert lines == ['Priority 3 Must do: Restore health, mana and buffs']


def test_every_tier_is_named_and_activities_use_known_tiers():
    assert sorted(aph.TIERS) == [1, 2, 3, 4, 5, 6]
    for tier, label in {**aph.ACTIVITIES, **aph.CLIENT_ACTIVITIES}.values():
        assert tier in aph.TIERS and label


def test_priority_changes_are_logged_once_with_detail_and_distance(monkeypatch):
    lines = []
    monkeypatch.setattr(aph, 'log_priority', lines.append)
    driver = NS()
    aph.show_activity_priority(driver, 'repair', 120.4, detail='Oliver Dwor')
    aph.show_activity_priority(driver, 'repair', 80, detail='Oliver Dwor')
    aph.show_activity_priority(driver, 'potions', None, detail='health')
    assert lines == ['Priority 3 Must do: Repair equipment (Oliver Dwor) | start ~120 yd',
                     'Priority 4 Housekeeping: Buy potions (health)']
