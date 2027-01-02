"""Live 20261228-044200: Gilthares Firebough dead in two minutes, among 24 of Theramore's soldiers."""
from types import SimpleNamespace as NS

from test_recorded_clear import Scene, no_walls

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.crowd_model import Crowd
from wotlkbuddy.questing import escort_sweep as W
from wotlkbuddy.questing.encounter import Enemy
from wotlkbuddy.questing.escort import load_routes

MARINE = 3385
NOBODY = no_walls        # the fixture that takes the walls out of these tests


def soldier(guid, x, y=0., z=0., level=16):
    return Enemy(guid, MARINE, 'Theramore Marine', Vec3(x, y, z), level, 'normal', 356)


def test_the_camp_ends_where_nobody_lives_for_a_while():
    way, living = W.stretch(load_routes()[3465], Crowd(1, 27, 'Scourge'))
    assert living >= 15 and 200 < W.length(way) < 400
    assert all(p.y < -3560. for p in way)     # the gate, long before the pirates


def test_a_road_with_one_here_and_there_is_not_cleared():
    way, living = W.stretch(load_routes()[11856], Crowd(1, 20, 'Scourge'))      # Kaya Flathoof
    assert living >= 4 and W.length(way) < 130


def camp(monkeypatch, soldiers, hostile=True):
    route = tuple(Vec3(float(x), 0., 0.) for x in range(0, 90, 40))
    monkeypatch.setattr(W, 'AT_A_TIME', 90.)     # far enough apart here to be shot one by one
    scene = Scene(monkeypatch, soldiers, route=())
    scene.health = 382
    state = scene.state
    scene.state = lambda: NS(**{**vars(state()), 'player': NS(**{**vars(state().player), 'level': 27, 'max_health': 642,
                                                                  'health': 642}), 'quest_completions': ()})
    crowd = NS(near=lambda p, r: [(MARINE, m.position.x, m.position.y, m.position.z) for m in soldiers],
               templates={MARINE: NS(faction=1077)}, hostile=lambda t: hostile)
    lines = []

    def go():
        return W.sweep(route, crowd, log=lines.append, now=lambda: scene.clock, driver=scene.driver,
                       nav=NS(find_path=lambda m, a, b: [a, b]), travel=scene.travel, sample=scene.sample,
                       sleep=scene.wait)
    return scene, go, lines


def test_soldiers_far_below_him_are_shot_too_and_he_comes_back(monkeypatch):
    aside, above = soldier('aside', 40., 60.), soldier('above', 40., 0., 12.)
    scene, go, lines = camp(monkeypatch, [soldier(f's{i}', 10.+18*i, 8.) for i in range(5)]+[aside, above])
    assert go() is True
    assert {m.guid for m in scene.mobs} == {'aside', 'above'}       # neither would reach the one he escorts
    assert scene.me.distance_to(Vec3(0., 0., 0.)) < 5. and 'going back' in lines[-3]+lines[-2]+lines[-1]


def test_he_turns_round_before_the_first_are_back(monkeypatch):
    scene, go, _ = camp(monkeypatch, [soldier(f's{i}', 4.+16*i, 8.) for i in range(6)])
    fight = scene.fight
    scene.driver.on_aggro = lambda s: (scene.wait(100.), fight(s))[1]
    go()
    assert 0 < len(scene.shots) < 6 and scene.me.x < 5.


def test_two_or_three_are_not_worth_the_walk(monkeypatch):
    scene, go, _ = camp(monkeypatch, [soldier('a', 20.), soldier('b', 60.)])
    assert go() is False and not scene.shots


def test_only_beside_one_whose_escort_he_can_take_now():
    from wotlkbuddy.questing.quest_items import known_catalog
    catalog = known_catalog()
    if catalog is None:
        return
    me = lambda level=27, done=(), active=(): NS(
        player=NS(level=level, guid='me'), quest_completions=done,
        resources=NS(race_token='Scourge', class_token='MAGE'), quests=tuple(NS(quest_id=q) for q in active))
    assert W.escort_offered(3465, me(), catalog).quest_id == 898
    assert W.escort_offered(3465, me(done=((898, True),)), catalog) is None
    assert W.escort_offered(3465, me(active=(898,)), catalog) is None
    assert W.escort_offered(3465, me(level=10), catalog) is None
    assert W.escort_offered(3339, me(), catalog) is None
