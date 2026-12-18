from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.threat_scan import ignore_gray


def test_gray_caster_does_not_block_level_19_route():
    player = NS(level=19)
    mystic = NS(entry=1773, name='Rot Hide Mystic', level=12, classification='normal',
                guid='a', position=Vec3(0, 0, 0))
    peer = NS(entry=1769, name='Moonrage Whitescalp', level=15, classification='normal',
              guid='b', position=Vec3(0, 0, 0))
    elite = NS(entry=2529, name='Son of Arugal', level=12, classification='elite',
               guid='c', position=Vec3(0, 0, 0))
    logs = []
    assert ignore_gray(player, (mystic, peer, elite), logs.append) == (peer, elite)
    assert 'Rot Hide Mystic (level 12)' in logs[0]


def test_weak_out_of_sight_caster_no_longer_stops_him_but_a_strong_one_does():
    import pytest
    from wotlkbuddy.live.control import LiveControlError
    from wotlkbuddy.questing.threat_scan import reject_blocked_caster_route
    from wotlkbuddy.combat import mob_roles
    player = NS(level=19, max_health=377, dead=False)
    origin, ahead = Vec3(0, 0, 0), [Vec3(0, 30, 0)]
    def caster(level, rank='normal'):
        return NS(entry=1867, name='Dalaran Apprentice', level=level, classification=rank,
                  health=263, guid='g', position=Vec3(5, 18, 0))
    assert mob_roles.is_caster(1867)
    logs = []
    reject_blocked_caster_route(NS(), [caster(14)], [(18, 'g')], origin, ahead,
                                player=player, log=logs.append)
    assert 'weak enough to fight' in logs[0]
    with pytest.raises(LiveControlError):
        reject_blocked_caster_route(NS(), [caster(18, 'elite')], [(18, 'g')], origin, ahead,
                                    player=player)


def test_group_quests_are_never_worked_or_taken():
    from wotlkbuddy.questing.group_quests import is_group_quest, solo_profile
    from wotlkbuddy.questing.realm_quest_catalog import GROUP_CONTENT_INFO
    assert is_group_quest(99) and is_group_quest(452)        # Arugal's Folly, Pyrewood Ambush
    assert not is_group_quest(447)                           # A Recipe For Death
    assert 1 in GROUP_CONTENT_INFO
    profile = NS(quests=(NS(quest_id=99), NS(quest_id=447)))
    from dataclasses import dataclass
    @dataclass(frozen=True)
    class P:
        quests: tuple
    assert [q.quest_id for q in solo_profile(P(profile.quests)).quests] == [447]


def test_one_guard_on_the_way_to_a_named_objective_is_taken_not_waited_for():
    """Live 20261217-035009: Arlan, level 11, below Captain Vachon.

    Twenty-two stops in six minutes at 192/192 health and 365/520 mana, each
    one followed by the same mesh approach into the same guard's firing line.
    """
    import pytest
    from wotlkbuddy.live.control import LiveControlError
    from wotlkbuddy.questing.threat_scan import reject_blocked_caster_route
    from wotlkbuddy.combat import mob_roles
    player = NS(level=11, max_health=192, dead=False)
    origin, ahead = Vec3(0, 0, 0), [Vec3(0, 30, 0)]
    def guard(level=12):
        return NS(entry=1867, name='Dalaran Apprentice', level=level,
                  classification='normal', health=263, guid='g',
                  position=Vec3(5, 18, 0))
    assert mob_roles.is_caster(1867)
    logs = []
    named = NS(entrance_approach_guid='0xF13000068000086D')
    reject_blocked_caster_route(named, [guard()], [(18, 'g')], origin, ahead,
                                player=player, log=logs.append)
    assert 'Named objective ahead: taking Dalaran Apprentice (level 12)' in logs[0]
    # Live 20261218-001901: one ordinary guard standing alone is a fight he
    # wins on any quest route, named objective or not.
    reject_blocked_caster_route(NS(), [guard()], [(18, 'g')], origin, ahead,
                                player=player, log=logs.append)
    assert 'each stands alone' in logs[-1]
    with pytest.raises(LiveControlError):
        reject_blocked_caster_route(NS(), [guard(14)], [(18, 'g')], origin, ahead,
                                    player=player, log=logs.append)
    assert 'Out-of-sight casters stop this route: Dalaran Apprentice (level 14' in logs[-1]
    with pytest.raises(LiveControlError):
        reject_blocked_caster_route(named, [guard(), guard()], [(18, 'g')], origin,
                                    ahead, player=player, log=logs.append)
    with pytest.raises(LiveControlError):
        reject_blocked_caster_route(NS(entrance_approach_guid='0xF1',
                                       hunt_travel_kind='retreat'), [guard()],
                                    [(18, 'g')], origin, ahead, player=player,
                                    log=logs.append)
