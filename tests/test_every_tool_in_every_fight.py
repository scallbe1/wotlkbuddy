"""Live 20261225-202600: two deaths with Frost Nova, Blink and Polymorph all ready and none cast.

Once with a plan for a sheep that was long awake, once right after the
resurrection, when he was not told who stands where. And three enemies that ran
for their friends got another slow Fireball.
"""
import inspect
from time import monotonic
from types import SimpleNamespace as NS

import pytest

from test_bandage_before_potion import BEAR, Bear
from test_linked_crowd_control import ESCORT, PRIMARY, RULE, state as frame
from wotlkbuddy.combat import mage_tactics
from wotlkbuddy.combat.crowd_control import LinkedFight, linked_focus
from wotlkbuddy.combat.runtime import selected_action
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.assist import runs_at
from wotlkbuddy.questing.defense import opened_on

PEASANT = 2267


def test_the_plan_ends_when_the_sheep_is_released():
    driver = NS(linked_fight=LinkedFight(PRIMARY, ESCORT, RULE, monotonic()+20), target_objective_name=lambda _: True)
    said = []
    result, authorized = linked_focus(frame(PRIMARY, dead=True, hp=0, combat=True), driver=driver, log=said.append,
                                      fresh=lambda _: frame(aura=('Polymorph',), combat=True, attacks=False))
    assert authorized and result.player.target_guid == ESCORT.guid
    assert driver.linked_fight is None and opened_on(driver, ESCORT.guid)      # his fight, though it sleeps still


def test_a_third_enemy_is_rooted_while_the_sheep_sleeps_far_off(monkeypatch):
    """Its plan names neither of them, and that alone held the Nova back."""
    monkeypatch.setattr('wotlkbuddy.combat.class_runtime.combat_tactics', lambda s: mage_tactics)
    for sheep_at, rooted in ((20., True), (5., False)):
        bear = Bear(210)
        sheep = NS(guid='sheep', entry=PEASANT, position=Vec3(sheep_at, 0, 0), on_him=False, health=700, name='', level=24)
        survey = bear.survey
        bear.driver.awareness.survey = lambda s, w, probe=False: (s, (*survey(s, w)[1], sheep), ())
        bear.driver.linked_fight = LinkedFight(NS(guid='dead', entry=1), sheep, RULE, 200+monotonic(), primary_dead=True)
        assert ('nova' in bear.kite()) is rooted


def peasant(health, *, blast=0, auras=(), entry=PEASANT):
    spells = tuple(NS(slot=i, key=str(i), spell_id=n, name=name, usable=True, in_range=True, cooldown_ms=cd)
                   for i, n, name, cd in ((2, 8400, 'Fireball', 0), (5, 7322, 'Frostbolt', 0), (6, 2138, 'Fire Blast', blast)))
    return NS(truncated=False, player=NS(guid='me', dead=False, health=300, max_health=458, level=24, target_guid='t'),
              resources=NS(class_token='MAGE', mana=900, max_mana=1500), action_spells=spells, player_auras=(),
              target_auras=auras, current_cast_remaining_ms=0, fire_blast_samples=(),
              combat_target=NS(entry_id=entry, health=health, max_health=713, attackable=True, dead=False,
                               reaction=2, attacks_player=True))


@pytest.mark.parametrize('health, kw, spell', [
    (713, {}, 'Fireball'),
    (517, {}, 'Fireball'),
    (351, {}, 'Frostbolt'),                         # the next Fireball makes it run: slow it first
    (351, dict(auras=('Frostbolt',)), 'Fireball'),  # slowed already: now the hard one
    (351, dict(auras=('Frost Nova',)), 'Fireball'),
    (351, dict(entry=BEAR), 'Fireball'),            # a bear does not run for help
    (187, dict(blast=5000), 'Frostbolt'),           # it is running
    (150, dict(entry=BEAR), 'Frostbolt'),           # with Fire Blast behind it, dead in two seconds
    (80, {}, 'Fire Blast'),
])
def test_an_enemy_about_to_run_is_slowed_and_finished_quickly(health, kw, spell):
    assert selected_action(peasant(health, **kw), defending=True).name == spell


def test_who_runs_and_when():
    assert runs_at(PEASANT) == .30 and runs_at(BEAR) == 0. and runs_at(None) == 0.


def test_after_a_resurrection_he_knows_who_stands_where():
    from wotlkbuddy.questing import session_recovery
    source = inspect.getsource(session_recovery.recover_death)
    restore = source[source.index('def restore('):source.index('scout = GhostScout(')]
    assert 0 < restore.index('bind_combat_awareness(') < restore.index('recover_and_buff(')
    assert 0 < restore.index('bind_combat_clearance(') < restore.index('recover_and_buff(')
