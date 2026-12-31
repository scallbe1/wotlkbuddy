"""Everything he does in a capital, in one visit, and the way up the mage tower."""
from math import hypot
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.navigation import seams
from wotlkbuddy.navigation.proxy import NavigationProxy
from wotlkbuddy.questing import gear_procurement as gp, return_turnin, service_travel, teleport as tp, town_visit as tv
from wotlkbuddy.questing.flightmasters import Flightmaster, flightmaster_for_node
from wotlkbuddy.questing.worlddata import MAP_YARDS, Spawn

THUUL, STREET, BELOW = Vec3(1475., -4223.1, 59.3), Vec3(1525.8, -4211.7, 41.3), Vec3(1462.8, -4230.9, 39.4)
ZORAMGAR = Vec3(3355., 1033., 6.)


def on_platform(p):
    """The mage tower above its ground floor, and the top of its ramp."""
    return p.x <= 1506 and p.z > 43


class Mesh(NavigationProxy):
    """Two halves with no link: a search across ends on the near side, as the real one does."""
    def __init__(self): self.asked = 0

    def _mesh_path(self, map_id, a, b, smooth):
        self.asked += 1
        if map_id != 1 or on_platform(a) == on_platform(b):
            return [a, b]
        return [a, Vec3(b.x, b.y, 39.5) if not on_platform(a) else Vec3(1503., -4222., 44.)]


@pytest.mark.parametrize('start', [STREET, BELOW])
def test_the_way_up_the_mage_tower_and_down_again(start):
    nav = Mesh()
    up, down = nav.find_path(1, start, THUUL), nav.find_path(1, THUUL, start)
    assert up[0] == start and up[-1] == THUUL and down[0] == THUUL and down[-1] == start
    assert [p for p in up if 1500 < p.x < 1512] == [p for p in down if 1500 < p.x < 1512][::-1]     # the ramp


def test_a_way_the_mesh_has_costs_one_search_and_a_far_dead_end_no_more():
    nav = Mesh()
    nav.find_path(1, STREET, BELOW)
    assert nav.asked == 1
    nav._mesh_path = lambda m, a, b, s: [a, a]
    asked = []
    assert seams.mended(lambda a, b: asked.append(1) or [a, a], 1, ZORAMGAR, Vec3(3000., 900., 5.)) == [ZORAMGAR]*2
    assert len(asked) == 1


def test_the_points_across_a_break_are_a_short_walkable_slope():
    for seam in seams.seams():
        for a, b in zip(seam.points, seam.points[1:]):
            assert hypot(a.x-b.x, a.y-b.y) < 10 and abs(a.z-b.z) < hypot(a.x-b.x, a.y-b.y)


def player(money=100000, combat=False):
    return NS(player=NS(guid='me', level=26, dead=False, in_combat=combat), truncated=False, hearth=NS(bind_name='x'),
              resources=NS(race_token='Scourge', class_token='MAGE', money_copper=money, free_bag_slots=20))


def visit(args, todo, *, at=BELOW, st=None, log=None):
    st = st or player()
    driver = NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True)
    return tv.town_visit(args, cap=lambda: st, driver=driver, location=lambda: (st, NS(map_id=1, position=at)), pid=1,
                         nav=None, db=object(), inventory=None, profile=None, profiles_root=None,
                         log=(log if log is not None else []).append, todo=todo)


def test_every_errand_once_each_with_what_came_of_it():
    args, log, ran = NS(_hunt_memory={}), [], []

    def refuse():
        raise LiveControlError('the road is blocked')
    todo = [('Portal', lambda: ran.append('portal') or 'learned'), ('Bags', refuse),
            ('Armor', lambda: ran.append('armor') or 'bought for 5 copper')]
    assert visit(args, todo, log=log) and ran == ['portal', 'armor']
    text = '\n'.join(log)
    assert 'Portal: learned' in text and 'Bags: put off (the road is blocked)' in text and 'Armor: bought' in text
    assert not visit(args, todo) and ran == ['portal', 'armor']
    assert not visit(args, todo, at=ZORAMGAR) and ran == ['portal', 'armor']        # not a city
    assert visit(args, todo) and len(ran) == 4                                      # the next visit


def test_a_fight_stops_the_visit_and_the_errand_is_taken_up_after_it():
    args, st, ran = NS(_hunt_memory={}), player(), []

    def errand():
        ran.append(1)
        if len(ran) == 1:
            st.player.in_combat = True
            raise LiveControlError('attacked')
        return 'done'
    with pytest.raises(LiveControlError):
        visit(args, [('Flight path', errand)], st=st)
    st.player.in_combat = False
    assert visit(args, [('Flight path', errand)], st=st) and len(ran) == 2


def test_the_stone_stays_beside_his_quests_when_he_shops_in_a_capital(monkeypatch):
    monkeypatch.setattr(service_travel, 'town_innkeeper', lambda *a, **k: pytest.fail('looked for an inn'))
    st, memory = player(), {}
    assert service_travel.after_town_service(
        st, memory=memory, map_id=1, spawns=None, capture=None, driver=None, guard=None, log=print, now=None, sleep=None,
        world_position=lambda s: (1, NS(map_id=1, position=Vec3(1634., -4439., 16.)))) is st and memory == {}
    assert tp.city_at(1, ZORAMGAR) is None


def test_a_later_phase_copy_of_a_flightmaster_is_the_same_flightmaster():
    node = NS(node_id=23, map_id=1, position=Vec3(1677.6, -4315.7, 61.2), name='Orgrimmar')
    copy, doras = Spawn(31426, 1, 1675.8, -4311.6, 61.9), Spawn(3310, 1, 1676.2, -4313.4, 61.9)
    db = NS(nearby=lambda *a, **k: (copy, doras))
    masters = {3310: Flightmaster(3310, 'Doras'), 31426: Flightmaster(31426, 'Doras')}
    assert flightmaster_for_node(masters, db, node).master.entry == 3310
    masters[31426] = Flightmaster(31426, 'Somebody Else')
    assert flightmaster_for_node(masters, db, node) is None


def test_the_vendor_list_has_wands_and_he_with_none_wants_one():
    wands = [o for o in gp.load_offers() if o.entry == 5816]
    assert wands and all(o.slot == 18 and o.score > 100 for o in wands)
    st = NS(player=NS(level=26), equipped_armor=(), bag_armor=())
    assert [o.item_name for o in gp.shopping_list(wands, st, 40000)] == ['Dusk Wand']


def test_a_hand_in_on_the_same_continent_is_never_too_far():
    assert BELOW.distance_to(ZORAMGAR) > 4000 and return_turnin.MAX_DELIVERY_RADIUS == MAP_YARDS > 15000


def test_a_place_nearer_wins_and_one_far_off_is_still_found():
    from wotlkbuddy.questing.realm_execution import nearest_reach
    near, far = [900.], [12000.]
    assert nearest_reach(lambda r: [d for d in near+far if d <= r]) == near
    assert nearest_reach(lambda r: [d for d in far if d <= r]) == far
    assert nearest_reach(lambda r: []) is None


CAMP, ANASTASIA = Vec3(1806., 691., 46.), Vec3(1813.7, 56.4, -47.3)


def test_open_country_above_the_undercity_is_not_the_undercity():
    """Live 20261231-071902: at the Scarlet camp he 'was in the city' and set out on 14 minutes of errands."""
    assert tp.city_at(0, CAMP) is None and tp.city_at(0, ANASTASIA).trainer == 2492
    assert tp.city_at(0, ANASTASIA, 'Undercity') and tp.city_at(0, ANASTASIA, 'Tirisfal Glades') is None
    assert tp.city_at(1, STREET, 'Orgrimmar')


def test_in_the_city_he_hands_in_before_he_shops(monkeypatch):
    """The operator 20261231: 'we just went to undercity and upgraded armor but we didnt speak to anastasia'."""
    from wotlkbuddy.questing import quest_batching as qb
    from wotlkbuddy.questing.profile import OrderStep, QuestingProfile
    speak = NS(quest_id=1881, title='Speak with Anastasia', level=10, complete=True, objectives=(), failed=False)
    turnin = OrderStep('turnin', quest_id=1881, name='Speak with Anastasia', entry=4568, npc_name='Anastasia Hartwell',
                       world_position=ANASTASIA, supported=True)
    profile = QuestingProfile('Tirisfal', 'x', (), (), (turnin,), .2, 2, ())
    st = NS(**{**vars(player()), 'quests': (speak,), 'quest_completions': {}})
    monkeypatch.setattr(tv, 'city', lambda state, where: tp.city_at(where.map_id, where.position))
    for place, there in ((Vec3(1700., 400., -60.), True), (Vec3(1700., 400., 50.), False)):
        found = qb.next_door(NS(), profile, st, NS(map_id=0, position=place))
        assert (found is speak) == there
    asks = lambda **more: qb.hand_in_here(NS(_continuous_training_check=True, only='objectives', **more), profile, st,
                                          NS(map_id=0, position=Vec3(1700., 400., -60.)))
    assert asks() is speak and qb.hand_in_here(NS(only='train'), profile, st, NS(map_id=0, position=ANASTASIA)) is speak
    monkeypatch.setattr('wotlkbuddy.questing.escort.running_escort', lambda args, state: speak)
    assert asks() is None               # someone is walking with him: nothing is announced that he will not do


def test_a_hand_in_nearer_than_the_lower_work_comes_first(monkeypatch):
    from wotlkbuddy.questing import quest_batching as qb
    monkeypatch.setattr(qb, 'receiver_distance', lambda *_: 250.)
    monkeypatch.setattr(qb, 'objective_distance', lambda profile, lower, current, state: lower.yards)
    asks = lambda level, yards: qb.on_the_doorstep(None, NS(quest_id=1, level=level), NS(profile_step=1, yards=yards),
                                                   NS(position=None), NS(player=NS(level=10)))
    assert asks(10, 589.) and not asks(10, 100.) and not asks(12, 589.)
