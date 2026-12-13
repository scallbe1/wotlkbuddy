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
