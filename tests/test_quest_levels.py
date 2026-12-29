"""The operator 20261223, of a quest too hard for him yet: hold it until he is higher."""
from dataclasses import dataclass
from types import SimpleNamespace as NS

from wotlkbuddy.questing.group_quests import not_for_him, solo_profile, waits_for_level
from wotlkbuddy.questing.objective_diagnostics import active_journal_coverage
from wotlkbuddy.questing.profile import OrderStep


@dataclass(frozen=True)
class Profile:
    quests: tuple
    steps: tuple = ()


def test_king_of_the_foulweald_waits_until_34():
    profile = Profile((NS(quest_id=6621), NS(quest_id=549)))
    assert [q.quest_id for q in solo_profile(profile, 22).quests] == [549]
    assert [q.quest_id for q in solo_profile(profile, 33).quests] == [549]
    assert solo_profile(profile, 34) is profile
    assert waits_for_level(6621, 22) == 34 and waits_for_level(549, 22) is None
    assert not_for_him(6621, 22) and not not_for_him(6621, 34)


def test_dangerous_waits_until_26_too():
    # The operator 20261224: 'yes hold onto Dangerous to level 26'.
    assert waits_for_level(567, 23) == 26 and waits_for_level(567, 26) is None


def test_the_log_says_why_it_is_left_alone():
    def quest(done):
        return NS(player=NS(level=22), quests=[NS(quest_id=6621, title='King of the Foulweald', complete=done, objectives=())])
    turnin = OrderStep('turnin', 6621, 'King of the Foulweald', 2121, npc_name='Shadow Priest Allister')
    profile = Profile((), (turnin,))
    assert active_journal_coverage(profile, quest(False))[0]['status'] == 'waits_for_level_34'
    assert active_journal_coverage(profile, quest(True))[0]['status'] == 'ready_to_turn_in'


def test_the_quest_picker_passes_it_over_until_34(monkeypatch):
    from argparse import Namespace
    from wotlkbuddy.questing import session_objectives as service
    offered = []

    def pick(profile, state, **k):
        offered.append([q.quest_id for q in profile.quests])
    for name in ('next_active_kill_quest', 'next_active_collect_quest', 'next_active_gameobject_quest'):
        monkeypatch.setattr(service, name, pick)
    profile = Profile((NS(quest_id=6621), NS(quest_id=549)))
    for level in (22, 34):
        service.select_objective(Namespace(only='all'), profile, NS(player=NS(level=level), quests=[]),
                                 NS(map_id=0), rank_override=lambda c: (0,))
    assert offered == [[549]]*3 + [[6621, 549]]*3
