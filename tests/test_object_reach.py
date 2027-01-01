"""Live 20270101-023137, level 17: three quests set aside one after the other, and so Baron Longshore was next."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live import standstill
from wotlkbuddy.live.codec import QuestObjective, QuestRecord
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing import object_reach as reach, potion_procurement as potions, safe_rest
from wotlkbuddy.questing.gameobject_quests import ActiveGameObjectQuest, object_probe_range
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable

BOOTY = QuestRecord(888, 16, False, 'Stolen Booty', (QuestObjective(1, False, 'item', 'Shipment of Boots: 0/1'),
                                                     QuestObjective(2, False, 'item', 'Telescopic Lens: 0/1')))


def test_the_item_says_which_row_of_the_log_it_is():
    goal = ActiveGameObjectQuest(888, 'Stolen Booty', 22, 'CollectItem', 3767, "Drizzlik's Emporium", 5076, 1, (), 2)
    say = lambda name: NS(tracked_item_name=name, quests=(BOOTY,))
    assert reach.the_row_of(goal, say('Shipment of Boots')).objective_index == 1
    assert reach.the_row_of(goal, say('Telescopic Lens')) is goal
    with pytest.raises(LiveControlError):
        reach.the_row_of(goal, say('Linen Cloth'))


def test_what_the_mouse_does_not_find_is_looked_at_from_every_side():
    valve, at = NS(guid=9, position=Vec3(0., 0., 5.)), [Vec3(2.5, 0., 5.)]
    sides, stood = [], {}

    def navigate(state, spot):
        if spot.y > 1:
            raise EncounterRouteUnavailable('a wall')
        at[0] = spot
        sides.append(spot)
        return state
    look = lambda: reach.other_side('s', valve, stood, navigate=navigate, reachable=object_probe_range, log=lambda _: None,
                                    world_position=lambda _: (1, NS(position=at[0], x=at[0].x, y=at[0].y, z=at[0].z)))[1]
    assert look() and look()
    assert sides[0].distance_to(sides[1]) >= reach.NEW_SIDE_YARDS
    while look():
        pass
    assert len(sides) <= 7


def test_he_dives_to_an_object_on_the_lake_bed_and_comes_up_again():
    """The Bubbling Fissure of the Stagnant Oasis lies 15 yards under the surface he swam on."""
    depth, keys, held = [86.3], [], [None]

    def capture():
        if held[0] == reach.DIVE_SCANCODE:
            depth[0] = max(71., depth[0]-1.)
        elif held[0] == reach.JUMP_SCANCODE:
            depth[0] = min(86.3, depth[0]+1.)
        return NS(swimming=True)

    def down(key):
        keys.append(key)
        held[0] = key
    driver = NS(keyboard=NS(key_down=down, key_up=lambda key: held.__setitem__(0, None)), wow_is_foreground=lambda: True)
    place = lambda _: (1, NS(x=0., y=2., z=depth[0], position=Vec3(0., 2., depth[0])))
    fissure = NS(guid=1, position=Vec3(0., 0., 71.2))

    @reach.comes_up_again
    def work(*, driver, capture, pid, world_position, sleep):
        reach.dive(capture(), fissure, driver=driver, world_position=world_position, fresh=lambda s, _: capture(),
                   log=lambda _: None)
        assert object_probe_range(fissure, place(None)[1])
        raise LiveControlError('whatever happens there')
    with pytest.raises(LiveControlError, match='whatever'):
        work(driver=driver, capture=capture, pid=1, world_position=place, sleep=lambda _: None)
    assert keys == [reach.DIVE_SCANCODE, reach.JUMP_SCANCODE] and depth[0] == 86.3 and held[0] is None
    # On dry land nothing is held down: there the same key makes him sit.
    assert reach.dive(NS(swimming=False), fissure, driver=driver, world_position=place, fresh=None, log=None)
    assert len(keys) == 2


def test_he_does_not_eat_on_the_round_of_an_elite_he_has_met():
    """Rocklance walks round the oasis and killed him twice at his meal."""
    here, rocklance = NS(map_id=1, position=Vec3(-1240., -3076., 93.)), 5841
    leg = (Vec3(-1235., -3080., 93.), Vec3(-1200., -3100., 94.))
    driver = NS(elite_entries={'r': rocklance}, guard_routes={(1, rocklance): (leg,)})
    found = safe_rest.elite_rounds(driver, here, NS(level=17))
    assert [m.position for m in found] == list(leg)
    assert safe_rest.clearance(NS(level=17, max_health=302), found[0]) >= safe_rest.REST_CLEARANCE
    assert not safe_rest.elite_rounds(NS(elite_entries={}, guard_routes=driver.guard_routes), here, NS(level=17))


def test_potions_are_not_worth_waiting_for_a_seller_who_walks_about(monkeypatch):
    """38 minutes on Lizzarik's round."""
    spot = lambda entry: NS(entry=entry, map_id=1, position=Vec3(0., 0., 0.))
    options = [(spot(3658), 'Lizzarik', ()), (spot(3499), 'Ranik', ())]
    db = NS(patrol=lambda entry, map_id, at: (1, 2) if entry == 3658 else ())
    monkeypatch.setattr('wotlkbuddy.live.world_position.verified_live_position', lambda s, pid: (pid, NS()))
    seen = [None]
    monkeypatch.setattr('wotlkbuddy.questing.npc_patrol.nearby_npc', lambda *a: seen[0])
    left = lambda: [t[1] for t in potions.at_their_stalls(options, cap=lambda: None, driver=None, db=db, pid=1, log=lambda _: None)]
    assert left() == ['Ranik']
    seen[0] = NS()
    assert left() == ['Lizzarik', 'Ranik']


def test_a_wait_he_chose_is_not_cut_short():
    frame = NS(player=NS(guid='g', level=1, health=1, in_combat=False, target_guid='', map_x=0., map_y=0., zone_name='', dead=False),
               resources=None, current_cast_name=None, quests=())
    clock = [0.]
    look = standstill.watched(lambda: frame, now=lambda: clock[0])
    standstill.expect(600, now=lambda: clock[0])
    try:
        look()
        clock[0] = 500.
        look()
        clock[0] = 601.
        with pytest.raises(standstill.Standstill):
            look()
    finally:
        standstill.expect(0)


def test_the_place_beside_an_object_is_not_the_object():
    """Live 20270101-045611, the Regulator Valve: 4.1 yards from the place to stand, 6.6 from the valve, 'within
    reach' of it, and no other side tried."""
    from wotlkbuddy.questing.gameobject_quests import approach_loaded_object, within_reach_of
    from wotlkbuddy.questing.object_view import staging_points
    valve, at = NS(guid=9, entry=61935, position=Vec3(841.2, -2676.4, 92.6)), [Vec3(844.3, -2682.2, 91.8)]
    world = lambda: NS(map_id=1, position=at[0], x=at[0].x, y=at[0].y, z=at[0].z)
    blocked = EncounterRouteUnavailable('Short GameObject route blocked by navmesh geometry')
    place = next(staging_points(valve.position, at[0]))
    assert not within_reach_of(place, world(), blocked)
    assert within_reach_of(Vec3(place.x, place.y, place.z), world(), blocked)       # a boat on the bank, say
    tried = []

    def navigate(state, spot):
        tried.append(spot)
        if len(tried) == 2:
            at[0] = spot            # the first side ends where he stands
        return state
    state, ready = approach_loaded_object('s', valve, world(), navigate=navigate, world_position=lambda _: (1, world()), pid=1,
                                          capture=lambda: 's', guard=lambda _: None, log=lambda _: None)
    assert ready and len(tried) == 2


def test_with_the_boots_in_his_bags_he_goes_for_the_lens():
    """Live 20270101-065618: the profile has the lens first and the log the boots; for 83 minutes he went for the boots."""
    from dataclasses import replace
    from wotlkbuddy.questing.kill_order import rows_in_profile_order
    spec = NS(quest_id=888, objectives=(NS(kind='CollectItem', entry=5077, count=1), NS(kind='CollectItem', entry=5076, count=1)))
    boots, lens = replace(BOOTY.objectives[0], done=True, description='Shipment of Boots: 1/1'), BOOTY.objectives[1]
    assert rows_in_profile_order(spec, replace(BOOTY, objectives=(boots, lens))).objectives == (lens, boots)
    as_logged = NS(quest_id=888, objectives=spec.objectives[::-1])
    assert rows_in_profile_order(as_logged, BOOTY) is BOOTY
    unknown = replace(BOOTY, quest_id=1)
    assert rows_in_profile_order(spec, unknown) is unknown
