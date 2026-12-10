"""A locked or sleeping screen makes Windows refuse the capture (BitBlt).
The run waits for it instead of crashing, with movement keys released."""
import pytest

from wotlkbuddy.live.capture import CAPTURE_OUTAGE_SECONDS, capture_through_outage
from wotlkbuddy.live.control import LiveControlError


class ScreenShotError(Exception):
    pass


def _clock():
    t = [0.]
    return (lambda: t[0]), (lambda s: t.__setitem__(0, t[0] + s))


def test_a_brief_lock_is_waited_out_with_keys_released_then_restored():
    now, sleep = _clock()
    calls, events = [0], []

    def grab():
        calls[0] += 1
        if calls[0] <= 5:
            raise ScreenShotError('Windows graphics function failed (no error provided): BitBlt')
        return 'frame'
    out = capture_through_outage(grab, sleep=sleep, now=now, log=events.append,
                                 release=lambda: events.append('release'), restore=lambda: events.append('restore'))
    assert out == 'frame'
    assert events.index('release') < events.index('restore')
    assert any('restored' in str(e) for e in events)


def test_a_long_outage_stops_cleanly_with_a_plain_reason():
    now, sleep = _clock()

    def grab():
        raise ScreenShotError('BitBlt')
    with pytest.raises(LiveControlError, match='keep the display awake'):
        capture_through_outage(grab, sleep=sleep, now=now, log=lambda m: None,
                               release=lambda: None, restore=lambda: None)
    assert now() >= CAPTURE_OUTAGE_SECONDS


def test_other_errors_are_not_swallowed():
    with pytest.raises(ValueError):
        capture_through_outage(lambda: (_ for _ in ()).throw(ValueError('bad monitor')), log=lambda m: None,
                               release=lambda: None, restore=lambda: None)
