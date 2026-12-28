"""Run 20261227-040901: Thunder Bluff three times, with the Hearthstone ready and a road to Orgrimmar."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation import roads
from wotlkbuddy.questing import session_training as st, trainer_eligibility as te

ASTRANAAR, INN = Vec3(2607.7, -458.1, 106.6), Vec3(2341, -2566, 102)
PEPHREDO, URSYN, JENEU = Vec3(1473.6, -4218.6, 43.3), Vec3(-948.7, 248.4, 97.2), Vec3(3355, 1033, 6)


class Mesh:
    """Short straight steps; the way up to Thunder Bluff is a lift."""
    def raw(self, a, b):
        if b.distance_to(URSYN) < 200:
            return [a, Vec3(-1314.9, 181.9, 68.8), Vec3(-1307.4, 177.7, 130.3), b]
        return [a, b] if a.distance_to(b) <= 400 else [a]

    def find_path(self, map_id, a, b, *, smooth=True):
        return roads.along_road(map_id, a, b, self.raw) or self.raw(a, b)


def state(cooldown=0):
    return NS(player=NS(level=26, guid='me'), resources=NS(race_token='Scourge', money_copper=1),
              hearth=NS(cooldown_remaining=cooldown, bind_name='x'))


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setattr('wotlkbuddy.questing.hearth_travel.bound_anchor', lambda *a: (1, INN))
    monkeypatch.setattr('wotlkbuddy.questing.teleport.castable', lambda s: ())
    return NS(position=ASTRANAAR, map_id=1)


def trainer(name, where):
    return NS(name=name, entry=1, position=where)


@pytest.mark.parametrize('cooldown', [0, 900])
def test_the_trainer_he_can_get_to(world, cooldown):
    ursyn, pephredo = trainer('Ursyn', URSYN), trainer('Pephredo', PEPHREDO)
    known, rest = te.by_travel_time((ursyn, pephredo), state=state(cooldown), where=world, nav=Mesh(),
                                    driver=NS(hearth_memory={}), spawns=None)
    assert known == (pephredo,) and rest == ()


def test_one_trip_over_two_roads():
    way = Mesh().find_path(1, JENEU, PEPHREDO)
    assert way[-1] == PEPHREDO and 9000 < roads.yards(way) < 12000
    assert min(p.distance_to(Vec3(2310.5, -2554.7, 102.2)) for p in way) < 600      # by the crossing outside it
    assert max(a.distance_to(b) for a, b in zip(way[1:], way[2:-1])) < 120
    from wotlkbuddy.live.world_travel import validate_nav_path
    assert validate_nav_path(way, JENEU, PEPHREDO, max_step=18.)


def test_roads_that_do_not_meet_give_nothing(monkeypatch):
    line = lambda y: tuple(Vec3(x, y, 0) for x in range(0, 2000, 15))
    monkeypatch.setattr(roads, 'roads', lambda m: (line(0), line(500)))
    assert roads.along_road(987, Vec3(0, 0, 0), Vec3(1990, 500, 0), Mesh().raw) is None


@pytest.mark.parametrize('ready,first', [('Je\'neu', True), (None, False)])
def test_a_nearer_hand_in_comes_before_the_trainer(monkeypatch, world, ready, first):
    monkeypatch.setattr(te, 'widening_trainers', lambda **k: ((), (trainer('Pephredo', PEPHREDO),)))
    asked = []
    monkeypatch.setattr(st, 'nearer_hand_in', lambda a, p, l, distance: asked.append(distance) or ready)
    assert st.hand_in_first(NS(), quest_profile=None, profiles_root=None, location=lambda: (state(), world),
                            cap=state, driver=NS(), nav=None, db=None, goal=None, log=lambda _: None) is first
    assert 3500 < asked[0] < 4500


class Lifted(Mesh):
    """Mulgore: walk to the foot of Thunder Bluff's lift, ride it, walk to the trainer."""
    FOOT, TOP = Vec3(-1314.9, 181.9, 68.8), Vec3(-1307.4, 177.7, 130.3)

    def raw(self, a, b):
        return [a, b] if (a.z > 90) == (b.z > 90) else [a, self.FOOT, self.TOP, b]

    find_path = lambda self, m, a, b, smooth=True: self.raw(a, b)


def test_a_known_lift_is_part_of_the_way():
    from wotlkbuddy.questing.hearth_travel import walking_cost
    camp, ursyn = Vec3(-1500, 100, 40), Vec3(-1100, 200, 131)
    cost = walking_cost(Lifted(), 1, camp, ursyn)
    assert 400 < cost-7*30 < 440           # the walk, and one round of the lift


def test_the_undercity_is_not_ruled_out_for_its_lifts(monkeypatch):
    monkeypatch.setattr('wotlkbuddy.questing.teleport.castable', lambda s: ())
    here = NS(position=Vec3(-1500, 100, 40), map_id=1)
    up = trainer('Up the lift', Vec3(-1100, 200, 131))
    known, _ = te.by_travel_time((up,), state=state(900), where=here, nav=Lifted(),
                                 driver=NS(hearth_memory={}), spawns=None)
    assert known == (up,)


def test_a_long_trip_walks_to_the_lift_and_rides_it(monkeypatch):
    from wotlkbuddy.questing import service_travel as sv
    trainer_at, here, done = Vec3(-400, 900, 131), [Vec3(-2500, 100, 40)], []
    monkeypatch.setattr(sv, '_verified_spawn', lambda *a, **k: trainer_at)
    monkeypatch.setattr(sv, 'guard_defense', lambda *a, **k: None)
    monkeypatch.setattr(sv, 'after_town_service', lambda result, **k: result)
    monkeypatch.setattr('wotlkbuddy.questing.hearth_travel.consider_hearth', lambda s, w, d, **k: (s, w))
    s = NS(player=NS(guid='me', dead=False, in_combat=False), truncated=False, sequence=1)

    def transit(state, dest, **k):
        done.append(('walk', round(dest.z)))
        here[0] = dest
        return state

    def ride(crossing, **k):
        done.append(('ride', crossing.elevator.entry))
        here[0] = Lifted.TOP
    assert sv.visit_service_npc(
        npc_name='Ursyn', npc_id=3048, pid=1, capture=lambda: s, driver=NS(keyboard=None), nav=Lifted(), spawns=None,
        visit=lambda **k: 'trained', destination_hint=None, log=lambda _: None, transit=transit, ride=ride,
        world_position=lambda _: (1, NS(position=here[0], map_id=1))) == 'trained'
    assert done == [('walk', 69), ('ride', 4171), ('walk', 131)]


@pytest.fixture(scope='module')
def spawns():
    from pathlib import Path
    from wotlkbuddy.questing.worlddata import CreatureSpawnDatabase
    with CreatureSpawnDatabase(Path('datadb/CreatureSpawns.db')) as opened:
        yield opened


@pytest.mark.parametrize('place', [ASTRANAAR, INN, JENEU])
def test_the_real_trainer_list_is_searched_as_wide_as_he_looks(world, spawns, place):
    """Live 20261227-044127: the wider search was refused by the list itself and ended the run."""
    from test_quest_ways import EMPTY
    from wotlkbuddy.questing.npc_catalog import nearby_service_npcs
    found, trainers = te.widening_trainers(
        profile=EMPTY, db=spawns, where=NS(position=place, map_id=1), profiles_root=None,
        catalog=nearby_service_npcs, state=NS(**vars(state()), action_spells=()), nav=Mesh(),
        goal=NS(level=24, pending=()), driver=NS(hearth_memory={}))
    assert len(found) >= 3
    assert trainers[0].position.distance_to(PEPHREDO) < 50


def test_with_a_rune_the_portal_beats_the_town_next_door(monkeypatch, spawns):
    """Live 20261228-144543: 1100 yards from Thunder Bluff he took the stone, two flights and the lift there."""
    from test_quest_ways import EMPTY
    from wotlkbuddy.questing import teleport
    from wotlkbuddy.questing.npc_catalog import nearby_service_npcs
    portal = next(t for t in teleport.teleports() if t.map_id == 1 and 'Orgrimmar' in t.name)

    def stairs(map_id, a, b):           # the portal lands a floor above the mages
        return [a, b] if a.distance_to(b) > 100 else [a, Vec3(a.x+30, a.y, (a.z+b.z)/2), b]

    def nearest(has_rune):
        monkeypatch.setattr(teleport, 'castable', lambda s: (portal,) if has_rune else ())
        return te.widening_trainers(
            profile=EMPTY, db=spawns, where=NS(position=Vec3(-60, -400, -28), map_id=1), profiles_root=None,
            catalog=nearby_service_npcs, state=NS(**vars(state()), action_spells=()),
            nav=NS(find_path=stairs), goal=NS(level=27, pending=()), driver=NS(hearth_memory={}))[1][0]
    assert nearest(True).position.distance_to(PEPHREDO) < 50
    assert nearest(False).position.distance_to(PEPHREDO) > 3000


@pytest.mark.parametrize('ready,trips', [("Torek's Assault", 0), (None, 1)])
def test_the_run_start_visit_lets_a_nearer_hand_in_go_first(monkeypatch, world, ready, trips):
    s = NS(**vars(state()), gear_scan_complete=False, truncated=False)
    s.resources.free_bag_slots = 20
    monkeypatch.setattr(st, 'training_priority', lambda *a, **k: (s, None, False))
    monkeypatch.setattr(st, 'missing_frost_requires_check', lambda *a: False)
    monkeypatch.setattr(st, 'rank_training_due', lambda *a: False)
    monkeypatch.setattr(st, 'estimated_vendor_copper', lambda *a: 0)
    monkeypatch.setattr(st, 'should_vendor_before_training', lambda *a, **k: False)
    monkeypatch.setattr(te, 'widening_trainers', lambda **k: ((), (trainer('Pephredo', PEPHREDO),)))
    monkeypatch.setattr(st, 'nearer_hand_in', lambda *a: ready)
    visits = []
    monkeypatch.setattr(st, 'visit_and_train', lambda **k: visits.append(k))
    st.execute_training_phase(
        NS(only='train', _town_start=True), quest_profile=NS(min_free_bag_slots=2), profiles_root=None,
        cap=lambda: s, driver=NS(), location=lambda: (s, world), pid=1, nav=None, db=None,
        hud=NS(set=lambda **k: None), set_native_status=lambda *a: None, serialize_vendor_sale=None, report={},
        log=lambda _: None)
    assert len(visits) == trips


def test_a_long_walk_is_not_cut_short_by_a_clock(monkeypatch):
    """Live 20261227-044808: seven and a half minutes, then he turned back in the middle of the Barrens."""
    from wotlkbuddy.questing import service_travel as sv
    clock, here, spare = [0.], [Vec3(2300, -2510, 105)], []
    monkeypatch.setattr(sv, '_verified_spawn', lambda *a, **k: PEPHREDO)
    monkeypatch.setattr(sv, 'guard_defense', lambda *a, **k: None)
    monkeypatch.setattr(sv, 'after_town_service', lambda result, **k: result)
    monkeypatch.setattr('wotlkbuddy.questing.hearth_travel.consider_hearth', lambda s, w, d, **k: (s, w))
    s = NS(player=NS(guid='me', dead=False, in_combat=False), truncated=False, sequence=1)
    stops = iter([Vec3(1960, -2330, 91), Vec3(840, -2330, 94), Vec3(440, -3010, 99), Vec3(900, -3900, 90), PEPHREDO])

    def transit(state, dest, *, started, max_seconds, now, **k):
        spare.append(max_seconds-(now()-started))
        clock[0] += 200
        here[0] = next(stops)
        return state
    assert sv.visit_service_npc(
        npc_name='Pephredo', npc_id=5882, pid=1, capture=lambda: s, driver=NS(), nav=None, spawns=None,
        visit=lambda **k: 'trained', destination_hint=None, log=lambda _: None, transit=transit,
        now=lambda: clock[0], world_position=lambda _: (1, NS(position=here[0], map_id=1))) == 'trained'
    assert spare == [450]*len(spare) and clock[0] > 450


def test_an_interrupted_trainer_trip_goes_on(monkeypatch):
    from wotlkbuddy.live.control import LiveControlError
    from wotlkbuddy.questing import goal_commitment as gc
    s, said = NS(player=NS(guid='me', level=26), quests=()), []
    args = NS(_goal_memory={})
    outcome = []

    def phase(a, **k):
        gc.remember_trip(a, s, 'train with Pephredo')
        if outcome:
            raise outcome.pop()
    monkeypatch.setattr(st, 'execute_training_phase', phase)
    monkeypatch.setattr('wotlkbuddy.questing.local_object_priority.finish_local_object_first', lambda *a: False)
    monkeypatch.setattr('wotlkbuddy.questing.first_aid.first_aid_phase', lambda *a, **k: None)
    monkeypatch.setattr('wotlkbuddy.questing.hearth.ensure_hearth_bound', lambda **k: None)
    run = lambda: st.run_training_phases(
        args, quest_profile=None, profiles_root=None, cap=lambda: s, driver=None, location=None, pid=1, nav=None,
        db=None, hud=None, set_native_status=None, serialize_vendor_sale=None, report={}, log=said.append)
    waits = lambda: gc.errand_waits(args, s, 'Walking to other quest givers', said.append)
    outcome.append(LiveControlError('a wolf on the road'))
    with pytest.raises(LiveControlError):
        run()
    assert waits() and waits() and len(said) == 1 and 'Pephredo' in said[0]
    assert not gc.errand_waits(args, s, gc.TRAINING)
    run()
    assert not waits()


def test_the_clock_of_a_walk_to_an_object_starts_anew_on_new_ground():
    from wotlkbuddy.questing.gameobject_quests import clock_per_leg
    time = [0.]
    leg = clock_per_leg(lambda: time[0])
    began = leg(Vec3(0, 0, 0), 0.)
    time[0] = 800.
    began = leg(Vec3(900, 0, 0), began)
    assert began == 800.
    time[0] = 1600.
    assert leg(Vec3(905, 0, 0), began) == 800.       # going nowhere: the clock runs on
    assert leg(Vec3(10, 0, 0), began) == 800.        # and back where he has been
