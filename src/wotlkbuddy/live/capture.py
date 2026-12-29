"""Read WotLKBuddy telemetry from screen pixels, without accessing WoW memory.

WoW rescales UI textures: an addon cell of 2.4 units takes 3.2 physical pixels
in a window 1037 pixels high, so physical sampling pitch must be
calibrated from the on-screen marker instead of assumed to equal CELL.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from math import ceil, floor
from time import sleep as real_sleep
from typing import Callable

from wotlkbuddy.live.addon_memory import AddonMemory, NoFrame
from wotlkbuddy.live.lookout import LOOKOUT
from wotlkbuddy.live.quest_history import with_history
from wotlkbuddy.live.codec import (COLS, MAGIC, ROWS, ClientTelemetry,
                                   TelemetryError, decode_pixels, parse_payload)


LEAST_PITCH = 1.5       # physical pixels to a cell; the grid is drawn small to leave the screen to the game


@dataclass(frozen=True, slots=True)
class _Layout:
    x: float
    y: float
    pitch_x: float
    pitch_y: float


_last_layout: _Layout | None = None
_monitor_layout: tuple[tuple[int, ...], _Layout] | None = None


class TransientFrameUnavailable(TelemetryError):
    """Screen marker missing or mixed during bounded capture retries."""


class _ValidChecksumPayloadError(TelemetryError):
    """The RGB frame was intact, but its decoded records are invalid."""


def _bgra_pixel(buffer: bytes, width: int, height: int, x: int, y: int) -> tuple[int, int, int]:
    if not (0 <= x < width and 0 <= y < height):
        raise TelemetryError('Captured frame ends before telemetry grid')
    offset = 4 * (y * width + x)
    b, g, r = buffer[offset:offset + 3]
    return r, g, b


def _sample(buffer: bytes, width: int, height: int, layout: _Layout,
            col: int, row: int) -> tuple[int, int, int]:
    x = int(layout.x + (col + 0.5) * layout.pitch_x)
    y = int(layout.y + (row + 0.5) * layout.pitch_y)
    return _bgra_pixel(buffer, width, height, x, y)


@lru_cache(maxsize=1)
def _parse_verified(sequence: int, payload: bytes) -> ClientTelemetry:
    # Exact bytes, not the wrapping 8-bit sequence or 16-bit checksum alone.
    return parse_payload(payload, sequence)


def _decode(buffer: bytes, width: int, height: int, layout: _Layout) -> ClientTelemetry:
    def pixel(col: int, row: int) -> tuple[int, int, int]:
        return _sample(buffer, width, height, layout, col, row)
    sequence, payload = decode_pixels(pixel)
    try:
        return _parse_verified(sequence, payload)
    except TelemetryError as exc:
        # A valid checksum proves the layout decoded; do not misreport malformed
        # addon data as a screen-capture problem.
        raise _ValidChecksumPayloadError(
            f'Telemetry checksum valid but payload invalid: {exc}'
        ) from exc


def _origins(buffer: bytes, width: int, height: int):
    """Yield distinct marker upper-left corners and first-row tile pitch hints."""
    pattern = b'\xff\x00\xff'  # magenta in BGRA format
    seen: set[tuple[int, int]] = set()
    offset = 0
    while True:
        hit = buffer.find(pattern, offset)
        if hit < 0:
            return
        offset = hit + len(pattern)
        if hit % 4:
            continue
        pixel_number = hit // 4
        x, y = pixel_number % width, pixel_number // width
        if x > width - COLS * 2 or y > height - 2:
            continue
        # Keep only the upper-left pixel of each solid magenta marker tile.
        if x and _bgra_pixel(buffer, width, height, x - 1, y) == MAGIC[0]:
            continue
        if y and _bgra_pixel(buffer, width, height, x, y - 1) == MAGIC[0]:
            continue
        if (x, y) in seen:
            continue
        seen.add((x, y))

        # Calibrate with cyan and yellow: both occur immediately after magenta.
        # Searching for their left edges works with fractional tile sizes.
        cyan = yellow = None
        for xx in range(x + 1, min(x + 32, width)):
            rgb = _bgra_pixel(buffer, width, height, xx, y)
            if rgb == MAGIC[1] and cyan is None:
                cyan = xx
            if rgb == MAGIC[2] and yellow is None:
                yellow = xx
        if cyan is None or yellow is None or not (x < cyan < yellow):
            continue
        pitch = (yellow - x) / 2.0
        if LEAST_PITCH <= pitch <= 12:
            yield (x, y, pitch)


def find_origin(buffer: bytes, width: int, height: int) -> tuple[int, int]:
    """Locate the marker (without assuming its rendered tile width is 4 px)."""
    if width < COLS * 2 or height < 2 or len(buffer) != width * height * 4:
        raise TelemetryError('Invalid screenshot dimensions / pixel layout')
    for x, y, _pitch in _origins(buffer, width, height):
        return (x, y)
    raise TelemetryError('Telemetry marker not visible; keep the WoW window unobstructed')


def _pitches(estimate: float, increment: float, steps: int):
    """Try likely scales first, then progressively farther pitches."""
    rounded = round(estimate / increment) * increment
    yield rounded
    for step in range(1, steps + 1):
        low, high = rounded - step * increment, rounded + step * increment
        if low >= LEAST_PITCH:
            yield round(low, 5)
        if high <= 12:
            yield round(high, 5)


def decode_bgra_frame(buffer: bytes, width: int, height: int) -> ClientTelemetry:
    """Auto-calibrate fractional pixel pitch and validate data with checksum."""
    global _last_layout
    if len(buffer) != width * height * 4:
        raise TelemetryError('Invalid screenshot dimensions / pixel layout')
    if _last_layout is not None:
        try:
            return _decode(buffer, width, height, _last_layout)
        except _ValidChecksumPayloadError:
            raise
        except TelemetryError:
            _last_layout = None  # Changed game window scale/position or mixed frame.

    had_marker = False
    # A handful of origin candidates suffices; false positives fail checksum.
    for x, y, estimate in _origins(buffer, width, height):
        had_marker = True
        for x_shift in (0.0, -1.0, -0.5, 0.5):
            x_origin = x + x_shift
            for y_shift in (0.0, -1.0, -0.5, 0.5):
                y_origin = y + y_shift
                for px in _pitches(estimate, 0.05, 20):
                    if x_origin + COLS * px > width + 2:
                        continue
                    # First-row header and first payload cell are known. Reject
                    # most incorrect scales without sampling the whole payload.
                    row0 = _Layout(x_origin, y_origin, px, px)
                    try:
                        header = [_sample(buffer, width, height, row0, col, 0)
                                  for col in range(7)]
                    except TelemetryError:
                        continue
                    if tuple(header[:4]) != MAGIC or header[4][0] != 3:
                        continue
                    if header[6][0] not in (ord('P'), ord('E')) or header[6][1] != 9:
                        continue
                    size = header[4][1] + 256 * header[4][2]
                    if not 1 <= size <= (COLS * ROWS - 6) * 3:
                        continue
                    used_rows = (6 + (size + 2) // 3 + COLS - 1) // COLS
                    for py in _pitches(estimate, 0.05, 20):
                        if y_origin + used_rows * py > height + 2:
                            continue
                        layout = _Layout(x_origin, y_origin, px, py)
                        try:
                            result = _decode(buffer, width, height, layout)
                            _last_layout = layout
                            return result
                        except _ValidChecksumPayloadError:
                            raise
                        except TelemetryError:
                            continue
    if not had_marker:
        raise TelemetryError('Telemetry marker not visible; keep WoW unobstructed')
    raise TelemetryError('Telemetry marker found but no valid checksum; '
                         'check for mixed frames, UI effects, or a changed addon')


def _monitor_key(index, monitor):
    fields=('left','top','width','height')
    if not all(type(monitor.get(k)) is int for k in fields):
        return None
    return (index, *(monitor[k] for k in fields))


_memory = AddonMemory()


def from_memory():
    """The addon's frame out of the game's memory; None while there is none to be had there.

    Live 20261229-122628: the operator turns his monitor off, and the picture of the screen stood
    still for hours while the game went on. Once this has worked the picture is not looked at again.
    """
    try:
        frame = _memory.frame()
    except NoFrame as exc:
        if _memory.worked:
            raise TransientFrameUnavailable(f'The addon reports nothing: {exc}') from exc
        return None
    try:
        return _parse_verified(*frame)
    except TelemetryError as exc:
        raise _ValidChecksumPayloadError(f'Telemetry checksum valid but payload invalid: {exc}') from exc


_window = None          # reads the game's window instead of the screen, when the screen stands still


def read_the_window(log, *, pictures=None, sleep=real_sleep):
    """Read the game's own window from now on. True when the grid changes there."""
    global _window
    if pictures is None:
        from wotlkbuddy.live.window_picture import pictures
    try:
        ways = pictures()
    except (OSError, AttributeError) as exc:
        log(f'The game window cannot be read: {exc}')
        return False
    for name, picture in ways:
        try:
            first = decode_bgra_frame(*picture()).sequence
            sleep(.7)
            moving = decode_bgra_frame(*picture()).sequence != first
        except (TelemetryError, OSError) as exc:
            log(f'The game window ({name}): {exc}')
            continue
        if moving:
            _window = picture
            log(f'Reading the game window itself ({name}); the monitor may stay off')
            return True
        log(f'The game window ({name}) stands still too')
    return False


def look_at(screen, region):
    """The frame in this part of the screen, or in the game's window while that is what he reads."""
    state = from_memory()
    if state is not None:
        return state
    if _window is not None:
        return decode_bgra_frame(*_window())
    frame = screen.grab(region)
    return decode_bgra_frame(frame.raw, frame.width, frame.height)


def _grab_verified(screen, monitor, key):
    """Grab the calibrated RGB grid only, falling back to a full new capture."""
    global _monitor_layout
    if _window is not None:
        return decode_bgra_frame(*_window())
    if key is not None and _monitor_layout is not None and _monitor_layout[0]==key:
        layout=_monitor_layout[1]
        left=max(0,floor(layout.x))
        top=max(0,floor(layout.y))
        right=min(monitor['width'],ceil(layout.x+COLS*layout.pitch_x))
        bottom=min(monitor['height'],ceil(layout.y+ROWS*layout.pitch_y))
        if right>left and bottom>top:
            region=dict(left=monitor['left']+left,top=monitor['top']+top,
                        width=right-left,height=bottom-top)
            relative=_Layout(layout.x-left,layout.y-top,layout.pitch_x,layout.pitch_y)
            frame=screen.grab(region)
            try:
                return _decode(frame.raw,frame.width,frame.height,relative)
            except _ValidChecksumPayloadError:
                raise
            except TelemetryError:
                # Layout changed or a mixed frame: never return cached telemetry.
                _monitor_layout=None
    frame=screen.grab(monitor)
    result=decode_bgra_frame(frame.raw,frame.width,frame.height)
    _monitor_layout=(key,_last_layout) if key is not None and _last_layout is not None else None
    return result


def capture_monitor(monitor_index: int = 0, *,
                    sleep: Callable[[float], None] = real_sleep) -> ClientTelemetry:
    """Read a fresh checksum-valid frame, tolerating transient render faults.

    Missing markers or mixed-frame checksums permit two fresh grabs only, and a
    checksum-valid but unreadable payload permits PAYLOAD_REDRAW_GRABS. Every
    attempt takes a new screenshot: stale telemetry is never reused.
    """
    try:
        import mss
    except ImportError as exc:
        raise RuntimeError('Install screenshot capture: pip install -e ".[live]"') from exc

    def grab():
        for attempt in range(1, PAYLOAD_REDRAW_GRABS + 1):
            try:
                return with_history(_capture_once(mss, monitor_index, sleep))
            except _ValidChecksumPayloadError:
                if attempt >= PAYLOAD_REDRAW_GRABS:
                    raise
                # A valid checksum over an unreadable payload is the grid caught
                # mid-redraw, not a bad layout. Live Arlan 20261217-024803 ended
                # 21s after a Hearthstone loading screen because one frame
                # carried a duplicated death-state row and an eight-field bag
                # row -- neither row this AddOn can build. A payload that stays
                # broken across grabs is a real AddOn fault and still raises.
                sleep(.15)

    state = capture_through_outage(grab, sleep=sleep)
    LOOKOUT.note(state, grab)
    return state


def screen_digest(monitor_index: int = 0):
    """Fingerprint the whole screen, independent of the telemetry grid.

    A stalled frame needs to say which fault it is: identical bytes across two
    reports mean the capture never saw a new picture (display asleep, locked,
    or a stale composited frame), while changing bytes mean the game is drawing
    and only the AddOn stopped painting. Never raises -- a diagnostic must not
    end a run.
    """
    from hashlib import sha1
    try:
        import mss
        with mss.mss() as screen:
            if not 0 <= monitor_index < len(screen.monitors):
                return None
            return sha1(screen.grab(screen.monitors[monitor_index]).raw).hexdigest()[:12]
    except Exception:
        return None


# Fresh grabs allowed for a checksum-valid payload that cannot be read. Three is
# enough to cross one redraw and short enough that a genuine AddOn fault is
# still reported as an error rather than hidden.
PAYLOAD_REDRAW_GRABS=3

CAPTURE_OUTAGE_SECONDS = 180.


def capture_through_outage(grab, *, sleep=real_sleep, now=None, log=None, release=None, restore=None):
    """Wait out a Windows screen-capture outage instead of crashing the run.

    BitBlt fails while the screen is locked, the display is asleep or a secure
    desktop (UAC, Ctrl-Alt-Del) is up. A live run crashed that way 33 minutes
    in. Keys held for movement are released while blind and restored after.
    """
    from time import monotonic
    from wotlkbuddy.live.control import LiveControlError
    now = now or monotonic
    if log is None:
        from wotlkbuddy.live.console_log import log_console as log
    try:
        return grab()
    except Exception as exc:  # mss.exception.ScreenShotError, without importing mss here
        if type(exc).__name__ != 'ScreenShotError':
            raise
        first = exc
    if release is None:
        release, restore = _held_key_controls()
    log(f'Screen capture unavailable ({first}); the screen may be locked or asleep. '
        f'Keys released; waiting up to {CAPTURE_OUTAGE_SECONDS:.0f}s')
    release()
    deadline = now() + CAPTURE_OUTAGE_SECONDS
    while now() < deadline:
        sleep(2.)
        try:
            result = grab()
        except Exception as exc:
            if type(exc).__name__ != 'ScreenShotError':
                raise
            continue
        log('Screen capture restored; resuming')
        restore()
        return result
    raise LiveControlError('Screen capture unavailable for 3 minutes: keep the display awake and '
                           'the screen unlocked while the bot runs') from first


def _held_key_controls():
    try:
        from wotlkbuddy.live.control import WindowsKeyboard
        keyboard = WindowsKeyboard()
    except (OSError, ImportError, AttributeError):
        return (lambda: None), (lambda: None)

    def quietly(action):
        def run():
            try:
                action()
            except Exception:  # SendInput itself can fail on a locked desktop
                pass
        return run
    return quietly(keyboard._release_held), quietly(keyboard._restore_held)


def _capture_once(mss, monitor_index, sleep):
    global _window
    from wotlkbuddy.live.bag_memory import remember_bags
    state = from_memory()
    if state is not None:
        return remember_bags(state)
    with mss.mss() as screen:
        if not 0 <= monitor_index < len(screen.monitors):
            raise ValueError(f'Invalid monitor index {monitor_index}; available 0..{len(screen.monitors) - 1}')
        monitor=screen.monitors[monitor_index]
        key=_monitor_key(monitor_index,monitor)
        for attempt in range(3):
            try:
                return remember_bags(_grab_verified(screen,monitor,key))
            except TelemetryError as exc:
                missing=str(exc)=='Telemetry marker not visible; keep WoW unobstructed'
                mixed=str(exc).startswith('Telemetry marker found but no valid checksum;')
                if isinstance(exc,_ValidChecksumPayloadError) or not (missing or mixed):
                    raise
                if attempt == 2:
                    _window = None          # the screen again; it is looked at anew when that stands still
                    raise TransientFrameUnavailable(
                        'Telemetry marker not visible or checksum invalid in 3 consecutive frames; '
                        'keep WoW unobstructed and /wbt show') from exc
                sleep(0.12)
    raise AssertionError('Unreachable screenshot retry state')


def telemetry_rate(capture, *, seconds=1.0, now=None, sleep=real_sleep):
    """New telemetry frames per second, measured by reading for `seconds`."""
    from time import monotonic
    now = now or monotonic
    first = capture()
    started, last, frames = now(), first.sequence, 0
    while now() - started < seconds:
        sleep(.01)
        sequence = capture().sequence
        if sequence != last:
            frames, last = frames + 1, sequence
    return frames / max(1e-6, now() - started)


def telemetry_rate_line(capture, **kwargs):
    """One log line: how often the AddOn publishes (0.05 s target, 0.15 s on a slow game)."""
    try:
        rate = telemetry_rate(capture, **kwargs)
    except Exception as exc:  # a measurement only; never stop the run for it
        return f'Telemetry rate: not measured ({exc})'
    note = ('' if rate >= 12 else
            '; slower than the 20 the AddOn aims for: reinstall the AddOn and /reload, '
            'or the game is busy and the AddOn stretched its interval')
    return f'Telemetry rate: {rate:.0f} frames a second{note}'


def capture_once(monitor_index: int = 0) -> ClientTelemetry:
    """One screenshot read, without waiting out a screen outage (for measuring)."""
    import mss
    return _capture_once(mss, monitor_index, real_sleep)
