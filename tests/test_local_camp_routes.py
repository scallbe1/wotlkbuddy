from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation import route_planner as planner
from wotlkbuddy.questing.planned_route import crowd_route


class LocalCampRoutes(TestCase):
    def test_connected_short_approach_does_not_start_zone_search(self):
        origin = Vec3(-467, 940, 94)
        world = NS(position=origin, map_id=0)
        nav = NS(find_path=lambda m,a,b:[a,b])
        state = NS(player=NS(level=19),resources=NS(race_token='Scourge'))
        crowd = Mock()
        crowd.cost.return_value = float('inf')
        crowd.fights.return_value = [(1, 9000., 9000., 0.)]
        crowd.unwinnable.return_value = True
        crowd.blocked.return_value = [(1, 100., 900., 100.)]
        crowd.refused.return_value = False
        with patch('wotlkbuddy.navigation.crowd_model.Crowd',return_value=crowd), \
                patch.object(planner,'threats_on',return_value=[]), \
                patch.object(planner,'long_plan',return_value=None) as search:
            for dest in (Vec3(-435,927,119), Vec3(-424,919,111)):
                self.assertIsNone(crowd_route(nav,world,dest,[origin,dest],NS(),
                                             lambda:state,Mock(),Mock()))
            search.assert_not_called()
            far = Vec3(600, 940, 94)
            crowd_route(nav,world,far,[origin,far],NS(),lambda:state,Mock(),Mock())
            search.assert_called_once()

    def test_short_flanks_use_connected_segments_on_both_sides(self):
        origin, dest = Vec3(0,0,0), Vec3(34,0,0)
        paths = planner.side_routes(NS(find_path=lambda m,a,b:[a,b]),0,origin,dest)
        self.assertEqual({name for name,path in paths},{'left-side','right-side'})
        for _, path in paths:
            self.assertEqual((path[0],path[-1]), (origin,dest))
            self.assertLess(abs(path[1].y),34)
