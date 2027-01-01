"""A creature that killed him one-on-one is not fought again at that level (live 20261221-043443)."""
from types import SimpleNamespace as NS

from wotlkbuddy.questing import lost_fights
from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy
from wotlkbuddy.questing.hunt_targeting import above_him


def test_a_wizard_that_killed_him_alone_is_avoided_until_he_levels():
    lost_fights._LOST.clear()
    lost_fights._RECENT.clear()
    clock = [100.]
    lost_fights.note_attacker('me', 1889, 20, now=lambda: clock[0])
    clock[0] = 120.
    logs = []
    assert lost_fights.record_death('me', 18, logs.append, now=lambda: clock[0],
                                    names={1889: 'Dalaran Wizard'}) == 1889
    assert 'Dalaran Wizard' in logs[0]
    wizard = NS(entry=1889, level=20, classification='normal', health=405)
    assert unwinnable_enemy(NS(guid='me', level=18, max_health=307), wizard)
    assert not unwinnable_enemy(NS(guid='me', level=19, max_health=330), wizard)


def test_two_attackers_or_an_old_one_are_not_blamed():
    lost_fights._LOST.clear()
    lost_fights._RECENT.clear()
    lost_fights.note_attacker('me', 1, 18, now=lambda: 0.)
    lost_fights.note_attacker('me', 2, 18, now=lambda: 0.)
    assert lost_fights.record_death('me', 18, now=lambda: 10.) is None
    lost_fights.note_attacker('me', 3, 18, now=lambda: 0.)
    assert lost_fights.record_death('me', 18, now=lambda: 100.) is None
    assert not lost_fights._LOST.get(('me', 18))


def test_lower_level_gem_carriers_rank_first():
    state = NS(player=NS(level=18))
    assert above_him(NS(level=20), state) == 2
    assert above_him(NS(level=14), state) == 0 and above_him(NS(level=None), state) == 0


def test_a_death_to_a_weaker_creature_is_not_held_against_it():
    lost_fights._LOST.clear()
    lost_fights._RECENT.clear()
    lost_fights.note_attacker('me', 1765, 11, now=lambda: 0.)
    assert lost_fights.record_death('me', 18, now=lambda: 5.) is None


def test_a_fight_that_began_with_him_hurt_is_not_held_against_the_enemy():
    """Live 20270101-045611: 71 of 302 health when the Hatchling joined; it lasted 48 seconds more."""
    for began, blamed in ((71/302, None), (1., 3247)):
        for memory in (lost_fights._LOST, lost_fights._RECENT, lost_fights._BEGAN):
            memory.clear()
        logs = []
        for second, health in ((0., began), (20., .4), (40., .2)):
            lost_fights.note_attacker('me', 3247, 18, now=lambda: second, guid='h', health=health)
        assert lost_fights.record_death('me', 17, logs.append, now=lambda: 48.) == blamed
        assert ('already hurt' in logs[0]) is (blamed is None)
    assert lost_fights.share(NS(health=151, max_health=302)) == .5 and lost_fights.share(NS()) == 1.
