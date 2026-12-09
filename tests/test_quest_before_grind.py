from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.questing.level_milestones import quest_needs_milestone


@pytest.mark.parametrize('quest_level,needs', [(2, False), (1, False), (3, True),
                                             (0, False), (None, False)])
def test_live_quest_level_beats_grind_directive(quest_level, needs):
    state = NS(player=NS(level=2), quests=(NS(quest_id=376, level=quest_level),))
    assert quest_needs_milestone(state, NS(quest_id=376)) is needs
