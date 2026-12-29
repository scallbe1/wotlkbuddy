"""Known flight paths are flown when they beat walking; learned paths survive
the taxi map closing and survive the run."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.taxi_network import TaxiEdge, TaxiNetwork, TaxiNode
from wotlkbuddy.questing import flight_travel as ft
from wotlkbuddy.questing import flightpath_discovery as fd
from wotlkbuddy.questing.interaction import KeyboardQuestInput


def _typed_driver():
    driver = KeyboardQuestInput.__new__(KeyboardQuestInput)
    pressed = []
    driver._tap = lambda code, shifted=False, typing=False: pressed.append(code)
    driver.keyboard = NS(wow_is_foreground=lambda: True, emergency_stop_requested=lambda: False)
    driver.native_hud_enabled = True
    return driver, pressed

SEPULCHER = TaxiNode(10, 0, Vec3(473.9, 1533.9, 131.9), 'The Sepulcher, Silverpine Forest', (2224, 0))
UNDERCITY = TaxiNode(11, 0, Vec3(1567.0, 266.0, -43.0), 'Undercity, Tirisfal', (2224, 0))
NETWORK = TaxiNetwork({10: SEPULCHER, 11: UNDERCITY}, (TaxiEdge(1, 10, 11, 120, 1700.),))


class StraightNav:
    def find_path(self, map_id, start, end):
        return [start, end]


def _state(cash=5000):
    return NS(truncated=False, dialog=None, taxi=NS(riding=False, visible=False),
              player=NS(dead=False, in_combat=False, guid='me', health=100, max_health=100),
              resources=NS(money_copper=cash, race_token='Scourge', mana=1, max_mana=1))


def _driver(known):
    return NS(flight_memo={'catalog': (NETWORK, {}), 'db': object(), 'known': set(known)})


def test_flies_when_the_flight_saves_minutes():
    logs = []
    world = NS(map_id=0, position=Vec3(480, 1540, 132))
    far = Vec3(1500, 300, -40)
    choice = ft.plan_flight(_state(), world, far, driver=_driver({10, 11}), nav=StraightNav(), log=logs.append)
    assert choice is not None and (choice.source_id, choice.destination_id) == (10, 11)
    assert any('flying' in m for m in logs)


def test_walks_with_one_known_node_or_a_short_trip():
    world = NS(map_id=0, position=Vec3(480, 1540, 132))
    assert ft.plan_flight(_state(), world, Vec3(1500, 300, -40), driver=_driver({10}),
                          nav=StraightNav(), log=lambda m: None) is None
    assert ft.plan_flight(_state(), world, Vec3(600, 1500, 132), driver=_driver({10, 11}),
                          nav=StraightNav(), log=lambda m: None) is None


def test_walks_when_the_fare_is_not_affordable():
    world = NS(map_id=0, position=Vec3(480, 1540, 132))
    assert ft.plan_flight(_state(cash=150), world, Vec3(1500, 300, -40), driver=_driver({10, 11}),
                          nav=StraightNav(), log=lambda m: None) is None


def test_a_failed_booking_walks_and_is_not_retried_at_once(monkeypatch):
    driver = _driver({10, 11})
    driver.emergency_stop_requested = lambda: False
    driver.wow_is_foreground = lambda: True
    world = NS(map_id=0, position=Vec3(480, 1540, 132))
    state = _state()

    def broken(*a, **k):
        raise ft.LiveControlError('Taxi boarding not verified')
    monkeypatch.setattr(ft, 'fly', broken)
    logs = []
    out, where = ft.consider_flight(state, world, Vec3(1500, 300, -40), capture=lambda: state, driver=driver,
                                    nav=StraightNav(), world_position=lambda s: ('pid', world), pid='pid',
                                    log=logs.append)
    assert out is state and any('walking instead' in m for m in logs)
    assert ft.plan_flight(state, world, Vec3(1500, 300, -40), driver=driver, nav=StraightNav(),
                          log=lambda m: None) is None


@pytest.mark.parametrize('command', ['/run TakeTaxiNode(3)', '/run CloseTaxiMap()'])
def test_taxi_commands_pass_the_real_allowlist(command):
    driver, pressed = _typed_driver()
    driver.chat(command)
    assert pressed


@pytest.mark.parametrize('command', ['/run TakeTaxiNode(0)', '/run TakeTaxiNode(3);X()', '/click TaxiFrameCloseButton'])
def test_bad_taxi_commands_stay_rejected(command):
    driver, _ = _typed_driver()
    with pytest.raises(ValueError):
        driver.chat(command)


def test_a_stuck_taxi_map_no_longer_discards_the_learned_nodes():
    master = NS(name='Karos Razok', entry=2226)
    sent, logs = [], []
    stuck = NS(truncated=False, dead=False, taxi=NS(visible=True, riding=False),
               player=NS(guid='me', dead=False, in_combat=False, target_name='Karos Razok',
                         target_guid='0xF130000' + format(2226, '06X') + '000001'),
               dialog=None)
    driver = NS(chat=sent.append, emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True)
    import wotlkbuddy.questing.flightpath_discovery as mod
    original = mod.flightmaster_check
    mod.flightmaster_check = lambda m, o, d: (lambda s: s)
    try:
        fd.close_taxi_map(master, capture=lambda: stuck, driver=driver, owner='me', log=logs.append,
                          sleep=lambda s: None)
    finally:
        mod.flightmaster_check = original
    assert sent == ['/run CloseTaxiMap()']
    assert any('still open' in m for m in logs)


def test_learned_nodes_persist_without_a_realm_setting(monkeypatch, tmp_path):
    monkeypatch.delenv('WOTLKBUDDY_REALM', raising=False)
    monkeypatch.setattr(fd.Path, 'home', lambda: tmp_path)
    memo = {'catalog': (NETWORK, {})}
    context = fd.discovery_context(None, memo, 'me', lambda m: None)
    network, masters, known, store, realm = context
    assert store is not None and realm == 'default'


def test_flies_when_it_saves_over_thirty_seconds_like_copilotbuddy(monkeypatch):
    """CopilotBuddy flies when the full trip beats the walk by more than 30s;
    the old 60s rule walked a 45s saving."""
    a = TaxiNode(20, 0, Vec3(0, 0, 0), 'A', (2224, 0))
    b = TaxiNode(21, 0, Vec3(700, 0, 0), 'B', (2224, 0))
    network = TaxiNetwork({20: a, 21: b}, (TaxiEdge(2, 20, 21, 50, 840.),))  # 25s + 30s flight
    driver = NS(flight_memo={'catalog': (network, {}), 'db': object(), 'known': {20, 21}})
    world = NS(map_id=0, position=Vec3(0, 0, 0))
    choice = ft.plan_flight(_state(), world, Vec3(700, 0, 0), driver=driver, nav=StraightNav(),
                            log=lambda m: None)  # walk 100s
    assert choice is not None and choice.mode == 'flight'


def flying(monkeypatch, places, reasons):
    """consider_flight with a walk to the flight master that breaks off at `places` for `reasons`, then flies."""
    driver = _driver({10, 11})
    driver.emergency_stop_requested, driver.wow_is_foreground = lambda: False, lambda: True
    here, tries, state = [Vec3(480, 1540, 132)], [], _state()
    state.player.in_combat = False

    def fly(*a, **k):
        tries.append(1)
        if len(tries) <= len(reasons):
            here[0] = places[len(tries)-1]
            raise ft.LiveControlError(reasons[len(tries)-1])
        return state, NS(map_id=0, position=Vec3(1500, 300, -40))
    monkeypatch.setattr(ft, 'fly', fly)
    logs = []
    ft.consider_flight(state, NS(map_id=0, position=here[0]), Vec3(1500, 300, -40), capture=lambda: state,
                       driver=driver, nav=StraightNav(), pid='pid', log=logs.append,
                       world_position=lambda s: ('pid', NS(map_id=0, position=here[0])))
    return len(tries), any('walking instead' in m for m in logs)


DROP = 'NPC visit to Doras stopped: Terrain drop during turn (32.61 -> 30.35); fresh Detour replan required'


def test_a_step_down_on_the_way_does_not_cost_him_the_flight(monkeypatch):
    """Live 20261228-055726: 13 yards from Horthus he gave up the flight to Ratchet and set out on foot."""
    assert flying(monkeypatch, [Vec3(490, 1540, 132), Vec3(500, 1540, 132)], [DROP, DROP]) == (3, False)
    assert flying(monkeypatch, [Vec3(490, 1540, 132)]*2, [DROP, DROP]) == (2, True)        # stuck there
    assert flying(monkeypatch, [Vec3(490, 1540, 132)], ['Taxi boarding not verified']) == (1, True)


def test_he_sells_beside_the_flight_master_unless_he_is_on_a_sale(monkeypatch):
    calls = []
    driver = NS(sell_in_passing=lambda: calls.append(1) or 'sold', emergency_stop_requested=lambda: False,
                wow_is_foreground=lambda: True)
    assert ft.sell_before_boarding(driver, print) is True
    driver.sell_in_passing = lambda: None
    assert ft.sell_before_boarding(driver, print) is False
    driver.sell_in_passing, driver.vendor_trip_active = (lambda: calls.append(1)), True
    assert ft.sell_before_boarding(driver, print) is False and calls == [1]
    assert ft.sell_before_boarding(NS(), print) is False


def test_after_landing_he_flies_on_when_that_saves_time_too(monkeypatch):
    """Live 20261229-004432: Sun Rock Retreat to the Crossroads, then 5200 yards on foot past Camp Taurajo's flight."""
    node = lambda i, x: TaxiNode(i, 0, Vec3(x, 0, 0), str(i), (2224, 0))
    network = TaxiNetwork({1: node(1, 0), 2: node(2, 3000), 3: node(3, 6000)},
                          (TaxiEdge(1, 1, 2, 50, 3000.), TaxiEdge(2, 2, 3, 50, 3000.), TaxiEdge(3, 2, 1, 50, 3000.)))
    driver, flown = NS(flight_memo={'catalog': (network, {}), 'db': object(), 'known': {1, 2, 3}}), []

    def fly(state, source, target, **kw):
        flown.append((source.node_id, target.node_id))
        return state, NS(map_id=0, position=target.position)
    monkeypatch.setattr(ft, 'fly', fly)
    _, where = ft.consider_flight(_state(), NS(map_id=0, position=Vec3(0, 0, 0)), Vec3(6100, 0, 0), capture=_state,
                                  driver=driver, nav=StraightNav(), world_position=None, pid=1, log=lambda m: None)
    assert flown == [(1, 2), (2, 3)] and where.position.x == 6000
