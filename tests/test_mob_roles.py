"""Realm-verified mob roles drive control choice, kill order and deferrals.

Expected roles are the realm's own data, re-verifiable via
tools/build_mob_roles.py against smart_scripts and the deployed client's
Spell.dbc: the Friar casts Lesser Heal (healer), the Neophyte casts
Frostbolt (ranged caster despite priest class), the Vanguard casts only
Defensive Stance and Shield Bash (melee), and the camp entries all report
creature_template.detection_range 18.
"""
import importlib.util
from pathlib import Path
from types import SimpleNamespace as NS

from wotlkbuddy.combat import mob_roles
from wotlkbuddy.combat.crowd_control import (
    CONTROL_RULES, healer_order, is_caster, is_healer, reactive_healer_pull)
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.encounter import Enemy
from wotlkbuddy.questing.threat_scan import roster_threat_reaches_route

RULE = CONTROL_RULES['MAGE'][0]
FRIAR = Enemy('friar', 1538, 'Scarlet Friar', Vec3(20, 14, 0), 12, 'normal', 186)
NEOPHYTE = Enemy('neophyte', 1539, 'Scarlet Neophyte', Vec3(21, 15, 0), 12, 'normal', 198)
VANGUARD = Enemy('vanguard', 1540, 'Scarlet Vanguard', Vec3(20, 3, 0), 12, 'normal', 240)
DALARAN = Enemy('apprentice', 1867, 'Dalaran Apprentice', Vec3(-30, 1320, 60),
                13, 'normal', 241)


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


def builder():
    """The build rule itself: a role is derived from the realm, never typed in."""
    filename = Path(__file__).resolve().parents[1] / 'tools/build_mob_roles.py'
    spec = importlib.util.spec_from_file_location('mob_role_builder', filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_cast_counts_against_a_mob_only_when_it_lands_on_someone_else():
    build = builder()
    assert build.classify('Frostbolt', 2) == 'caster'         # cast on top aggro
    assert build.classify('Frost Armor', 1) == 'melee'        # a self-buff is not a caster
    assert build.classify('Fire Shot', 2) == 'ranged'         # a hunter stays a hunter
    assert build.classify('Fireball Volley', 2) == 'caster'   # a mage volley is not a shot
    assert build.classify('Hammer of Justice', 7) == 'melee'  # 'ice' hides in 'Justice'
    assert build.classify('Lesser Heal', 1) == 'healer'


def test_silverpine_mobs_carry_their_realm_roles():
    assert mob_roles.role_of(1867) == 'caster'    # Frostbolt, not a melee mage
    assert mob_roles.detection_yards(1867) == 18.0
    assert is_caster(DALARAN)
    for entry in (1797, 1891, 1894, 1895, 1924, 1525, 1538, 1674):
        assert mob_roles.known_capabilities(entry) is not None, entry


def test_the_roster_covers_every_continent_not_where_it_was_first_built():
    # The realm's lowest entry on each continent, plus Outland: a rebuild that
    # reintroduces a coordinate box -- the original bug -- fails right here.
    for entry in (3, 40, 193, 385, 620, 1150, 21878):
        assert mob_roles.known_capabilities(entry) is not None, entry
