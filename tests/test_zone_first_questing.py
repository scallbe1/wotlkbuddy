"""Zone-first questing: finish the profile's own zone before quests that
require leaving it; skip-reason transparency; 'Wanted!' passes name gates."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.interaction import _NPC_NAME
from wotlkbuddy.questing.npc_catalog import nearby_profile_quest_givers
from wotlkbuddy.questing.quest_priority import describe_priority, quest_ranker


def _steps(n=8):
    return [NS(kind='runto', quest_id=0, world_position=Vec3(0, 0, 0))
            for _ in range(n)]


def _profile(quests):
    return NS(steps=_steps(), quests=quests)


def _state(quests):
    return NS(quests=[NS(quest_id=q, level=l, objectives=(), complete=False)
                      for q, l in quests])


NEAR = NS(quest_id=1, objectives=[NS(hotspots=(Vec3(300, 0, 0),))])
FAR = NS(quest_id=2, objectives=[NS(hotspots=(Vec3(6000, 0, 0),))])


def test_exclamation_giver_names_pass_the_gate():
    assert _NPC_NAME.fullmatch('Wanted!')
    assert _NPC_NAME.fullmatch("Haggard's Anchor")
    assert _NPC_NAME.fullmatch('Bad|Name') is None
    assert _NPC_NAME.fullmatch('! Leading') is None


def test_an_old_quest_in_another_zone_beats_newer_zone_work():
    """Operator: go to other zones to finish quests, especially old ones. But 20261229, 'Log says walking
    2010 yards to go. Like are you kidding': a level is worth 400 yards, not any distance."""
    profile = _profile((NEAR, FAR))
    state = _state([(1, 10), (2, 4)])
    candidates = [NS(quest_id=1, profile_step=1), NS(quest_id=2, profile_step=2)]
    rank = quest_ranker(profile, state, NS(position=Vec3(3800, 0, 0)))
    assert min(candidates, key=rank).quest_id == 2      # 3500 yards and 2200
    rank = quest_ranker(profile, state, NS(position=Vec3(0, 0, 0)))
    assert min(candidates, key=rank).quest_id == 1      # 300 yards and 6000
    state = _state([(1, 10), (2, 10)])  # same level: the nearer one
    rank = quest_ranker(profile, state, NS(position=Vec3(0, 0, 0)))
    assert min(candidates, key=rank).quest_id == 1


def test_priority_line_states_the_zone_verdict():
    profile = _profile((NEAR, FAR))
    state = _state([(1, 10), (2, 4)])
    text = describe_priority(profile, state, NS(position=Vec3(0, 0, 0)),
                             NS(quest_id=2, title='Conscript of the Horde',
                                profile_step=2))
    assert 'cross-zone work' in text and 'finish the zone' in text


def test_recovery_lists_in_zone_givers_first():
    from wotlkbuddy.questing.missed_quests import recovery_offers
    far_step = NS(kind='pickup', giver_type='object', supported=True,
                  entry=200, npc_name='Far Giver', quest_id=2, conditions=(),
                  world_position=Vec3(100, 0, 0), name='Far Quest')
    near_step = NS(kind='pickup', giver_type='object', supported=True,
                   entry=100, npc_name='Near Giver', quest_id=1,
                   conditions=(), world_position=Vec3(0, 50, 0),
                   name='Near Quest')
    profile = NS(steps=_steps() + [far_step, near_step], quests=(NEAR, FAR))
    state = _state([])
    state.player = NS(guid='p', level=10, dead=False, in_combat=False)
    state.truncated = False
    state.quest_completions = []
    state.resources = NS(race_token='SCOURGE', class_token='MAGE')
    current = NS(position=Vec3(0, 0, 0), map_id=0)
    offers = recovery_offers(profile, state, current, Mock(), {},
                             now=100., radius=4000)
    assert [o.giver.name for o in offers][0] == 'Near Giver'


def test_nearby_sweep_states_why_a_local_giver_was_skipped():
    turnin = NS(kind='turnin', supported=True, entry=1, quest_id=10,
                npc_name='Gilda', name='Q10', conditions=(),
                world_position=Vec3(20, 0, 0))
    pickup = NS(kind='pickup', supported=True, entry=1, quest_id=11,
                npc_name='Gilda', name='Q11', conditions=(),
                world_position=Vec3(20, 0, 0))
    profile = NS(steps=[turnin, pickup])
    telemetry = NS(player=NS(guid='p', level=10, dead=False, in_combat=False),
                   resources=NS(race_token='SCOURGE', class_token='MAGE'),
                   quests=[NS(quest_id=10)], quest_completions=[],
                   truncated=False, merchant_open=False, dialog=None)
    notes = []
    found = nearby_profile_quest_givers(
        profile=profile, telemetry=telemetry, spawns=Mock(),
        origin=Vec3(0, 0, 0), map_id=0, note=notes.append)
    assert found == ()
    assert any('earlier quest from this giver not turned in' in line
               for line in notes)


def test_target_command_for_wanted_is_typeable():
    from wotlkbuddy.questing.interaction import _SPECIAL
    command = '/targetexact Wanted!'
    assert all(ch.isalpha() and ch.isascii() or ch.isdigit() or ch in _SPECIAL
               for ch in command)


def test_object_steps_are_left_to_the_object_path():
    from test_object_quest_givers import _poster_step, _telemetry
    notes = []
    found = nearby_profile_quest_givers(
        profile=NS(steps=[_poster_step()]), telemetry=_telemetry(),
        spawns=Mock(), origin=Vec3(2285, 288, 35), map_id=0, note=notes.append)
    assert found == () and notes == []



def test_a_lower_level_remote_quest_beats_a_regional_one():
    near = NS(quest_id=1, objectives=[NS(hotspots=(Vec3(1600, 0, 0),))])
    far = NS(quest_id=2, objectives=[NS(hotspots=(Vec3(4000, 0, 0),))])
    profile = _profile((near, far))
    state = _state([(1, 12), (2, 4)])
    candidates = [NS(quest_id=1, profile_step=1), NS(quest_id=2, profile_step=2)]
    rank = quest_ranker(profile, state, NS(position=Vec3(0, 0, 0)))
    assert min(candidates, key=rank).quest_id == 2


def test_within_the_zone_the_lowest_level_quest_goes_first():
    """Operator: clean up the journal with the easiest XP first. Live: Beren's
    Peril (level 21, 130y) ranked against A Recipe For Death (level 12)."""
    near = NS(quest_id=1, objectives=[NS(hotspots=(Vec3(100, 0, 0),))])
    farther = NS(quest_id=2, objectives=[NS(hotspots=(Vec3(1200, 0, 0),))])
    profile = _profile((near, farther))
    state = _state([(1, 21), (2, 12)])
    candidates = [NS(quest_id=1, profile_step=1), NS(quest_id=2, profile_step=2)]
    rank = quest_ranker(profile, state, NS(position=Vec3(0, 0, 0)))
    assert min(candidates, key=rank).quest_id == 2


def test_finish_this_camp_before_walking_to_an_older_quest():
    """Operator (20261212): gather and hand in efficiently, keeping priorities.
    A level 16 quest 120 yards away is finished before a level 12 one 900 out;
    a nearby quest above his level still waits."""
    here = NS(quest_id=1, objectives=[NS(hotspots=(Vec3(120, 0, 0),))])
    away = NS(quest_id=2, objectives=[NS(hotspots=(Vec3(900, 0, 0),))])
    profile = _profile((here, away))
    candidates = [NS(quest_id=1, profile_step=1), NS(quest_id=2, profile_step=2)]
    state = _state([(1, 16), (2, 12)])
    state.player = NS(level=19)
    assert min(candidates, key=quest_ranker(profile, state, NS(position=Vec3(0, 0, 0)))).quest_id == 1
    state = _state([(1, 21), (2, 12)])
    state.player = NS(level=19)
    assert min(candidates, key=quest_ranker(profile, state, NS(position=Vec3(0, 0, 0)))).quest_id == 2
