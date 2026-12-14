from dataclasses import replace
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from wotlkbuddy.combat.ground_fire import dodge, escape_direction, watch_cast, FireHit
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.codec import parse_payload, TelemetryError
from wotlkbuddy.live.control import _MOVEMENT_SCANCODES

PLAYER = b'P\tTras\tplayer\t19\t350\t377\t1\t0\t0\t0\t0\t0\tZone\ttarget\tWatcher'
HERE = NS(position=Vec3(0,0,0),map_id=0,facing_rad=0.)


class GroundFire(TestCase):
    def setUp(self):
        self.state = parse_payload(PLAYER+b'\nFS\t1', 2)
        self.driver = NS(combat_position=Mock(return_value=HERE),
                         awareness=NS(survey=lambda *a,**k:(self.state,(),())),
                         direct_path_clear=lambda a,b:True, keyboard=Mock(),
                         emergency_stop_requested=lambda:False, wow_is_foreground=lambda:True)

    def test_old_addon_and_no_hit_leave_cast_alone(self):
        for data in (PLAYER, PLAYER+b'\nFS\t0'):
            state=parse_payload(data,1)
            self.assertFalse(dodge(state,driver=self.driver,fresh=Mock(),log=Mock())[1])
        self.driver.keyboard.key_down.assert_not_called()

    def test_bad_or_duplicate_event(self):
        for extra in (b'\nFS\t1\nFS\t2', b'\nFS\t-1'):
            with self.assertRaises(TelemetryError):
                parse_payload(PLAYER+extra,1)

    def test_move_away_from_add_and_wall(self):
        add=NS(guid='other',position=Vec3(0,16,0))
        self.assertEqual(escape_direction(HERE,[add],'target',lambda a,b:b.x>=0,(),19),'strafe-right')
        self.assertIsNone(escape_direction(HERE,[],'target',lambda a,b:False,(),19))

    def test_hit_interrupts_bolt_wait(self):
        fresh=Mock(return_value=self.state)
        with self.assertRaises(FireHit):
            watch_cast(fresh,self.driver)(replace(self.state,flamestrike_hit=0),2.5)
        self.assertLessEqual(fresh.call_args.args[1],.2)

    @patch('wotlkbuddy.questing.elite_avoidance.route_patrols',return_value=())
    def test_measured_strafe_only_once_per_event(self, _):
        self.driver.combat_position.side_effect=[HERE, NS(map_id=0,position=Vec3(0,10,0))]
        for expected in (True, False):
            _, moved = dodge(self.state,driver=self.driver,fresh=Mock(return_value=self.state),log=Mock())
            self.assertEqual(moved,expected)
        scan = _MOVEMENT_SCANCODES['strafe-left']
        self.driver.keyboard.key_down.assert_called_once_with(scan)
        self.driver.keyboard.key_up.assert_called_once_with(scan)

    @patch('wotlkbuddy.questing.elite_avoidance.route_patrols',return_value=())
    def test_releases_key_on_failed_observation(self, _):
        with self.assertRaisesRegex(RuntimeError,'Escape'):
            dodge(self.state,driver=self.driver,fresh=Mock(side_effect=RuntimeError('Escape')),log=Mock())
        self.driver.keyboard.key_up.assert_called_once()
