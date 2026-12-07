"""Backing away behind a live cage: verified displacement, fail-closed geometry."""
from types import SimpleNamespace as NS

from wotlkbuddy.combat.crowd_control import CONTROL_RULES, LinkedFight
from wotlkbuddy.combat.mage_tactics import back_off_behind_control
from wotlkbuddy.game.types import Vec3

RULE = CONTROL_RULES['MAGE'][0]


class Yard:
    """Mage at the origin facing +x, with a pursuer in front on the same floor."""

    def __init__(self, *, pursuer=12., camp=None, clear=True, moved=-4.):
        self.x = 0.
        self.pursuer = pursuer
        self.camp = camp
        self.clear = clear
        self.moved = moved
        self.commands = []
        self.notes = []
        self.driver = NS(awareness=NS(survey=self.survey),
                         combat_position=self.position,
                         direct_path_clear=lambda a, b: self.clear,
                         emergency_stop_requested=lambda: False,
                         wow_is_foreground=lambda: True, keyboard=self)

    def survey(self, state, where, probe=False):
        mobs = [NS(guid='pursuer', entry=1779, position=Vec3(self.pursuer, 0, 0))]
        if self.camp is not None:
            mobs.append(NS(guid='camp', entry=1779, position=Vec3(self.camp, 0, 0)))
        return state, tuple(mobs), ()

    def position(self, state):
        return NS(position=Vec3(self.x, 0, 0), map_id=0, z=0, facing_rad=0)

    def key_down(self, key):
        self.commands.append('down')

    def key_up(self, key):
        self.commands.append('up')
        self.x = self.moved

    def state(self, *, attacks=True, in_range=True):
        return NS(truncated=False,
                  player=NS(guid='owner', target_guid='pursuer', dead=False,
                            in_combat=True, health=140, max_health=317),
                  combat_target=NS(entry_id=1779, dead=False, attackable=True,
                                   attacks_player=attacks, fireball_in_range=in_range,
                                   health=180, max_health=273),
                  target_auras=(), current_cast_remaining_ms=0,
                  fireball_cast_remaining_ms=0, resources=NS(class_token='MAGE'))

    def run(self, *, now=100., fight='active', attacks=True, in_range=True):
        if fight == 'active':
            self.driver.linked_fight = LinkedFight(
                NS(guid='pursuer', entry=1779), NS(guid='caged', entry=1782), RULE, 1000.)
        elif fight == 'expired':
            self.driver.linked_fight = LinkedFight(
                NS(guid='pursuer', entry=1779), NS(guid='caged', entry=1782), RULE, 50.)
        else:
            self.driver.linked_fight = None
        return back_off_behind_control(
            self.state(attacks=attacks, in_range=in_range), driver=self.driver,
            fresh=lambda s, *a: self.state(attacks=attacks, in_range=in_range),
            log=self.notes.append, sleep=lambda _: None, now=lambda: now)


def test_a_live_cage_buys_a_measured_step_away_from_the_camp():
    # A caged creature cannot follow, so the step is free while the cage holds.
    yard = Yard()
    yard.run()
    assert yard.commands == ['down', 'up'] and yard.x == -4
    assert yard.notes == ['Control back-off: verified separation 12.0->16.0y behind the cage']


def test_nothing_is_given_up_without_a_controlled_enemy():
    for fight in ('none', 'expired'):
        yard = Yard()
        yard.run(fight=fight)
        assert yard.commands == [] and yard.x == 0 and yard.notes == []


def test_a_camp_behind_us_refuses_the_step():
    # Backing up toward more enemies is not backing up into safe territory.
    yard = Yard(camp=-20.)
    yard.run()
    assert yard.commands == [] and yard.x == 0


def test_an_unclear_path_refuses_the_step():
    yard = Yard(clear=False)
    yard.run()
    assert yard.commands == [] and yard.x == 0


def test_an_attacker_not_confirmed_on_us_does_not_move_us():
    yard = Yard()
    yard.run(attacks=False)
    assert yard.commands == [] and yard.x == 0
    yard = Yard()
    yard.run(in_range=False)
    assert yard.commands == [] and yard.x == 0


def test_the_step_is_rate_limited_and_reported_when_unconfirmed():
    yard = Yard()
    yard.run()
    yard.run()
    assert yard.commands == ['down', 'up']            # the second beat stayed put

    quiet = Yard(moved=0.)
    quiet.run()
    assert quiet.commands == ['down', 'up']
    assert quiet.notes == ['Control back-off: step not confirmed; holding the measured position']
