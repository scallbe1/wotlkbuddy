"""The operator 20261224: 'if we root multiple enemies at once shouldnt we cast it?' It was never cast once."""
from itertools import count
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.combat import blizzard as bz, close_in, keep_facing as kf, mage_tactics
from wotlkbuddy.combat.ground_fire import watch_cast
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live import world_travel
from wotlkbuddy.live.codec import ActionSpell
from wotlkbuddy.questing.encounter import Enemy

RAIDER = 2261


def mob(guid, x, y=0., on_him=True, health=500):
    return Enemy(guid, RAIDER, guid, Vec3(x, y, 0), 21, 'normal', health, on_him=on_him)


def scene(*enemies, health=400):
    me = NS(guid='me', target_guid='a', in_combat=True, dead=False, health=health, max_health=412, level=23)
    said, clicks = [], []
    world = {'enemies': enemies, 'obs': '-', 'aim': False, 'frames': 0}

    def state(_=None, wait=0):
        world['frames'] += 1
        if world['obs'] == 'channel' and world['frames'] % 5 == 0:
            world['enemies'] = tuple(NS(**{**vars(m), 'health': m.health - 36}) for m in world['enemies'])
        return NS(player=me, combat_target=NS(entry_id=RAIDER, attacks_player=True, dead=False, health=500),
                  truncated=False, actionbar_page=1, current_cast_remaining_ms=0, target_auras=('Frost Nova',),
                  spell_targeting=world['aim'], blizzard_observation=world['obs'], action_spells=(
                      ActionSpell(5, 7322, 'Frostbolt', True, True, 0),))

    def click():
        clicks.append(1)
        world.update(aim=False, obs='channel')
    driver = NS(linked_fight=None, combat_position=lambda _: NS(position=Vec3(0, 0, 0), map_id=0),
                awareness=NS(survey=lambda s, where, probe=False: (s, world['enemies'], ())),
                corpse_mouse=lambda: NS(move=lambda x, y: world.update(obs='b'), left_click=click),
                aim_blizzard=lambda s, a: world.update(aim=True), chat=lambda text: said.append(text))
    return state, driver, said, clicks, world


def cast(state, driver, seconds=.2):
    logs, clock = [], count(0, seconds)
    bz.try_blizzard(state(), driver, state, logs.append, now=lambda: next(clock))
    return logs


def test_two_rooted_attackers_get_a_blizzard_even_beside_him():
    state, driver, said, clicks, _ = scene(mob('a', 4), mob('b', 5, 4))
    logs = cast(state, driver)
    assert clicks == [1] and logs[0] == 'Blizzard on 2 rooted attackers: a, b'
    assert not any('hits nobody' in line for line in logs)


@pytest.mark.parametrize('enemies,why', [
    ((mob('a', 8),), 'only one of them'),
    ((mob('a', 8), mob('b', 9), mob('idle', 14, on_him=False)), 'not in the fight yet'),
    ((mob('a', 8), mob('shooter', 25)), 'only one of them')])
def test_the_log_says_why_not(enemies, why):
    state, driver, _, clicks, _ = scene(*enemies)
    logs = cast(state, driver)
    assert not clicks and logs and why in logs[0]


def test_it_never_wakes_the_sheep():
    state, driver, _, clicks, _ = scene(mob('a', 8), mob('b', 9), mob('sheep', 12, on_him=False))
    driver.linked_fight = NS(secondary=NS(guid='sheep'))
    assert 'wake the sheep' in cast(state, driver)[0] and not clicks


def test_one_that_lands_wrong_is_stopped():
    state, driver, said, _, world = scene(mob('a', 8), mob('b', 9))
    driver.awareness.survey = lambda s, where, probe=False: (s, (mob('a', 8), mob('b', 9)), ())
    logs = cast(state, driver)
    assert 'hits nobody' in logs[-1] and said == ['/stopcasting']


@pytest.mark.parametrize('others,first', [
    ((3.6, 4.), 'nova'), ((3.6,), 'nova'),      # two at his side: freeze them and get away (the operator 20261228)
    ((20.,), 'sheep')])
def test_who_stands_beside_him_is_frozen_who_is_on_the_way_is_sheeped(monkeypatch, others, first):
    order = []
    monkeypatch.setattr(mage_tactics, 'reactive_control', lambda s, **_: order.append('sheep') or s)
    monkeypatch.setattr(mage_tactics, 'frost_kite', lambda s, **_: order.append('nova') or s)
    monkeypatch.setattr(mage_tactics, 'nova_ready', lambda s, d: object())
    state, driver, *_ = scene(mob('a', 3), *(mob(str(x), x) for x in others))
    mage_tactics.reactive_control_and_kite(state(), driver=driver, fresh=None, log=lambda _: None)
    assert order[0] == first


class Keys:
    def __init__(self):
        self.down = []

    def key_down(self, scan):
        self.down.append(scan)

    def key_up(self, scan):
        pass


def facing(target_at):
    keys = Keys()
    driver = NS(keyboard=keys, combat_position=lambda _: NS(x=0., y=0., map_id=0, facing_rad=0.),
                target_position=lambda _: target_at, emergency_stop_requested=lambda: False,
                wow_is_foreground=lambda: True)
    world_travel._TURN_CALIBRATIONS[keys] = ('me', 0, 1, 3.)
    state = NS(player=NS(guid='me', dead=False, in_combat=True), combat_target=NS(dead=False),
               flamestrike_hit=0, truncated=False, current_cast_remaining_ms=1500, fireball_cast_remaining_ms=None)
    return state, driver, keys


def test_he_turns_after_an_enemy_that_runs_past_him():
    state, driver, keys = facing(Vec3(-10, 2, 0))
    assert kf.keep_facing(state, driver, sleep=lambda _: None) and len(keys.down) == 1
    state, driver, keys = facing(Vec3(10, 1, 0))
    assert not kf.keep_facing(state, driver, sleep=lambda _: None) and not keys.down


def test_he_turns_during_the_cast_not_only_before_it():
    state, driver, keys = facing(Vec3(0, 12, 0))
    watch_cast(lambda s, delay=.15: s, driver)(state, .1)
    assert keys.down


def test_a_target_out_of_range_is_faced_until_it_comes_back():
    away = NS(dead=False, fireball_in_range=False, entry_id=2266, name='Hillsbrad Farmer')
    back = NS(dead=False, fireball_in_range=True, entry_id=2266, name='Hillsbrad Farmer')
    player = NS(target_guid='g', in_combat=True)
    frames = iter([away, away, back])
    turned, logs = [], []
    driver = NS(face_combat_target=lambda s: turned.append(1) or s)
    out = close_in.face_until_in_range(NS(player=player, combat_target=away), driver=driver, log=logs.append,
                                       fresh=lambda s, _: NS(player=player, combat_target=next(frames)))
    assert out.combat_target is back and len(turned) == 3 and len(logs) == 1


def test_a_lost_key_press_is_repeated_and_a_failure_named():
    """Live 20261228: 3 of 4 'did not start', given up a third of a second after one press."""
    state, driver, _, clicks, world = scene(mob('a', 8), mob('b', 9))
    presses = []
    driver.aim_blizzard = lambda s, a: presses.append(1) or world.update(aim=len(presses) > 1)
    cast(state, driver)
    assert len(presses) == 2 and clicks == [1]
    state, driver, _, clicks, world = scene(mob('a', 8), mob('b', 9))
    driver.aim_blizzard = lambda s, a: None
    assert 'did not show its circle' in cast(state, driver)[-1] and not clicks


def test_with_three_more_on_him_the_cone_may_wake_the_sheep():
    from wotlkbuddy.combat.cone_of_cold import in_the_cone
    for awake, hit in ((2, 0), (3, 3)):
        state, driver, *_ = scene(*(mob(g, 4, i) for i, g in enumerate('abc'[:awake])), mob('sheep', 5))
        driver.combat_position = lambda _: NS(position=Vec3(0, 0, 0), map_id=0, facing_rad=0.)
        driver.linked_fight = NS(secondary=NS(guid='sheep'))
        assert len(in_the_cone(state(), driver)) == hit


def test_he_turns_to_them_before_he_puts_it_down():
    """Live 20261228-234349: he had run past them, cast it on the empty floor ahead and lost 445 health in it."""
    state, driver, _, clicks, world = scene(mob('a', 9), mob('b', 10))
    order = []
    driver.face_combat_target = lambda s: order.append('turn') or s
    driver.corpse_mouse = lambda: NS(move=lambda x, y: order.append('aim') or world.update(obs='b'),
                                     left_click=lambda: clicks.append(1) or world.update(aim=False, obs='channel'))
    cast(state, driver)
    assert order[:2] == ['turn', 'aim'] and clicks == [1]


@pytest.mark.parametrize('distance,facing_rad,cast_it', [(9.5, 0., True), (9.5, 3.1, False), (4., 0., False), (20., 0., False)])
def test_with_none_of_them_under_the_cursor_only_straight_ahead(distance, facing_rad, cast_it):
    state, driver, _, clicks, world = scene(mob('a', distance), mob('b', distance, 1.))
    driver.combat_position = lambda _: NS(position=Vec3(0, 0, 0), map_id=0, facing_rad=facing_rad)
    driver.corpse_mouse = lambda: NS(move=lambda x, y: None,
                                     left_click=lambda: clicks.append(1) or world.update(aim=False, obs='channel'))
    logs = cast(state, driver)
    assert bool(clicks) is cast_it and (cast_it or 'under the cursor' in logs[-1])


def test_one_hurt_by_somebody_else_is_no_hit():
    state, driver, said, _, world = scene(mob('a', 8), mob('b', 9))
    seen = iter(range(500, 0, -1))
    driver.awareness.survey = lambda s, where, probe=False: (s, (mob('a', 8), mob('b', 9, health=next(seen))), ())
    assert 'hits nobody' in cast(state, driver)[-1] and said == ['/stopcasting']


def test_the_circle_goes_to_their_feet_not_to_the_floor_behind_them():
    """Live 20261229-004432: 'it hits nobody' on two rooted ones nine yards before him."""
    state, driver, _, clicks, world = scene(mob('a', 9), mob('b', 10))
    at = []

    def move(x, y):
        at.append((x, round(y, 2)))
        world.update(obs='a' if .44 <= y <= .57 else '-')
    driver.corpse_mouse = lambda: NS(move=move, left_click=lambda: clicks.append(at[-1]) or world.update(aim=False, obs='channel'))
    cast(state, driver)
    assert clicks == [(.5, .56)]
