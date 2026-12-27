from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation import route_planner as planner
from wotlkbuddy.questing.hunt_navigation import plan_hunt_legs


class CampSegmentPlanning(TestCase):
    def setUp(self):
        self.start = Vec3(1805.48, 518.36, 33.55)
        self.dest = Vec3(-101.32, 782.84, 67.47)
        self.world = NS(position=self.start, map_id=0)
        self.state = NS(player=NS(level=19), resources=NS(race_token='Scourge'))
        self.nav = NS(find_path=lambda m,a,b:[a,b])

    def plan(self):
        return plan_hunt_legs(self.world,self.dest,None,False,True,False,None,
                              self.nav,NS(),lambda:self.state,Mock(),Mock())

    def test_weaver_uses_only_first_segment_for_optional_detours(self):
        crowd = Mock()
        crowd.cost.return_value = float('inf')
        crowd.fights.return_value = [(1, 9000., 9000., 0.)]
        crowd.unwinnable.return_value = True
        crowd.blocked.return_value = [(1, 100., 900., 100.)]
        crowd.refused.return_value = False
        with (patch('wotlkbuddy.questing.elite_avoidance.route_patrols',return_value=()),
              patch('wotlkbuddy.navigation.crowd_model.Crowd',return_value=crowd),
              patch.object(planner,'threats_on',return_value=[]),
              patch.object(planner,'long_plan',return_value=None) as search,
              patch.object(planner,'plan_route',wraps=planner.plan_route) as compare):
            legs,gap = self.plan()
        self.assertIsNone(gap)
        self.assertTrue(160 < planner.length(legs) <= 450)
        self.assertEqual(compare.call_args.args[3],legs[-1])
        self.assertTrue(compare.call_args.kwargs['local_only'])
        search.assert_not_called()

    def test_mandatory_patrol_bypass_still_runs(self):
        with (patch('wotlkbuddy.questing.elite_avoidance.route_patrols',return_value=(object(),)),
              patch('wotlkbuddy.questing.elite_avoidance.patrol_path_clear',return_value=False),
              patch('wotlkbuddy.questing.recorded_corridors.plan_recorded_passage',return_value=None),
              patch('wotlkbuddy.questing.hunt_navigation.toward_recorded_corridor',return_value=None),
              patch('wotlkbuddy.questing.planned_route.crowd_route',return_value=None),
              patch('wotlkbuddy.questing.patrol_route_policy.patrol_aware_bypass',
                    return_value=(self.start,Vec3(1800,600,38))) as bypass):
            legs,_ = self.plan()
        bypass.assert_called_once()
        self.assertEqual(legs[-1],Vec3(1800,600,38))
