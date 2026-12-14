"""Creatures that appear only when another dies are hunted through their summoner."""
from wotlkbuddy.questing.death_summons import summoners_of, with_summoners


def test_nightlash_comes_when_a_rot_hide_mystic_dies():
    # The Dead Fields (437): Nightlash (1983) has no spawn; a dying Rot Hide
    # Mystic (1773) summons her at the Dead Fields (realm SmartAI, 20%).
    assert summoners_of(1983) == (1773,)
    assert with_summoners((1983,)) == (1983, 1773)


def test_ordinary_creatures_bring_nothing_extra():
    assert with_summoners((1780, 1781)) == (1780, 1781)
    assert summoners_of(None) == ()


def test_nightlash_is_a_summoned_source_and_out_of_range_targets_are_followed():
    # Live 20261213-204710: Tras saw Nightlash 49 yards away, walked 17 yards
    # toward her, found her out of range and went back to Rot Hide Mystics.
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing.death_summons import summoners_of
    from wotlkbuddy.questing.hunt_engagement import in_fireball_range
    assert summoners_of(1983) and not summoners_of(1773)
    target=lambda r:NS(combat_target=NS(entry_id=1983,attackable=True,dead=False,fireball_in_range=r))
    assert in_fireball_range(target(True),1983)
    assert not in_fireball_range(target(False),1983)


def test_the_range_check_takes_a_log_and_the_first_aid_gate_wraps_prepare_engagement():
    # Live 20261214-151106: in_fireball_range sat between @first_aid_gate and
    # prepare_engagement, so the gate wrapped the wrong function and the
    # three-argument call crashed the run.
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing import hunt_engagement as he
    logs = []
    state = NS(combat_target=None)
    assert he.in_fireball_range(state, 1983, logs.append) is False and logs
    assert he.prepare_engagement.__wrapped__.__name__ == 'prepare_engagement'
