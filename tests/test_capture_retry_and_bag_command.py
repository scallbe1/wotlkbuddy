"""One frame without the marker is read again; a bag command is checked before a key is pressed."""
from types import SimpleNamespace
from unittest.mock import patch
import sys

import pytest

from wotlkbuddy.questing.interaction import KeyboardQuestInput
from wotlkbuddy.live.capture import capture_monitor
from wotlkbuddy.live.codec import TelemetryError


def driver():
    d=KeyboardQuestInput.__new__(KeyboardQuestInput)
    keys=[]
    d._tap=lambda key, shifted=False, **kwargs: keys.append((key,shifted))
    return d,keys


MISSING='Telemetry marker not visible; keep WoW unobstructed'


class FakeScreen:
    monitors=[{'left':0,'top':0,'width':1,'height':1}]
    def __init__(self):
        self.calls=0
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def grab(self,monitor):
        self.calls+=1
        return SimpleNamespace(raw=b'\x00\x00\x00\xff',width=1,height=1)


def test_one_missing_marker_is_retried_with_fresh_screenshot():
    fake=FakeScreen()
    result=object()
    delays=[]
    with patch.dict(sys.modules,{'mss':SimpleNamespace(mss=lambda:fake)}), \
         patch('wotlkbuddy.live.capture.decode_bgra_frame',
               side_effect=[TelemetryError(MISSING),result]) as decode:
        assert capture_monitor(sleep=delays.append) is result
    assert decode.call_count==2
    assert fake.calls==2
    assert delays==[.12]


def test_persistent_marker_dropout_fails_without_stale_telemetry():
    fake=FakeScreen()
    with patch.dict(sys.modules,{'mss':SimpleNamespace(mss=lambda:fake)}), \
         patch('wotlkbuddy.live.capture.decode_bgra_frame',
               side_effect=TelemetryError(MISSING)):
        with pytest.raises(TelemetryError,match='3 consecutive frames'):
            capture_monitor(sleep=lambda _:None)
    assert fake.calls in (3,4)        # the first time in a run one more, for the log


def test_real_corrupt_checksum_is_never_silently_retried():
    fake=FakeScreen()
    with patch.dict(sys.modules,{'mss':SimpleNamespace(mss=lambda:fake)}), \
         patch('wotlkbuddy.live.capture.decode_bgra_frame',
               side_effect=TelemetryError('Telemetry marker found but no valid checksum')):
        with pytest.raises(TelemetryError,match='checksum'):
            capture_monitor(sleep=lambda _:None)
    assert fake.calls==1


def test_bounded_bag_command():
    d,keys=driver()
    d.chat('/wbtbag 0 5 5571 1 0')
    for invalid in ('/wbtbag 0 5 5571 5 0','/wbtbag 0 37 5571 1 0',
                    '/wbtcoords 2157 657 35 555','/wbtbag 0 5 5571 1 0;print(1)'):
        with pytest.raises(ValueError):
            d.chat(invalid)
