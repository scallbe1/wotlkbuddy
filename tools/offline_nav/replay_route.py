import sys
sys.path[:0] = [str(__import__('pathlib').Path(__file__).resolve().parents[2]/'src'), str(__import__('pathlib').Path(__file__).parent)]
from replay_nav import OfflineNav
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.route_planner import plan_route, threats_on, samples
from wotlkbuddy.questing.recorded_corridors import recorded_corridors
nav = OfflineNav('nav/libnav.so', 'mmaps', max_polys=int(__import__('os').environ.get('POLYS','0')))
a = Vec3(*map(float, sys.argv[1:4])); b = Vec3(*map(float, sys.argv[4:7]))
direct = nav.find_path(0, a, b)
print('direct', len(direct), round(sum(x.distance_to(y) for x, y in zip(direct, direct[1:]))))
for t in threats_on(0, [p for p, _ in samples(direct)], 19, 'Scourge'):
    print(' on direct:', t.name, type(t).__name__, 'closest', round(min(t.clearance(p) for p, _ in samples(direct))), 'radius', t.radius(19))
plan = plan_route(nav, 0, a, b, player_level=19, race='Scourge', corridors=recorded_corridors(0), log=print)
print('queries', nav.calls)
if plan:
    print(plan.via, round(plan.seconds), 'lookout' if plan.lookout else '', len(plan.path), plan.path[-1])
    for ap in plan.approaches: print('  ', ap)
