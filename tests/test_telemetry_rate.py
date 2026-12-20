"""The AddOn publishes every 0.05 s; the run log says what rate it actually sees."""
from types import SimpleNamespace as NS
from pathlib import Path


def test_rate_counts_new_frames_per_second():
    from wotlkbuddy.live.capture import telemetry_rate_line
    clock = [0.]
    def now():
        return clock[0]
    def sleep(dt):
        clock[0] += dt
    def capture():
        return NS(sequence=int(clock[0] / .05) % 256)      # a new frame every 0.05 s
    assert 'Telemetry rate: 20 frames a second' == telemetry_rate_line(capture, now=now, sleep=sleep)


def test_a_slow_rate_says_what_to_do_and_a_failure_never_stops_the_run():
    from wotlkbuddy.live.capture import telemetry_rate_line
    clock = [0.]
    def sleep(dt):
        clock[0] += dt
    slow = telemetry_rate_line(lambda: NS(sequence=int(clock[0] / .15) % 256),
                               now=lambda: clock[0], sleep=sleep)
    assert slow.startswith('Telemetry rate: 6 frames') and 'reinstall the AddOn' in slow
    def broken():
        raise RuntimeError('Telemetry marker not visible')
    assert 'not measured (Telemetry marker not visible)' in telemetry_rate_line(broken)


def test_the_addon_publishes_every_twentieth_of_a_second_at_most():
    lua = Path(__file__).resolve().parents[1] / 'addons/WotLKBuddyTelemetry/WotLKBuddyTelemetry.lua'
    text = lua.read_text(encoding='utf-8')
    assert 'local MIN_INTERVAL, MAX_INTERVAL, COST_SHARE = 0.05, 0.15, 10' in text
    assert 'if elapsedTime < 0.15 then return end' not in text
