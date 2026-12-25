"""Live 20261225-183755: Drull was free, and on the walk to the gate three guards at once killed him."""
from types import SimpleNamespace as NS

import pytest
from test_recorded_clear import no_walls  # noqa: F401
from test_staging_and_control_regressions import mob

from wotlkbuddy.combat import crowd_control as cc
from wotlkbuddy.combat.mage_profile import POLYMORPH_RULE
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import recorded_clear as rc
from wotlkbuddy.questing.death_recovery import way_to_safe_side

DRULL, TOGTHAR = Vec3(-485.26, -1343.86, 53.65), Vec3(-445.851, -1486.69, 92.085)
DIED = Vec3(-504.426, -1365.398, 53.749)
TOWN = Vec3(-6.4, -941.8, 57.2)
ROUTE = rc.route_to(0, DRULL)
STRAIGHT = NS(find_path=lambda m, a, b: [a, b])


def test_only_the_yard_is_shut():
    assert ROUTE.drop is not None and rc.route_to(0, TOGTHAR).drop is None      # that jump goes up
    assert rc.shut_in(ROUTE, STRAIGHT, 0, DRULL) and rc.shut_in(ROUTE, STRAIGHT, 0, DIED)
    assert not rc.shut_in(ROUTE, STRAIGHT, 0, TOWN) and not rc.shut_in(ROUTE, STRAIGHT, 1, DRULL)
    round_by_the_gate = NS(find_path=lambda m, a, b: [a, Vec3(-538., -1526., 64.), b])
    assert not rc.shut_in(ROUTE, round_by_the_gate, 0, ROUTE.out[-2])


class Yard:
    def __init__(self, monkeypatch, cooldown=1000.):
        self.clock, self.ready, self.me, self.said, self.fights, self.turns = 0., cooldown, DRULL, [], 0, 0
        self.attack_at = None
        self.driver = NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True, on_aggro=self.fight)
        monkeypatch.setattr(rc.Clear, 'walk', self.walk)
        monkeypatch.setattr(rc.Clear, 'rest', lambda clear, state, *a: state)
        monkeypatch.setattr('wotlkbuddy.combat.mage_tactics.backward_pulse', self.turn)

    def walk(self, path, map_id):
        self.me = path[-1]

    def turn(self, driver, sleep, seconds, way):
        self.turns += 1

    def sleep(self, seconds):
        self.clock += seconds

    def fight(self, state):
        self.fights, self.attack_at = self.fights+1, None
        return self.capture()

    def capture(self):
        attacked = self.attack_at is not None and self.clock >= self.attack_at
        return NS(truncated=False, player=NS(guid='me', dead=False, in_combat=attacked),
                  hearth=NS(cooldown_remaining=max(0., self.ready-self.clock)))

    def wait(self, destination=TOWN, **kw):
        return rc.wait_for_the_stone(self.capture(), NS(map_id=0, position=self.me), destination, capture=self.capture,
                                     driver=self.driver, nav=STRAIGHT, log=self.said.append, now=lambda: self.clock,
                                     world_position=lambda s: (1, NS(map_id=0, position=self.me)), sleep=self.sleep, **kw)


def test_he_waits_out_of_sight_until_the_stone_is_ready(monkeypatch):
    yard = Yard(monkeypatch)
    yard.attack_at = 300.
    state, world = yard.wait()
    assert state.hearth.cooldown_remaining == 0 and world.position == ROUTE.wait[0]
    assert 1000. <= yard.clock <= 1005. and yard.fights == 1
    assert 14 <= yard.turns <= 17           # never idle long enough to be logged out


@pytest.mark.parametrize('how', ['on to the next guard in there', 'no home inn known', 'outside'])
def test_he_does_not_wait_without_need(monkeypatch, how):
    yard = Yard(monkeypatch)
    if how == 'outside':
        yard.me = Vec3(-590., -1379., 65.)
    before = yard.me
    yard.wait(DIED if how.startswith('on') else TOWN, bound=lambda: how != 'no home inn known')
    assert yard.clock == 0. and yard.me == before


def test_dead_in_the_yard_he_comes_back_to_life_outside_it():
    above = rc.safe_side(0, DIED)
    assert above and all(p.z > 64. and p.distance_to(DIED) <= 37.5 for p in above)
    assert rc.climbed(0, DIED) == above
    ghost = NS(position=Vec3(-898.73, -1473.56, 58.08))
    walked = []

    def find(m, a, b):
        walked.append(b)
        n = int(a.distance_to(b)/5)+1
        return [Vec3(a.x+(b.x-a.x)*i/n, a.y+(b.y-a.y)*i/n, a.z+(b.z-a.z)*i/n) for i in range(n+1)]
    path = way_to_safe_side(NS(find_path=find), 0, ghost, DIED, lambda m: None)
    assert path[-1].distance_to(above[0]) < .1 and walked == [above[0]]
    assert not rc.safe_side(0, Vec3(-540., -1357., 65.)) and not rc.safe_side(0, Vec3(-551., -1526., 53.))
    assert way_to_safe_side(NS(find_path=find), 0, ghost, Vec3(500., 500., 40.), lambda m: None) == ()


def test_with_a_wounded_mage_on_him_the_fresh_guard_is_sheeped(monkeypatch):
    """Three looks at a mage at half health, 1.5 to 2.8 seconds each, and two fresh Watchmen left alone."""
    mage, guard, sheeped = mob('mage', 9), mob('guard', 3), []
    health = {'mage': 250, 'guard': 441}

    def frame(guid):
        return NS(player=NS(target_guid=guid, in_combat=True, dead=False, level=24, health=400, max_health=458),
                  target_auras=(), action_spells=(NS(name='Polymorph', cooldown_ms=0),), truncated=False,
                  combat_target=NS(entry_id=100, attackable=True, dead=False, health=health[guid], max_health=441,
                                   reaction=2, attacks_player=True, creature_type='Humanoid'))
    monkeypatch.setattr(cc, 'control_rules', lambda *a: (POLYMORPH_RULE,))
    monkeypatch.setattr(cc, 'control_candidate', lambda *a: True)
    monkeypatch.setattr(cc, 'others_on_him', lambda *a, **k: (guard,))
    monkeypatch.setattr(cc, 'casts_at_range', lambda e: e is mage)
    monkeypatch.setattr(cc, 'exact_hostile', lambda s, e: s.player.target_guid == e.guid)
    monkeypatch.setattr(cc, 'select_exact', lambda s, e, **k: frame(e.guid))
    monkeypatch.setattr(cc, 'control_when_ready', lambda s, e, *a: (s, NS(spell_id=1)))
    monkeypatch.setattr(cc, 'reactive_cast', lambda s, first, sheep, *a, **k: sheeped.append((first, sheep)) or s)
    driver = NS(awareness=NS(survey=lambda s, w, probe: (s, (mage, guard), ())), verified_polymorph_id=118,
                combat_position=lambda s: NS(map_id=0, position=Vec3(0., 0., 0.)))
    cc.reactive_control(frame('mage'), driver=driver, fresh=lambda s, *a: s, log=lambda m: None)
    assert sheeped == [(mage, guard)]
