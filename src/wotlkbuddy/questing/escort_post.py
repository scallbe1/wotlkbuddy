"""Where to stand while he guards somebody who stays where he is.

Live 20261228-221810, Gerenzo's Orders: Piznik stands in the end of a mine tunnel, and eight
times two of the Windshear appear seven yards from him, between him and the way out. The mage
stood beside him, so all of them were on both at once, with rock on three sides. The credit
needs him within 40 yards. From twenty yards off with a clear line he shoots them one by one,
and each has to run to him.

The places they appear at are in the realm's scripts: escort_ambushes.tsv, made by
tools/extract_escort_routes.py.
"""
from functools import lru_cache
from math import cos, pi, sin
from pathlib import Path

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError

TABLE = Path(__file__).with_name('escort_ambushes.tsv')
FROM_THEM = (16., 26.)      # yards from every place they appear at
FROM_HIM = 28.              # Frostbolt still reaches who stands beside him
BEHIND = 25.                # they appear farther than this from him: he has time to shoot from his side
STRAIGHT = 1.12             # the way there is this much longer than the line at most: nothing between
TIRED = .60                 # of his mana or health: he drinks and eats until the next ones come


@lru_cache(maxsize=1)
def ambushes():
    """{escort entry: places}"""
    found = {}
    for line in TABLE.read_text('utf-8').splitlines():
        if line and not line.startswith('#'):
            entry, _, x, y, z = line.split('\t')
            found.setdefault(int(entry), []).append(Vec3(float(x), float(y), float(z)))
    return found


def length(path):
    return sum(a.distance_to(b) for a, b in zip(path, path[1:]))


def shooting_place(npc, places, find_path, hidden):
    """The place on the ground farthest from where they appear, in range and in plain sight; None without one."""
    if not places or min(p.distance_to(npc) for p in places) > BEHIND:
        return None
    best = None
    for radius in (28., 25., 22., 19.):
        for k in range(24):
            goal = Vec3(npc.x+radius*cos(k*pi/12), npc.y+radius*sin(k*pi/12), npc.z)
            way = find_path(npc, goal)
            if not way or len(way) < 2 or length(way) > 1.5*FROM_HIM:
                continue
            spot = way[-1]
            gaps = [spot.distance_to(p) for p in places]
            if (spot.distance_to(npc) > FROM_HIM or min(gaps) < FROM_THEM[0] or max(gaps) > FROM_THEM[1]
                    or best is not None and min(gaps) <= best[0]
                    or any(hidden(spot, p) or length(find_path(spot, p) or ()) > STRAIGHT*spot.distance_to(p)+1.
                           or not find_path(spot, p) for p in (*places, npc))):
                continue
            best = min(gaps), spot
    return best and best[1]


_places = {}        # escort entry -> the place to shoot from, or None


def find_post(entry, nav, map_id, log):
    """Look for the place once, before the quest is taken: the first of them come five seconds after that."""
    if entry in _places or entry not in ambushes():
        return
    from wotlkbuddy.questing.escort import load_routes
    from wotlkbuddy.questing.sight import no_shot
    npc = load_routes()[entry][0]
    try:
        spot = shooting_place(npc, ambushes()[entry], lambda a, b: nav.find_path(map_id, a, b),
                              lambda a, b: no_shot(map_id, a, b))
    except (OSError, ValueError, RuntimeError, TimeoutError):
        return
    _places[entry] = spot
    log('Escort: he stays where he is; '
        + (f'shooting from {spot.distance_to(npc):.0f} yards away, clear of where they appear' if spot
           else 'no better place to shoot from, staying near him'))


def his_post():
    """The place to shoot from for the one he guards now, or None."""
    from wotlkbuddy.questing.ward import current
    ward = current()
    return None if ward is None else _places.get(ward.entry)


def post_finder(position, cap, nav, log):
    """post() for escort.follow."""
    from wotlkbuddy.questing.ward import current

    def post():
        ward = current()
        if ward is not None and ward.entry in ambushes() and ward.entry not in _places:
            find_post(ward.entry, nav, position(cap()).map_id, log)
        return his_post()
    return post


def blink_there(state, where, spot, *, driver, nav, cap, log, face=None):
    """The first twenty yards at once, when the way is one straight line.

    Live 20261228-234349: on foot he came past the place they appear at as the first two did.
    """
    from time import sleep
    from wotlkbuddy.combat.blink import BLINK_YARDS, ready_blink
    from wotlkbuddy.live.face_point import face_point
    here = where.position
    if state.player.in_combat or ready_blink(state) is None or here.distance_to(spot) < BLINK_YARDS:
        return False
    way = nav.find_path(where.map_id, here, spot)
    if not way or length(way) > 1.03*here.distance_to(spot)+.5:
        return False
    state = (face or face_point)(spot, capture=cap, keyboard=driver.keyboard, position=driver.combat_position,
                                 stop_requested=lambda: driver.emergency_stop_requested() or not driver.wow_is_foreground())
    if state.player.in_combat or ready_blink(state) is None:
        return False
    driver.cast_blink(state)
    sleep(.3)
    log(f'Escort: Blink toward the place he shoots from, {here.distance_to(spot):.0f} yards off')
    return True


def rest_at_post(state, npc, *, cap, driver, log, attacked):
    """Drink and eat between two attacks; up again when the next ones come. True when he sat down."""
    from wotlkbuddy.combat.mage_supplies import maintain_mage_supplies
    player, resources = state.player, state.resources
    if resources is None or (player.health >= TIRED*max(1, player.max_health)
                             and resources.mana >= TIRED*max(1, resources.max_mana)):
        return False

    def look():
        frame = cap()
        if attacked(frame):
            raise LiveControlError('the next ones are here; up again')
        return frame
    maintain_mage_supplies(capture=look, driver=driver, log=log, health_goal=.9, mana_goal=.9, restock=False)
    return True
