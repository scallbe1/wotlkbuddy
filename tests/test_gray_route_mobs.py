from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.threat_scan import ignore_gray


def test_gray_caster_does_not_block_level_19_route():
    player = NS(level=19)
    mystic = NS(entry=1773, name='Rot Hide Mystic', level=12, classification='normal',
                guid='a', position=Vec3(0, 0, 0))
    peer = NS(entry=1769, name='Moonrage Whitescalp', level=15, classification='normal',
              guid='b', position=Vec3(0, 0, 0))
    elite = NS(entry=2529, name='Son of Arugal', level=12, classification='elite',
               guid='c', position=Vec3(0, 0, 0))
    logs = []
    assert ignore_gray(player, (mystic, peer, elite), logs.append) == (peer, elite)
    assert 'Rot Hide Mystic (level 12)' in logs[0]
