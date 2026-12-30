"""Live 20261225-143150: 72 cycles in eight minutes on nearly full bags, then the run was over."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.professions.craft import Town
from wotlkbuddy.questing import merchant, service_travel, session_controller
from wotlkbuddy.questing import session_inventory as service
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
from wotlkbuddy.questing.npc_catalog import NpcDestination

OTT = NpcDestination('Ott', 3539, Vec3(671, 0, 0), 671, 'catalog', 'merchant')


def bags(free, **player):
    return NS(truncated=False, player=NS(**{**dict(guid='p', dead=False, in_combat=False), **player}),
              resources=NS(free_bag_slots=free), merchant_open=False, dialog=None)


def sell_from_durnholde(monkeypatch, free, hearth=lambda **_: False, **kw):
    visits = []
    monkeypatch.setattr(merchant, 'verified_live_position',
                        lambda s, pid: (pid, NS(position=Vec3(0, 0, 0), map_id=0)))
    monkeypatch.setattr(merchant, 'nearby_service_npcs', lambda *, radius, **_: (OTT,) if radius > 671 else ())
    monkeypatch.setattr('wotlkbuddy.questing.vendor_egress.vendor_hearth', hearth)
    monkeypatch.setattr(service_travel, 'visit_service_npc', lambda **k: visits.append(k))
    monkeypatch.setattr(merchant, 'sell_at_verified_merchant', lambda **k: k['npc_id'])
    sold = merchant.free_bag_space(
        profile=None, profiles_root='p', pid=1, capture=lambda: bags(free),
        driver=NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True),
        nav=None, spawns=NS(), **kw)
    return sold, visits


def test_with_full_bags_he_travels_to_the_nearest_merchant_however_far(monkeypatch):
    sold, visits = sell_from_durnholde(monkeypatch, 1)
    assert sold == 3539
    assert visits[0]['npc_id'] == 3539 and visits[0]['destination_hint'] == OTT.position
    assert visits[0]['visit'] is merchant.visit_npc and 'radius' not in visits[0]


def test_the_hearthstone_is_weighed_against_a_merchant_that_far_off(monkeypatch):
    """Live 20261228-144543: home to sell, 5300 yards from Camp Taurajo, as if no merchant were nearer."""
    known = []
    sell_from_durnholde(monkeypatch, 1, hearth=lambda **kw: known.append(kw['options']))
    assert known == [(OTT,)]


def test_two_free_slots_are_not_worth_that_journey(monkeypatch):
    with pytest.raises(EncounterRouteUnavailable, match='no merchant'):
        sell_from_durnholde(monkeypatch, 2)
    assert sell_from_durnholde(monkeypatch, 1, local_only=True) == (None, [])


def ensure(monkeypatch, free, **kw):
    def none_near(**_):
        raise EncounterRouteUnavailable('Full bags: no merchant')
    monkeypatch.setattr(service, 'free_bag_space', none_near)
    said = []
    result = service.SessionInventory({}).ensure_reward_space(
        quest_profile=NS(min_free_bag_slots=2), profiles_root='p', pid=1, cap=None, driver=NS(), nav=None,
        db=None, location=lambda: (bags(free), None), hud=NS(set=lambda **_: None),
        set_native_status=lambda *_: None, log=said.append, **kw)
    return result, said


def test_with_two_free_slots_he_goes_on_questing(monkeypatch):
    result, said = ensure(monkeypatch, 2)
    assert result is None and 'will do for now' in said[-1]
    with pytest.raises(service.BagSpaceBlocked):
        ensure(monkeypatch, 1)
    with pytest.raises(EncounterRouteUnavailable):
        ensure(monkeypatch, 2, force_sale=True)


@pytest.mark.parametrize('free, sells', [(2, 1), (9, 1), (10, 0)])
def test_he_empties_his_bags_before_leaving_town(free, sells):
    calls = []
    town = Town.__new__(Town)
    town.cap, town.log = lambda: bags(free), lambda _: None
    town.driver = NS(service_bag_pressure=calls.append)
    town.sell_here()
    assert len(calls) == sells


class Clock:
    def __init__(self):
        self.now, self.slept = 0., 0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now, self.slept = self.now+seconds, self.slept+seconds


def session(monkeypatch, state):
    clock, said = Clock(), []
    monkeypatch.setattr(session_controller, 'time', clock)
    monkeypatch.setattr(session_controller, 'log_console', said.append)
    monkeypatch.setattr(session_controller, 'WindowsKeyboard',
                        lambda: NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True))
    monkeypatch.setattr(session_controller, 'capture_monitor', lambda _: state())
    game = session_controller.QuestSession(NS(monitor=0, auto_minutes=360, max_cycles=80), None, None, 0.)
    return game, clock, said


def test_cycles_that_end_at_once_are_spread_out(monkeypatch):
    game, clock, said = session(monkeypatch, lambda: bags(2))
    waits = []
    for _ in range(12):
        before = clock.slept
        game.pause_after_empty_cycles()
        waits.append(clock.slept-before)
        clock.now += 3.5
    assert waits == [0, 0, 0, 10, 20, 30, 40, 50, 60, 60, 60, 60]
    game.quest_ids.append(498)
    before = clock.slept
    game.pause_after_empty_cycles()
    assert clock.slept == before and game.quick_cycles == 0
    clock.now += 400
    game.pause_after_empty_cycles()
    assert game.quick_cycles == 0


def unreadable():
    raise LiveControlError('no frame')


@pytest.mark.parametrize('state', [lambda: bags(2, in_combat=True), lambda: bags(2, dead=True), unreadable])
def test_an_attack_ends_the_pause(monkeypatch, state):
    game, clock, _ = session(monkeypatch, state)
    game.quick_cycles, game.cycle_mark = 7, (0., (0, 0))
    game.pause_after_empty_cycles()
    assert clock.slept == 1


@pytest.mark.parametrize('why', ['no forward progress during continuous ghost movement',
                                 'Unexpected movement during wall backtrack', 'something new'])
def test_a_merchant_behind_a_shut_gate_is_not_tried_again_and_again(monkeypatch, why):
    """Live 20261230-022238: 78 times to the same merchant in the Hall of Legends, 50 minutes."""
    monkeypatch.setattr(merchant, 'STUCK_ON_THE_WAY', [])
    hall = [NpcDestination(n, i, Vec3(x, 0, 0), x, 'catalog', 'merchant')
            for i, (n, x) in enumerate([('Teena', 40), ('Next door', 60), ('Down the street', 180)], 1)]
    tried = []

    def visit(*, npc_name, **_):
        tried.append(npc_name)
        if npc_name != 'Down the street':
            raise LiveControlError(f'NPC visit to {npc_name} stopped: {why}')
    state = bags(1)
    monkeypatch.setattr(merchant, 'verified_live_position', lambda s, pid: (pid, NS(position=Vec3(0, 0, 0), map_id=1)))
    monkeypatch.setattr(merchant, 'nearby_service_npcs', lambda **_: tuple(hall))
    monkeypatch.setattr('wotlkbuddy.questing.vendor_egress.vendor_hearth', lambda **_: False)
    monkeypatch.setattr(merchant, 'visit_npc', visit)
    monkeypatch.setattr(merchant, 'sell_at_verified_merchant', lambda **k: k['npc_id'])
    sell = lambda: merchant.free_bag_space(
        profile=None, profiles_root='p', pid=1, capture=lambda: state, nav=None, spawns=NS(),
        driver=NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True))
    assert sell() == 3 and tried == ['Teena', 'Down the street']
    assert sell() == 3 and tried[2:] == ['Down the street']


def test_other_trouble_on_the_way_still_ends_the_trip(monkeypatch):
    monkeypatch.setattr(merchant, 'STUCK_ON_THE_WAY', [])
    assert merchant.got_stuck('NPC visit to X stopped: Backtracked but fresh Detour route unavailable: y')
    assert not merchant.got_stuck('Aggro/combat detected')
