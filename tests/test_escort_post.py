"""Live 20261228-221810, Gerenzo's Orders: he guarded Piznik from the corner they were both cornered in."""
from math import hypot
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing import escort as E, escort_post as P, ward

PIZNIK = Vec3(962.967, -263.785, -5.31819)


def test_the_places_come_from_the_realm():
    places = P.ambushes()[4276]
    assert len(places) == 2 and all(7. < p.distance_to(PIZNIK) < 9. for p in places)
    assert 10638 in P.ambushes()        # Kanati Greycloud
    assert all(len(E.load_routes()[entry]) == 1 for entry in P.ambushes())


def tunnel(a, b):
    """The mine: open to the west of Piznik, ten yards wide."""
    inside = lambda p: p.x <= PIZNIK.x+2 and abs(p.y-PIZNIK.y) <= 10
    return [a, b] if inside(a) and inside(b) else []


def test_he_shoots_from_down_the_tunnel():
    places = P.ambushes()[4276]
    spot = P.shooting_place(PIZNIK, places, tunnel, lambda a, b: False)
    assert spot.distance_to(PIZNIK) <= P.FROM_HIM
    assert all(P.FROM_THEM[0] <= spot.distance_to(p) <= P.FROM_THEM[1] for p in places)
    assert spot.x < min(p.x for p in places)
    assert P.shooting_place(PIZNIK, places, tunnel, lambda a, b: True) is None          # he sees nothing from there


def test_who_appears_far_off_leaves_him_where_he_is():
    assert P.shooting_place(PIZNIK, [Vec3(PIZNIK.x-45, PIZNIK.y, PIZNIK.z)], tunnel, lambda a, b: False) is None


def guard(monkeypatch, *, tired=False, attack_at=99):
    """The follow loop beside one who stands still; returns what he did."""
    monkeypatch.setattr(ward, '_ward', None)
    spot, did, frame = Vec3(20., 0., 0.), [], NS(n=0, me=Vec3(1., 0., 0.))
    npc = NS(entry=4276, guid='piznik', position=Vec3(0., 0., 0.), health=484, target=None, on_him=None)
    foe = NS(entry=3998, guid='foe', name='Vermin', position=Vec3(3., 0., 0.), health=500, target='piznik', on_him=False)

    def cap():
        frame.n += 1
        quest = NS(quest_id=1090, complete=frame.n > 12, failed=False)
        return NS(quests=(quest,), player=NS(guid='me', in_combat=False, dead=False))

    def walk(state, where, point):
        did.append('walk')
        frame.me = point
    here = lambda s: NS(position=frame.me, map_id=1)
    E.follow(NS(quest_id=1090, title='t', npc_entry=4276, npc_name='Piznik', route=(npc.position,)), cap=cap,
             position=here, census=lambda s, w: [npc], enemies=lambda s, w: [foe] if frame.n >= attack_at else [],
             walk=walk, engage=lambda s, t: did.append('shoot'), defend=None, log=lambda _: None,
             post=lambda: spot, rest=lambda s, n: did.append('rest') or tired, sleep=lambda _: None)
    return did, hypot(frame.me.x-spot.x, frame.me.y-spot.y)


def test_he_goes_there_once_and_shoots_from_there(monkeypatch):
    did, off = guard(monkeypatch, attack_at=6)
    assert did[0] == 'walk' and did.count('walk') == 1 and off == 0.
    assert 'rest' in did and did[-1] == 'shoot'


@pytest.mark.parametrize('mana,attacked,sits', [(2000, False, False), (900, False, True), (900, True, True)])
def test_between_two_attacks_he_drinks_until_the_next_come(monkeypatch, mana, attacked, sits):
    asked = []

    def supplies(*, capture, **k):
        asked.append(k['restock'])
        capture()
    monkeypatch.setattr('wotlkbuddy.combat.mage_supplies.maintain_mage_supplies', supplies)
    state = NS(player=NS(health=683, max_health=683), resources=NS(mana=mana, max_mana=2157))
    run = lambda: P.rest_at_post(state, None, cap=lambda: state, driver=None, log=None, attacked=lambda s: attacked)
    if attacked:
        with pytest.raises(LiveControlError, match='up again'):
            run()
    else:
        assert run() is sits
    assert bool(asked) is sits


@pytest.mark.parametrize('bend,fighting,ready,blinks', [
    (0., False, True, True), (9., False, True, False), (0., True, True, False), (0., False, False, False)])
def test_he_blinks_down_a_straight_tunnel(monkeypatch, bend, fighting, ready, blinks):
    """Live 20261228-234349: on foot he was at the place they appear just as the first two came."""
    monkeypatch.setattr('wotlkbuddy.combat.blink.ready_blink', lambda s: ready or None)
    monkeypatch.setattr('time.sleep', lambda s: None)
    here, spot, cast, turned = Vec3(0., 0., 0.), Vec3(27., 0., 0.), [], []
    state = NS(player=NS(in_combat=fighting))
    nav = NS(find_path=lambda m, a, b: [a, Vec3(13., bend, 0.), b])
    driver = NS(keyboard=None, combat_position=None, cast_blink=lambda s: cast.append(1))
    done = P.blink_there(state, NS(position=here, map_id=1), spot, driver=driver, nav=nav, cap=None, log=lambda _: None,
                         face=lambda point, **k: turned.append(point) or state)
    assert done is blinks and bool(cast) is blinks and turned == [spot]*blinks


def test_the_place_is_known_before_the_quest_is_taken(monkeypatch):
    monkeypatch.setattr(P, '_places', {})
    monkeypatch.setattr(ward, '_ward', None)
    said = []
    P.find_post(4276, NS(find_path=lambda m, a, b: tunnel(a, b)), 1, said.append)
    assert P.his_post() is None                 # he guards nobody yet
    ward.watch_over(NS(entry=4276, guid='piznik'), 'Piznik')
    assert P.his_post() is not None and len(said) == 1


@pytest.mark.parametrize('back_at,away,waits', [(150., 5., True), (9999., 5., False), (150., 500., False)])
def test_he_waits_for_him_to_come_back(back_at, away, waits):
    """Live 20261229-004432: thirteen minutes to get to Piznik, and he left halfway through his return."""
    from wotlkbuddy.questing.escort_session import wait_for_him
    clock, fought = [0.], []
    escort = NS(title='t', npc_name='Piznik', npc_entry=4276, route=(Vec3(0., 0., 0.),))

    def observe():
        return NS(player=NS(dead=False, in_combat=clock[0] == 10.)), NS(position=Vec3(away, 0., 0.))
    here = wait_for_him(escort, observe=observe, defend=fought.append, halted=lambda: False, log=lambda _: None,
                        census=lambda s, w: [NS(entry=4276, health=484, position=Vec3(0., 0., 0.))] if clock[0] >= back_at else [],
                        sleep=lambda s: clock.__setitem__(0, clock[0]+s), now=lambda: clock[0])
    assert here is waits and (away > 60 or len(fought) == 1)
