"""Operator: use scrolls when we find them instead of selling them."""
from types import SimpleNamespace as NS

from wotlkbuddy.live.potion_telemetry import PotionStack, parse_potion_rows
from wotlkbuddy.questing.scrolls import read_scrolls, usable_scrolls


def frame(stacks, *, level=16, combat=False):
    return NS(truncated=False, merchant_open=False, current_cast_remaining_ms=0,
              player=NS(level=level, dead=False, in_combat=combat),
              potion_inventory=NS(bag_complete=True, stacks=tuple(stacks)))


def driver():
    sent = []
    return NS(chat=sent.append, emergency_stop_requested=lambda: False,
              wow_is_foreground=lambda: True), sent


def test_scroll_rows_parse_with_the_potion_block():
    obs = parse_potion_rows(['PH\t1\t0\t1\t2', 'PB\t0\t7\t3013\t1\t1\t1', 'PB\t0\t9\t858\t3\t1\t1'])
    assert {s.item for s in obs.stacks} == {3013, 858}


def test_only_ready_stat_scrolls_he_is_high_enough_for():
    stacks = (PotionStack(0, 7, 3013, 1, 1, True),       # Protection: yes
              PotionStack(0, 8, 2290, 1, 20, True),      # Intellect II needs 20
              PotionStack(0, 9, 858, 2, 3, True),        # a potion, not a scroll
              PotionStack(1, 2, 1181, 1, 1, False))      # not ready
    assert [s.item for s in usable_scrolls(frame(stacks))] == [3013]
    assert usable_scrolls(frame(stacks, combat=True)) == []


def test_a_used_scroll_is_confirmed_by_the_stack_going_down():
    full, empty = frame((PotionStack(0, 7, 3013, 1, 1, True),)), frame(())
    frames = iter([full, empty])
    d, sent = driver()
    logs = []
    read_scrolls(full, capture=lambda: next(frames), driver=d, sleep=lambda _: None,
                 log=logs.append, now=lambda: 0.)
    assert sent == ['/use 0 7'] and logs[-1] == 'Scroll 3013 used'


def test_a_refused_scroll_waits_and_is_not_spammed():
    full = frame((PotionStack(0, 7, 955, 1, 5, True),))
    d, sent = driver()
    logs = []
    read_scrolls(full, capture=lambda: full, driver=d, sleep=lambda _: None,
                 log=logs.append, now=lambda: 0.)
    assert sent == ['/use 0 7'] and 'was not used' in logs[-1]
    read_scrolls(full, capture=lambda: full, driver=d, sleep=lambda _: None,
                 log=logs.append, now=lambda: 60.)
    assert sent == ['/use 0 7']
