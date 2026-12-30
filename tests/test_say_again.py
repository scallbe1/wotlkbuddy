"""Live 20261230-022238: beside Keldran he typed his name once, did not get him, and left with the quest."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.questing import npc_visit
from wotlkbuddy.questing.return_turnin import encounter_route_failure


@pytest.mark.parametrize('heard', [1, 2, 9])
def test_a_name_that_did_not_take_is_typed_once_more(heard):
    typed, clock = [], [0.]
    driver = NS(chat=typed.append, emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True)

    def capture():
        on = len(typed) >= heard
        return NS(truncated=False, player=NS(guid='me', dead=False, in_combat=False,
                                             target_name='Keldran' if on else '',
                                             target_guid='0xF130001608000001' if on else ''))

    def ask():
        return npc_visit.target_npc('Keldran', 5640, 'me', capture, driver,
                                    lambda s: clock.__setitem__(0, clock[0]+s), lambda: clock[0], lambda _: None)
    if heard < 9:
        assert ask().player.target_name == 'Keldran'
    else:
        with pytest.raises(npc_visit.NpcTargetUnavailable):
            ask()
    assert typed == ['/targetexact Keldran']*min(heard, 2) and clock[0] < 8


def test_a_step_down_while_turning_is_a_new_route_not_the_end_of_the_trip():
    assert encounter_route_failure('Terrain drop during turn (42.87 -> 40.81); fresh Detour replan required')
