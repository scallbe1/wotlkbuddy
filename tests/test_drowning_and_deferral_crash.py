"""Live 20261220-045740: under the lake by the Corpse Laden Boat he searched for a
shore at his own depth for three minutes and drowned; then a quest set aside by
failed attempts (no blocker evidence) stopped the run with a TypeError."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import recovery_rest, shore
from wotlkbuddy.questing.quest_priority import refresh_live_deferrals


class Lake:
    """Shore everywhere at z 46; nothing walkable near his depth of z 24."""
    def nearest_point(self, map_id, probe):
        return Vec3(probe.x, probe.y, 46.) if probe.z >= 42 else None

    def find_path(self, map_id, a, b):
        return (a, b)


def test_the_bank_is_found_above_him():
    point = shore.bank_point(Lake(), 0, Vec3(730., 982., 24.), 30., 0.)
    assert point is not None and point.z == 46.


def test_with_no_bank_he_swims_back_to_the_dry_ground_he_came_from(monkeypatch):
    monkeypatch.setattr('wotlkbuddy.questing.resurrection_site.water_check', lambda m: (lambda p: p.z < 40))
    monkeypatch.setattr(shore, 'shore_path', lambda nav, where, point: (where.position, point))
    driver = NS(hunt_terrain=NS(anchors=[(0, Vec3(600., 1000., 50.)), (0, Vec3(676., 1041., 49.)),
                                         (0, Vec3(700., 1000., 30.))]))
    where = NS(map_id=0, position=Vec3(730., 982., 24.))
    path = recovery_rest.way_back_out(Lake(), where, driver, [])
    assert path[-1] == Vec3(676., 1041., 49.)     # the latest dry anchor, not the wet one


def test_a_set_aside_quest_without_blocker_evidence_does_not_crash():
    state = NS(player=NS(guid='me', dead=False, in_combat=False, level=16), quests=(), action_spells=(),
               equipped_armor=(), recent_kills=())
    memory = {('me', 424): (1e12, 16, 0, (), None, float('inf'))}
    refresh_live_deferrals(state, NS(map_id=0, position=Vec3(0, 0, 0)), NS(), memory, lambda _: None)
