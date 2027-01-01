from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import flightpath_discovery
from wotlkbuddy.questing.flightmasters import Flightmaster
from wotlkbuddy.questing.flightpath_discovery import select_local_node
from wotlkbuddy.live.control import LiveControlError


def candidate(n,x,z=0):
    return NS(node=NS(node_id=n),spawn=NS(position=Vec3(x,0,z)))


def test_local_discovery_selects_unknown_same_floor_node_with_bounded_path():
    where=NS(map_id=0,position=Vec3(0,0,0))
    nodes=(candidate(1,10),candidate(2,15,9),candidate(3,20),candidate(4,30))
    nav=NS(find_path=lambda m,a,b:[a,b])
    assert select_local_node(nodes,{1},{3:100},where,nav,lambda:0)==nodes[3]


def test_remote_route_not_selected_even_if_near_in_straight_line():
    where=NS(map_id=0,position=Vec3(0,0,0))
    nav=NS(find_path=lambda m,a,b:[a,Vec3(0,100,0),b])
    assert select_local_node((candidate(1,30),),set(),{},where,nav,lambda:0) is None


MASTER = Flightmaster(77, 'Flykeeper Montague')


def node(node_id, x, map_id=0):
    return NS(node_id=node_id, map_id=map_id, position=Vec3(x, 0, 0),
              name=f'Node {node_id}')


def spawn(x, entry=None):
    return NS(entry=entry or MASTER.entry, position=Vec3(x, 0, 0))


def sweep_world(monkeypatch, nodes, spawns, learn=None):
    """The sweep against a fake network and a fake measured-spawn database."""
    state = NS(truncated=False, dialog=NS(kind='none'),
               taxi=NS(riding=False, visible=False),
               resources=NS(mana=100, max_mana=100, race_token='Scourge'),
               player=NS(guid='owner', health=300, max_health=300, dead=False,
                         in_combat=False, zone_name='Silverpine Forest'))
    where = NS(map_id=0, position=Vec3(0, 0, 0))
    known = set()
    searched = []
    network = NS(nodes_in_zone=lambda zone, team, *, known, map_id:
                 tuple(n for n in nodes if n.node_id not in known and n.map_id == map_id))
    db = NS(nearby=lambda map_id, position, radius: [
        searched.append(node_id) or s for node_id, s in
        [(0, s) for s in spawns if s.position.distance_to(position) <= radius]])
    monkeypatch.setattr(flightpath_discovery, 'discovery_context',
        lambda db_, memo, guid, log: (network, {MASTER.entry: MASTER}, known, None, ''))
    learned = []

    def default_learn(candidate, net, **kwargs):
        learned.append((candidate.node.node_id, kwargs['budget']))
        known.add(candidate.node.node_id)
        return True

    monkeypatch.setattr(flightpath_discovery, 'learn_flightmaster', learn or default_learn)
    args = NS(only='objectives', _continuous_training_check=True, _hunt_memory={})
    kwargs = dict(location=lambda: (state, where), cap=lambda: state, driver=NS(),
                  nav=NS(), db=db, pid=1, log=lambda _: None)
    return args, state, known, learned, searched, kwargs


def test_the_zone_sweep_walks_to_the_nearest_unlearned_node_in_the_zone(monkeypatch):
    # Silverpine's only bat sits a few hundred yards off the quest ground, which
    # is far enough that the 80 yard opportunistic search never sees it.
    args, state, known, learned, _, kwargs = sweep_world(monkeypatch,
        (node(10, 440.), node(11, 1500.)), [spawn(455.), spawn(1510.)])
    flightpath_discovery.discover_zone_flightpath(args, **kwargs)
    assert [node_id for node_id, _ in learned] == [10]
    assert learned[0][1] >= 440. / flightpath_discovery.WALK_YARDS_PER_SECOND
    flightpath_discovery.discover_zone_flightpath(args, **kwargs)
    assert [node_id for node_id, _ in learned] == [10, 11]
    assert known == {10, 11}


def test_a_node_without_one_clear_master_waits_instead_of_retrying_every_cycle(monkeypatch):
    args, state, known, learned, searched, kwargs = sweep_world(monkeypatch,
        (node(10, 440.),), [spawn(445.), spawn(450.)])
    flightpath_discovery.discover_zone_flightpath(args, **kwargs)
    assert learned == [] and known == set()
    memo = args._hunt_memory['owner']['flight_discovery']
    assert memo['zone_retry'][10] > 0
    searched.clear()
    flightpath_discovery.discover_zone_flightpath(args, **kwargs)
    assert searched == []


def test_a_refused_visit_is_retried_but_a_death_leaves_no_stamp(monkeypatch):
    args, state, known, learned, _, kwargs = sweep_world(monkeypatch,
        (node(10, 440.),), [spawn(455.)], learn=lambda candidate, net, **kw: None)
    flightpath_discovery.discover_zone_flightpath(args, **kwargs)
    memo = args._hunt_memory['owner']['flight_discovery']
    assert 0 < memo['zone_retry'][10] < float('inf')

    memo['zone_retry'].clear()

    def died(candidate, net, **kw):
        raise LiveControlError('Verified death')

    monkeypatch.setattr(flightpath_discovery, 'learn_flightmaster', died)
    with pytest.raises(LiveControlError):
        flightpath_discovery.discover_zone_flightpath(args, **kwargs)
    assert memo['zone_retry'] == {}


def test_the_zone_sweep_waits_for_a_healthy_quiet_moment(monkeypatch):
    args, state, known, learned, _, kwargs = sweep_world(monkeypatch,
        (node(10, 440.),), [spawn(455.)])
    state.player.health = 60
    flightpath_discovery.discover_zone_flightpath(args, **kwargs)
    state.player.health = 300
    state.player.in_combat = True
    flightpath_discovery.discover_zone_flightpath(args, **kwargs)
    assert learned == [] and known == set()


def visit_targets(monkeypatch):
    """Which door a flightmaster visit walks through."""
    from wotlkbuddy.questing import npc_visit, service_travel

    calls = []
    monkeypatch.setattr(flightpath_discovery, 'observe_flightmaster',
        lambda arrived, candidate, network, **kwargs: ((), None))
    monkeypatch.setattr(npc_visit, 'visit_npc',
        lambda **kwargs: calls.append('visit_npc') or NS())
    monkeypatch.setattr(service_travel, 'visit_service_npc',
        lambda **kwargs: calls.append('visit_service_npc') or NS())
    candidate = NS(node=NS(node_id=10, map_id=0, name='The Sepulcher, Silverpine Forest'),
                   master=NS(entry=2226, name='Karos Razok'),
                   spawn=NS(position=Vec3(0., 914., 0.)))
    known = set()
    network = NS(edges=())
    return calls, candidate, known, network


def test_a_far_node_travels_by_staged_service_trip_and_a_close_one_walks(monkeypatch):
    # visit_npc resolves a spawn within a 100 yard lookup: it can never aim at a
    # bat on the other side of the zone, which is exactly what the sweep does.
    calls, candidate, known, network = visit_targets(monkeypatch)
    state = sweep_state()
    driver = NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True)
    flightpath_discovery.learn_flightmaster(candidate, network, cap=lambda: state,
        driver=driver, nav=NS(), db=NS(), pid=1, owner='owner', known=known,
        store=None, realm='', log=lambda _: None, far=True)
    assert calls == ['visit_service_npc']
    flightpath_discovery.learn_flightmaster(candidate, network, cap=lambda: state,
        driver=driver, nav=NS(), db=NS(), pid=1, owner='owner', known=known,
        store=None, realm='', log=lambda _: None, far=False)
    assert calls == ['visit_service_npc', 'visit_npc']


def test_an_unreachable_flightmaster_defers_rather_than_stopping_the_phase(monkeypatch):
    # Live: 'No verified nearby spawn of Karos Razok (2226)' ended the objective
    # phase every cycle, so a run with no other executable objective just stood
    # there. An optional errand that cannot be done is not a reason to stop.
    from wotlkbuddy.questing import npc_visit

    calls, candidate, known, network = visit_targets(monkeypatch)
    state = sweep_state()
    driver = NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True)

    def missing_spawn(**kwargs):
        raise LiveControlError('No verified nearby spawn of Karos Razok (2226)')

    monkeypatch.setattr(npc_visit, 'visit_npc', missing_spawn)
    logs = []
    assert not flightpath_discovery.learn_flightmaster(candidate, network,
        cap=lambda: state, driver=driver, nav=NS(), db=NS(), pid=1, owner='owner',
        known=known, store=None, realm='', log=logs.append, far=False)
    assert any('Flight visit deferred' in line for line in logs)

    state.player.dead = True
    with pytest.raises(LiveControlError, match='No verified nearby spawn'):
        flightpath_discovery.learn_flightmaster(candidate, network, cap=lambda: state,
            driver=driver, nav=NS(), db=NS(), pid=1, owner='owner', known=known,
            store=None, realm='', log=lambda _: None, far=False)


def sweep_state():
    return NS(truncated=False, dialog=NS(kind='none'),
              taxi=NS(riding=False, visible=False),
              resources=NS(mana=100, max_mana=100, race_token='Scourge'),
              player=NS(guid='owner', health=300, max_health=300, dead=False,
                        in_combat=False, zone_name='Silverpine Forest'))


def test_a_talked_but_unverified_node_is_not_walked_back_to_this_run(monkeypatch):
    """Live 20261212-145837: Tras talked to Timothy Cunningham (which teaches
    the node), the map check failed, and 11 minutes later the sweep walked
    1080y back to him."""
    args, state, known, learned, _, kwargs = sweep_world(monkeypatch,
        (node(10, 440.),), [spawn(455.)], learn=lambda candidate, net, **kw: False)
    flightpath_discovery.discover_zone_flightpath(args, **kwargs)
    memo = args._hunt_memory['owner']['flight_discovery']
    assert memo['zone_retry'][10] == float('inf')


def test_completed_quests_are_handed_in_before_the_sweep(monkeypatch):
    """Live 20261212-145837: 32y from Gunther Arcanus with Return the Book done,
    the sweep walked him 1080y away to a flight master."""
    args, state, known, learned, _, kwargs = sweep_world(monkeypatch,
        (node(10, 440.),), [spawn(455.)])
    state.quests = (NS(quest_id=366, complete=True),)
    flightpath_discovery.discover_zone_flightpath(args, **kwargs)
    assert learned == []


def test_quests_nearer_than_the_flight_path_come_first(monkeypatch):
    """Live 20261226-233720: Zoram'gar at 3705 yards, his quest camp at 1014."""
    args, state, known, learned, _, kwargs = sweep_world(monkeypatch, (node(10, 440.),), [spawn(455.)])
    flightpath_discovery.discover_zone_flightpath(args, **kwargs, work_yards=lambda *_: 300.)
    assert learned == []
    flightpath_discovery.discover_zone_flightpath(args, **kwargs, work_yards=lambda *_: 900.)
    assert [n for n, _ in learned] == [10]


@pytest.mark.parametrize('known_before,learned', [(set(), True), ({9}, True), ({11}, False)])
def test_a_first_flight_path_opens_no_map_and_still_counts(monkeypatch, tmp_path, known_before, learned):
    """Live 20261226-233720, Vhulgra: nothing opened, twice, and every run would go back to her."""
    from wotlkbuddy.navigation.taxi_discovery import TaxiDiscoveryStore
    from wotlkbuddy.questing import npc_visit
    monkeypatch.setattr(npc_visit, 'visit_npc', lambda **_: NS())
    monkeypatch.setattr(flightpath_discovery, 'observe_flightmaster', lambda *_, **__: (frozenset(), None))
    store, known = TaxiDiscoveryStore(tmp_path/'taxi.json'), set(known_before)
    candidate = NS(node=node(10, 5.), master=MASTER, spawn=spawn(5.), approach_yards=5.)
    network = NS(edges=(NS(source=10, destination=11),))
    assert flightpath_discovery.learn_flightmaster(candidate, network, cap=lambda: NS(), driver=NS(), nav=NS(),
        db=NS(), pid=1, owner='owner', known=known, store=store, realm='r', log=lambda _: None) is False
    assert (10 in known) is learned and (10 in store.known('r', 'owner')) is learned


def test_he_does_not_leave_a_town_without_its_flight_path(monkeypatch):
    """A hand-in far away comes after the flight master of the town he is in, and one that did not answer is left."""
    args, state, known, learned, _, kwargs = sweep_world(monkeypatch, (node(10, 300.), node(11, 1500.)), [spawn(310.), spawn(1510.)])
    state.quests = (NS(quest_id=366, complete=True),)
    flightpath_discovery.discover_zone_flightpath(args, **kwargs)
    assert [n for n, _ in learned] == [10]
    flightpath_discovery.discover_zone_flightpath(args, **kwargs)
    assert [n for n, _ in learned] == [10]


def test_he_talks_to_a_far_flightmaster_before_anything_else(monkeypatch):
    """Live 20270101-163018: he stood before Tal in Thunder Bluff and walked off to the inn without a word."""
    from wotlkbuddy.questing import service_travel
    done, tal = [], spawn(275.)
    here = NS(map_id=0, position=Vec3(275., 0, 0))
    state = NS(player=NS(guid='owner', dead=False, in_combat=False), hearth=None)
    monkeypatch.setattr(service_travel, '_verified_spawn', lambda *a, **k: tal.position)
    monkeypatch.setattr(service_travel, 'guard_defense', lambda *a, **k: None)
    monkeypatch.setattr(service_travel, 'verified_live_position', lambda *a, **k: (1, here))
    monkeypatch.setattr('wotlkbuddy.questing.hearth_travel.consider_hearth', lambda s, w, *a, **k: (s, w))
    monkeypatch.setattr('wotlkbuddy.questing.npc_visit.visit_npc', lambda **k: done.append('at ' + k['npc_name']) or state)
    monkeypatch.setattr(service_travel, 'after_town_service', lambda s, **k: done.append('inn') or s)
    monkeypatch.setattr(flightpath_discovery, 'observe_flightmaster', lambda *a, **k: done.append('talk') or (frozenset({10}), None))
    monkeypatch.setattr(flightpath_discovery, 'show_activity_priority', lambda *a, **k: None)
    known, place = set(), NS(node=node(10, 275.), master=MASTER, spawn=tal, approach_yards=275.)
    assert flightpath_discovery.learn_flightmaster.__wrapped__(
        place, NS(edges=()), cap=lambda: state, driver=NS(), nav=None, db=None, pid=1, owner='owner', known=known,
        store=None, realm='', log=lambda _: None, far=True) is True
    assert done == ['at Flykeeper Montague', 'talk', 'inn'] and known == {10}
