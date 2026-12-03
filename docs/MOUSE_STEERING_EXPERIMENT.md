# Mouse steering experiment

On a stationary character in a clear area, with menus closed and no target under the center cursor, run `py -3.12 tools/inspect_mouse_steering.py --enable-input`. Switch to WoW within five seconds. The experiment measures signed character yaw for a single 12-pixel horizontal right-drag. Repeat with `--pixels -12` to check direction and sensitivity. It never issues forward input. A camera-only response, translation, combat or identity change fails closed. Continuous keyboard steering remains the default; mouse steering is not yet enabled for autonomous travel.
