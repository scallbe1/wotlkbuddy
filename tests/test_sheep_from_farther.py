"""Two Dalaran mages just past Polymorph range (live 20261223-172959, 38m16)."""
from types import SimpleNamespace as NS

from wotlkbuddy.combat import crowd_control as cc
from wotlkbuddy.combat import mage_tactics as mt
from wotlkbuddy.game.types import Vec3

WIZARD = NS(guid='wizard', entry=1889, name='Dalaran Wizard', position=Vec3(36, 0, 0))
RULE = cc.CONTROL_RULES['MAGE'][0]


class Field:
    """He walks along x toward a mage standing at 36 yards."""

    def __init__(self, blocked=False, joins_at=None):
        self.x, self.pulses, self.logs = 0., 0, []
        self.joins_at = joins_at
        keyboard = NS(key_down=lambda code: None, key_up=self.stepped)
        self.driver = NS(keyboard=keyboard, emergency_stop_requested=lambda: False,
                         wow_is_foreground=lambda: True, face_combat_target=lambda s: s,
                         direct_path_clear=lambda a, b: not blocked,
                         combat_position=lambda s: NS(position=Vec3(self.x, 0, 0)),
                         awareness=NS(survey=lambda s, w, probe=False: (s, (WIZARD,), ())))

    def stepped(self, code):
        self.pulses += 1
        self.x += 2.8

    def state(self, *_):
        near = 36-self.x <= 30
        return NS(player=NS(target_guid='wizard', dead=False, level=21,
                            in_combat=self.joins_at is not None and self.x >= self.joins_at),
                  combat_target=NS(entry_id=1889, attackable=True, dead=False, health=379, max_health=379,
                                   reaction=2, classification='normal', level=19,
                                   creature_type='Humanoid', attacks_player=False),
                  target_auras=(), recent_kills=(),
                  action_spells=(NS(name='Polymorph', spell_id=118, usable=True, in_range=near,
                                    cooldown_ms=0),))

    def step_in(self, monkeypatch):
        monkeypatch.setattr(cc, 'sleep', lambda s: None)
        return cc.step_into_range(self.state(), WIZARD, RULE, self.driver, self.state, self.logs.append)


def test_he_walks_into_polymorph_range_instead_of_opening_with_fireball(monkeypatch):
    field = Field()
    state = field.step_in(monkeypatch)
    assert cc.control_action(state, WIZARD, RULE, field.driver).spell_id == 118
    assert field.pulses == 3, 'and no closer than he must'
    assert 'stepping forward to sheep' in field.logs[0]


def test_he_does_not_step_through_a_wall_or_on_after_a_fight_starts(monkeypatch):
    walled = Field(blocked=True)
    walled.step_in(monkeypatch)
    assert walled.pulses == 0
    noticed = Field(joins_at=2)
    assert noticed.step_in(monkeypatch).player.in_combat and noticed.pulses == 1


def haste(health, attackers, target_health=379, kills=()):
    used = []
    state = NS(truncated=False, player=NS(dead=False, in_combat=True, health=health, max_health=382),
               resources=NS(class_token='MAGE'), actionbar_page=1, spell_targeting=False,
               current_cast_remaining_ms=0, fireball_cast_remaining_ms=0, player_auras=(),
               recent_kills=kills,
               action_spells=(NS(name='Icy Veins', spell_id=12472, usable=True, cooldown_ms=0, slot=9),),
               combat_target=NS(dead=False, attacks_player=True, health=target_health, max_health=379))
    driver = NS(cast_icy_veins=lambda s, spell: used.append(spell), _seen_attackers=set(attackers))
    mt.haste_hard_fight(state, driver=driver, fresh=lambda s, d=None: s, log=lambda m: None)
    return used


def test_icy_veins_goes_off_when_two_are_on_him_or_he_is_losing():
    assert haste(382, {'watcher', 'wizard'}) == [12472]
    assert haste(200, {'wizard'}) == [12472]
    assert haste(200, {'watcher', 'wizard'}, kills=((1, 'watcher', 'Dalaran Watcher'),)) == [12472]


def test_icy_veins_is_kept_for_hard_fights():
    assert haste(382, {'wizard'}) == []
    assert haste(350, {'watcher', 'wizard'}, kills=((1, 'watcher', 'Dalaran Watcher'),)) == []
    assert haste(200, {'wizard'}, target_health=60) == [], 'nearly dead already'
