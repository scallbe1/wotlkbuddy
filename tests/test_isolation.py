"""Live 20261218-175956: two guards and two patrols around Captain Melrache."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.encounter import Enemy

from wotlkbuddy.questing.isolation import forecast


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








def test_realm_route_through_the_fight_counts_a_far_patrol():
    far = foe('far', 3070., -540., 1538, level=12, name='Scarlet Friar')
    d = driver(moving=())
    d.guard_routes = {(0, 1538): [(Vec3(3070., -540., 120.), Vec3(3010., -540., 120.))]}
    f = forecast(GUARD, (GUARD, far), SPOT, player=state('guard').player, driver=d, map_id=0)
    assert f.count == 2 and 'walks past' in f.reasons[0]
    # Live 20261222-200459: a patrol three levels below him came down the stairs
    # into the fight and he died. Its level does not matter, its route does.
    weak = foe('far', 3070., -540., 1538, level=8, name='Scarlet Friar')
    f = forecast(GUARD, (GUARD, weak), SPOT, player=state('guard').player, driver=d, map_id=0)
    assert f.count == 2
    # The operator 20261221: one whose loop stays far off is no reason to put off the fight.
    d.guard_routes = {(0, 1538): [(Vec3(3070., -540., 120.), Vec3(3130., -540., 120.))]}
    f = forecast(GUARD, (GUARD, weak), SPOT, player=state('guard').player, driver=d, map_id=0)
    assert f.count == 1


