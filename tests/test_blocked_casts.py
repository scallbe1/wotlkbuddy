"""Live 20261220-122215: a stun and an interrupt ended fights as 'two casts without damage'."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.questing import defense
from wotlkbuddy.questing.defense import CombatInterrupted, settle_previous_cast


@pytest.fixture(autouse=True)
def fresh_memory():
    defense._error_before.clear()
    defense._blocked_run.clear()


def frame(error=None, health=75):
    return NS(player=NS(guid='me', target_guid='hand'), ui_error=error,
              combat_target=NS(entry_id=1870, dead=False, health=health))


def cast_sent(error):
    """What wait_for_defensive_cast records as the cast goes out."""
    defense._error_before['me'] = error[0] if error else None


def test_casts_refused_while_stunned_are_not_misses():
    logs = []
    pending = ('hand', 1870, 75, 'Frostbolt')
    misses = 0
    for seq in range(1, 5):                 # four casts, each answered by a stun error
        cast_sent((seq - 1, 'hand', "Can't do that while stunned") if seq > 1 else None)
        misses = settle_previous_cast(frame((seq, 'hand', "Can't do that while stunned")), pending,
                                      misses, log=logs.append)
    assert misses == 0
    assert 'not counted as a miss' in logs[-1] and 'while stunned' in logs[-1]


def test_an_interrupted_cast_is_not_a_miss_but_a_real_miss_still_counts():
    pending = ('hand', 1870, 75, 'Frostbolt')
    cast_sent(None)
    assert settle_previous_cast(frame((1, 'hand', 'Interrupted')), pending, 0, log=print) == 0
    cast_sent((1, 'hand', 'Interrupted'))
    misses = settle_previous_cast(frame((1, 'hand', 'Interrupted')), pending, 0, log=print)  # old error
    assert misses == 1
    with pytest.raises(CombatInterrupted):
        settle_previous_cast(frame((1, 'hand', 'Interrupted')), pending, misses, log=print)


def test_an_unrelated_error_still_counts_and_endless_blocking_stops_being_excused():
    pending = ('hand', 1870, 75, 'Frostbolt')
    cast_sent(None)
    assert settle_previous_cast(frame((1, 'hand', 'Out of range.')), pending, 0, log=print) == 1
    defense._error_before.clear()
    for seq in range(1, defense.MAX_BLOCKED_IN_A_ROW + 1):
        cast_sent((seq - 1, 'hand', 'Interrupted'))
        assert settle_previous_cast(frame((seq, 'hand', 'Interrupted')), pending, 0, log=print) == 0
    cast_sent((99, 'hand', 'Interrupted'))
    assert settle_previous_cast(frame((100, 'hand', 'Interrupted')), pending, 0, log=print) == 1
