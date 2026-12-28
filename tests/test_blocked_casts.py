"""Live 20261220-122215: a stun and an interrupt ended fights as 'two casts without damage'."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.questing import defense
from wotlkbuddy.questing.defense import CombatInterrupted, settle_previous_cast


@pytest.fixture(autouse=True)
def fresh_memory():
    defense._error_before.clear()
    defense._blocked_run.clear()
    defense._blocked_since.clear()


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
    defense._blocked_since['me'] -= defense.STUN_SECONDS + 1     # that lockout is long over
    misses = settle_previous_cast(frame((1, 'hand', 'Interrupted')), pending, 0, log=print)  # old error
    assert misses == 1
    gone = frame((1, 'hand', 'Interrupted'))
    gone.combat_target.attackable, gone.combat_target.attacks_player = True, False
    with pytest.raises(CombatInterrupted):
        settle_previous_cast(gone, pending, misses, log=print)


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


def test_one_stun_error_covers_the_presses_that_follow_it():
    # Live 20261220-211022: one "while stunned" error, then two more Fire
    # Blasts with no new error, counted as misses; the fight broke off.
    pending = ('hand', 1870, 47, 'Fire Blast')
    stunned = (5, 'hand', "Can't do that while stunned")
    cast_sent(None)
    misses = settle_previous_cast(frame(stunned, health=47), pending, 0, log=print)
    for _ in range(2):
        cast_sent(stunned)
        misses = settle_previous_cast(frame(stunned, health=47), pending, misses, log=print)
    assert misses == 0


def test_focus_loss_counts_down_two_minutes_in_the_console():
    from wotlkbuddy.live.control import wait_for_foreground, FOCUS_GRACE_SECONDS
    assert FOCUS_GRACE_SECONDS == 120.
    clock = [0.]
    logs = []
    back = wait_for_foreground(lambda: False, stop=lambda: False, release=lambda: None,
                               restore=lambda: None, log=logs.append, now=lambda: clock[0],
                               sleep=lambda dt: clock.__setitem__(0, clock[0] + dt))
    assert back is False
    countdown = [line for line in logs if 'stopping in' in line]
    assert countdown[0].endswith('stopping in 105s unless it comes back to the front')
    assert [int(line.split('stopping in ')[1].split('s')[0]) for line in countdown] == [105, 90, 75, 60, 45, 30, *range(15, 0, -1)]
    assert logs[-1] == 'WoW stayed in the background for 120s; stopping'
