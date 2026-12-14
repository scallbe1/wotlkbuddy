"""Independent regression tests for the hunt telemetry boundary."""
import itertools
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.questing.hunt_telemetry import HuntTelemetry
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.frame_stall import FrameStall, TelemetryStalled


def snapshot(sequence=1, **player_changes):
    player = dict(guid='character', dead=False, in_combat=False)
    player.update(player_changes)
    return NS(sequence=sequence, player=NS(**player), truncated=False,
              resources=object(), combat_target=object(), mage_buffs=object(),
              quests=(NS(quest_id=364),))


class Clock:
    """A clock the fake sleep advances, so patience is measured, not slept."""

    def __init__(self):
        self.t = 0.

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


def monitor(*, frames=(), elapsed=0, sleep=None, now=None, tracker=None):
    driver = Mock()
    driver.emergency_stop_requested.return_value = False
    driver.wow_is_foreground.return_value = True
    return HuntTelemetry(Mock(side_effect=frames), driver, 'character', 364,
                         0, 60, now or (lambda: elapsed), sleep or Mock(), Mock(),
                         tracker=tracker)


@pytest.mark.parametrize('changes', [{'dead': True}, {'guid': 'other'}])
def test_guard_rejects_character_loss(changes):
    with pytest.raises(LiveControlError, match='Character/telemetry'):
        monitor().guard(snapshot(**changes))


def test_guard_rejects_focus_loss():
    telemetry = monitor()
    telemetry.driver.wow_is_foreground.return_value = False
    with pytest.raises(LiveControlError, match='focus'):
        telemetry.guard(snapshot())


def test_guard_enforces_hunt_budget():
    with pytest.raises(LiveControlError, match='time budget'):
        monitor(elapsed=61).guard(snapshot())


def test_fresh_waits_for_new_sequence():
    newest = snapshot(2)
    telemetry = monitor(frames=[snapshot(), newest])
    assert telemetry.fresh(snapshot()) is newest
    assert telemetry.capture.call_count == 2


def test_fresh_rejects_stalled_stream():
    # Used to give up after exactly 10 polls, about 0.95 seconds of patience --
    # short enough that a half-second stutter cost a whole quest cycle and a
    # route restart. Patience now belongs to the shared frame clock, so this
    # asserts the fault and how long the picture was frozen instead of a poll
    # count, on a clock the fake sleep advances.
    clock = Clock()
    telemetry = monitor(frames=itertools.repeat(snapshot()), sleep=clock.sleep,
                        tracker=FrameStall(now=clock.now, log=Mock()))
    with pytest.raises(TelemetryStalled, match='stalled') as fault:
        telemetry.fresh(snapshot(), 0.)
    assert 'frame unchanged for 3.0s' in str(fault.value)


def test_fresh_rejects_changed_character_even_on_new_sequence():
    telemetry = monitor(frames=[snapshot(2, guid='other')])
    with pytest.raises(LiveControlError, match='Character/telemetry'):
        telemetry.fresh(snapshot())


def test_journal_requires_exact_quest():
    telemetry = monitor()
    state = snapshot()
    assert telemetry.qlog(state) is state.quests[0]
    state.quests = (NS(quest_id=365),)
    with pytest.raises(LiveControlError, match='disappeared'):
        telemetry.qlog(state)


def test_rest_never_starts_resource_actions_in_combat(monkeypatch):
    from wotlkbuddy.questing import sustain
    supplies = Mock()
    monkeypatch.setattr(sustain, 'maintain_mage_supplies', supplies)
    state = snapshot(in_combat=True)
    assert monitor().rest(state) is state
    supplies.assert_not_called()
