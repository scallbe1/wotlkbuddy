"""Live 20261223-060120: dead inside Fenris Keep, a ghost for five hours.

Someone was always within 26 yards of every place, behind a wall or on the
floor above. Nobody he could not have been noticed by.
"""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import recorded_clear, resurrection_site as rs, sight
from wotlkbuddy.questing.death_recovery import quietest_moment

NAV = NS(find_path=lambda m, a, b: [a, b])
PLAYER = NS(level=21, dead=True)


def hide(x, y=0., z=0., level=18, guid='g', entry=1943):
    return NS(guid=guid, entry=entry, level=level, health=400, name='Raging Rot Hide', position=Vec3(x, y, z))


def test_only_one_that_would_notice_him_counts(monkeypatch):
    monkeypatch.setattr(sight, 'walled', lambda m, a, b: a.x < 0 or b.x < 0)
    near, far, behind_wall = rs.hazards_of(PLAYER, 0, [hide(12.), hide(25.), hide(-6.)])
    here = Vec3(0., 0., 0.)
    assert rs.nearby_threats(here, (near, far, behind_wall)) == (near,)
    assert rs.nearby_threats(here, (Vec3(25., 0., 0.),))        # nothing known about it: the old distance


def test_a_patrol_counts_where_it_will_walk_while_he_eats(monkeypatch):
    monkeypatch.setattr(sight, 'wall_atlas', lambda: None)
    loop = [(Vec3(60., 0., 0.), Vec3(0., 0., 0.)), (Vec3(0., 0., 0.), Vec3(60., 0., 0.))]
    driver = NS(guard_routes={(0, 1943): loop})
    here = Vec3(0., 5., 0.)
    assert not rs.nearby_threats(here, rs.hazards_of(PLAYER, 0, [hide(50.)]))
    assert rs.nearby_threats(here, rs.hazards_of(PLAYER, 0, [hide(50.)], driver))


def test_with_no_empty_place_he_takes_the_quietest_moment(monkeypatch):
    monkeypatch.setattr(sight, 'wall_atlas', lambda: None)
    clock, here = [0.], Vec3(30., 0., 0.)

    def hazards(state, corpse):     # one always there, a second most of the time
        stands = [hide(38.)] + ([hide(24.)] if int(clock[0]) % 20 > 3 else [])
        return rs.hazards_of(PLAYER, 0, stands)

    def sleep(seconds):
        clock[0] += seconds
    state = NS(player=PLAYER, death_state=NS(ghost=True, retrieve_ready=True))
    spot = quietest_moment(observe=lambda: (state, NS(position=here, map_id=0)), walk=None, corpse=Vec3(0., 0., 0.),
                           corpse_map=0, nav=NAV, read_hazards=hazards, scouted=(), wet=lambda p: False,
                           sleep=sleep, log=lambda m: None)
    assert spot == here and 30. <= clock[0] <= 45. and int(clock[0]) % 20 <= 3
    assert rs.reclaim_window_ok(NAV, 0, here, hazards(None, None), fallback=rs.LAST_RESORT)
    assert not rs.reclaim_window_ok(NAV, 0, here, hazards(None, None))


def test_he_gets_up_on_the_climb_below_where_he_died():
    died = Vec3(1000.825, 683.694, 69.797)
    cleared = recorded_clear.climbed(0, died)
    assert cleared and cleared[-1].distance_to(died) < 12.
    below, beside = cleared[-12], Vec3(975.6, 698.4, 75.)
    ranked = sorted([beside, below], key=lambda p: rs.reclaim_site_rank(p, died, died, (), cleared=cleared))
    assert ranked[0] == below
    assert not recorded_clear.climbed(0, Vec3(500., 500., 40.)) and not recorded_clear.climbed(1, died)
