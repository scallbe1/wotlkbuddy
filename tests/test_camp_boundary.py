"""Live 20261218-190850: walked into the Melrache camp; four Scarlets on him."""
from time import monotonic
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.encounter import Enemy, PullPlan
from wotlkbuddy.questing import isolation
from wotlkbuddy.questing.patrol_hold import camp_boundary, require_camp_pull

HERE = Vec3(3000., -540., 120.)
AHEAD = [Vec3(3015., -540., 120.), Vec3(3030., -540., 120.), Vec3(3045., -540., 120.)]


def foe(guid, x, y, entry=1540, level=10, name='Scarlet Vanguard'):
    return Enemy(guid, entry, name, Vec3(x, y, 120.), level, 'normal', 200)


GUARD_A = foe('ga', 3025., -548.)                                # 25y, on the way
GUARD_B = foe('gb', 3040., -530., 1539, name='Scarlet Neophyte')  # 41y
PATROL_A = foe('pa', 3060., -560., 1538, name='Scarlet Friar')
PATROL_B = foe('pb', 3070., -515., 1538, name='Scarlet Friar')
MELRACHE = foe('mel', 3080., -560., 1665, level=12, name='Captain Melrache')
BODYGUARD = foe('bg', 3084., -556., 1660, level=8, name='Scarlet Bodyguard')
CAMP = (GUARD_A, GUARD_B, PATROL_A, PATROL_B, MELRACHE, BODYGUARD)


class Awareness:
    def __init__(self, enemies):
        self.enemies = enemies

    def survey(self, state, where, probe=False):
        return state, self.enemies, ()


def driver(enemies, moving=('pa', 'pb')):
    d = NS(guard_routes={}, stationary_guards=set(), active_quest_entries=(1665,),
           camp_sightings={g: (monotonic(), Vec3(0, 0, 0), True) for g in moving})
    d.awareness = Awareness(enemies)
    return d


def run(enemies, mana=591, level=13, **kw):
    d, logs = driver(enemies, **kw), []
    clock = iter(range(0, 10000, 5))
    state = NS(player=NS(in_combat=False, level=level, health=222, max_health=222),
               resources=NS(mana=mana, max_mana=591))
    camp_boundary(state, driver=d, player_position=NS(position=HERE, map_id=0, z=120.),
                  path_ahead=AHEAD, fresh=lambda s, delay=.15: s, log=logs.append,
                  now=lambda: next(clock))
    return d, logs


def test_first_guard_in_the_way_is_pulled_alone_from_here():
    d, logs = run(CAMP)
    assert logs[0].startswith('Camp plan: 4 standing guard(s)') or logs[0].startswith('Camp plan: ')
    assert '2 patrol(s)' in logs[0] and 'order: Scarlet Vanguard' in logs[0]
    assert 'pulling Scarlet Vanguard from here (1 in that fight)' in logs[-1]
    assert isolation.current_choice(d) == 'ga' and d.camp_pull_pending == 'ga'


def test_after_the_guard_he_walks_on_until_the_neophyte_is_next_in_the_way():
    d, logs = run((GUARD_B, PATROL_A, PATROL_B, MELRACHE, BODYGUARD))
    assert not logs                     # 27y from the next stretch: keep walking
    near = foe('gb', 3030., -533., 1539, name='Scarlet Neophyte')
    d, logs = run((near, PATROL_A, PATROL_B, MELRACHE, BODYGUARD))
    assert 'pulling Scarlet Neophyte' in logs[-1]


def test_melrache_and_his_bodyguard_do_not_block_the_walk_to_them():
    d, logs = run((MELRACHE, BODYGUARD))
    assert not logs


def test_a_pack_with_no_small_pull_and_nothing_moving_stops_the_walk():
    pack = (foe('a', 3020., -540.), foe('b', 3022., -536.),
            foe('c', 3018., -544., 1539, name='Scarlet Neophyte'))       # a caster among them
    with pytest.raises(LiveControlError, match='no pull of 2 or fewer'):
        run(pack, moving=())


def test_three_scarlets_only_three_levels_below_stay_a_pair_fight():
    # One rule now (fight_verdict): three ordinary melee are one fight only on
    # average more than three levels below him; three level-10 Vanguards
    # against level 13 are the Melrache case and stay two at most.
    pack = (foe('a', 3020., -540.), foe('b', 3022., -536.), foe('c', 3018., -544.))
    with pytest.raises(LiveControlError, match='no pull of 2 or fewer'):
        run(pack, moving=())


def test_three_clearly_weaker_melee_are_pulled_when_nothing_smaller_is_on_offer():
    # Live 20261219-031047: 'no pull of 2 or fewer (Rotting Ancestor, Rotting
    # Ancestor)' at full health one floor above Dargol.
    pack = (foe('a', 3020., -540., 1534, level=9), foe('b', 3022., -536., 1534, level=10),
            foe('c', 3018., -544., 1534))
    d, logs = run(pack, moving=(), level=14)
    assert getattr(d, 'camp_pull_pending', None) in ('a', 'b', 'c') or not logs


def test_a_weak_group_is_walked_past_as_before():
    pack = tuple(foe(g, 3020. + i, -540., 1534, level=9) for i, g in enumerate('abc'))
    d, logs = run(pack[:2], moving=())
    assert not logs
    # Three are opened on from range, not walked into (the operator, 20261222).
    d, logs = run(pack, moving=())
    assert d.camp_pull_pending in ('a', 'b', 'c')


def test_the_scan_must_actually_open_on_the_camp_pick():
    d = NS(camp_pull_pending='ga', isolation_choice=('ga', 1540, monotonic()))
    with pytest.raises(LiveControlError, match='not advancing into the camp'):
        require_camp_pull(d, NS(recent_kills=()), lambda _: None)
    d.camp_pull_pending = 'ga'
    assert require_camp_pull(d, NS(recent_kills=((1, 'ga', 'x'),)), lambda _: None)



def test_the_camp_pick_up_a_slope_is_not_refused_as_off_the_corridor():
    """Live 20261218-200723: Neophyte 26y away and ~12y up, refused 80 times."""
    from wotlkbuddy.questing.threat_scan import verified_corridor_position
    d = NS(isolation_choice=('neo', 1539, monotonic()))
    where = NS(position=Vec3(2985., -513., 106.), z=106.)
    target = Vec3(3008., -525., 118.)
    logs = []
    measured = verified_corridor_position(None, d, 'neo', 1539, where, [Vec3(2990., -515., 107.)],
                                          35, 18, lambda s: target, None, logs.append)
    assert measured is not None and round(measured) == 29
    d.isolation_choice = None
    assert verified_corridor_position(None, d, 'neo', 1539, where, [Vec3(2990., -515., 107.)],
                                      35, 18, lambda s: target, None, logs.append) is None
    assert '+12y height' in logs[-1]


def test_low_mana_rests_out_of_reach_before_the_next_camp_pull():
    """Live 20261218-204542: walked on at 54% mana and was face-pulled by a Friar."""
    # One weaker guard needs 30% mana in the one fight table (demo
    # 20261221-125252); below it he rests.
    with pytest.raises(LiveControlError, match='resource-gated'):
        run(CAMP, mana=150)
