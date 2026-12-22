"""Live 20261218-183533: he walked into a Scarlet Friar patrol's path near Melrache."""
from time import monotonic
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.encounter import Enemy
from wotlkbuddy.questing import isolation
from wotlkbuddy.questing.patrol_hold import hold_for_patrol

HERE = Vec3(3000., -560., 120.)
AHEAD = [Vec3(3015., -560., 120.), Vec3(3030., -560., 120.)]


def friar(x, y):
    return Enemy('friar', 1538, 'Scarlet Friar', Vec3(x, y, 120.), 10, 'normal', 186)


class Awareness:
    def __init__(self, frames):
        self.frames = list(frames)

    def survey(self, state, where, probe=False):
        frame = self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]
        return state, frame, ()


def run(frames, extra=(), level=13, routes=None):
    d = NS(guard_routes=routes or {}, stationary_guards=set(),
           camp_sightings={'friar': (monotonic(), Vec3(0, 0, 0), True)})
    d.awareness = Awareness([(*f, *extra) for f in frames])
    d.withdraw_before_rest = lambda s: (logs.append('WITHDREW'), s)[1]
    logs = []
    clock = iter(range(1000))
    state = NS(player=NS(in_combat=False, level=level, health=222, max_health=222))
    hold_for_patrol(state, driver=d, player_position=NS(position=HERE, map_id=0, z=120.),
                    path_ahead=AHEAD, fresh=lambda s, delay=.15: s, log=logs.append,
                    now=lambda: next(clock))
    return d, logs


def test_holds_then_names_the_patrol_as_the_pull_when_it_comes_alone():
    d, logs = run([[friar(3040., -575.)], [friar(3035., -570.)], [friar(3028., -566.)]])
    assert 'holding here' in logs[0]
    assert 'pulling it from here' in logs[-1]
    assert isolation.current_choice(d) == 'friar'


def test_steps_back_when_the_patrol_would_bring_company():
    guard = Enemy('guard', 1540, 'Scarlet Vanguard', Vec3(3006., -560., 120.), 10, 'normal', 198)
    other = Enemy('guard2', 1539, 'Scarlet Neophyte', Vec3(3004., -552., 120.), 10, 'normal', 186)
    d, logs = run([[friar(3040., -575.)], [friar(3034., -569.)], [friar(3030., -566.)]],
                  extra=(guard, other))
    assert 'stepping back' in logs[-2] and logs[-1] == 'WITHDREW'


def test_company_around_a_patrol_that_is_not_coming_is_no_reason_to_step_back():
    """Live 20261219-010719: the crypt patrol, 37-40y off with company, never came up."""
    guard = Enemy('guard', 1540, 'Scarlet Vanguard', Vec3(3038., -570., 120.), 10, 'normal', 198)
    other = Enemy('guard2', 1539, 'Scarlet Neophyte', Vec3(3036., -578., 120.), 10, 'normal', 186)
    d, logs = run([[friar(3034., -575.)], [friar(3034., -575.)]], extra=(guard, other))
    assert 'WITHDREW' not in logs and 'no clean pull' in logs[-1]


def test_a_patrol_on_the_floor_below_is_not_held_for():
    below = Enemy('friar', 1538, 'Scarlet Friar', Vec3(3020., -560., 100.), 10, 'normal', 186)
    d, logs = run([[below]])
    assert not logs


def test_carries_on_when_the_patrol_walks_away():
    frames = [[friar(3035., -580.)]] + [[friar(3035. + 4 * i, -580. - 6 * i)] for i in range(1, 8)]
    d, logs = run(frames)
    assert 'walking away' in logs[-1]


def test_no_patrol_near_the_route_means_no_hold():
    d, logs = run([[friar(3000., -650.)]])
    assert not logs


def test_a_weaker_patrol_is_watched_only_briefly():
    # Live 20261221: 30 s watching Rot Hide Brutes (17) at 19 for a clean pull.
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing.patrol_hold import hold_seconds, WEAKER_HOLD_SECONDS, HOLD_SECONDS
    assert hold_seconds(NS(level=19), NS(level=17)) == WEAKER_HOLD_SECONDS <= 10
    assert hold_seconds(NS(level=19), NS(level=19)) == HOLD_SECONDS <= 20


def test_a_far_weaker_patrol_does_not_stop_him():
    # The operator 20261221: Rot Hide Brutes (16-17) far behind him on their loops at 19.
    loop = {(0, 1538): [(Vec3(2955., -560., 120.), Vec3(3020., -560., 120.))]}
    d, logs = run([[friar(2955., -560.)]], level=11, routes=loop)
    assert any('holding here' in line for line in logs)          # not weaker: holds
    d, logs = run([[friar(2955., -560.)]], level=12, routes=loop)
    assert not any('holding here' in line for line in logs)
    d, logs = run([[friar(3040., -575.)], [friar(3035., -570.)], [friar(3028., -566.)]], level=12)
    assert 'holding here' in logs[0]            # ahead of him, on his way (Melrache)
