"""Opt-in stationary mouse steering experiment. Run in a clear area."""
import argparse
from dataclasses import asdict
import json
from time import sleep

from wotlkbuddy.live.capture import capture_monitor
from wotlkbuddy.live.control import LiveControlError, WindowsKeyboard
from wotlkbuddy.live.mouse_steering import measure_mouse_yaw
from wotlkbuddy.live.world_mouse import WorldObjectMouse
from wotlkbuddy.live.world_position import verified_live_position


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--enable-input', action='store_true')
    parser.add_argument('--monitor', type=int, default=0)
    parser.add_argument('--pid', type=int)
    parser.add_argument('--pixels', type=int, default=12)
    args = parser.parse_args()
    if not args.enable_input:
        parser.error('Explicit --enable-input required')
    print('Stop movement in a clear area, close menus, and switch to WoW within 5 seconds.')
    sleep(5)
    keyboard = WindowsKeyboard()
    def guard():
        if keyboard.emergency_stop_requested() or not keyboard.wow_is_foreground():
            raise LiveControlError('Escape pressed or WoW lost foreground')
    guard()
    snapshot = capture_monitor(args.monitor)
    pid, _ = verified_live_position(snapshot, pid=args.pid)
    mouse = WorldObjectMouse(pid=pid)
    def sample():
        guard()
        snap = capture_monitor(args.monitor)
        _, pos = verified_live_position(snap, pid=pid)
        return snap, pos
    result = measure_mouse_yaw(args.pixels, sample=sample, drag=mouse.steer_relative, guard=guard)
    print(json.dumps(asdict(result), indent=2))


if __name__ == '__main__':
    main()
