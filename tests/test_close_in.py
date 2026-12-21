"""A caster that outranges him is fought from closer (live 20261221-033956)."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.combat.close_in import close_on_shooter


def setup(others=()):
    me = [Vec3(0, 0, 0)]
    wizard = NS(guid='w', position=Vec3(38, 0, 0))
    keys = []

    def key_down(code):
        keys.append(code)
        me[0] = Vec3(me[0].x + 2.8, 0, 0)       # one 0.4 s step at 7 yards a second

    def frame():
        d = me[0].distance_to(wizard.position)
        return NS(player=NS(target_guid='w', in_combat=True, dead=False),
                  combat_target=NS(entry_id=1889, name='Dalaran Wizard', fireball_in_range=d <= 35))
    driver = NS(combat_position=lambda s: NS(position=me[0]),
                awareness=NS(survey=lambda s, w, probe: (None, [wizard, *others], [])),
                keyboard=NS(key_down=key_down, key_up=lambda c: None),
                emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True)
    return driver, frame, keys, me


def test_he_steps_toward_a_caster_that_outranges_him():
    driver, frame, keys, me = setup()
    logs = []
    state = close_on_shooter(frame(), driver=driver, fresh=lambda s, d: frame(), log=logs.append,
                             sleep=lambda s: None)
    assert state.combat_target.fireball_in_range and 0 < len(keys) <= 3
    assert any('closing to 30' in line for line in logs)


def test_not_into_a_crowd():
    driver, frame, keys, me = setup(others=(NS(guid='a', position=Vec3(45, 5, 0)),))
    logs = []
    close_on_shooter(frame(), driver=driver, fresh=lambda s, d: frame(), log=logs.append,
                     sleep=lambda s: None)
    assert not keys and any('not closing in' in line for line in logs)
