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


def post_finder(position, cap, nav, log):
    """post(npc position) for escort.follow: the place to shoot from, looked for once; None beside one who walks."""
    from wotlkbuddy.questing.sight import no_shot
    from wotlkbuddy.questing.ward import current
    known = {}

    def post(npc):
        ward = current()
        if ward is None or ward.entry not in ambushes():
            return None
        if ward.entry not in known:
            map_id = position(cap()).map_id
            try:
                spot = shooting_place(npc, ambushes()[ward.entry], lambda a, b: nav.find_path(map_id, a, b),
                                      lambda a, b: no_shot(map_id, a, b))
            except (OSError, ValueError, RuntimeError, TimeoutError):
                spot = None
            known[ward.entry] = spot
            log(f'Escort: {ward.name} stays where he is; '
                + (f'shooting from {spot.distance_to(npc):.0f} yards away, clear of where they appear' if spot
                   else 'no better place to shoot from, staying near him'))
        return known[ward.entry]
    return post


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
