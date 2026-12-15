from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock
from threading import enumerate as threads

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation import long_route
from wotlkbuddy.questing.route_diagnostics import watch_spawn_route


class TestSpawnProgress(TestCase):
    def test_slow_grid_reports_before_two_hundred_expansions(self):
        messages = []
        nav = NS(nearest_point=lambda *a:None)
        # A clock that reads 5.1s by the first expansion, with the plan budget
        # lifted: this test is about the report, not about how long a search may
        # take (long_route.plan_budget covers that).
        ticks = iter([0., 1., 5.1, 5.1, 5.1, 5.1, 5.1])
        long_route.long_route(nav,0,Vec3(0,0,0),Vec3(132,0,0),refuse=lambda _:False,
                              cost=lambda _:0., budget=600., now=lambda: next(ticks),
                              log=messages.append)
        self.assertIn('1/6000 grid points', messages[1])
        self.assertIn('5s elapsed',messages[1])

    def test_fast_route_no_extra_messages(self):
        messages = []
        nav = NS(find_path=lambda m,a,b:[a,b])
        long_route.long_route(nav,0,Vec3(0,0,0),Vec3(20,0,0),refuse=lambda _:False,
                              cost=lambda _:0.,log=messages.append)
        self.assertEqual(len(messages),2)

    def test_monitor_stops_on_interruption(self):
        @watch_spawn_route
        def run(**kwargs):
            raise RuntimeError('interrupted')
        with self.assertRaisesRegex(RuntimeError,'interrupted'):
            run(goal=Vec3(1,2,3), nav=NS())
        self.assertFalse(any(t.name=='spawn-route-status' for t in threads()))

    def test_search_checks_stop_before_next_leg(self):
        from wotlkbuddy.questing.planned_route import supervised_search_log
        guard = Mock(side_effect=RuntimeError('Escape'))
        report = supervised_search_log(Mock(), guard, Mock())
        with self.assertRaisesRegex(RuntimeError,'Escape'):
            report('Long route: 5s elapsed')
