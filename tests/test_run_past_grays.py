"""Creatures far below him neither stop his run nor earn a pull (live 20261225-023531)."""
import re
from contextlib import nullcontext
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live import world_position
from wotlkbuddy.live.world_position import NearbyCreature
from wotlkbuddy.questing import threat_scan

GNOLL, BEAR = 1674, 1797


def mob(entry, level, x=0., y=0.):
    return NS(entry=entry, name='x', level=level, classification='normal', position=Vec3(x, y, 0))


def test_what_he_runs_past():
    mage = NS(level=24)
    past = lambda level, yards, wanted=(): threat_scan.runs_past(mage, mob(GNOLL, level), yards, wanted)
    assert past(7, 2) and past(12, 3)                   # half his level or less, even on the path
    assert past(15, 30) and not past(15, 8)             # gray: not inside its own aggro range
    assert not past(20, 30) and not past(None, 30)      # worth a look, or unknown
    assert not past(7, 30, (GNOLL,))                    # a quest needs it


def test_fight_gray_still_stops(monkeypatch):
    monkeypatch.setattr(threat_scan, 'FIGHT_GRAY', True)
    assert not threat_scan.runs_past(NS(level=24), mob(GNOLL, 7), 30)


def test_no_pull_for_a_level_7_on_the_path_but_the_bears_still_count():
    ahead = dict(origin=Vec3(0, 0, 0), path_ahead=(Vec3(30, 0, 0),))
    assert threat_scan.ignore_gray(NS(level=24), (mob(GNOLL, 7, 8, 1),), **ahead) == ()
    bear = mob(BEAR, 12, 5, 6)
    assert threat_scan.ignore_gray(NS(level=19), (bear,), **ahead) == (bear,)


@pytest.mark.parametrize('level, hazard', [(7, False), (22, True), (None, True)])
def test_the_running_look_uses_the_same_rule(monkeypatch, level, hazard):
    here = NS(map_id=0, z=0., position=Vec3(0, 0, 0))
    monkeypatch.setattr('wotlkbuddy.game.win32.ProcessMemory', lambda *a, **k: nullcontext(object()))
    monkeypatch.setattr(world_position, 'observe_world_position', lambda *a, **k: here)
    monkeypatch.setattr(world_position, 'observed_race_token', lambda s: 'Scourge')
    monkeypatch.setattr(world_position, 'passive_creature', lambda m, race_token=None: False)
    monkeypatch.setattr(world_position, 'observe_nearby_creature_details', lambda *a, **k: (
        NearbyCreature('0x1', GNOLL, Vec3(20, 0, 0), 137, 14, level),))
    player = NS(guid='0x01', level=24)
    look = lambda **k: world_position.fast_travel_observation(NS(truncated=False, player=player), pid=1, **k)[1]
    assert look(walk_past=lambda m, yards: threat_scan.runs_past(player, m, yards)) is hazard
    assert look() is True
    elite = look(walk_past=lambda m, yards: True, patrol_observer=lambda where, mobs: True)
    assert elite is True                                # a dangerous patrol always stops him


def test_the_session_wires_it_in():
    import inspect
    from wotlkbuddy.questing import session_startup
    assert re.search(r'walk_past=lambda mob,yards:runs_past', inspect.getsource(session_startup))
