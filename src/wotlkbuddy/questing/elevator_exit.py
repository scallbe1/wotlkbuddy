"""Ride the lift a quest route needs instead of refusing the route.

Live 20261218-173651: after handing in The Prodigal Lich Returns at the
bottom of the Undercity, every trip back to Captain Melrache stopped with
'Route requires unverified vertical transport at leg 64'. The delivery walk
had ridden elevator 20655 down minutes earlier; the quest-objective walk
never used it. Any objective route that stops at a known lift now rides it
and the next cycle replans from the landing.
"""
from contextlib import contextmanager
import re

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError

_EDGE = re.compile(r'vertical transport at leg \d+: \(([-\d.]+),([-\d.]+),([-\d.]+)\) -> '
                   r'\(([-\d.]+),([-\d.]+),([-\d.]+)\)')


def transport_destination(exc):
    """The far end of the lift leg named in a refusal, or None."""
    match = _EDGE.search(str(exc))
    if match is None:
        return None
    x, y, z = (float(v) for v in match.groups()[3:])
    return Vec3(x, y, z)


@contextmanager
def ride_out_transport(*, location, cap, driver, nav, pid, report, log):
    try:
        yield
    except LiveControlError as exc:
        landing = transport_destination(exc)
        if landing is None or nav is None or not pid:
            raise
        state, where = location()
        if state.player.in_combat or state.player.dead:
            raise
        from wotlkbuddy.questing.capture_session import ride_on_the_way
        try:
            raw = nav.find_path(where.map_id, where.position, landing)
        except (OSError, RuntimeError, ValueError, TimeoutError):
            raise exc
        if not ride_on_the_way(raw, where, landing, sample=location, cap=cap, driver=driver,
                               nav=nav, pid=pid, log=log):
            log('Quest route needs a lift that is not in the known elevator table; '
                'not riding an unverified platform')
            raise
        report['elevator_ride'] = {'landing': [round(landing.x, 1), round(landing.y, 1),
                                               round(landing.z, 1)]}
        log('Quest route: elevator ridden; replanning the objective from the landing')
