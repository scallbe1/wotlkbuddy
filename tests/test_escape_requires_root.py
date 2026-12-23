"""An escape is only an escape with a root on the attacker.

Live Arlan 20261216-212928: a level 11 face-pull at level 8, no Frost Nova
learned (it arrives at 10), and the 'emergency escape' spent 32 seconds and
24.9 yards -- effective 0.78 yards per second -- edging sideways while the
mob walked with him, then logged 'defensive fallback' and finished him.
"""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
import wotlkbuddy.questing.defense as defense
import wotlkbuddy.questing.emergency_disengage as ed
import wotlkbuddy.questing.hunt_routes as hunt_routes
from wotlkbuddy.questing.emergency_disengage import disengage_if_overmatched, root_if_ready


def attacker(health=194):
    return NS(guid='mob', entry=1522, entry_id=1522, name='Vile Fin Muckseeker',
              level=11, classification='normal', health=health, max_health=health,
              position=Vec3(4., 0., 0.), dead=False, attackable=True, reaction=2)


def state(*, auras=(), actions=(), health=177, level=8):
    return NS(player=NS(guid='mage', health=health, max_health=177, level=level,
                        in_combat=True, dead=False, target_guid='mob', facing_rad=0.),
              combat_target=attacker(), resources=NS(mana=486, max_mana=486),
              target_auras=auras, action_spells=tuple(actions),
              current_cast_remaining_ms=0, fireball_cast_remaining_ms=0)


def driver():
    return NS(combat_position=lambda s: NS(position=Vec3(0., 0., 0.), facing_rad=0.),
              awareness=NS(survey=lambda s, w, probe=False: (s, (attacker(),), ())),
              direct_path_clear=lambda *a, **k: True,
              emergency_stop_requested=lambda: False,
              chat=lambda _: None, emergency_escape=None, cast_frost_nova=None)


@pytest.fixture(autouse=True)
def _plumbing(monkeypatch):
    monkeypatch.setattr(defense, 'verified_attacker', lambda s: True)
    monkeypatch.setattr(ed, 'unwinnable_enemy', lambda player, mob: True)
    monkeypatch.setattr(hunt_routes, 'remember_pack', lambda *a, **k: None)


def where(driver, state):
    return driver.combat_position(state), attacker(), (attacker(),), ()


def test_no_root_on_the_bar_means_the_run_is_held(monkeypatch):
    """A mage at level 8 has nothing to root with: holding the fight beats a
    step that only spreads the same damage over more seconds."""
    monkeypatch.setattr(ed, 'escape_observation', lambda s, d: where(d, s))
    notes = []
    out, escaping = disengage_if_overmatched(state(), driver=driver(),
                                             fresh=lambda s, d: s, log=notes.append)
    assert escaping is False
    assert not out.player.dead
    assert any('running without one only spreads the damage' in n for n in notes)


def test_a_rooted_attacker_is_allowed_to_be_run_away_from(monkeypatch):
    monkeypatch.setattr(ed, 'escape_observation', lambda s, d: where(d, s))
    monkeypatch.setattr(ed, 'verified_escape_step',
                        lambda s, d, o, **k: (s, True))
    notes = []
    _, escaping = disengage_if_overmatched(state(auras=('Frost Nova',)),
                                           driver=driver(), fresh=lambda s, d: s,
                                           log=notes.append)
    assert escaping is True
    assert not any('running without one only spreads the damage' in n for n in notes)


def test_the_root_report_says_what_the_bar_holds():
    d = driver()
    where_ = d.combat_position(state())
    _, rooted = root_if_ready(state(), d, attacker(), where_, lambda s, t: s,
                              lambda _: None)
    assert rooted is False
    _, rooted = root_if_ready(state(auras=('Frost Nova',)), d, attacker(), where_,
                              lambda s, t: s, lambda _: None)
    assert rooted is True


def test_once_clear_of_a_rooted_attacker_he_shoots(monkeypatch):
    """Live 20261223-190419: two Frost Novas, 18 seconds walking, no cast, dead."""
    far = attacker()
    far.position = Vec3(ed.SHOOT_FROM+1, 0., 0.)
    monkeypatch.setattr(ed, 'escape_observation',
                        lambda s, d: (d.combat_position(s), far, (far,), ()))
    def unexpected(*_, **__):
        raise AssertionError('far enough: no more steps')
    monkeypatch.setattr(ed, 'verified_escape_step', unexpected)
    _, escaping = disengage_if_overmatched(state(auras=('Frost Nova',)), driver=driver(),
                                           fresh=lambda s, d: s, log=lambda _: None)
    assert escaping is False
