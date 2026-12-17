"""Ensure checksum-valid Lua record failures are reported accurately."""

import pytest

from wotlkbuddy.live.capture import decode_bgra_frame
from wotlkbuddy.live.codec import CELL, COLS, ROWS, TelemetryError, encode_pixels


def _screenshot(payload: bytes) -> tuple[bytes, int, int]:
    """Render the protocol tiles into an unscaled BGRA screenshot."""
    width, height = COLS * CELL, ROWS * CELL
    buffer = bytearray(width * height * 4)
    for index, (r, g, b) in enumerate(encode_pixels(payload)):
        col, row = index % COLS, index // COLS
        for yy in range(row * CELL, (row + 1) * CELL):
            for xx in range(col * CELL, (col + 1) * CELL):
                at = 4 * (yy * width + xx)
                buffer[at:at + 4] = bytes((b, g, r, 255))
    return bytes(buffer), width, height


PLAYER = (
    b'P\tAarr\t0x000000000000025F\t1\t100\t100\t0\t0\t'
    b'0.50000\t0.50000\t0\t1\tTirisfal Glades\t\t\n'
)


def test_valid_telemetry_screenshot_decodes() -> None:
    frame, width, height = _screenshot(PLAYER)
    decoded = decode_bgra_frame(frame, width, height)
    assert decoded.player.name == 'Aarr'


def test_malformed_completion_is_not_misreported_as_bad_checksum() -> None:
    frame, width, height = _screenshot(PLAYER + b'C\t363\tnil\n')
    with pytest.raises(TelemetryError, match='checksum valid but payload invalid: Malformed completed-quest status'):
        decode_bgra_frame(frame, width, height)


def test_capture_retries_mixed_frame_and_a_grid_caught_mid_redraw(monkeypatch):
    from types import SimpleNamespace as NS
    from wotlkbuddy.live import capture
    from unittest.mock import MagicMock,Mock
    import sys
    screen=MagicMock()
    screen.monitors=[{}]
    screen.grab.return_value=NS(raw=b'',width=1,height=1)
    ctx=MagicMock()
    ctx.__enter__.return_value=screen
    monkeypatch.setitem(sys.modules,'mss',NS(mss=lambda:ctx))
    good=object()
    decoder=Mock(side_effect=[TelemetryError('Telemetry marker found but no valid checksum; check for mixed frames'),good])
    monkeypatch.setattr(capture,'decode_bgra_frame',decoder)
    assert capture.capture_monitor(sleep=lambda _:None) is good
    assert screen.grab.call_count==2
    # A valid checksum over an unreadable payload is the grid caught mid-redraw,
    # so it gets fresh screenshots too -- each one is a new grab, never cached
    # telemetry -- and a payload that stays broken is still reported.
    screen.grab.reset_mock()
    decoder.side_effect=capture._ValidChecksumPayloadError('bad record')
    with pytest.raises(TelemetryError,match='bad record'):
        capture.capture_monitor(sleep=lambda _:None)
    assert screen.grab.call_count==capture.PAYLOAD_REDRAW_GRABS


def test_a_grid_caught_mid_redraw_is_read_on_the_next_grab(monkeypatch):
    """Live Arlan 20261217-024803: one frame after the Hearthstone loading
    screen carried a duplicated death-state row, and the run ended 21s in."""
    from types import SimpleNamespace as NS
    from wotlkbuddy.live import capture
    from unittest.mock import MagicMock,Mock
    import sys
    screen=MagicMock()
    screen.monitors=[{}]
    screen.grab.return_value=NS(raw=b'',width=1,height=1)
    ctx=MagicMock()
    ctx.__enter__.return_value=screen
    monkeypatch.setitem(sys.modules,'mss',NS(mss=lambda:ctx))
    good=object()
    decoder=Mock(side_effect=[
        capture._ValidChecksumPayloadError(
            'Telemetry checksum valid but payload invalid: Malformed or duplicate death state'),
        good])
    monkeypatch.setattr(capture,'decode_bgra_frame',decoder)
    assert capture.capture_monitor(sleep=lambda _:None) is good
    assert screen.grab.call_count==2


def test_verified_frame_decode_reuse_never_aliases_sequence_collision(monkeypatch):
    from wotlkbuddy.live import capture
    from unittest.mock import Mock
    capture._parse_verified.cache_clear()
    parse=Mock(wraps=capture.parse_payload)
    monkeypatch.setattr(capture,'parse_payload',parse)
    try:
        a,w,h=_screenshot(PLAYER)
        b,_,_=_screenshot(PLAYER.replace(b'Aarr',b'Tras'))
        first=capture.decode_bgra_frame(a,w,h)
        assert capture.decode_bgra_frame(a,w,h) is first
        assert parse.call_count==1
        assert capture.decode_bgra_frame(b,w,h).player.name=='Tras'
        assert parse.call_count==2
    finally:
        capture._parse_verified.cache_clear()


def test_capture_crops_calibrated_grid_and_recalibrates_when_moved(monkeypatch):
    from wotlkbuddy.live import capture
    from types import SimpleNamespace as NS
    import sys
    tile,tw,th=_screenshot(PLAYER)
    width,height=320,200
    monitor=dict(left=-320,top=0,width=width,height=height)
    calls=[]
    origin=[(8,8)]
    class Screen:
        monitors=[monitor]
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def grab(self,region):
            calls.append(dict(region))
            x,y=origin[0]
            full=bytearray(width*height*4)
            for row in range(th):
                at=4*((y+row)*width+x)
                full[at:at+tw*4]=tile[row*tw*4:(row+1)*tw*4]
            rw,rh=region['width'],region['height']
            rx,ry=region['left']-monitor['left'],region['top']
            raw=b''.join(full[4*((ry+i)*width+rx):4*((ry+i)*width+rx+rw)] for i in range(rh))
            return NS(raw=raw,width=rw,height=rh)
    monkeypatch.setitem(sys.modules,'mss',NS(mss=Screen))
    monkeypatch.setattr(capture,'_last_layout',None)
    monkeypatch.setattr(capture,'_monitor_layout',None)
    assert capture.capture_monitor().player.name=='Aarr'
    assert calls[-1]==monitor
    assert capture.capture_monitor().player.name=='Aarr'
    assert calls[-1]['width']<width and calls[-1]['height']<height
    origin[0]=(30,30)
    assert capture.capture_monitor().player.name=='Aarr'
    assert calls[-1]==monitor
