"""Live 20261224-174931: Farmer Getz was never pulled, for a Farmhand that would not have come."""
from argparse import Namespace
from math import inf
from time import monotonic
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.combat.mob_roles import VOIDWALKER
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.assist import helps
from wotlkbuddy.questing import clear_nearby, kill_order
from wotlkbuddy.questing.encounter import Enemy, assess_encounter
from wotlkbuddy.questing.fight_verdict import decide
from wotlkbuddy.questing.isolation import forecast
from wotlkbuddy.questing.session_objectives import wait_for_deferred_objective

GETZ, RAY, FARMER, FARMHAND, WILKES = 2403, 232, 2266, 2360, 2449
CONJUROR = 1914
HERE = NS(position=Vec3(0, 0, 0), map_id=None)


def mob(entry, x, y=0., level=23, health=618):
    return Enemy(f'{entry}-{x}-{y}', entry, str(entry), Vec3(x, y, 0), level, 'normal', health)


def him():
    return NS(level=23, health=412, max_health=412, dead=False, guid='me'), NS(mana=1396, max_mana=1396)


def test_only_the_same_faction_comes_when_one_is_attacked():
    assert not helps(FARMHAND, GETZ) and not helps(GETZ, FARMHAND) and not helps(FARMER, RAY)
    assert helps(FARMER, FARMHAND) and helps(GETZ, WILKES)
    assert helps(VOIDWALKER, CONJUROR) and helps(CONJUROR, VOIDWALKER)      # a pet fights for its master
    assert helps(None, GETZ) and helps(99999999, GETZ)                      # not in the realm data: it comes


def test_getz_is_a_fight_with_one_beside_a_farmhand():
    player, resources = him()
    getz, farmhand, farmer = mob(GETZ, 28, level=24, health=665), mob(FARMHAND, 28, 4), mob(FARMER, 28, 12)
    crowd = (getz, farmhand, farmer)
    state = NS(player=player, resources=resources, action_spells=())
    assert decide(state, getz, crowd, HERE, NS()).kind == 'take'
    assert assess_encounter(player, resources, HERE.position, getz, crowd, (GETZ,)).enemies == (getz,)
    pulled = forecast(farmhand, crowd, HERE.position, player=player, driver=NS(), map_id=None)
    assert [m.entry for m in pulled.joiners] == [FARMER]


def test_whoever_stands_by_him_still_counts():
    player, _ = him()
    getz, farmhand = mob(GETZ, 28, level=24), mob(FARMHAND, 6)
    assert forecast(getz, (getz, farmhand), HERE.position, player=player, driver=NS(), map_id=None).count == 2


@pytest.mark.parametrize('expires,kills,waits', [(900., 0, False), (900., 1, True), (inf, 0, True)])
def test_he_does_not_stand_idle_over_a_quest_set_aside_for_a_while(monkeypatch, expires, kills, waits):
    monkeypatch.setattr(clear_nearby, 'clear_nearby', lambda **_: kills)
    state = NS(truncated=False, player=NS(guid='me', level=23, dead=False),
               quests=(NS(quest_id=527, complete=False, objectives=()),))
    memory = {('me', 527): (monotonic()+expires, 23, 0.)}
    args, report = Namespace(_session_identity={'guid': 'me'}, _quest_deferrals=memory), {}
    waited = wait_for_deferred_objective(args, state, NS(quest_id=527), report, lambda _: None,
                                         location=lambda: None, driver=NS(), cap=lambda: state)
    assert waited is waits and bool(memory) is waits and ('active_objective' in report) is waits


def test_a_refused_kill_lets_the_others_of_the_quest_go_first(monkeypatch):
    from wotlkbuddy.questing import hunt_engagement as H
    monkeypatch.setattr(kill_order, '_put_off', {})
    monkeypatch.setattr(H, 'clear_named_guard', lambda *a, **kw: None)
    state = NS(player=NS(target_guid=None))
    routes = NS(route_replans=0, staging_visited=[], force_spawn_search=False)
    H.reject_quest_pull(state, None, 'getz', None, routes=routes, allowed_sources=(GETZ,), unhittable_guids=set(),
                        unhittable_positions=[], world_position=lambda _: (1, HERE), driver=NS(), now=monotonic,
                        log=lambda _: None, fresh=lambda s: s)
    pairs = [(NS(entry=e), None) for e in (GETZ, RAY, FARMHAND)]
    assert kill_order.reachable_first(pairs)[0].entry == RAY


def test_he_waits_for_a_wandering_guard_to_step_away_and_then_pulls(monkeypatch):
    # The operator: watch the guards and time the attack to pull one at a time.
    from wotlkbuddy.questing import isolation
    from wotlkbuddy.questing.pull_windows import strays, watch_for_gap
    monkeypatch.setattr(isolation, 'WANDER_SECONDS', 0.)         # watched long enough: it only wanders
    player, resources = him()
    player.in_combat, player.target_guid, player.level = False, 'getz', 23
    getz = Enemy('getz', GETZ, 'Farmer Getz', Vec3(28, 0, 0), 24, 'normal', 665)
    friend = lambda y: Enemy('wilkes', WILKES, 'Citizen Wilkes', Vec3(28, y, 0), 25, 'normal', 713)
    state = NS(player=player, resources=resources, action_spells=(), combat_target=NS(
        entry_id=GETZ, attackable=True, dead=False, health=665, reaction=2, level=24, classification='normal'))
    walk = iter([4., 6., 9., 15., 15.])
    clock = iter(range(99))
    here = NS(position=Vec3(0, 0, 0), map_id=0)
    awareness = NS(_fresh=lambda s: s, survey=lambda s, where, probe=False: (s, (getz, friend(next(walk))), ()))
    driver, logs = NS(), []

    def watch():
        return watch_for_gap(state, getz, here, driver=driver, awareness=awareness, player_position=lambda _: here,
                             sleep=lambda _: None, log=logs.append, now=lambda: next(clock))
    _, verdict, enemies = watch()
    assert verdict.kind == 'take' and verdict.group == (getz,)
    assert 'stands apart' in logs[-1]
    assert strays(driver, enemies) and not strays(NS(), enemies)       # nobody moves: no use waiting
    walk = iter([4.] * 20)
    assert watch()[1] is None


def test_a_farmhand_does_not_close_the_window_on_getz():
    from wotlkbuddy.questing.pull_windows import guard_margins
    getz, farmhand, wilkes = mob(GETZ, 28), mob(FARMHAND, 28, 3), mob(WILKES, 28, 5)
    margins = guard_margins(HERE.position, getz, (getz, farmhand, wilkes))
    assert margins[farmhand.guid][1] > 0 > margins[wilkes.guid][1]


def test_he_is_rested_for_those_who_may_come_as_well():
    """Live 20270101-194754, the raptors by the Stolen Silver: pulled at 90% health and 76% mana as 'one in that fight'."""
    from wotlkbuddy.questing.fight_verdict import decide
    claw = lambda guid, x, y=0., level=16: Enemy(guid, 3256, 'Sunscale Scytheclaw', Vec3(x, y, 0), level, 'normal', 356)
    camp = (claw('a', 20), claw('b', 31, 9), claw('c', 31, -11, 18))
    player = NS(guid='me', level=19, health=325, max_health=362, target_guid='a', in_combat=False, dead=False)
    state = NS(player=player, resources=NS(mana=780, max_mana=1038), action_spells=(), quests=())
    here = NS(position=Vec3(0, 0, 0), map_id=None)
    driver = NS(camp_sightings={'a': (monotonic()-20, Vec3(18, 0, 0), True, 2.)})
    assert decide(state, camp[0], camp, here, driver).kind == 'rest'
    player.health, state.resources.mana = 362, 1030
    assert decide(state, camp[0], camp, here, driver).kind == 'take'
    assert decide(state, camp[0], camp, here, NS()).reason.count('more') == 0
