"""A frozen telemetry frame is a channel fault, not a failed quest step.

Live 20261214-202406: the painted frame stopped advancing for eight minutes
while Tras stood 141 yards from the camp. Every caller raised an interruption,
the session restarted the cycle, and the first new-frame read stalled again --
60 times, 59 of the run's 80 cycles, zero yards travelled.
"""
from types import SimpleNamespace

import pytest

from wotlkbuddy.live.frame_stall import FrameStall, TelemetryStalled, await_frame, hold_for_frame
from wotlkbuddy.questing.hunt_telemetry import HuntTelemetry


def frame(sequence):
    return SimpleNamespace(sequence=sequence, truncated=False,
                           player=SimpleNamespace(guid='PLAYER', dead=False),
                           resources=1, combat_target=1, mage_buffs=1)


class Watch:
    """A fake clock, a readable log, and the real frame tracker under test."""

    def __init__(self, *, screen=None):
        self.t = 0.
        self.lines = []
        self.tracker = FrameStall(now=self.now, log=self.lines.append, screen=screen)

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


class Stream:
    """The AddOn repaints from `resume_at` onward and paints nothing before."""

    def __init__(self, watch, *, resume_at=None, frozen_sequence=1):
        self.watch = watch
        self.resume_at = resume_at
        self.frozen_sequence = frozen_sequence
        self.grabs = 0

    def __call__(self):
        self.grabs += 1
        if self.resume_at is not None and self.watch.t >= self.resume_at:
            return frame(self.frozen_sequence + int(self.watch.t * 4))
        return frame(self.frozen_sequence)


def test_a_frame_that_arrives_is_not_reported_as_a_fault():
    watch = Watch()
    got = await_frame(capture=Stream(watch, resume_at=0.2), sequence=1,
                      guard=lambda _state: None, tracker=watch.tracker,
                      message='stalled', sleep=watch.sleep)
    assert got.sequence != 1
    assert watch.tracker.frozen_for() == 0.
    assert watch.lines == []


def test_a_stutter_past_the_old_deadline_no_longer_loses_the_cycle():
    # The old callers gave up after ~0.95s, which is how a half-second stutter
    # came to cost a whole quest cycle and a navigation restart.
    watch = Watch()
    got = await_frame(capture=Stream(watch, resume_at=1.4), sequence=1,
                      guard=lambda _state: None, tracker=watch.tracker,
                      message='stalled', sleep=watch.sleep)
    assert got.sequence != 1
    assert watch.t < 2.
    assert watch.lines == []


def test_a_frozen_frame_raises_the_channel_fault_with_its_length():
    watch = Watch()
    with pytest.raises(TelemetryStalled) as fault:
        await_frame(capture=Stream(watch), sequence=1, guard=lambda _state: None,
                    tracker=watch.tracker, message='Telemetry stream stalled',
                    sleep=watch.sleep)
    assert 'frame unchanged for 3.0s' in str(fault.value)
    assert 2.9 <= fault.value.frozen_for <= 3.2
    assert 'Telemetry frame unchanged for' in watch.lines[-1]


def test_the_hunt_call_site_raises_the_channel_fault():
    # The session only waits in place for faults it can name; a plain
    # interruption from this site would restart the cycle again instead.
    watch = Watch()
    driver = SimpleNamespace(emergency_stop_requested=lambda: False,
                             wow_is_foreground=lambda: True)
    state = HuntTelemetry(capture=Stream(watch), driver=driver, guid='PLAYER',
                          quest_id=516, started=0., max_seconds=600.,
                          now=watch.now, sleep=watch.sleep, log=lambda _m: None,
                          tracker=watch.tracker)
    with pytest.raises(TelemetryStalled):
        state.fresh(frame(1), 0.)


def test_one_report_names_the_freeze_and_who_is_at_fault():
    watch = Watch(screen=lambda: 'abc123')
    watch.tracker.note(1)
    watch.tracker.report('waiting in place')
    watch.sleep(31.)
    watch.tracker.report('waiting in place')
    assert len(watch.lines) == 2
    assert 'unchanged for 0.0s' in watch.lines[0]
    assert 'comparing screen fingerprint' in watch.lines[0]
    assert 'unchanged for 31.0s' in watch.lines[1]
    assert 'whole screen identical, so display or capture is frozen' in watch.lines[1]


def test_changing_pixels_put_the_fault_on_the_addon():
    painted = ['a', 'c']
    watch = Watch(screen=lambda: painted[0])
    watch.tracker.note(1)
    watch.tracker.report('waiting')
    painted[0] = 'c'
    watch.sleep(31.)
    watch.tracker.report('waiting')
    assert 'the AddOn frame is not repainting' in watch.lines[-1]


def test_the_run_waits_in_place_and_resumes_when_the_screen_returns():
    watch = Watch()
    watch.tracker.note(1)
    held = hold_for_frame(capture=Stream(watch, resume_at=6.), tracker=watch.tracker,
                          sleep=watch.sleep, limit=30.)
    assert held is True
    assert watch.t == pytest.approx(6.)
    assert 'Telemetry resumed after 6.0s' in watch.lines[-1]


def test_a_screen_that_never_returns_stops_the_run_instead_of_another_cycle():
    from wotlkbuddy.questing.session_supervisor import SessionTelemetryFrozen
    watch = Watch()
    watch.tracker.note(1)
    with pytest.raises(SessionTelemetryFrozen) as stop:
        hold_for_frame(capture=Stream(watch), tracker=watch.tracker,
                       sleep=watch.sleep, limit=20.)
    assert 'run stopped instead of restarting quest cycles' in str(stop.value)
    assert watch.t == pytest.approx(20.)


def test_a_long_freeze_reports_on_the_schedule_not_once_per_poll():
    watch = Watch()
    stream = Stream(watch)
    watch.tracker.note(1)
    with pytest.raises(Exception):
        hold_for_frame(capture=stream, tracker=watch.tracker,
                       sleep=watch.sleep, limit=100.)
    reported = [line for line in watch.lines if 'unchanged for' in line]
    assert 2 <= len(reported) <= 5
    assert stream.grabs > 40


def test_a_dead_grid_is_reloaded_once_and_a_live_one_never(monkeypatch):
    """Live 20261229-122628: the same frame for an hour and a half after a teleport, and 41 tries in vain."""
    from wotlkbuddy.live import frame_stall
    monkeypatch.setattr(frame_stall, '_reloaded', [None])
    watch, reloads, pictures = Watch(), [], iter(range(99))
    screen = Stream(watch)

    def reload():
        reloads.append(watch.t)
        screen.resume_at = watch.t
        return frame(screen.frozen_sequence)

    def look(front=True):
        return frame_stall.revive_addon(capture=screen, reload=reload, front=lambda: front, log=watch.lines.append,
                                        screen=lambda: next(pictures), now=watch.now, sleep=watch.sleep)
    assert not look(front=False) and not reloads
    assert look() and len(reloads) == 1 and watch.lines[-1] == 'The addon reports again'
    assert not look() and len(reloads) == 1
    screen.resume_at = None                     # dead again at once: not reloaded over and over
    assert not look()
    watch.t += frame_stall.RELOAD_AGAIN
    assert look() and len(reloads) == 2


@pytest.mark.parametrize('readable', (True, False))
def test_with_the_monitor_off_he_reads_the_game_window(monkeypatch, readable):
    """Live 20261229-140149: the whole screen stood still, and reloading the addon changed nothing."""
    from wotlkbuddy.live import frame_stall
    monkeypatch.setattr(frame_stall, '_reloaded', [None])
    watch, asked = Watch(), []
    look = lambda: frame_stall.revive_addon(
        capture=Stream(watch), reload=lambda: asked.append('reload'), front=lambda: True, log=watch.lines.append,
        screen=lambda: 'same', window=lambda: asked.append('window') or readable, now=watch.now, sleep=watch.sleep)
    assert look() is readable and asked == ['window']
    assert look() is readable and len(asked) == (2 if readable else 1)


def test_a_game_that_stopped_drawing_is_put_away_and_back(monkeypatch):
    """Live 20261229-141020: its own window stood still as well, though it answered to keys."""
    from wotlkbuddy.live import frame_stall
    monkeypatch.setattr(frame_stall, '_reloaded', [None])
    watch = Watch()
    screen = Stream(watch)
    assert frame_stall.revive_addon(capture=screen, reload=None, front=lambda: True, log=watch.lines.append,
                                    screen=lambda: 'same', window=lambda: pytest.fail('not needed'),
                                    redraw=lambda: setattr(screen, 'resume_at', 0.), now=watch.now, sleep=watch.sleep)
    assert watch.lines[-1] == 'WoW draws again'


def test_the_window_is_read_only_while_its_grid_changes(monkeypatch):
    from wotlkbuddy.live import capture
    monkeypatch.setattr(capture, '_window', None)
    frames = {'black': iter(()), 'dead': iter([5, 5]), 'live': iter([5, 6, 7])}

    def decode(name, width, height):
        number = next(frames[name], None)
        if number is None:
            raise capture.TelemetryError('Telemetry marker not visible')
        return frame(number)
    monkeypatch.setattr(capture, 'decode_bgra_frame', decode)
    ways = lambda *names: lambda: [(n, lambda n=n: (n, 1, 1)) for n in names]
    said = []
    assert not capture.read_the_window(said.append, pictures=ways('black', 'dead'), sleep=lambda _: None)
    assert capture._window is None and len(said) == 2
    assert capture.read_the_window(said.append, pictures=ways('black', 'live'), sleep=lambda _: None)
    assert capture.look_at(None, None).sequence == 7
