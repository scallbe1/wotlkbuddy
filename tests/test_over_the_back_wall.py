"""Live 20261224-203318: back to life behind Durnholde's wall, 50 yards from the Jailor, and no way to him on foot.

The operator recorded the way: a jump onto the rim, round it to the prisoner, one guard at a time.
"""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from test_cave_quest import Ledge
from test_recorded_clear import Scene, no_walls  # noqa: F401
from test_staging_and_control_regressions import mob as guard

from wotlkbuddy.combat import crowd_control as cc
from wotlkbuddy.combat.mage_profile import POLYMORPH_RULE
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.codec import QuestObjective, QuestRecord
from wotlkbuddy.questing import recorded_clear as rc
from wotlkbuddy.questing.combat import next_collect_objective
from wotlkbuddy.questing.encounter import Enemy, PullPlan
from wotlkbuddy.questing.object_prerequisites import prerequisite_for

PRISONER = Vec3(-445.851, -1486.69, 92.085)     # Tog'thar's chain
BACK_TO_LIFE = Vec3(-406.80, -1453.83, 90.90)
KEY = prerequisite_for(498, 1722)


def test_the_route_ends_at_the_prisoner_and_passes_the_jailor():
    route = rc.route_to(0, PRISONER)
    assert route and route is rc.route_past(0, (KEY.landmark.position,))
    assert route[-1].entry == KEY.source_entry
    stands = [s for s in route if s.target is not None]
    assert len(stands) == 5 and all(s.point.distance_to(s.target) <= rc.SHOT_YARDS for s in stands)
    clear = rc.Clear(route, driver=NS(), nav=None, travel=None, sample=None, sleep=None, log=None)
    assert clear.in_the_hole(BACK_TO_LIFE)
    below = [i for i, s in enumerate(route) if clear.in_the_hole(s.point)]
    assert below == [2]                         # the last point on foot; the next is past the jump and the rim
    assert route[3].point.distance_to(route.rim[-1]) < 1.
    assert clear.leg(0, route[0].point, 0)[0] == 2
    middle = route.rim[6]
    assert clear.in_the_hole(middle) and rc.join(route, None, NS(map_id=0, position=middle)) == 0


def test_he_jumps_across_from_the_take_off(monkeypatch):
    route = rc.route_to(0, PRISONER)
    start, rim = route.out[-2], route.out[-1]
    game = Ledge(start, start.x)
    monkeypatch.setattr('wotlkbuddy.live.face_point.face_point', lambda p, **k: setattr(game, 'aim', p))
    game.edge = 1e9
    driver = NS(keyboard=game, combat_position=None, emergency_stop_requested=lambda: False,
                wow_is_foreground=lambda: True)
    sample = lambda: (NS(sequence=1, player=NS(in_combat=False)), NS(position=game.me, map_id=0))
    rc.Clear(route, driver=driver, nav=None, travel=None, sample=sample, sleep=game.sleep,
             log=lambda m: None).jump_to(rim)
    assert game.jumped and not game.down and game.me.distance_to(rim) < .3


def test_off_the_wall_he_climbs_again_and_does_not_walk_round_through_the_camp():
    far = [Vec3(0., 0., 0.), Vec3(60., 0., 0.), Vec3(9., 0., 0.)]
    way = lambda path: rc.Clear((), driver=NS(), nav=NS(find_path=lambda m, a, b: path), travel=None, sample=None,
                                sleep=None, log=None).short_way(0, path[0], path[-1])
    assert way(far) == [] and way([far[0], far[2]]) == [far[0], far[2]]


def test_from_behind_the_wall_to_the_key(monkeypatch):
    """Up the jump, the guards one by one from the recorded stands, and it is over once he has the key."""
    route = rc.route_to(0, PRISONER)
    mobs = [Enemy(f'g{i}', s.entry, 'Syndicate', s.target, 21, 'normal', 500)
            for i, s in enumerate(s for s in route if s.target is not None)]
    scene = Scene(monkeypatch, mobs, route=route)
    scene.me = BACK_TO_LIFE
    jumps = []

    def climb(self, here):
        jumps.append(here)
        scene.me = route.rim[-1]
    monkeypatch.setattr(rc.Clear, 'climb_out', climb)
    spec = NS(quest_id=498, objectives=(NS(kind='CollectItem', entry=KEY.item_id, count=1,
                                           hotspots=(KEY.landmark.position,)),))
    profile = NS(quests=(spec,), steps=(NS(kind='objective', quest_id=498, entry=KEY.item_id,
                                           objective_type='CollectItem', supported=True),))

    def capture():
        state = scene.sample()[0]
        got = int('g4' not in {m.guid for m in scene.mobs})
        state.quests = (QuestRecord(498, 22, bool(got), 'The Rescue',
                                    (QuestObjective(1, bool(got), 'item', f'{KEY.item_name}: {got}/1'),)),)
        state.tracked_item_id, state.tracked_item_name = KEY.item_id, KEY.item_name
        state.truncated, state.player.guid, state.player.dead = False, 'me', False
        return state
    walked = Mock()
    services = NS(telemetry=NS(capture=capture, guid='me', log=lambda m: None, sleep=scene.wait,
                               now=lambda: scene.clock), navigate=walked, clear_remaining_aggro=scene.fight)
    rc.clear_for_quest(services, profile, 498, next_collect_objective, driver=scene.driver, nav=scene.clear.nav,
                       travel=scene.travel, world_position=lambda s: (1, scene.sample()[1]))
    assert len(jumps) == 1 and not walked.called
    assert [g for g, _ in scene.shots] == ['g0', 'g1', 'g2', 'g3', 'g4']


@pytest.mark.parametrize('another_on_him', [False, True])
def test_the_sheep_is_fought_when_it_is_the_only_one_that_came(monkeypatch, another_on_him):
    """Live 20261224-203318: the first target could not be selected; he stood by for 30 s until the sheep woke."""
    primary, escort, rule = guard('primary', 0), guard('escort', 20), POLYMORPH_RULE
    action = NS(name=rule.spell, spell_id=118, usable=True, in_range=True, cooldown_ms=0)

    def frame(target, combat, auras=()):
        return NS(player=NS(target_guid=target, in_combat=combat, dead=False, level=15), target_auras=auras,
                  combat_target=NS(entry_id=100, attackable=True, dead=False, health=100, max_health=100,
                                   reaction=2, creature_type='Humanoid', classification='normal', level=12,
                                   attacks_player=False), action_spells=(action,))
    monkeypatch.setattr(cc, 'others_on_him', lambda *a, **k: (primary,) if another_on_him else ())
    monkeypatch.setattr(cc, 'select_exact', lambda s, e, **k: frame(e.guid if e is escort else 'neighbour', True))
    driver = NS(chat=Mock(), cast_action_spell=Mock())
    frames = iter((frame('escort', False), frame('escort', True, (rule.aura,))))
    plan = PullPlan(True, (primary, escort), 'pair')
    monkeypatch.setattr(cc, 'exact_hostile', lambda s, e: s.player.target_guid == e.guid)
    state, result = cc.cast_control(frame('escort', False), primary, escort, rule, plan, plan, driver=driver,
                                    fresh=lambda *_: next(frames), log=lambda _: None)
    assert result is None                       # on to the defence, with somebody to defend against
    from wotlkbuddy.questing.defense import opened_on
    assert opened_on(driver, 'escort') is not another_on_him
    assert (driver.linked_fight is None) is not another_on_him
    assert (state.player.target_guid == 'escort') is not another_on_him
