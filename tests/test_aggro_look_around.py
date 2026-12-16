from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.aggro_recovery import settle_aggro
from wotlkbuddy.questing.ranged_pull import turn_in_place
from wotlkbuddy.live.control import _MOVEMENT_SCANCODES, LiveControlError

UNRESOLVED = 'Aggro persists but no exact living attacker could be verified'


def snapshot(health=317, combat=True, guid='owner'):
    return NS(truncated=False,
              player=NS(guid=guid, dead=False, in_combat=combat, health=health,
                        max_health=317),
              resources=NS(class_token='MAGE', race_token='Scourge', mana=786,
                           max_mana=786))


def driver():
    return NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True)


def failing_then_safe(*, times, safe):
    return Mock(side_effect=[LiveControlError(UNRESOLVED)] * times + [safe])


def bleeding(start=300, step=9):
    """A capture whose health keeps falling: something is still biting."""
    box = {'health': start}

    def capture():
        box['health'] = max(0, box['health'] - step)
        return snapshot(health=box['health'])

    return capture


def test_a_hurt_player_turns_to_look_for_an_attacker_he_cannot_see():
    # A Dalaran Apprentice bit from the left, outside the frame, and every
    # defensive path needs to see the attacker: the loop spent 16 seconds and
    # half his health pressing /targetenemy at something it could not verify.
    live = snapshot()
    hurt = snapshot(health=254)
    safe = snapshot(health=151, combat=False)
    defend = failing_then_safe(times=2, safe=safe)
    look = Mock(return_value=hurt)
    logs = []
    settled = settle_aggro(initial=live, capture=bleeding(), driver=driver(),
        defend=defend, sleep=lambda _: None, now=lambda: 0., log=logs.append, look=look)
    assert settled is safe
    assert look.call_count == 2
    assert any('Attacker not yet resolved' in line for line in logs)


def test_an_unhurt_player_does_not_spin_at_nothing():
    live = snapshot()
    safe = snapshot(combat=False)
    defend = failing_then_safe(times=1, safe=safe)
    look = Mock(return_value=live)
    settled = settle_aggro(initial=live, capture=lambda: live, driver=driver(),
        defend=defend, sleep=lambda _: None, now=lambda: 0., look=look)
    assert settled is safe
    look.assert_not_called()


def test_a_look_that_cannot_turn_does_not_end_the_recovery():
    live = snapshot()
    hurt = snapshot(health=254)
    safe = snapshot(health=254, combat=False)
    defend = failing_then_safe(times=1, safe=safe)
    look = Mock(side_effect=LiveControlError('Look-around did not rotate the character'))
    logs = []
    settled = settle_aggro(initial=live, capture=lambda: hurt, driver=driver(),
        defend=defend, sleep=lambda _: None, now=lambda: 0., log=logs.append, look=look)
    assert settled is safe
    assert any('Look-around skipped' in line for line in logs)


def test_a_short_focus_blip_is_survived_but_a_long_one_is_not():
    live = snapshot()
    safe = snapshot(combat=False)
    polls = []

    d = driver()
    d.wow_is_foreground = lambda: bool(polls.append(1) or len(polls) > 2)
    defend = Mock(return_value=safe)
    assert settle_aggro(initial=live, capture=lambda: live, driver=d, defend=defend,
        sleep=lambda _: None) is safe
    defend.assert_called_once()

    never = driver()
    never.wow_is_foreground = lambda: False
    defend = Mock()
    with pytest.raises(LiveControlError, match='interrupted'):
        settle_aggro(initial=live, capture=lambda: live, driver=never, defend=defend,
            sleep=lambda _: None)
    defend.assert_not_called()


class FakeKeyboard:
    """The real keyboard is an object; the facing cache holds it weakly."""

    def __init__(self, keys):
        self.keys = keys

    def key_down(self, scan):
        self.keys.append(('down', scan))

    def key_up(self, scan):
        self.keys.append(('up', scan))


def turning(facing_series, drift=0.):
    """A driver whose keyboard turns, plus the world positions it reports."""
    keys = []
    angles = list(facing_series)
    reads = []

    def player_position(_state):
        value = angles[min(len(angles) - 1, len(reads))]
        reads.append(value)
        return NS(map_id=0, position=Vec3(drift * (len(reads) - 1), 0., 0.),
                  facing_rad=value)

    keyboard = FakeKeyboard(keys)
    d = driver()
    d.keyboard = keyboard
    return d, keys, player_position


def test_turn_in_place_stops_once_it_has_turned_far_enough():
    state = snapshot()
    d, keys, player_position = turning([0., .45, .9, 1.4, 1.8, 1.8])
    assert turn_in_place(state, capture=lambda: state, driver=d,
        player_position=player_position, degrees=100., sleep=lambda _: None) is state
    turn = _MOVEMENT_SCANCODES['turn-right']
    assert keys.count(('down', turn)) == 4
    assert keys.count(('up', turn)) == 4


def test_turn_in_place_refuses_to_walk_him_into_the_dark():
    state = snapshot()
    d, _, player_position = turning([0., .5, 1.], drift=6.)
    with pytest.raises(LiveControlError, match='moved the character'):
        turn_in_place(state, capture=lambda: state, driver=d,
            player_position=player_position, degrees=100., sleep=lambda _: None)


def test_turn_in_place_reports_a_keyboard_that_does_not_turn():
    state = snapshot()
    d, keys, player_position = turning([0., 0., 0., 0., 0.])
    with pytest.raises(LiveControlError, match='did not rotate'):
        turn_in_place(state, capture=lambda: state, driver=d,
            player_position=player_position, degrees=100., sleep=lambda _: None)
    assert keys


def ticks_only_between_checks(start=317, step=39):
    """The live shape: a bite lands in the wait after the re-capture, so the
    health read right after a failed attempt is the same number it began with."""
    box = {'health': start}

    def capture():
        return snapshot(health=box['health'])

    def sleep(_):
        box['health'] = max(0, box['health'] - step)
    return capture, sleep


def test_a_look_around_survives_damage_that_lands_between_checks():
    # Death at 9m36s-10m05s: HP 317 down to 14 with 786/786 mana and no cast,
    # because each attempt re-read health before the bite arrived and concluded
    # that nothing was hurting him.
    safe = snapshot(health=161, combat=False)
    capture, sleep = ticks_only_between_checks()
    look = Mock(return_value=snapshot(health=278))
    settled = settle_aggro(initial=snapshot(), capture=capture, driver=driver(),
        defend=failing_then_safe(times=2, safe=safe), sleep=sleep, now=lambda: 0.,
        log=lambda _: None, look=look)
    assert settled is safe
    assert look.call_count == 1


def test_the_search_stops_after_one_full_sweep():
    # Four 100-degree turns pass a full circle; a mob that simply is not there
    # must not buy an infinite pivot at low health.
    capture, sleep = ticks_only_between_checks(start=300, step=9)
    look = Mock(return_value=snapshot(health=120))
    settle_aggro(initial=snapshot(health=300), capture=capture, driver=driver(),
        defend=Mock(side_effect=[LiveControlError(UNRESOLVED)] * 8 + [snapshot(combat=False)]),
        sleep=sleep, now=lambda: 0., log=lambda _: None, look=look)
    assert look.call_count == 4


def test_recovery_gives_up_instead_of_bleeding_out_with_nothing_to_hit():
    """Arden-style death: aggro from off screen, /targetenemy never verified, and
    the loop spends itself while he is bitten down (live Arlan 20261216-181214,
    six of eleven deaths, one attempt logged at 1/117 with 331/331 mana)."""
    initial = snapshot(health=300)
    defend = Mock(side_effect=LiveControlError(UNRESOLVED))
    notes = []
    out = settle_aggro(initial=initial, capture=bleeding(start=300, step=60),
                       driver=driver(), defend=defend, log=notes.append,
                       now=lambda: 0., sleep=lambda _: None, seconds=90)
    assert not out.player.dead
    assert defend.call_count == 2
    assert any('leaving it to the survival ladder' in note for note in notes)
