"""The operator 20261223: 'there is no way we're doing The Weaver at level 22 ... more like level 26'."""
from dataclasses import dataclass
from types import SimpleNamespace as NS

from wotlkbuddy.questing.group_quests import not_for_him, solo_profile, waits_for_level
from wotlkbuddy.questing.objective_diagnostics import active_journal_coverage
from wotlkbuddy.questing.profile import OrderStep


@dataclass(frozen=True)
class Profile:
    quests: tuple
    steps: tuple = ()


def test_the_weaver_waits_until_25():
    profile = Profile((NS(quest_id=480), NS(quest_id=549)))
    assert [q.quest_id for q in solo_profile(profile, 22).quests] == [549]
    assert [q.quest_id for q in solo_profile(profile, 24).quests] == [549]
    assert solo_profile(profile, 25) is profile     # the operator 20261225: from 25
    assert waits_for_level(480, 22) == 25 and waits_for_level(549, 22) is None
    assert not_for_him(480, 22) and not not_for_him(480, 25)


def test_dangerous_waits_until_26_too():
    # The operator 20261224: 'yes hold onto Dangerous to level 26'.
    assert waits_for_level(567, 23) == 26 and waits_for_level(567, 26) is None


def test_the_log_says_why_it_is_left_alone():
    def quest(done):
        return NS(player=NS(level=22), quests=[NS(quest_id=480, title='The Weaver', complete=done, objectives=())])
    turnin = OrderStep('turnin', 480, 'The Weaver', 2121, npc_name='Shadow Priest Allister')
    profile = Profile((), (turnin,))
    assert active_journal_coverage(profile, quest(False))[0]['status'] == 'waits_for_level_25'
    assert active_journal_coverage(profile, quest(True))[0]['status'] == 'ready_to_turn_in'


def test_the_quest_picker_passes_it_over_until_26(monkeypatch):
    from argparse import Namespace
    from wotlkbuddy.questing import session_objectives as service
    offered = []

    def pick(profile, state, **k):
        offered.append([q.quest_id for q in profile.quests])
    for name in ('next_active_kill_quest', 'next_active_collect_quest', 'next_active_gameobject_quest'):
        monkeypatch.setattr(service, name, pick)
    profile = Profile((NS(quest_id=480), NS(quest_id=549)))
    for level in (22, 26):
        service.select_objective(Namespace(only='all'), profile, NS(player=NS(level=level), quests=[]),
                                 NS(map_id=0), rank_override=lambda c: (0,))
    assert offered == [[549]]*3 + [[480, 549]]*3
