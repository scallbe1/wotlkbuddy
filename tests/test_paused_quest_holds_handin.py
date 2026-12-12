from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from test_active_objectives_v025 import active
from test_postquest_v021 import snap
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import quest_batching
from wotlkbuddy.questing.elite_evacuation import EliteEvacuation
from wotlkbuddy.questing.quest_priority import defer_blocked_quest


def test_far_handin_waits_while_the_spider_quest_is_paused(monkeypatch):
    recipe = replace(active(447, 'A Recipe For Death'), level=12)
    journey = replace(active(493, 'Journey to Hillsbrad Foothills'), level=20, complete=True)
    state = snap(quests=(recipe, journey))
    memory = {}
    with pytest.raises(EliteEvacuation):
        with defer_blocked_quest(state, 447, memory):
            raise EliteEvacuation('Unsafe encounter: elite patrol area evacuated; defer quest')
    args = NS(_quest_deferrals=memory)
    here = NS(position=Vec3(0, 0, 0))
    logs = []
    monkeypatch.setattr(quest_batching, 'receiver_distance', lambda p, q, o: 2899.)
    assert quest_batching.paused_quest_holds(args, state, None, journey, here, logs.append)
    assert 'Journey to Hillsbrad Foothills' in logs[0] and 'A Recipe For Death' in logs[0]
    monkeypatch.setattr(quest_batching, 'receiver_distance', lambda p, q, o: 120.)
    assert not quest_batching.paused_quest_holds(args, state, None, journey, here, logs.append)
    assert not quest_batching.paused_quest_holds(NS(_quest_deferrals={}), state, None, journey,
                                                 here, logs.append)
