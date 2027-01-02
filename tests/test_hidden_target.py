"""Live 20261228-202656: 25 Frostbolts at a Rifleman behind a wall while a Soldier beat him to death."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.combat import crowd_control, find_attacker as F
from wotlkbuddy.combat.crowd_control import LinkedFight
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live import face_point as face
from wotlkbuddy.questing import defense

ME = Vec3(0., 0., 0.)
REFUSED = 'Target not in line of sight'


def mob(guid, x, on_him=True):
    return NS(guid=guid, entry=3376, position=Vec3(x, 0., 0.), level=24, health=600, on_him=on_him)


@pytest.fixture
def fight(monkeypatch):
    game = NS(target='rifleman', rows=[mob('rifleman', 21.), mob('soldier', 3.)], keys=[], said=[], clear=True)
    game.others = lambda: [m for m in game.rows if m.guid != game.target]

    def state(*a):
        return NS(player=NS(guid='me', in_combat=True, dead=False, target_guid=game.target), combat_target=None)

    def select(s, enemy, **k):
        game.target = enemy.guid
        return state()
    monkeypatch.setattr(crowd_control, 'select_exact', select)
    monkeypatch.setattr(crowd_control, 'protected_control_target', lambda s, d: False)
    monkeypatch.setattr(face, 'face_point', lambda p, **k: state())
    monkeypatch.setattr('wotlkbuddy.combat.mage_tactics.backward_pulse',
                        lambda driver, sleep, seconds, direction='backward': game.keys.append(direction))
    game.driver = NS(awareness=NS(read=lambda s, p: tuple(game.rows), names={},
                                  survey=lambda s, w, probe: (s, list(game.rows), ())),
                     combat_position=lambda s: NS(position=ME), keyboard=NS(key_down=None),
                     direct_path_clear=lambda a, b: game.clear, face_combat_target=lambda s: s,
                     emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True)
    game.act = lambda hidden=('rifleman',): F.leave_the_hidden_one(
        state(), driver=game.driver, fresh=state, log=game.said.append, hidden=lambda g, within=4.: g in hidden, sleep=None)
    return game


def test_he_fights_the_one_beside_him(fight):
    fight.act()
    assert fight.target == 'soldier' and not fight.keys


def test_a_target_he_can_see_is_kept(fight):
    fight.act(hidden=())
    assert fight.target == 'rifleman' and not fight.said


def test_with_a_sheep_the_hidden_one_comes_after_the_one_beside_him(fight):
    fight.rows.append(mob('sheep', 3.))
    rifleman, sheep = NS(guid='rifleman'), NS(guid='sheep')
    fight.driver.linked_fight = linked = LinkedFight(rifleman, sheep, None, 1e9)
    fight.act()
    assert fight.target == linked.primary.guid == 'soldier' and linked.remaining == (rifleman,)


def test_the_sheep_is_not_woken_for_it(fight):
    fight.rows[1:] = [mob('sheep', 3.)]
    fight.driver.linked_fight = LinkedFight(NS(guid='rifleman'), NS(guid='sheep'), None, 1e9)
    fight.act()
    assert fight.target == 'rifleman' and fight.keys == ['backward']*2


def test_one_that_has_not_noticed_him_is_left_for_the_sheep(fight, monkeypatch):
    # Live 20270102-060110: a Rock Keeper behind a hump, not after him, and the Geomancer before it sheeped twice
    monkeypatch.setattr(crowd_control, 'exact_hostile', lambda s, e: s.player.target_guid == e.guid)
    fight.rows[:] = [mob('rifleman', 21., on_him=False), mob('sheep', 12.)]
    named = lambda guid: NS(guid=guid, name=guid.title(), entry=3376)
    fight.driver.linked_fight = LinkedFight(named('rifleman'), named('sheep'), None, 1e9)
    fight.act()
    assert fight.target == 'sheep' and fight.driver.linked_fight is None and not fight.keys
    assert defense.opened_on(fight.driver, 'sheep') and 'sheeped Sheep instead' in fight.said[0]


def test_alone_with_it_he_steps_to_where_he_sees_it(fight):
    del fight.rows[1:]
    fight.act()
    assert fight.keys == ['forward']*2


def test_he_backs_off_instead_when_others_stand_there(fight):
    fight.rows[1:] = [mob('camp', 15., on_him=False)]
    fight.act()
    assert fight.keys == ['backward']*2


def test_no_step_where_he_cannot_walk(fight):
    del fight.rows[1:]
    fight.clear = False
    fight.act()
    assert not fight.keys


def snap(error):
    return NS(player=NS(guid='me', target_guid='far', in_combat=True),
              combat_target=NS(entry_id=1943, dead=False, health=449, attackable=True, attacks_player=True), ui_error=error)


def test_a_refusal_marks_it_hidden_even_when_the_client_says_it_only_once(monkeypatch):
    monkeypatch.setattr(defense, '_unseen', {})
    monkeypatch.setattr(defense, 'creature_entry_from_guid', lambda guid: 1943)
    pending = ('far', 1943, 449, 'Frostbolt')
    defense.settle_previous_cast(snap((5, 'far', REFUSED)), pending, 0, log=lambda _: None)
    assert defense.hidden('far')
    defense._unseen.clear()
    monkeypatch.setattr(defense, 'blocked_cast', lambda *a: None)       # said long ago, not repeated
    defense.settle_previous_cast(snap((5, 'far', REFUSED)), pending, 1, log=lambda _: None)
    assert defense.hidden('far')


def test_he_does_not_wait_out_a_cast_that_was_refused(monkeypatch):
    monkeypatch.setattr(defense, '_error_before', {'me': 4})
    assert defense.refused_at_once(snap((5, 'far', REFUSED)))
    assert not defense.refused_at_once(snap((4, 'far', REFUSED)))
    assert not defense.refused_at_once(snap((5, 'far', "Can't do that while stunned")))


def test_two_he_cannot_see_are_not_worth_turning_to_and_fro(fight, monkeypatch):
    """Live 20261229-053000: 350 times in 40 minutes, each refusal forgotten before the next one."""
    from wotlkbuddy.questing import defense
    monkeypatch.setattr(defense, 'monotonic', lambda: 100.)
    monkeypatch.setattr(defense, '_unseen', {'rifleman': 98., 'soldier': 93.})
    assert defense.hidden('rifleman') and not defense.hidden('soldier') and defense.hidden('soldier', F.STILL_HIDDEN)
    asked = []
    monkeypatch.setattr(F, 'step_to_see', lambda state, **k: asked.append('step') or state)
    fight.act(hidden=('rifleman', 'soldier'))
    assert asked == ['step'] and fight.target == 'rifleman'
