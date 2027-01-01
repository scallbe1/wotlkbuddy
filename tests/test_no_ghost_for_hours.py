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
    clock, here, rank = [0.], Vec3(30., 0., 0.), 'elite'

    def hazards(state, corpse):     # one always there, a second most of the time
        stands = [hide(38.)] + ([hide(24., guid='h')] if int(clock[0]) % 20 > 3 else [])
        return rs.hazards_of(PLAYER, 0, [NS(**{**vars(m), 'classification': rank}) for m in stands])

    def sleep(seconds):
        clock[0] += seconds
    state = NS(player=PLAYER, death_state=NS(ghost=True, retrieve_ready=True))
    spot = quietest_moment(observe=lambda: (state, NS(position=here, map_id=0)), walk=None, corpse=Vec3(0., 0., 0.),
                           corpse_map=0, nav=NAV, read_hazards=hazards, places=(here,), wet=lambda p: False,
                           sleep=sleep, log=lambda m: None)
    assert spot == here and 30. <= clock[0] <= 45. and int(clock[0]) % 20 <= 3
    assert rs.reclaim_window_ok(NAV, 0, here, hazards(None, None), fallback=rs.LAST_RESORT)
    assert not rs.reclaim_window_ok(NAV, 0, here, hazards(None, None))
    clock[0], rank = 0., 'normal'       # those he beats one at a time: not half a minute
    assert quietest_moment(observe=lambda: (state, NS(position=here, map_id=0)), walk=None, corpse=Vec3(0., 0., 0.),
                           corpse_map=0, nav=NAV, read_hazards=hazards, places=(here,), wet=lambda p: False,
                           sleep=sleep, log=lambda m: None) == here and clock[0] <= 25.


def test_dead_on_a_recorded_route_he_gets_up_on_the_part_he_had_cleared(monkeypatch):
    """Not in the gully beside it (live 20261223-162310), and as far from anyone as the choice allows."""
    from wotlkbuddy.questing.death_recovery import scout_reclaim_site
    monkeypatch.setattr(sight, 'wall_atlas', lambda: None)
    died = Vec3(-325., 984., 129.6)
    cleared = recorded_clear.climbed(0, died)
    assert cleared and cleared[-1].distance_to(died) < 4.
    assert not recorded_clear.climbed(0, Vec3(500., 500., 40.)) and not recorded_clear.climbed(1, died)
    ghost = [died]

    def walk(path, label):
        ghost[0] = path[-1]
        return True
    state = NS(player=PLAYER, death_state=NS(ghost=True, retrieve_ready=True))
    where = lambda: (state, NS(position=ghost[0], map_id=0))
    guards = [hide(-317.5, 973.8, 133.2, guid='a'), hide(-314.7, 944.9, 131.9, guid='b')]
    spot, how = scout_reclaim_site(
        observe=where, walk=walk, corpse=died, corpse_map=0, nav=NAV,
        read_hazards=lambda s, c: rs.hazards_of(PLAYER, 0, guards), read_spawn_hints=None, scout_surroundings=None,
        sleep=lambda s: None, now=lambda: 0., log=lambda m: None, breadcrumbs=[])
    assert how == rs.LAST_RESORT and spot in cleared
    assert min(spot.distance_to(g.position) for g in guards) > 8.


def test_a_patrol_is_one_enemy_however_long_its_way(monkeypatch):
    monkeypatch.setattr(sight, 'wall_atlas', lambda: None)
    loop = [(Vec3(30., 0., 0.), Vec3(0., 0., 0.)), (Vec3(0., 0., 0.), Vec3(30., 0., 0.))]
    found = rs.hazards_of(PLAYER, 0, [hide(15.)], NS(guard_routes={(0, 1943): loop}))
    assert len(found) > 3 and len(rs.nearby_threats(Vec3(0., 5., 0.), found)) == 1


def test_a_ghost_stuck_fast_gets_up_where_it_is(monkeypatch):
    """Live 20261225-194753: 32 yards from his body, well within reach, and three minutes of trying to leave."""
    from wotlkbuddy.questing import death_recovery as dr
    monkeypatch.setattr(sight, 'wall_atlas', lambda: None)
    here, walks, said, clock = Vec3(30., 0., 0.), [], [], [0.]
    monkeypatch.setattr(dr, 'plan_resurrection_sites',
                        lambda *a, **k: [(Vec3(0., 20.+i, 0.), ()) for i in range(0, 12, 3)])
    monkeypatch.setattr(dr, 'validate_nav_path', lambda raw, *a, **k: raw)
    monkeypatch.setattr(dr, 'watch_reclaim_with_status', lambda **k: None)     # a patrol is about at first

    def sleep(s):
        clock[0] += s

    def walk(path, label):
        walks.append(path)
        return False
    state = NS(player=PLAYER, death_state=NS(ghost=True, retrieve_ready=True))
    spot, how = dr.scout_reclaim_site(
        observe=lambda: (state, NS(position=here, map_id=0)), walk=walk, corpse=Vec3(0., 0., 0.), corpse_map=0,
        nav=NS(find_path=lambda m, a, b: (a, b)), read_hazards=lambda s, c: (), read_spawn_hints=None,
        scout_surroundings=None, sleep=sleep, now=lambda: clock[0], log=said.append, breadcrumbs=[])
    assert spot == here and how == rs.LAST_RESORT and len(walks) == 1 and any('stuck fast' in m for m in said)


def test_dead_in_the_middle_of_a_pool_he_gets_up_in_the_water(monkeypatch):
    """Live 20261229-213958, the gully in Thousand Needles: every place within reach of the body is under water."""
    from wotlkbuddy.questing import death_recovery
    monkeypatch.setattr(sight, 'wall_atlas', lambda: None)
    monkeypatch.setattr(rs, 'water_check', lambda m: lambda p: True)
    ghost, clock, said = [Vec3(37., 0., 0.)], [0.], []

    def walk(path, label):
        ghost[0] = path[-1]
        return True

    def sleep(seconds):
        clock[0] += seconds
    state = NS(player=PLAYER, swimming=True, death_state=NS(ghost=True, retrieve_ready=True))
    nav = NS(find_path=lambda m, a, b: [a, b], nearest_point=lambda m, p: p)
    spot, how = death_recovery.scout_reclaim_site(
        observe=lambda: (state, NS(position=ghost[0], map_id=1)), walk=walk, corpse=Vec3(0., 0., 0.), corpse_map=1,
        nav=nav, read_hazards=lambda s, c: rs.hazards_of(PLAYER, 1, [hide(35., 5.)]), read_spawn_hints=None,
        scout_surroundings=None, sleep=sleep, now=lambda: clock[0], log=said.append, breadcrumbs=[])
    assert how == rs.LAST_RESORT and spot.distance_to(Vec3(35., 5., 0.)) > 26. and 'swimming ashore' in ' '.join(said)
    typed = []
    death_recovery.retrieve_on_land(state, NS(position=spot), 1, NS(chat=typed.append), lambda: None, dry=False)
    assert typed == ['/run RetrieveCorpse()']


def test_one_ordinary_enemy_does_not_keep_him_a_ghost(monkeypatch):
    """The operator 20261231: 'he takes way too long to find a safe place to resurrect'. Live 20270101-043841: 40
    seconds beside his body for a single weak enemy 20 yards away."""
    monkeypatch.setattr(sight, 'wall_atlas', lambda: None)
    here, corpse = Vec3(30., 0., 0.), Vec3(0., 0., 0.)
    state = NS(player=PLAYER, death_state=NS(ghost=True, retrieve_ready=True))

    def watch(*stands):
        clock = [0.]
        found = rs.watch_reclaim_window(sample=lambda: (state, NS(position=here, map_id=0)), corpse=corpse, nav=NAV, map_id=0,
                                        read_hazards=lambda *_: rs.hazards_of(PLAYER, 0, stands), now=lambda: clock[0],
                                        sleep=lambda s: clock.__setitem__(0, clock[0]+s))
        return found, clock[0]
    found, seconds = watch(hide(38.))
    assert found == here and rs.LONE_SECONDS <= seconds <= 6.
    assert watch(hide(70.)) == (here, .5)
    for stands in ((hide(38.), hide(24., guid='h')), (NS(**{**vars(hide(38.)), 'classification': 'elite'}),)):
        found, seconds = watch(*stands)
        assert found is None and seconds <= 11.
