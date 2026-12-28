"""Live 20261228-063455: axes from 29 yards, 642 health down to 112, and he looked for whoever it was."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.combat import find_attacker as F
from wotlkbuddy.combat.crowd_control import LinkedFight
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live import face_point as face

ME = Vec3(0., 0., 0.)


def logger(guid, x, on_him=True, health=449):
    return NS(guid=guid, entry=3989, position=Vec3(x, 0., 0.), level=19, health=health, on_him=on_him)


def scene(rows, monkeypatch, target=''):
    game = NS(target=target, turned=[], said=[])

    def state():
        return NS(player=NS(guid='me', in_combat=True, dead=False, target_guid=game.target, health=400, max_health=642),
                  target_auras=(), combat_target=None)

    def chat(text):
        # Tab goes round everyone in front of him, whoever they are after.
        guids = [m.guid for m in rows]
        game.target = guids[(guids.index(game.target)+1) % len(guids) if game.target in guids else 0]
    monkeypatch.setattr(face, 'face_point', lambda p, **k: game.turned.append(p.x) or state())
    game.driver = NS(awareness=NS(read=lambda s, p: tuple(rows), names={3989: 'Venture Co. Logger'}),
                     combat_position=lambda s: NS(position=ME), keyboard=NS(key_down=None), chat=chat,
                     emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True)
    game.find = lambda: F.find_attacker(state(), driver=game.driver, fresh=lambda s, d=.1: state(), log=game.said.append)
    game.state = state
    return game


def test_he_turns_to_the_one_that_is_after_him(monkeypatch):
    game = scene([logger('bystander', 5., on_him=False), logger('thrower', 29.), logger('far', 60.)], monkeypatch)
    state, found = game.find()
    assert found and state.player.target_guid == 'thrower' and game.turned == [29.]
    assert game.said == ['Venture Co. Logger is hitting him from 29 yards; fighting it']


def test_nobody_after_him_means_nobody_is_picked(monkeypatch):
    game = scene([logger('bystander', 5., on_him=False), logger('unread', 6., on_him=None)], monkeypatch)
    assert game.find()[1] is False and not game.turned


def test_the_sheep_comes_last(monkeypatch):
    game = scene([logger('sheep', 5.), logger('thrower', 29.)], monkeypatch)
    game.driver.linked_fight = NS(secondary=NS(guid='sheep'))
    assert game.find()[0].player.target_guid == 'thrower'


@pytest.mark.parametrize('rows,left', [
    ([], True),                                             # out of sight, or dead and gone
    ([logger('first', 55., on_him=False)], True),           # ran off
    ([logger('first', 55.)], False),                        # far, but still after him
    ([logger('first', 12., on_him=False)], False),
])
def test_the_one_he_was_fighting_has_left(monkeypatch, rows, left):
    game = scene(rows, monkeypatch)
    first = NS(guid='first')
    gone, seen = F.has_left(game.state(), first, game.driver, None, 100.)
    assert gone is False                                    # never on one reading
    assert F.has_left(game.state(), first, game.driver, seen, 101.5)[0] is left


def test_a_sheep_is_not_renewed_for_one_that_ran_off(monkeypatch):
    """Live 20261228-040248: one Marine left, sheeped five times over, a minute and a half."""
    from wotlkbuddy.combat import crowd_control as C
    game = scene([logger('sheep', 20.)], monkeypatch)
    monkeypatch.setattr(C, 'refresh_expired_control', lambda *a, **k: pytest.fail('sheeped it again'))
    monkeypatch.setattr(C, 'exact_hostile', lambda s, e: s.player.target_guid == e.guid)
    monkeypatch.setattr(C, 'free_attacker', lambda *a: None)
    monkeypatch.setattr(C, 'recovery_needed', lambda s: False)
    game.driver.linked_fight = LinkedFight(NS(guid='first'), NS(guid='sheep', name='', entry=3989),
                                           NS(spell='Polymorph', aura=118, duration=50), 0., primary_seen=-1e9)
    state, fights = C.linked_focus(game.state(), driver=game.driver, fresh=lambda s, d=.1: game.state(), log=game.said.append)
    assert fights and state.player.target_guid == 'sheep' and game.driver.linked_fight is None
