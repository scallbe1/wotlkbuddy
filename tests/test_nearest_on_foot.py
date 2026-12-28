"""Live 20261227-194221: the chest behind the wall, and a trip given up for want of a drink."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import gameobject_quests as gq, npc_visit

MOUTH = Vec3(0., 0., 0.)
WALL, NEAR, CUT_OFF = Vec3(60., 0., 0.), Vec3(0., 110., 0.), Vec3(10., 0., 0.)


class Cave:
    """60 yards off through the wall is 300 on foot; the one round the corner is 120; one has no way to it."""
    ways = {WALL: Vec3(0., 150., 0.), NEAR: Vec3(20., 50., 0.)}

    def find_path(self, map_id, a, b):
        return [a, self.ways[b], b] if b in self.ways else [a, a]


def test_the_shortest_walk_comes_first_not_the_shortest_line():
    assert gq.on_foot([WALL, NEAR, CUT_OFF], MOUTH, lambda p: p, Cave(), 1) == [NEAR, WALL, CUT_OFF]
    assert gq.next_object_hotspot((WALL, NEAR), set(), MOUTH, Cave(), 1) == (1, NEAR)
    assert gq.next_object_hotspot((WALL, NEAR), {1}, MOUTH, Cave(), 1) == (0, WALL)


def test_without_a_navmesh_the_straight_line_decides():
    class Down:
        def find_path(self, *a):
            raise RuntimeError('worker gone')
    for nav in (None, Down()):
        assert gq.on_foot([NEAR, WALL], MOUTH, lambda p: p, nav, 1) == [WALL, NEAR]


@pytest.mark.parametrize('reason,mana,rests', [
    ('Unsafe encounter: resource-gated corridor pack; recover and re-approach same objective', 1095, True),
    ('Unsafe encounter: resource-gated corridor pack; recover and re-approach same objective', 1755, False),
    ('Unsafe encounter: resource-gated corridor pack; recover and re-approach same objective', 1560, True),    # 89%
    ('Unsafe encounter: camp ahead has no pull of 2 or fewer from here', 1095, False)])
def test_a_walk_stopped_for_want_of_mana_is_a_rest_not_a_blocked_road(reason, mana, rests):
    state = NS(player=NS(health=582, max_health=582), resources=NS(mana=mana, max_mana=1755))
    rested = []
    driver = NS(recover_corridor_resources=rested.append)
    assert npc_visit.rested_for_pack(reason, state, driver, None, print) is rests and bool(rested) is rests
