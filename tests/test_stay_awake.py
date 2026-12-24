"""Live 20261224-042841: five minutes waiting for Zixil, then the screen saver ended the run."""
import ctypes
from threading import Event
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live import stay_awake
from wotlkbuddy.questing.gear_procurement import standing_or_in_sight


def test_the_screen_is_held_on_and_given_back():
    states, moves, ticks = [], [], iter([False, False, True])
    stop = NS(wait=lambda seconds: next(ticks))
    stay_awake.keep_awake(stop, states.append, lambda: moves.append(1))
    assert states == [0x80000003, 0x80000000] and len(moves) == 2


def test_it_is_given_back_when_the_run_fails():
    states, begun = [], Event()

    def state(flags):
        states.append(flags)
        begun.set()
    with pytest.raises(RuntimeError):
        with stay_awake.screen_kept_on(calls=(state, lambda: None)):
            assert begun.wait(2.)
            raise RuntimeError('the run ended')
    assert states[-1] == stay_awake.ES_CONTINUOUS


@pytest.mark.skipif(not hasattr(ctypes, 'WinDLL'), reason='Windows calls')
def test_windows_accepts_the_request():
    state, still_here = stay_awake.windows_calls()
    assert state(stay_awake.ES_CONTINUOUS | stay_awake.ES_DISPLAY_REQUIRED)
    still_here()
    assert state(stay_awake.ES_CONTINUOUS)


def test_no_standing_around_for_a_walking_vendor():
    here = NS(map_id=0, position=Vec3(0, 0, 0))
    zixil = (NS(entry=3537, position=Vec3(300, 0, 0)), 'Zixil', ())
    smith = (NS(entry=99, position=Vec3(40, 0, 0)), 'Smith', ())
    db = NS(patrol=lambda entry, map_id, at: (at,) if entry == 3537 else ())
    said, seen = [], []
    driver = NS(awareness=NS(read=lambda state, at: seen))
    assert standing_or_in_sight([zixil, smith], NS(), here, driver=driver, db=db, log=said.append) == [smith]
    assert 'Zixil wait' in said[0]
    seen.append(NS(entry=3537, guid='0xF130000DD1000001', health=100, position=Vec3(15, 0, 0)))
    assert standing_or_in_sight([zixil, smith], NS(), here, driver=driver, db=db, log=said.append) == [zixil, smith]
