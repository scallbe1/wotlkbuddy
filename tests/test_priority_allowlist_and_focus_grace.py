"""HUD priority commands pass the real chat allowlist; bandages use any cloth;
lost WoW focus gets a short grace period before the run stops."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.live.control import wait_for_foreground
from wotlkbuddy.questing.activity_priority_hud import ACTIVITIES
from wotlkbuddy.questing.first_aid import craftable_rank, recipe_cost
from wotlkbuddy.questing.interaction import KeyboardQuestInput


def _typed_driver():
    driver = KeyboardQuestInput.__new__(KeyboardQuestInput)
    pressed = []
    driver._tap = lambda code, shifted=False, typing=False: pressed.append(code)
    driver.keyboard = NS(wow_is_foreground=lambda: True, emergency_stop_requested=lambda: False)
    driver.native_hud_enabled = True
    return driver, pressed


@pytest.mark.parametrize('kind', sorted((*ACTIVITIES, 'clear')))
def test_every_priority_kind_is_typed_through_the_real_allowlist(kind):
    driver, pressed = _typed_driver()
    driver.set_priority_status(kind, 12)
    assert pressed
    driver, pressed = _typed_driver()
    driver.set_priority_status(kind)
    assert pressed


@pytest.mark.parametrize('command', ['/wbtpriority bogus 5', '/wbtpriority firstaid x',
                                     '/wbtpriority firstaid 1234567', '/wbtpriority firstaid 5; /run X()'])
def test_malformed_priority_commands_stay_rejected(command):
    driver, pressed = _typed_driver()
    with pytest.raises(ValueError):
        driver.chat(command)
    assert pressed == []


def _supply(rank, cloth):
    return NS(bandage_rank=rank, cloth_totals=cloth)


def test_linen_still_crafts_after_wool_is_learned():
    assert craftable_rank(_supply(3, (4, 0, 0, 0, 0, 0, 0))) == 2   # Heavy Linen
    assert craftable_rank(_supply(3, (1, 0, 0, 0, 0, 0, 0))) is None  # no plain Linen once Heavy is known
    assert craftable_rank(_supply(1, (1, 0, 0, 0, 0, 0, 0))) == 1   # plain Linen when it is the best known
    assert craftable_rank(_supply(3, (4, 1, 0, 0, 0, 0, 0))) == 3   # Wool first


def test_no_usable_cloth_or_recipe_means_no_craft():
    assert craftable_rank(_supply(3, (0, 0, 0, 0, 0, 0, 0))) is None
    assert craftable_rank(_supply(-1, (9, 0, 0, 0, 0, 0, 0))) is None
    assert craftable_rank(_supply(2, (9,))) is None


def test_heavy_bandages_cost_two_cloth():
    assert [recipe_cost(r) for r in (1, 2, 3, 4)] == [1, 2, 1, 2]


class Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


def _wait(front, *, stop=lambda: False, grace=5.0):
    clock, events, logs = Clock(), [], []
    ok = wait_for_foreground(lambda: front(clock.t), stop=stop,
                             release=lambda: events.append('release'),
                             restore=lambda: events.append('restore'),
                             grace=grace, log=logs.append, now=clock.now, sleep=clock.sleep)
    return ok, events, logs, clock.t


def test_focus_in_front_needs_no_wait():
    assert _wait(lambda t: True) == (True, [], [], 0.0)


def test_focus_back_within_grace_releases_then_restores_keys():
    ok, events, logs, waited = _wait(lambda t: t >= 3.0)
    assert ok and events == ['release', 'restore'] and 3.0 <= waited < 5.0
    assert 'waiting up to 5s' in logs[0] and 'back in front' in logs[-1]


def test_focus_gone_past_grace_stops_without_restoring_keys():
    ok, events, logs, waited = _wait(lambda t: False)
    assert not ok and events == ['release'] and waited >= 5.0
    assert 'stopping' in logs[-1]


def test_escape_ends_the_grace_at_once():
    ok, events, _, waited = _wait(lambda t: False, stop=lambda: True)
    assert not ok and events == ['release'] and waited == 0.0
