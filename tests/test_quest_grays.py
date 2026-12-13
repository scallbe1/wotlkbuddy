"""Gray creatures the quest needs are fought; --fight-gray fights every gray."""
from types import SimpleNamespace as NS

from wotlkbuddy.questing import threat_scan


def mobs():
    stalker = NS(entry=1780, name='Moss Stalker', level=13, classification='normal')
    bear = NS(entry=1778, name='Giant Grizzled Bear', level=13, classification='normal')
    return stalker, bear


def test_quest_needs_a_gray_creature_so_it_is_not_walked_past():
    player = NS(level=19)
    stalker, bear = mobs()
    logs = []
    kept = threat_scan.ignore_gray(player, (stalker, bear), logs.append, quest_entries=(1780, 1781))
    assert kept == (stalker,)
    assert 'Giant Grizzled Bear' in logs[0] and 'Moss Stalker' not in logs[0]


def test_fight_gray_option_keeps_every_gray(monkeypatch):
    monkeypatch.setattr(threat_scan, 'FIGHT_GRAY', True)
    stalker, bear = mobs()
    assert threat_scan.ignore_gray(NS(level=19), (stalker, bear)) == (stalker, bear)


def test_help_lists_fight_gray(capsys):
    import pytest
    from wotlkbuddy.cli import main
    with pytest.raises(SystemExit):
        main(['run', '--help'])
    assert '--fight-gray' in capsys.readouterr().out


def test_a_gray_whose_own_aggro_range_reaches_the_route_is_not_walked_into():
    # Live 20261213-031527: two Giant Grizzled Bears (level 12) beside the
    # path were 'not stopped for', face-pulled together and killed him.
    from wotlkbuddy.game.types import Vec3
    player = NS(level=19)
    beside = NS(entry=1797, name='Giant Grizzled Bear', level=12, classification='normal',
                position=Vec3(5, 6, 0))
    far_off = NS(entry=1797, name='Giant Grizzled Bear', level=12, classification='normal',
                 position=Vec3(5, 40, 0))
    kept = threat_scan.ignore_gray(player, (beside, far_off), origin=Vec3(0, 0, 0),
                                   path_ahead=(Vec3(30, 0, 0),))
    assert kept == (beside,)
