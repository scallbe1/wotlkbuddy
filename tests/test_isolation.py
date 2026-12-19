"""Live 20261218-175956: two guards and two patrols around Captain Melrache."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.encounter import Enemy, PullPlan
from wotlkbuddy.questing import isolation
from wotlkbuddy.questing.isolation import gate_pull, isolation_order, forecast


def foe(guid, x, y, entry=1540, level=10, name='Scarlet Vanguard'):
    return Enemy(guid, entry, name, Vec3(x, y, 120.), level, 'normal', 200)


SPOT = Vec3(3000., -540., 120.)
GUARD = foe('guard', 3018., -540.)                       # 18y away, alone
NEOPHYTE = foe('neo', 3045., -540., 1539, name='Scarlet Neophyte')
PATROL_A = foe('pa', 2995., -568., 1538, name='Scarlet Friar')  # 28y from him, moving
PATROL_B = foe('pb', 3010., -515., 1538, name='Scarlet Friar')  # 27y from him, moving
FAR = foe('pb', 3090., -480., 1538, name='Scarlet Friar')
CENSUS = (GUARD, NEOPHYTE, PATROL_A, PATROL_B)


class Awareness:
    def __init__(self, enemies):
        self.enemies = enemies

    def survey(self, state, where, probe=False):
        return state, self.enemies, ()


def state(target):
    return NS(player=NS(in_combat=False, target_guid=target, level=13, health=222, max_health=222),
              resources=NS(mana=591, max_mana=591))


def driver(moving=('pa', 'pb')):
    d = NS(guard_routes={}, stationary_guards=set())
    from time import monotonic
    d.camp_sightings = {g: (monotonic(), Vec3(0, 0, 0), True) for g in moving}
    return d


def gate(target, plan_reason='isolated target', census=CENSUS, d=None):
    d = d or driver()
    logs = []
    chosen = next(m for m in census if m.guid == target)
    s, plan = gate_pull(state(target), PullPlan(True, (chosen,), plan_reason), driver=d,
                        awareness=Awareness(census), log=logs.append,
                        player_position=lambda s: NS(position=SPOT, map_id=0, z=SPOT.z))
    return plan, d, logs


def test_guard_with_a_patrol_walking_past_is_refused_and_the_patrol_is_next():
    plan, d, logs = gate('guard')
    assert not plan.allowed and 'isolation: 2' not in plan.reason
    assert any('Camp inventory' in line for line in logs)
    assert 'Scarlet Friar (patrol' in logs[-1]
    choice = isolation.current_choice(d)
    assert choice in ('pa', 'pb')          # a patrol first, never the guard
    assert isolation_order(d, [(18, 'guard', 1540), (25, choice, 1538)])[0][1] == choice


def test_a_lone_guard_with_no_patrol_near_is_pulled():
    plan, _, _ = gate('guard', census=(GUARD, NEOPHYTE, FAR))
    assert plan.allowed


def test_a_pair_is_allowed_but_three_are_not():
    partner = foe('mate', 3022., -538.)
    plan, _, _ = gate('guard', census=(GUARD, partner, FAR))
    assert plan.allowed
    third = foe('third', 3016., -544.)
    plan, _, _ = gate('guard', census=(GUARD, partner, third, FAR))
    assert not plan.allowed


def test_gray_enemies_do_not_count():
    gray = foe('gray', 3020., -541., level=5)
    plan, _, _ = gate('guard', census=(GUARD, gray, FAR))
    assert plan.allowed


def test_polymorph_takes_one_out_of_the_fight():
    partner = foe('mate', 3022., -538.)
    third = foe('third', 3016., -544.)
    plan, _, _ = gate('guard', plan_reason='verified crowd-controlled escort',
                      census=(GUARD, partner, third, FAR))
    assert plan.allowed


def test_realm_route_through_the_fight_counts_a_far_patrol():
    far = foe('far', 3070., -540., 1538, name='Scarlet Friar')
    d = driver(moving=())
    d.guard_routes = {(0, 1538): [(Vec3(3070., -540., 120.), Vec3(3010., -540., 120.))]}
    f = forecast(GUARD, (GUARD, far), SPOT, player=state('guard').player, driver=d, map_id=0)
    assert f.count == 2 and 'patrol route passes the fight' in f.reasons[0]


def test_weak_pack_with_no_smaller_option_is_still_taken():
    a, b, c = foe('a', 3018., -540., level=9), foe('b', 3020., -542., level=9), foe('c', 3016., -538., level=9)
    plan, _, logs = gate('a', plan_reason='bounded direct weak corridor exposure', census=(a, b, c))
    assert plan.allowed            # three melee four levels below: within the weak-trio limit
    d = foe('d', 3019., -539., level=9)
    plan, _, logs = gate('a', plan_reason='bounded direct weak corridor exposure', census=(a, b, c, d))
    assert plan.allowed and 'taking it' in logs[-1]
