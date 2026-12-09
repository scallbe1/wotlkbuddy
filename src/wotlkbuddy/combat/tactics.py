"""Class-specific tactical planning (the second of three architectural layers).

Layer 1, encounter assessment, is shared across classes: identifying
enemies, roles, nearby threats, terrain, and whether the encounter is
worth attempting lives in the survey/awareness modules. Layer 2, this
module, declares what a tactic is trying to accomplish, chosen from the
abilities the character actually has — a level 12 mage is not a level 40
mage, and a class label is never a capability. Layer 3, execution and
verification, is shared infrastructure: targeting, casting, aura and
cooldown confirmation in the combat modules.

Today the ability evidence is bound action names and a verified Polymorph
cast id (the spellbook probe is the eventual authority); the class token
serves only as a fallback for telemetry that reports neither, so existing
mage behavior is preserved while the selection principle is ability-first.
A future class adds entries here (or its own planner module beside this
one) without changing the engine: a Priest at level 12 has no crowd
control at all — its plan is absorb, focus-fire the healer, and heal —
and it must not inherit mage logic merely because both wear cloth.
"""
from wotlkbuddy.combat.profile_types import ControlRule  # noqa: F401 - re-exported
from wotlkbuddy.combat.mage_profile import POLYMORPH_RULE  # noqa: F401 - re-exported
from wotlkbuddy.combat.profiles import PROFILES

# Ability -> control rule. Selection iterates this map against observed
# abilities; nothing here is keyed by class name.
ABILITY_CONTROL_RULES = {rule.spell:rule for profile in PROFILES.values() for rule in profile.controls}

# The declared intent behind each ability, stated as the outcome the
# planner wants, not the button pressed.
ABILITY_INTENTS = {name:rule.intent for name,rule in ABILITY_CONTROL_RULES.items()}

# Driver attributes proving a spell actually fired at least once.
VERIFIED_CAST_ATTRS = {name:rule.verified_cast_attr for name,rule in ABILITY_CONTROL_RULES.items()}

# Compatibility fallback for telemetry with no action bindings and no
# verified cast: a class whose spell kit always contains the ability.
CLASS_FALLBACK_RULES = {token:p.controls for token,p in PROFILES.items() if p.controls}

# Deprecated class-keyed view kept for existing imports.
CONTROL_RULES = {token: rules for token, rules in CLASS_FALLBACK_RULES.items()}

# The follow-up intent every confirmed-control plan declares.
FOLLOWUP_INTENT = 'damage the uncontrolled attacker first'


def control_rules(state, driver=None):
    """Control tactics this character can execute, ability-first.

    Bound action names and verified cast ids decide first; the class
    token is consulted only when neither proves anything, so older
    telemetry keeps working without making the label the capability.
    """
    names = {getattr(a, 'name', '')
             for a in (getattr(state, 'action_spells', None) or ())}
    rules = tuple(rule for spell, rule in ABILITY_CONTROL_RULES.items()
                  if spell in names or isinstance(
                      getattr(driver, VERIFIED_CAST_ATTRS[spell], None), int))
    if rules:
        return rules
    token = getattr(getattr(state, 'resources', None), 'class_token', None)
    return CLASS_FALLBACK_RULES.get((token or '').upper(), ())


def declared_intents(state, driver=None):
    """What the chosen tactics intend to accomplish, for plan logging."""
    spells = {rule.spell for rule in control_rules(state, driver)}
    return tuple(ABILITY_INTENTS[spell] for spell in ABILITY_INTENTS
                 if spell in spells) + (FOLLOWUP_INTENT,)
