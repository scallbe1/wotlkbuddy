"""Blink on the road and in a fight (the operator, 20261223: it was never used)."""
from dataclasses import replace
from math import cos, hypot, sin
from types import SimpleNamespace as NS

import pytest

from test_fast_quest_navigation_v052 import ContinuousGame
from wotlkbuddy.combat import blink, mage_tactics
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.codec import ActionSpell
from wotlkbuddy.live.travel_blink import bind_travel_blink, reach
from wotlkbuddy.live.control import _MOVEMENT_SCANCODES
from wotlkbuddy.live.world_position import WorldPosition
from wotlkbuddy.live.world_travel import follow_world_path


class Road(ContinuousGame):
    """The simulated walk, with a Blink of 19.4 yards that costs 88 mana."""

    def __init__(self, mana=1300, works=True, mobs=(), open_ground=True):
        super().__init__()
        self.stood, self.held = 0, set()
        self.mana, self.works, self.ready_at, self.hops, self.notes = mana, works, 0., [], []
        driver = NS(keyboard=self, cast_blink=self.cast, direct_path_clear=lambda a, b: open_ground,
                    awareness=NS(survey=lambda s, w, probe: (s, mobs, ())))
        bind_travel_blink(driver)

    # He turns with W held.
    def key_down(self, code):
        super().key_down(code)
        self.held.add(code)

    def key_up(self, code):
        super().key_up(code)
        self.held.discard(code)
        self.key = next(iter(self.held), None)

    def sleep(self, seconds):
        self.time += seconds
        self.facing += 3.3*seconds*sum({'turn-right': 1, 'turn-left': -1}.get(k, 0) for k, c in
                                       _MOVEMENT_SCANCODES.items() if c in self.held)
        if _MOVEMENT_SCANCODES['forward'] in self.held:
            self.x += 8*seconds*cos(self.facing)
            self.y += 8*seconds*sin(self.facing)

    def cast(self, state):
        assert self.key in (None, _MOVEMENT_SCANCODES['forward']) and self.time >= self.ready_at
        self.stood += self.key is None
        self.ready_at = self.time+15
        self.hops.append((self.x, self.y))
        if self.works:
            self.mana -= 88
            self.x += 19.4*cos(self.facing)
            self.y += 19.4*sin(self.facing)

    def sample(self):
        state, where = super().sample()
        left = max(0, int(1000*(self.ready_at-self.time)))
        return replace(state, actionbar_page=1, resources=replace(state.resources, mana=self.mana, max_mana=1365),
                       action_spells=(ActionSpell(10, 1953, 'Blink', True, None, left),)), where

    def glance(self, snapshot, radius):
        return WorldPosition(self.guid, self.map_id, self.x, self.y, self.z, self.facing, 25), False

    def walk(self, *points, every=14., running=False):
        path = [Vec3(12, 18, 140), *(Vec3(x, y, 140) for x, y in points)]
        report = follow_world_path(
            path, sample=self.sample, keyboard=self, stop_requested=lambda: False, now=lambda: self.time,
            sleep=self.sleep, expected_quest_id=None, max_seconds=600, waypoint_spacing=18.,
            continuous_forward=True, threat_check_yards=every, on_threat=lambda s, w, legs: s,
            progress=self.notes.append,
            **dict(fast_observe=self.glance, passive_route_scan=True) if running else {})
        assert report.stopped_reason == 'complete', report.stopped_reason
        assert hypot(self.x-points[-1][0], self.y-points[-1][1]) < 2.5
        return self


def test_he_blinks_along_a_straight_road_and_arrives_sooner():
    on_foot, blinking = Road(mana=0).walk((312, 18)), Road().walk((312, 18))
    assert not on_foot.hops and len(blinking.hops) >= 2
    assert blinking.time < on_foot.time-4
    assert any(n.startswith('Blink: 19 yards') for n in blinking.notes)


def test_round_bends_he_blinks_only_on_the_straights():
    road = Road().walk((60, 18), (70, 30), (70, 120), (150, 120))
    assert road.hops
    for x, y in road.hops:      # each with twenty straight yards ahead of him
        assert x <= 42 or (abs(x-70) < 3 and 28 <= y <= 101) or (abs(y-120) < 3 and x <= 131), (x, y)


@pytest.mark.parametrize('road', [
    Road(mana=600),                                                                      # keeps it for fights
    Road(mobs=(NS(position=Vec3(50, 30, 140), level=21, guid='x'),)),                     # somebody at the landing
    Road(open_ground=False),                                                             # a ledge or a wall
])
def test_he_walks_when_a_blink_is_not_safe_or_not_free(road):
    assert not road.walk((80, 18)).hops


@pytest.mark.parametrize('running', [False, True])
def test_after_a_blink_that_did_nothing_he_tries_again_elsewhere(running):
    road = Road(works=False).walk((512, 18), running=running)
    assert len(road.hops) >= 3 and any('did not' in n or 'again in a moment' in n for n in road.notes)
    assert all(b[0]-a[0] > 30 for a, b in zip(road.hops, road.hops[1:]))


def test_he_blinks_while_running_every_time_it_is_ready():
    # The operator 20270101: 'maximize the distance and frequency of blink casting to maximize travel speed'.
    times = []
    road = Road()
    cast = road.cast
    road.blink = road.blink[0], lambda state: (times.append(road.time), cast(state))
    road.walk((1012, 18), running=True)
    gaps = [b-a for a, b in zip(times, times[1:])]
    assert len(gaps) >= 6 and max(gaps) < 17.5, gaps
    assert road.stood <= 1, 'he does not stop for it'
    walked = Road(mana=0).walk((1012, 18), running=True)
    assert road.time < walked.time-14


def test_running_round_bends_he_blinks_only_on_the_straights():
    road = Road().walk((60, 18), (70, 30), (70, 120), (150, 120), running=True)
    assert road.hops
    for x, y in road.hops:
        assert x <= 42 or (abs(x-70) < 3 and 28 <= y <= 101) or (abs(y-120) < 3 and x <= 131), (x, y)


def realm(monkeypatch, height, clear=lambda *a: True):
    from wotlkbuddy.navigation import realm_terrain
    from wotlkbuddy.questing import sight
    monkeypatch.setattr(realm_terrain, 'default_atlas', lambda: NS(height=lambda m, x, y: height(x)))
    monkeypatch.setattr(sight, 'wall_atlas', lambda: NS(clear=clear))


@pytest.mark.parametrize('height,clear,low,high', [
    (lambda x: 0., lambda *a: True, 20, 20),                        # flat
    (lambda x: x*.5, lambda *a: True, 16, 18),                      # a slope: twenty yards along the ground
    (lambda x: 4. if x > 7 else 0., lambda *a: True, 6, 6),          # a step higher than he is carried
    (lambda x: 0., lambda m, a, b: b.x < 3, 2, 2),                  # a fence
    (lambda x: None, lambda *a: None, 20, 20),                      # nothing known
])
def test_how_far_the_realm_lets_a_blink_go(monkeypatch, height, clear, low, high):
    realm(monkeypatch, height, clear)
    there = reach(1, Vec3(0., 0., 0.), 0.)
    assert low <= there.x <= high and there.z == (height(there.x) or 0.)


def test_he_does_not_blink_where_it_would_stop_short(monkeypatch):
    realm(monkeypatch, lambda x: 140.+5*(x > 52))
    road = Road().walk((312, 18), running=True)
    assert road.hops and not any(38 < x < 52 for x, _ in road.hops)


def test_a_recorded_climb_keeps_to_its_own_steps():
    assert not Road().walk((112, 18), every=5.).hops


# --- in a fight: he faces +x, the enemy is three yards in front of him ---

def fight(*, auras=('Frostbolt',), nova_ms=12000, blink_ms=0, health=200, target_health=400, others=(),
          beside=1, clear=True):
    him = [0.]
    spells = (NS(name='Blink', spell_id=1953, usable=True, cooldown_ms=blink_ms, slot=10),
              NS(name='Frost Nova', spell_id=122, usable=True, cooldown_ms=nova_ms, slot=8))
    state = NS(truncated=False, actionbar_page=1, spell_targeting=False, action_spells=spells, target_auras=auras,
               player=NS(dead=False, in_combat=True, health=health, max_health=397, target_guid='bear0'),
               combat_target=NS(dead=False, attacks_player=True, health=target_health, max_health=700, entry_id=2351))
    mobs = [NS(guid=f'bear{i}', entry=2351, position=Vec3(3., i, 0.)) for i in range(beside)]
    mobs += [NS(guid='other', entry=2351, position=Vec3(*p)) for p in others]
    driver = NS(cast_blink=lambda s: him.__setitem__(0, 19.4), direct_path_clear=lambda a, b: clear,
                combat_position=lambda s: NS(position=Vec3(him[0], 0., 0.), facing_rad=0.),
                awareness=NS(survey=lambda s, w, probe: (s, mobs, ())), _seen_attackers={m.guid for m in mobs[:beside]})
    logs = []
    blink.blink_past(state, driver=driver, fresh=lambda s: s, log=logs.append)
    return him[0] > 0, logs


def test_he_blinks_past_a_slowed_enemy_when_frost_nova_is_not_ready():
    moved, logs = fight()
    assert moved and 'moved 19 yards' in logs[0]
    assert fight(health=397, beside=2)[0], 'two on him: even at full health'


@pytest.mark.parametrize('why', [
    dict(auras=()),                         # it would be back on him at once
    dict(nova_ms=0),                        # Frost Nova first
    dict(blink_ms=9000),
    dict(health=390),
    dict(target_health=100),                # finish it
])
def test_he_keeps_blink_when_it_would_not_help(why):
    assert fight(**why) == (False, [])


@pytest.mark.parametrize('frost', ['Frost Nova', 'Frostbite'])
def test_a_frozen_enemy_is_left_behind_at_any_health_and_with_nova_ready(frost):
    # The operator 20261224: after an enemy is frozen, Blink away and go on casting.
    moved, logs = fight(auras=(frost,), nova_ms=0, health=397)
    assert moved and 'it is frozen' in logs[0]


@pytest.mark.parametrize('why,reason', [(dict(others=[(30., 10., 0.)]), 'another enemy'), (dict(clear=False), 'not open')])
def test_he_never_blinks_into_more_enemies_or_a_wall(why, reason):
    moved, logs = fight(**why)
    assert not moved and reason in logs[0]


def test_blizzard_on_the_minus_key_counts_as_known():
    assert mage_tactics.knows_blizzard(NS(action_spells=(), blizzard_observation='-'))
    assert not mage_tactics.knows_blizzard(NS(action_spells=(), blizzard_observation=None))


def test_blizzard_and_shoot_use_their_own_keys(monkeypatch):
    from wotlkbuddy.combat import blizzard
    from wotlkbuddy.questing.interaction import KeyboardQuestInput
    monkeypatch.setattr(blizzard, 'ready_blizzard', lambda s: 'spellbook')
    monkeypatch.setitem(blizzard.BAR_SLOT, 'me', 11)
    pressed, typed = [], []
    me = object.__new__(KeyboardQuestInput)
    me._tap, me.chat = pressed.append, typed.append
    me.aim_blizzard(NS(player=NS(guid='me')), 'spellbook')
    me.shoot_wand()
    assert pressed == [0x0c, 0x0d] and not typed      # - and =
    me.aim_blizzard(NS(player=NS(guid='somebody else')), 'spellbook')
    assert typed == ['/cast Blizzard'], 'where its button is not known'
