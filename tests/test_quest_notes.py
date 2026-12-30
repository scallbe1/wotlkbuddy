"""The operator 20261230: 'I would love to see something like "quest xxx 5 levels below current level ready to turn in now"'."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import leveling_plan
from wotlkbuddy.questing.quest_notes import compared, tell_ready


@pytest.mark.parametrize('level,said', [(26, '5 levels below him'), (30, '1 level below him'), (31, 'his level'),
                                        (33, '2 levels above him'), (0, ''), (float('inf'), '')])
def test_a_quest_is_compared_with_his_level(level, said):
    assert compared(level, 31) == said


def test_every_finished_quest_is_named_with_what_happens_to_it(monkeypatch):
    monkeypatch.setattr(leveling_plan, 'hand_ins_waiting', lambda _: {1432})
    monkeypatch.setattr(leveling_plan, 'waits_until', lambda _: 32)

    def quest(i, title, level, complete=True):
        return NS(quest_id=i, title=title, level=level, complete=complete, objectives=() if complete else ('Hoof 0/1',))
    ore = quest(1153, 'A New Ore Sample', 26)
    state = NS(player=NS(level=31, guid='me'), quests=[quest(1432, 'Alliance Relations', 30), ore, quest(5147, 'Arnak', 29, False),
                                            quest(1947, 'Journey to the Marsh', 30)])
    step = lambda i, x: NS(kind='turnin', supported=True, quest_id=i, entry=1, npc_name='Someone', world_position=Vec3(x, 0, 0))
    profile = NS(steps=[step(1153, 3300), step(1432, 900)])
    args, here, said = NS(), NS(position=Vec3(0, 0, 0), map_id=1), []
    tell_ready(args, profile, state, here, None, said.append)
    assert said == [
        "Ready to hand in: 'A New Ore Sample' (5 levels below him), 3300 yards away: after the work nearer by",
        "Ready to hand in: 'Alliance Relations' (1 level below him), 900 yards away: waiting until he is level 32",
        "Ready to hand in: 'Journey to the Marsh' (1 level below him): later, it is handed in somewhere else"]
    said.clear()
    tell_ready(args, profile, state, here, None, said.append)
    assert not said                                 # nothing has changed
    tell_ready(args, profile, state, here, ore, said.append)
    assert said[0] == "Ready to hand in: 'A New Ore Sample' (5 levels below him), 3300 yards away: handing it in now"


def test_a_quest_that_only_sends_him_to_somebody_is_ready_too():
    """Live 20261230-184258: Journey to the Marsh; the game never calls such a quest complete."""
    marsh = NS(quest_id=1947, title='Journey to the Marsh', level=38, complete=False, objectives=())
    step = NS(kind='turnin', supported=True, quest_id=1947, entry=1, npc_name='Tabetha', name='Journey to the Marsh',
              world_position=Vec3(830, 0, 0))
    said = []
    tell_ready(NS(), NS(steps=[step], quests=()), NS(player=NS(level=31, guid='me'), quests=[marsh]),
               NS(position=Vec3(0, 0, 0), map_id=1), None, said.append)
    assert said == ["Ready to hand in: 'Journey to the Marsh' (7 levels above him), 830 yards away: "
                    'after the work at his own level']
