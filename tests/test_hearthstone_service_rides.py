"""Hearthstone bind/ride behaviour: verified gossip bind, verified teleport,
fail-open walking fallback, and the HS telemetry row."""
import unittest
from dataclasses import replace
from itertools import count

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.hearth import (
    HearthRideUnavailable, bind_hearth_at_innkeeper, ride_hearthstone, stone_slot)
from wotlkbuddy.live.codec import (
    GossipServiceOption, HearthState, TelemetryError, parse_payload)
from wotlkbuddy.live.world_position import WorldPosition

GUID = '0x000000000000025F'
INN_GUID = '0xF130001638000000'          # entry 5688 = Innkeeper Renee
STONE = (0, 5, 6948, 20)

_BASE = (b'P\tAarr\t' + GUID.encode() +
         b'\t4\t60\t60\t0\t0\t0.4\t0.6\t2\t12\tDeathknell\t\t\n'
         b'T\t1919\t12\t12\t0\t1\t1\t0\t3\n')


def state(sequence=1, *, hearth=HearthState(0, 0),
          bags=(STONE,), dialog=None, services=(), complete=False):
    return replace(
        parse_payload(_BASE, sequence),
        sequence=sequence, truncated=False, hearth=hearth,
        bag_candidates=bags, dialog=dialog,
        gossip_services=services, gossip_services_complete=complete)


def location(x, y, map_id=0):
    return WorldPosition(player_guid=GUID, map_id=map_id, x=x, y=float(y), z=30.0,
                         facing_rad=0.0, objects_scanned=0)


class FakeClock:
    def __init__(self, start=0.0, step=1.0):
        self.value = start
        self.step = step

    def __call__(self):
        self.value += self.step
        return self.value


class FakeDriver:
    def __init__(self, *, foreground=True):
        self.sent = []
        self.interacted = 0
        self._foreground = foreground

    def chat(self, text):
        self.sent.append(text)

    def interact(self):
        self.interacted += 1

    def wow_is_foreground(self):
        return self._foreground

    def emergency_stop_requested(self):
        return False

    def remember_defeated(self, state):
        return None


def scripted(states):
    """capture() walking a script; the final entry repeats forever."""
    ticks = count()

    def capture():
        return states[min(next(ticks), len(states) - 1)]
    return capture


class TelemetryRow(unittest.TestCase):
    def test_absent_row_means_unknown_hearth(self):
        self.assertIsNone(parse_payload(_BASE, 1).hearth)

    def test_bound_ready_and_unbound_cooling_rows(self):
        bound = parse_payload(_BASE + b'HS\t0\t0\n', 2)
        self.assertEqual(bound.hearth, HearthState(0, 0))
        other = parse_payload(_BASE + b'HS\t1\t433\n', 3)
        self.assertEqual(other.hearth, HearthState(1, 433))
        unbound = parse_payload(_BASE + b'HS\t-1\t-1\n', 4)
        self.assertEqual(unbound.hearth, HearthState(None, None))

    def test_repeated_or_malformed_rows_rejected(self):
        with self.assertRaises(TelemetryError):
            parse_payload(_BASE + b'HS\t0\t0\nHS\t0\t0\n', 5)
        with self.assertRaises(TelemetryError):
            parse_payload(_BASE + b'HS\tx\t0\n', 6)
        with self.assertRaises(TelemetryError):
            parse_payload(_BASE + b'HS\t0\t99999\n', 7)


class StoneSlot(unittest.TestCase):
    def test_slot_only_when_stone_in_bags(self):
        self.assertEqual(stone_slot(state()), (0, 5))
        self.assertIsNone(stone_slot(state(bags=((0, 5, 42510, 20),))))


class Ride(unittest.TestCase):
    dest = Vec3(2259.0, 275.0, 70.0)

    def setUp(self):
        self.memory: dict = {'bind_entry': 5688, 'bind_map': 0}
        self.driver = FakeDriver()
        self.log = []
        positions = iter([location(-5.0, -942.0), location(2270.0, 290.0)])
        self.world_position = lambda s: (1, next(positions))

    def _ride(self, states):
        return ride_hearthstone(
            dest=self.dest, memory=self.memory, capture=scripted(states),
            driver=self.driver, world_position=self.world_position,
            log=self.log.append, sleep=lambda _s: None, now=FakeClock())

    def test_verified_teleport_returns_landed_state(self):
        landed = self._ride([state(1), state(2)])
        self.assertEqual(landed.sequence, 2)
        self.assertEqual(self.driver.sent, ['/use 0 5'])
        self.assertIn('arrival verified', ' '.join(self.log))

    def test_cooling_stone_walks(self):
        cooling = state(1, hearth=HearthState(0, 1500))
        with self.assertRaises(HearthRideUnavailable):
            self._ride([cooling, state(2)])
        self.assertEqual(self.driver.sent, [])

    def test_unbound_memory_walks(self):
        self.memory['bind_entry'] = None
        with self.assertRaises(HearthRideUnavailable):
            self._ride([state(1), state(2)])

    def test_short_walk_skips_stone(self):
        near = lambda s: (1, location(2280.0, 300.0))
        with self.assertRaises(HearthRideUnavailable):
            ride_hearthstone(dest=self.dest, memory=self.memory,
                capture=scripted([state(1)]), driver=self.driver,
                world_position=near, log=self.log.append,
                sleep=lambda _s: None, now=FakeClock())

    def test_350_yard_trip_rides_stone(self):
        # ~350 yd costs about a minute of running, so the ~15 s
        # cast-and-land wins even against the 30 minute cooldown.
        positions = iter([location(2259.0, -75.0), location(2270.0, 290.0)])
        landed = ride_hearthstone(dest=self.dest, memory=self.memory,
            capture=scripted([state(1), state(2)]), driver=self.driver,
            world_position=lambda s: (1, next(positions)),
            log=self.log.append, sleep=lambda _s: None, now=FakeClock())
        self.assertEqual(landed.sequence, 2)
        self.assertEqual(self.driver.sent, ['/use 0 5'])

    def test_unobserved_teleport_forgets_bind_point(self):
        stuck = lambda s: (1, location(-5.0, -942.0))
        with self.assertRaises(HearthRideUnavailable):
            ride_hearthstone(dest=self.dest, memory=self.memory,
                capture=scripted([state(1), state(2)]), driver=self.driver,
                world_position=stuck, log=self.log.append,
                sleep=lambda _s: None, now=FakeClock(0.0, 3.0))
        self.assertNotIn('bind_entry', self.memory)


class Bind(unittest.TestCase):
    def setUp(self):
        self.memory: dict = {}
        self.driver = FakeDriver()
        self.log = []

    def _bind(self, states):
        return bind_hearth_at_innkeeper(
            npc_name='Innkeeper Renee', npc_id=5688, map_id=0,
            memory=self.memory, capture=scripted(states), driver=self.driver,
            log=self.log.append, sleep=lambda _s: None, now=FakeClock(0.0, .5))

    def test_verified_gossip_bind_records_inn(self):
        greeting = state(1)
        targeted = replace(greeting, sequence=2,
                           player=replace(greeting.player,
                                          target_guid=INN_GUID,
                                          target_name='Innkeeper Renee'))
        inn_option = GossipServiceOption(2, 'innkeeper', 'Make this inn your home.')
        browse = GossipServiceOption(3, 'vendor', 'Let me browse your goods.')
        gossip = replace(targeted, sequence=3, dialog=type(
            'D', (), {'kind': 'gossip'})(),
            gossip_services=(inn_option, browse), gossip_services_complete=True)
        bound = replace(gossip, sequence=4, hearth=HearthState(0, 1800))
        result = self._bind([greeting, targeted, targeted, gossip, bound])
        self.assertEqual(self.memory, {'bind_entry': 5688, 'bind_map': 0})
        self.assertIn('/run SelectGossipOption(2)', self.driver.sent)
        self.assertIn('/run CloseGossip()', self.driver.sent)
        self.assertEqual(result.sequence, 4)

    def test_ambiguous_inn_options_refuse_selection(self):
        greeting = state(1)
        targeted = replace(greeting, sequence=2,
                           player=replace(greeting.player,
                                          target_guid=INN_GUID,
                                          target_name='Innkeeper Renee'))
        home = GossipServiceOption(1, 'quest', 'Make this inn your home.')
        home2 = GossipServiceOption(2, 'innkeeper', 'Make this inn your home.')
        gossip = replace(targeted, sequence=3, dialog=type(
            'D', (), {'kind': 'gossip'})(),
            gossip_services=(home, home2), gossip_services_complete=True)
        with self.assertRaises(HearthRideUnavailable):
            self._bind([greeting, targeted, targeted, gossip])
        self.assertEqual(self.memory, {})

    def test_missing_bind_confirmation_raises_without_memory(self):
        greeting = state(1)
        targeted = replace(greeting, sequence=2,
                           player=replace(greeting.player,
                                          target_guid=INN_GUID,
                                          target_name='Innkeeper Renee'))
        inn_option = GossipServiceOption(2, 'innkeeper', 'Make this inn your home.')
        gossip = replace(targeted, sequence=3, dialog=type(
            'D', (), {'kind': 'gossip'})(),
            gossip_services=(inn_option,), gossip_services_complete=True)
        unbound = replace(gossip, sequence=4, hearth=HearthState(None, None))
        with self.assertRaises(HearthRideUnavailable):
            self._bind([greeting, targeted, targeted, gossip, unbound])
        self.assertEqual(self.memory, {})

    def test_home_bind_popup_accept_is_typed(self):
        greeting = state(1)
        targeted = replace(greeting, sequence=2,
                           player=replace(greeting.player,
                                          target_guid=INN_GUID,
                                          target_name='Innkeeper Renee'))
        inn_option = GossipServiceOption(2, 'innkeeper', 'Make this inn your home.')
        gossip = replace(targeted, sequence=3, dialog=type(
            'D', (), {'kind': 'gossip'})(),
            gossip_services=(inn_option,), gossip_services_complete=True)
        # The client renders the confirmation as a StaticPopup: telemetry
        # never shows it, but the closed gossip frame is the cue, and the
        # hearthstone row flipping to bound is the full stop.
        dismissed = replace(gossip, sequence=4, dialog=None,
                            gossip_services=(), gossip_services_complete=False,
                            hearth=HearthState(None, None))
        bound = replace(dismissed, sequence=5, hearth=HearthState(0, 1800))
        self._bind([greeting, targeted, targeted, gossip, dismissed,
                    dismissed, bound])
        popup = [line for line in self.driver.sent if 'StaticPopup' in line]
        self.assertEqual(len(popup), 8)
        self.assertEqual(popup[0], '/click StaticPopup1Button1')
        self.assertEqual(popup[-1], '/click StaticPopup4Button1')
        self.assertEqual(self.memory, {'bind_entry': 5688, 'bind_map': 0})

    def test_staticpopup_accept_clicks_pass_chat_whitelist(self):
        from wotlkbuddy.questing.interaction import KeyboardQuestInput
        quest_input = KeyboardQuestInput.__new__(KeyboardQuestInput)
        quest_input._tap = lambda code, shifted=False, typing=False: None
        for i in range(1, 5):
            quest_input.chat(f'/click StaticPopup{i}Button1')
        self.assertRaises(ValueError, quest_input.chat,
                          '/run if true then end')

    def test_home_confirm_gossip_option_is_accepted(self):
        greeting = state(1)
        targeted = replace(greeting, sequence=2,
                           player=replace(greeting.player,
                                          target_guid=INN_GUID,
                                          target_name='Innkeeper Renee'))
        inn_option = GossipServiceOption(2, 'innkeeper', 'Make this inn your home.')
        gossip = replace(targeted, sequence=3, dialog=type(
            'D', (), {'kind': 'gossip'})(),
            gossip_services=(inn_option,), gossip_services_complete=True)
        accept = GossipServiceOption(1, 'close', 'Accept')
        cancel = GossipServiceOption(2, 'close', 'Cancel')
        confirming = replace(gossip, sequence=4, gossip_services=(accept, cancel),
                             hearth=HearthState(None, None))
        bound = replace(confirming, sequence=5, dialog=None,
                        gossip_services=(), gossip_services_complete=False,
                        hearth=HearthState(0, 1800))
        result = self._bind([greeting, targeted, targeted, gossip,
                             confirming, bound])
        self.assertEqual(self.memory, {'bind_entry': 5688, 'bind_map': 0})
        self.assertIn('/run SelectGossipOption(1)', self.driver.sent)
        self.assertIn('confirming the new home bind', ' '.join(self.log))
        self.assertEqual(result.hearth, HearthState(0, 1800))


class AfterService(unittest.TestCase):
    def test_missing_memory_is_transparent(self):
        from wotlkbuddy.questing.service_travel import after_town_service
        current = state(1)
        driver = FakeDriver()
        out = after_town_service(current, memory=None, map_id=0, spawns=None,
                                 capture=lambda: current, driver=driver,
                                 world_position=lambda s: (1, location(0, 0)),
                                 guard=lambda s: None, log=lambda m: None,
                                 now=FakeClock(), sleep=lambda _s: None)
        self.assertIs(out, current)

    def test_bind_attempt_retargets_service_npc_after_skip(self):
        from unittest import mock
        from wotlkbuddy.questing import service_travel
        current = state(1)
        retargeted = []
        with mock.patch.object(service_travel, 'town_innkeeper',
                               return_value={'name': 'Innkeeper Renee',
                                             'entry': 5688}), \
             mock.patch.object(service_travel, 'bind_hearth_at_innkeeper',
                               side_effect=HearthRideUnavailable(
                                   'Innkeeper Renee: no gossip frame opened')):
            out = service_travel.after_town_service(
                current, memory={}, map_id=0, spawns=None,
                capture=lambda: current, driver=FakeDriver(),
                world_position=lambda s: (1, location(0, 0)),
                guard=lambda s: None, log=lambda m: None,
                now=FakeClock(), sleep=lambda _s: None,
                retarget=lambda: retargeted.append(1) or state(2))
        self.assertEqual(retargeted, [1])
        self.assertIsNot(out, current)

    def test_bind_walk_reaches_innkeeper_before_binding(self):
        from unittest import mock
        from wotlkbuddy.game.types import Vec3
        from wotlkbuddy.questing import npc_visit, service_travel
        current = state(1)
        inn = {'name': 'Innkeeper Renee', 'entry': 5688,
               'position': Vec3(2216.0, 304.0, 35.0)}
        walked = []
        with mock.patch.object(service_travel, 'town_innkeeper',
                               return_value=inn), \
             mock.patch.object(npc_visit, 'visit_npc',
                               side_effect=lambda **kw: walked.append(kw) or current), \
             mock.patch.object(service_travel, 'bind_hearth_at_innkeeper',
                               return_value=current):
            service_travel.after_town_service(
                current, memory={}, map_id=0, spawns='SP',
                capture=lambda: current, driver=FakeDriver(),
                world_position=lambda s: (1, location(0, 0)),
                guard=lambda s: None, log=lambda m: None,
                now=FakeClock(), sleep=lambda _s: None, nav='NAV')
        self.assertEqual(len(walked), 1)
        self.assertEqual(walked[0]['npc_id'], 5688)
        self.assertEqual(walked[0]['destination_hint'], inn['position'])
        self.assertEqual(walked[0]['nav'], 'NAV')

    def test_bind_success_retargets_service_npc(self):
        from unittest import mock
        from wotlkbuddy.questing import service_travel
        current = state(1)
        retargeted = []
        with mock.patch.object(service_travel, 'town_innkeeper',
                               return_value={'name': 'Innkeeper Renee',
                                             'entry': 5688}), \
             mock.patch.object(service_travel, 'bind_hearth_at_innkeeper',
                               return_value=state(2)):
            out = service_travel.after_town_service(
                current, memory={}, map_id=0, spawns=None,
                capture=lambda: current, driver=FakeDriver(),
                world_position=lambda s: (1, location(0, 0)),
                guard=lambda s: None, log=lambda m: None,
                now=FakeClock(), sleep=lambda _s: None,
                retarget=lambda: retargeted.append(1) or state(3))
        self.assertEqual(retargeted, [1])

    def test_no_bind_attempt_means_no_retarget(self):
        from unittest import mock
        from wotlkbuddy.questing import service_travel
        current = state(1)
        retargeted = []
        with mock.patch.object(service_travel, 'town_innkeeper',
                               return_value=None):
            out = service_travel.after_town_service(
                current, memory={}, map_id=0, spawns=None,
                capture=lambda: current, driver=FakeDriver(),
                world_position=lambda s: (1, location(0, 0)),
                guard=lambda s: None, log=lambda m: None,
                now=FakeClock(), sleep=lambda _s: None,
                retarget=lambda: retargeted.append(1))
        self.assertEqual(retargeted, [])
        self.assertIs(out, current)


class BindDriver(FakeDriver):
    def __init__(self, memory):
        super().__init__()
        self.hearth_memory = memory


def _bind_env(*, hearth, inn=True, bind_error=None):
    """Run ensure_hearth_bound with a scripted stone and inn availability."""
    from unittest import mock
    from wotlkbuddy.questing import hearth as hearth_module
    from wotlkbuddy.questing import npc_visit as npc_visit_module
    calls = []
    logs = []
    clock = [1000.0]
    memory = {}
    driver = BindDriver(memory)
    frames = state(1, hearth=hearth)
    def visit(**kw):
        calls.append('visit')
    def bind(**kw):
        calls.append('bind')
        if bind_error is not None:
            raise bind_error
        kw['memory']['bind_entry'] = kw['npc_id']
        kw['memory']['bind_map'] = kw['map_id']
    with mock.patch.object(hearth_module, 'town_innkeeper',
                           return_value=(dict(entry=5688, name='Innkeeper Renee',
                                              position=location(2221.0, -51.0).position)
                                         if inn else None)), \
         mock.patch.object(hearth_module, 'bind_hearth_at_innkeeper', bind), \
         mock.patch.object(npc_visit_module, 'visit_npc', visit):
        result = hearth_module.ensure_hearth_bound(
            cap=lambda: frames, driver=driver, nav=object(), spawns=None,
            location=lambda: (frames, location(2220.0, -50.0)),
            pid=1, log=logs.append, now=lambda: clock[0],
            sleep=lambda _s: None)
    return result, memory, calls, logs


def test_unbound_stone_in_town_walks_and_binds():
    result, memory, calls, logs = _bind_env(hearth=HearthState(None, None))
    assert result is True
    assert calls == ['visit', 'bind']
    assert memory['bind_entry'] == 5688 and memory['bind_map'] == 0
    assert any('Hearthstone unbound: walking' in line for line in logs)
    assert any('bind map 0' in line for line in logs)


def test_bound_stone_records_memory_without_walking():
    result, memory, calls, logs = _bind_env(hearth=HearthState(0, 433))
    assert result is False
    assert calls == []
    assert memory['bind_entry'] == 'known' and memory['bind_map'] == 0
    assert any('already bound to map 0' in line for line in logs)


def test_stone_without_telemetry_row_never_walks():
    result, memory, calls, logs = _bind_env(hearth=None)
    assert result is False and calls == [] and 'bind_attempt' not in memory


def test_failed_bind_throttles_next_cycle():
    result, memory, calls, logs = _bind_env(
        hearth=HearthState(None, None),
        bind_error=HearthRideUnavailable('gossip frame never opened'))
    assert result is False
    assert memory.get('bind_entry') is None
    assert 'bind_attempt' in memory
    assert any('Hearthstone bind skipped' in line for line in logs)


def test_far_from_any_inn_does_not_walk():
    result, memory, calls, logs = _bind_env(
        hearth=HearthState(None, None), inn=False)
    assert result is False and calls == [] and 'bind_attempt' not in memory


if __name__ == '__main__':
    unittest.main()


def test_plain_valueerror_from_bind_never_ends_the_run():
    # Run 8 crash: the chat whitelist raises plain ValueError (no
    # LiveControlError family) for unapproved commands; a bind phase that
    # only catches LiveControlError let it kill the whole quest run.
    result, memory, calls, logs = _bind_env(
        hearth=HearthState(None, None),
        bind_error=ValueError(
            'Only verified quest-targeting and fixed quest API commands '
            'are allowed'))
    assert result is False
    assert 'bind_attempt' in memory
    assert any('Hearthstone bind skipped' in line for line in logs)


class BindLocationName(unittest.TestCase):
    """The 3.3.5 client reports the home bind only via GetBindLocation:
    GetHearthstoneInfo (4.x+) and GetHomeContinent/GetHomeZone (Vanilla/
    TBC) are both absent, which is why the bind in run 20261129-162321
    succeeded in the game but was never observable by the bot."""

    def test_fourth_column_reports_bind_town_name(self):
        row = parse_payload(_BASE + b'HS\t-1\t-1\tBrill\n', 2)
        self.assertEqual(row.hearth, HearthState(None, None, 'Brill'))

    def test_three_column_row_keeps_empty_name(self):
        row = parse_payload(_BASE + b'HS\t-1\t0\n', 2)
        self.assertEqual(row.hearth, HearthState(None, 0, ''))

    def test_confirms_bind_by_town_name_flip_alone(self):
        # Map id stays -1 forever on this client; the only proof is the
        # reported town changing after the inn option.
        greeting = state(1, hearth=HearthState(None, 0, 'The Undercity'))
        targeted = replace(greeting, sequence=2,
                           player=replace(greeting.player,
                                          target_guid=INN_GUID,
                                          target_name='Innkeeper Renee'))
        inn_option = GossipServiceOption(2, 'innkeeper', 'Make this inn your home.')
        gossip = replace(targeted, sequence=3, dialog=type(
            'D', (), {'kind': 'gossip'})(),
            gossip_services=(inn_option,), gossip_services_complete=True)
        bound = replace(gossip, sequence=4, hearth=HearthState(None, 1800, 'Brill'))
        memory, driver, log = {}, FakeDriver(), []
        bind_hearth_at_innkeeper(
            npc_name='Innkeeper Renee', npc_id=5688, map_id=0, memory=memory,
            capture=scripted([greeting, targeted, targeted, gossip, bound]),
            driver=driver, log=log.append, sleep=lambda _s: None,
            now=FakeClock(0.0, .5))
        self.assertEqual(memory, {'bind_entry': 5688, 'bind_map': 0,
                                  'observed_bind_name': 'brill'})

    def _ensure(self, frame, *, entry=5688):
        from unittest import mock
        from wotlkbuddy.game.types import Vec3
        from wotlkbuddy.questing import hearth as hearth_mod, npc_visit
        driver = FakeDriver()
        driver.hearth_memory = {}
        log = []
        visited = []
        inn = {'name': 'Innkeeper Renee', 'entry': entry,
               'position': Vec3(2216.0, 304.0, 35.0)}
        with mock.patch.object(hearth_mod, 'town_innkeeper',
                               return_value=inn), \
             mock.patch.object(npc_visit, 'visit_npc',
                               side_effect=lambda **kw: visited.append(kw)), \
             mock.patch.object(hearth_mod, 'bind_hearth_at_innkeeper',
                               side_effect=lambda **kw: visited.append(
                                   {'bind': kw.get('npc_id')})):
            walked = hearth_mod.ensure_hearth_bound(
                cap=lambda: frame, driver=driver, nav='NAV', spawns='SP',
                location=lambda: (frame, location(2216.0, 304.0)),
                pid=1, log=log.append)
        return walked, driver.hearth_memory, log, visited

    def test_expected_town_reported_means_no_walk(self):
        # The realm reports Renee's bind as "Gallows' End Tavern" — a
        # subzone name no prose of mine contains (the operator's naming
        # correction).  The stone reporting the expected town is proof to
        # stand still AND settle the entry, so the next town service does
        # not walk here again.
        frame = state(1, hearth=HearthState(None, 0, "Gallows' End Tavern"))
        walked, memory, log, visited = self._ensure(frame)
        self.assertFalse(walked)
        self.assertEqual(visited, [])
        self.assertEqual(memory['bind_map'], 0)
        self.assertEqual(memory['bind_entry'], 5688)
        joined = ' '.join(log)
        self.assertIn('already bound to map 0 (Gallows\' End Tavern)', joined)
        self.assertNotIn('walking to', joined)

    def test_prose_town_name_does_not_satisfy_the_innkeeper(self):
        # Regression (run 20261129-172314): 'Brill' came from my prompt,
        # not from the realm.  A town name may only satisfy verification
        # when the realm itself reports it for this innkeeper.
        frame = state(1, hearth=HearthState(None, 0, 'Brill'))
        walked, memory, log, visited = self._ensure(frame)
        self.assertIn('Hearthstone is bound to "Brill"; walking', ' '.join(log))
        self.assertEqual([v['npc_id'] for v in visited[:1]], [5688])

    def test_a_set_stone_is_not_moved_to_thunder_bluff(self):
        # Live 20270101-181833: set to Ratchet beside his quests, and he started the run beside Innkeeper Pala.
        walked, memory, log, visited = self._ensure(state(1, hearth=HearthState(None, 0, 'Ratchet')), entry=6746)
        self.assertFalse(walked)
        self.assertEqual(visited, [])

    def test_spawn_bind_is_reset_to_the_quest_town(self):
        frame = state(1, hearth=HearthState(None, 0, 'The Undercity'))
        walked, memory, log, visited = self._ensure(frame)
        self.assertIn('Hearthstone is bound to "The Undercity"; walking',
                      ' '.join(log))
        self.assertEqual([v['npc_id'] for v in visited[:1]], [5688])

    def test_unknown_town_counts_bound_but_resolves_no_map(self):
        # An innkeeper with no required town accepts any reported bind.
        frame = state(1, hearth=HearthState(None, 0, 'Sunken Ring'))
        walked, memory, log, visited = self._ensure(frame, entry=16445)
        self.assertFalse(walked)
        self.assertEqual(visited, [])
        self.assertNotIn('bind_map', memory)
        self.assertIn('map not resolved', ' '.join(log))

    def test_ride_ready_from_bind_name_alone(self):
        # After a restart memory re-resolves Brill to map 0; the frame has
        # no map id ever, so name resolution is the only readiness proof.
        memory = {'bind_entry': 5688, 'bind_map': 0}
        driver = FakeDriver()
        log = []
        positions = iter([location(-5.0, -942.0), location(2270.0, 290.0)])
        bound = state(1, hearth=HearthState(None, 0, 'Brill'))
        ride_hearthstone(dest=Vec3(2259.0, 275.0, 70.0), memory=memory,
                         capture=scripted([bound, state(2)]), driver=driver,
                         world_position=lambda s: (1, next(positions)),
                         log=log.append, sleep=lambda _s: None,
                         now=FakeClock())
        self.assertEqual(driver.sent, ['/use 0 5'])


def test_actual_hearthstone_slot_is_independent_of_equippable_bags():
    observed=parse_payload(_BASE + b"HS\t-1\t0\tGallows' End Tavern\t0\t16\n", 2)
    assert observed.hearth==HearthState(None,0,"Gallows' End Tavern",0,16)
    assert observed.bag_candidates==()
    assert stone_slot(observed)==(0,16)


def test_invalid_hearthstone_slot_rejected():
    with unittest.TestCase().assertRaises(TelemetryError):
        parse_payload(_BASE + b'HS\t0\t0\tBrill\t5\t37\n', 2)


def test_hearth_loading_frames_then_immediate_arrival():
    from wotlkbuddy.live.capture import TransientFrameUnavailable
    from unittest.mock import Mock
    driver=FakeDriver()
    clock=FakeClock(step=.5)
    cap=Mock(side_effect=[state(1),TransientFrameUnavailable('loading'),
                          TransientFrameUnavailable('loading'),state(2)])
    positions=iter([location(-5,-942),location(2270,290)])
    pauses=[]
    result=ride_hearthstone(dest=Ride.dest,memory={'bind_entry':5688,'bind_map':0},
        capture=cap,driver=driver,world_position=lambda s:(1,next(positions)),
        log=lambda s:None,sleep=pauses.append,now=clock)
    assert result.sequence==2
    assert cap.call_count==4
    assert pauses==[.25,.25,.25]
    assert driver.sent==['/use 0 5']
    assert clock.value<5


def test_hearth_loading_timeout_cannot_resume_walking():
    from wotlkbuddy.live.capture import TransientFrameUnavailable
    from wotlkbuddy.live.control import LiveControlError
    from unittest.mock import Mock
    driver=FakeDriver()
    cap=Mock(side_effect=[state(1)]+[TransientFrameUnavailable('loading')]*40)
    with unittest.TestCase().assertRaisesRegex(LiveControlError,'loading timeout'):
        ride_hearthstone(dest=Ride.dest,memory={'bind_entry':5688,'bind_map':0},
            capture=cap,driver=driver,world_position=lambda s:(1,location(-5,-942)),
            log=lambda s:None,sleep=lambda s:None,now=FakeClock(step=5))
    assert driver.sent==['/use 0 5']


def test_hearth_loading_does_not_mask_malformed_payload():
    from unittest.mock import Mock
    cap=Mock(side_effect=[state(1),TelemetryError('valid checksum but invalid record')])
    with unittest.TestCase().assertRaisesRegex(TelemetryError,'invalid record'):
        ride_hearthstone(dest=Ride.dest,memory={'bind_entry':5688,'bind_map':0},
            capture=cap,driver=FakeDriver(),world_position=lambda s:(1,location(-5,-942)),
            log=lambda s:None,sleep=lambda s:None,now=FakeClock())
    assert cap.call_count==2


def test_hearth_loading_keeps_escape_and_focus_guards():
    from wotlkbuddy.live.capture import TransientFrameUnavailable
    from wotlkbuddy.live.control import LiveControlError
    from unittest.mock import Mock
    driver=FakeDriver()
    def missing():
        driver._foreground=False
        raise TransientFrameUnavailable('loading')
    cap=Mock(side_effect=[state(1),TransientFrameUnavailable('loading')])
    def capture():
        if cap.call_count==1:
            cap()
        return missing() if cap.call_count>=2 else cap()
    with unittest.TestCase().assertRaisesRegex(LiveControlError,'focus loss'):
        ride_hearthstone(dest=Ride.dest,memory={'bind_entry':5688,'bind_map':0},
            capture=capture,driver=driver,world_position=lambda s:(1,location(-5,-942)),
            log=lambda s:None,sleep=lambda s:None,now=FakeClock())
    assert driver.sent==['/use 0 5']



def test_strategic_hearth_uses_route_cost_for_any_destination(monkeypatch):
    from wotlkbuddy.questing import hearth_travel as policy
    from types import SimpleNamespace as NS
    initial=state(1,hearth=HearthState(0,0,bind_name="Gallows' End Tavern"))
    landed=replace(initial,sequence=2,hearth=HearthState(0,1800,bind_name="Gallows' End Tavern"))
    origin=location(3800,1500)  # far enough to clear the 120 s bar
    arrival=location(2260,250)
    # Destination is far beyond the old town-landing radius.
    dest=Vec3(1800,250,30)
    driver=FakeDriver()
    driver.hearth_memory={'bind_entry':'known','bind_map':0}
    spawns=NS(find=lambda entry,*args:[NS(position=arrival.position)] if entry==5688 else [])
    nav=NS(find_path=lambda map_id,a,b:[a,b])
    def ride(**kwargs):
        assert kwargs['dest']==arrival.position
        assert kwargs['planned_bind']=="gallows' end tavern"
        return landed
    monkeypatch.setattr(policy,'ride_hearthstone',ride)
    assert policy.consider_hearth(initial,origin,dest,spawns=spawns,
        capture=scripted([initial,landed]),driver=driver,nav=nav,
        world_position=lambda s:(1,arrival if s.sequence==2 else origin),
        pid=1,log=lambda _:None)==(landed,arrival)


def test_strategic_hearth_rejects_unknown_bind_and_cooldown(monkeypatch):
    from wotlkbuddy.questing import hearth_travel as policy
    from types import SimpleNamespace as NS
    origin=location(2800,1000)
    driver=FakeDriver()
    driver.hearth_memory={'bind_entry':'known','bind_map':0}
    def unexpected(*args,**kwargs):
        raise AssertionError('unverified or cooling Hearthstone')
    monkeypatch.setattr(policy,'ride_hearthstone',unexpected)
    for bind,cooldown in [('Unknown Inn',0),("Gallows' End Tavern",120)]:
        initial=state(1,hearth=HearthState(0,cooldown,bind_name=bind))
        assert policy.consider_hearth(initial,origin,Vec3(1800,250,30),
            spawns=NS(find=unexpected),capture=unexpected,driver=driver,nav=None,
            world_position=unexpected,pid=1,log=lambda _:None)==(initial,origin)


def test_strategic_hearth_walks_when_cast_overhead_exceeds_saving():
    from wotlkbuddy.questing.hearth_travel import travel_saving, MIN_SAVING_SECONDS
    from types import SimpleNamespace as NS
    nav=NS(find_path=lambda map_id,a,b:[a,b])
    assert travel_saving(nav,0,Vec3(0,0,0),Vec3(40,0,0),Vec3(80,0,0))<MIN_SAVING_SECONDS


def test_strategic_hearth_prefers_actual_route_over_straight_line():
    from wotlkbuddy.questing.hearth_travel import travel_saving, MIN_SAVING_SECONDS
    from types import SimpleNamespace as NS
    origin,anchor,dest=Vec3(0,0,0),Vec3(100,0,0),Vec3(50,0,0)
    def path(map_id,a,b):
        return [a,Vec3(0,800,0),Vec3(50,800,0),b] if a==origin else [a,b]
    assert travel_saving(NS(find_path=path),0,origin,anchor,dest)>MIN_SAVING_SECONDS


def test_hearth_follows_copilotbuddys_shortcut_rule():
    """Taken when the whole trip beats walking by more than 30 seconds."""
    from wotlkbuddy.questing.hearth_travel import MIN_SAVING_SECONDS
    from wotlkbuddy.questing.flight_travel import MIN_SAVING_SECONDS as FLIGHT
    assert MIN_SAVING_SECONDS == FLIGHT == 30


def test_hearthstone_then_a_known_flight_counts_as_the_way_home(monkeypatch):
    # Live 20261213-031527, replayed on the realm mesh: from the spiders the
    # walk is 325 s; from the Sepulcher inn the bat to the Undercity is 229 s.
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing import hearth_travel
    spiders, inn, apothecary = Vec3(1222, 1900, 12), Vec3(511, 1636, 126), Vec3(1434, 405, -85)
    walk = {spiders: 325., inn: 350.}
    fly = {inn: 229.}
    monkeypatch.setattr(hearth_travel, 'walking_cost', lambda nav, m, a, b, danger=None: walk[a]*7)
    monkeypatch.setattr(hearth_travel, 'flight_seconds', lambda nav, m, a, b, **kw: fly.get(a))
    saving = hearth_travel.travel_saving(None, 0, spiders, inn, apothecary)
    assert round(saving) == 325-229-15 and saving > hearth_travel.MIN_SAVING_SECONDS


def test_every_travel_decision_is_logged_once():
    from types import SimpleNamespace as NS
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing.flight_travel import plan_flight
    driver, logs = NS(), []
    world = NS(position=Vec3(0, 0, 0), map_id=0)
    assert plan_flight(None, world, Vec3(50, 0, 0), driver=driver, nav=None, log=logs.append) is None
    assert plan_flight(None, world, Vec3(50, 0, 0), driver=driver, nav=None, log=logs.append) is None
    assert logs == ['Travel: walking 50 yards (too short for a flight to save time)']
