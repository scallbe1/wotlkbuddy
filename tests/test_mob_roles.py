"""Realm-verified mob roles drive control choice, kill order and deferrals.

Expected roles are the realm's own data, re-verifiable via
tools/build_mob_roles.py against smart_scripts and the deployed client's
Spell.dbc: the Friar casts Lesser Heal (healer), the Neophyte casts
Frostbolt (ranged caster despite priest class), the Vanguard casts only
Defensive Stance and Shield Bash (melee), and the camp entries all report
creature_template.detection_range 18.
"""
from types import SimpleNamespace as NS

from wotlkbuddy.combat import mob_roles
from wotlkbuddy.combat.crowd_control import (
    CONTROL_RULES, healer_order, is_caster, is_healer, reactive_healer_pull)
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.horde.encounter import Enemy
from wotlkbuddy.horde.threat_scan import roster_threat_reaches_route

RULE = CONTROL_RULES['MAGE'][0]
FRIAR = Enemy('friar', 1538, 'Scarlet Friar', Vec3(20, 14, 0), 12, 'normal', 186)
NEOPHYTE = Enemy('neophyte', 1539, 'Scarlet Neophyte', Vec3(21, 15, 0), 12, 'normal', 198)
VANGUARD = Enemy('vanguard', 1540, 'Scarlet Vanguard', Vec3(20, 3, 0), 12, 'normal', 240)


def frame(enemy, *, combat=False, aura=(), ):
    return NS(player=NS(target_guid=enemy.guid, dead=False, in_combat=combat,
                        health=190, max_health=192, level=13),
              resources=NS(class_token='MAGE', mana=500, max_mana=520),
              combat_target=NS(entry_id=enemy.entry, attackable=True, dead=False,
                  health=enemy.health, max_health=enemy.health, reaction=2,
                  classification='normal', level=enemy.level,
                  creature_type='Humanoid', attacks_player=combat and not aura),
              target_auras=aura, action_spells=(NS(name='Polymorph', spell_id=118,
                  usable=True, in_range=True, cooldown_ms=0),), recent_kills=())


def test_camp_roles_match_realm_casts():
    assert mob_roles.role_of(1538) == 'healer'      # Lesser Heal
    assert mob_roles.role_of(1539) == 'caster'      # Frostbolt, despite priest class
    assert mob_roles.role_of(1540) == 'melee'       # Defensive Stance, Shield Bash
    assert mob_roles.role_of(4281) == 'ranged'      # Scarlet Scout shoots
    assert is_healer(FRIAR) and is_caster(NEOPHYTE) and not is_caster(VANGUARD)


def test_detection_radius_is_the_realm_value_and_unknowns_default():
    assert mob_roles.detection_yards(1538) == 18.0
    assert mob_roles.detection_yards(999999) is None
    assert mob_roles.role_of(999999) == 'melee'


def test_caster_pair_controls_the_caster_and_kills_the_melee_first():
    assert healer_order((NEOPHYTE, VANGUARD), VANGUARD) == (VANGUARD, NEOPHYTE, ())


def test_healer_is_sheeped_and_casters_die_before_melee():
    order = healer_order((FRIAR, NEOPHYTE, VANGUARD), VANGUARD)
    assert order is not None
    primary, escort, remaining = order
    assert escort is FRIAR               # healer sheeped first
    assert primary is NEOPHYTE           # caster killed before the melee
    assert remaining == (VANGUARD,)


def test_reactive_fight_carries_remaining_casters_for_ordered_finish():
    frames = iter([frame(FRIAR, combat=True), frame(FRIAR, combat=True),
                   frame(FRIAR, combat=True, aura=('Polymorph',)),
                   frame(VANGUARD, combat=True)])
    actions = []
    driver = NS(chat=actions.append,
                target_objective_name=lambda n: actions.append(n) or True,
                cast_action_spell=lambda s, i: actions.append((s.player.target_guid, i)))
    result = reactive_healer_pull(frame(VANGUARD, combat=True), VANGUARD,
                                  (FRIAR, NEOPHYTE), (RULE,), driver=driver,
                                  fresh=lambda *_: next(frames), log=lambda _: None)
    assert driver.linked_fight.secondary is FRIAR
    assert driver.linked_fight.remaining == (NEOPHYTE,)
    assert result.player.target_guid == VANGUARD.guid
    assert (FRIAR.guid, 118) in actions


def test_detection_circle_across_the_route_blocks_a_deferred_pull():
    origin, path = Vec3(0, 0, 0), (Vec3(40, 0, 0),)
    assert roster_threat_reaches_route(1538, Vec3(20, 14, 0), origin, path)
    assert not roster_threat_reaches_route(1538, Vec3(20, 25, 0), origin, path)
    assert not roster_threat_reaches_route(999999, Vec3(20, 14, 0), origin, path)
