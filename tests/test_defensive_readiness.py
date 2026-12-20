from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.questing.defense import defend_against_aggro

GUID='0xF1300005F5000001'
def snap(seq,combat=True):
    return NS(sequence=seq,truncated=False,player=NS(guid='aarr',dead=False,in_combat=combat,
        target_guid=GUID,health=40,max_health=117),
        resources=NS(class_token='MAGE',mana=22,max_mana=360),
        combat_target=NS(entry_id=1525,attackable=True,dead=False,health=29,max_health=102,
            attacks_player=True,reaction=2,fireball_in_range=True),
        mage_buffs=NS(knows_fireball=True),action_spells=(),current_cast_remaining_ms=0,
        fireball_cast_remaining_ms=0,player_auras=(),target_auras=())

def test_missing_ready_spell_does_not_call_legacy_rank_one_fireball():
    driver=NS(chat=Mock(),cast_action_spell=Mock(),cast_fireball=Mock(),
        emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True)
    samples=iter([snap(2),snap(3),snap(4),snap(5,False)])
    result=defend_against_aggro(initial=snap(1),capture=lambda:next(samples),
        driver=driver,sleep=lambda _:None)
    assert not result.player.in_combat
    driver.cast_fireball.assert_not_called()
    driver.cast_action_spell.assert_not_called()
    driver.chat.assert_called_once_with('/startattack')


def armed(seq, *, health=29):
    state = snap(seq)
    state.combat_target.health = health
    state.current_cast_name = None
    state.action_spells = (NS(spell_id=837, name='Frostbolt', key='5',
                              cooldown_ms=0, usable=True, in_range=True),)
    return state


def test_a_cast_is_not_followed_by_a_wait_for_the_projectile():
    # The old loop idled up to 0.9 s per cast polling for the damage number
    # before it would consider the next cast. Confirmation now happens on the
    # next decision, from the frame that decision needed anyway.
    from wotlkbuddy.questing.defense import CombatInterrupted
    sleeps = []
    driver = NS(chat=Mock(), cast_action_spell=Mock(), cast_fireball=Mock(),
        emergency_stop_requested=lambda:False, wow_is_foreground=lambda:True)
    frames = iter([armed(n) for n in range(2, 20)])
    try:
        defend_against_aggro(initial=armed(1), capture=lambda: next(frames),
            driver=driver, sleep=sleeps.append)
        raise AssertionError('expected the no-damage guard to abort the fight')
    except CombatInterrupted as error:
        assert 'Two casts without confirmed damage' in str(error)
        assert 'last Frostbolt' in str(error)
    assert driver.cast_action_spell.call_count == 2
    assert .30 not in sleeps


def test_damage_is_confirmed_from_the_next_decision_frame():
    from wotlkbuddy.questing.defense import settle_previous_cast
    notes = []
    hit = settle_previous_cast(armed(1, health=21), (GUID, 1525, 29, 'Frostbolt'),
                               0, log=notes.append)
    assert hit == 0 and notes == ['Defensive Frostbolt: observed target HP 29->21']
    assert settle_previous_cast(armed(1), (GUID, 1525, 29, 'Frostbolt'), 0,
                                log=notes.append) == 1


def test_a_long_wait_still_sleeps_the_cast_time():
    # Only the publish interval is forgiven. A two-second cast still holds the
    # beat, or the completion poll would read a cast bar that has not finished.
    from wotlkbuddy.questing.defense import CombatInterrupted, fresh_defense
    slept = []
    with pytest.raises(CombatInterrupted):
        fresh_defense(armed(1), 2.6, guard=lambda _: None, sleep=slept.append,
                      capture=lambda: armed(1), driver=NS(remember_defeated=None))
    assert slept[0] == pytest.approx(2.55)


def test_fresh_defense_uses_a_frame_that_already_arrived():
    # The addon repaints every 0.05 s. Sleeping a whole interval before the
    # first capture pushed every cast one interval later than it needed to be.
    from wotlkbuddy.questing.defense import fresh_defense
    slept = []
    state = fresh_defense(armed(1), .05, guard=lambda _: None, sleep=slept.append,
                          capture=lambda: armed(2), driver=NS(remember_defeated=None))
    assert state.sequence == 2
    assert sum(slept) == 0.0


def test_a_default_wait_keeps_its_time_at_the_faster_frame_rate():
    # Live 20261220-211022: the fight loops count frames. At 20 frames a
    # second a wait of '.15' that returned the next frame made eight attacker
    # checks last 0.4 s instead of 1.2 s, too short for a mob to reach him.
    from wotlkbuddy.questing.defense import fresh_defense
    slept = []
    fresh_defense(armed(1), .15, guard=lambda _: None, sleep=slept.append,
                  capture=lambda: armed(2), driver=NS(remember_defeated=None))
    assert sum(slept) == pytest.approx(.10)


def test_fresh_defense_still_aborts_when_the_client_stops_reporting():
    from wotlkbuddy.questing.defense import CombatInterrupted, fresh_defense
    with pytest.raises(CombatInterrupted):
        fresh_defense(armed(1), .15, guard=lambda _: None, sleep=lambda _: None,
                      capture=lambda: armed(1), driver=NS(remember_defeated=None))


def test_a_changed_target_does_not_count_as_a_failed_cast():
    from wotlkbuddy.questing.defense import CombatInterrupted, settle_previous_cast
    other = armed(1)
    other.player.target_guid = '0xF1300005F5000002'
    assert settle_previous_cast(other, (GUID, 1525, 29, 'Frostbolt'), 1,
                               log=lambda _: None) == 1
    with pytest.raises(CombatInterrupted):
        settle_previous_cast(armed(1), (GUID, 1525, 29, 'Frostbolt'), 1,
                            log=lambda _: None)


def stopped_attacker_frames(count):
    frames = []
    for n in range(2, 2 + count):
        frame = armed(n)
        frame.combat_target.attacks_player = False  # rooted or out of reach
        frames.append(frame)
    return frames


def test_a_rooted_attacker_we_already_fought_is_not_retargeted():
    # Frost Nova holds a mob out of the fight for 8 s and it stops swinging
    # while rooted. Requiring an attack in that same frame spent the whole root
    # window on /targetenemy retries, then handed the fight to recovery.
    from itertools import cycle

    from wotlkbuddy.questing.defense import CombatInterrupted
    driver = NS(chat=Mock(), cast_action_spell=Mock(), cast_fireball=Mock(),
        emergency_stop_requested=lambda:False, wow_is_foreground=lambda:True,
        _encounter_attackers={GUID})
    capture = cycle(stopped_attacker_frames(12))
    notes = []
    with pytest.raises(CombatInterrupted) as caught:
        defend_against_aggro(initial=armed(1), capture=lambda: next(capture),
            driver=driver, sleep=lambda _: None, log=notes.append)
    assert 'Two casts without confirmed damage' in str(caught.value)
    assert driver.cast_action_spell.call_count == 2
    assert '/targetenemy' not in [call.args[0] for call in driver.chat.call_args_list]
    assert any('keeping attacker' in note for note in notes)


def test_an_unproven_attacker_still_forces_reacquisition():
    # Fail closed: with no record of this fight's attackers the old path must
    # still run, so a stale or bystander target cannot be attacked forever.
    from itertools import cycle

    from wotlkbuddy.questing.defense import CombatInterrupted
    driver = NS(chat=Mock(), cast_action_spell=Mock(), cast_fireball=Mock(),
        emergency_stop_requested=lambda:False, wow_is_foreground=lambda:True,
        _encounter_attackers=None)
    capture = cycle(stopped_attacker_frames(12))
    with pytest.raises(CombatInterrupted) as caught:
        defend_against_aggro(initial=armed(1), capture=lambda: next(capture),
            driver=driver, sleep=lambda _: None)
    assert 'no exact living attacker' in str(caught.value)
    assert driver.chat.call_args_list[0].args == ('/targetenemy',)
