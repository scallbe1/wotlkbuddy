"""Priority 1 inside a fight: at critical health, use every escape the class has.

The ladder, in order, every combat beat:

1. Healing potion if one is ready (consumables.emergency_heal, called by the
   fight loops at the start of each beat). It waits above 25% health while a
   root and a bandage can do the job (mage_tactics.bandage_instead).
2. Root or control: the class's reactive tactics. For a Mage that is Frost
   Nova against a melee attacker (never a caster: a root does not stop a
   cast), else Polymorph on an extra attacker or on the sole attacker.
3. Back away from the rooted or controlled attacker, measured step by step.
4. Bandage only when it is a good choice: the attacker stays rooted or
   controlled for the whole channel, is not a caster, and nothing else is
   close. Otherwise keep fighting.

Fights the bot is pulled into always used this full ladder. Fights it starts
used only the root, so a critical character with Nova on cooldown, or facing
a caster, had nothing but a potion. Now both kinds of fight escalate the same
way once health is critical. Each fight logs the ladder once, with what is
available, so the run log shows why it chose what it did.

Fleeing outright is deliberately not attempted: running from a melee
attacker usually means being hit from behind, and it has not been tested
live.
"""
from __future__ import annotations

from wotlkbuddy.combat.consumables import ready_healing_potion
from wotlkbuddy.combat.controlled_recovery import (
    PROACTIVE_RECOVERY_HEALTH, RECOVERY_HEALTH, bandage_slot, recovery_needed)
from wotlkbuddy.combat import mob_roles


def critical(state) -> bool:
    """Health at which surviving outranks winning: 40%, or 60% with a bandage ready."""
    player = getattr(state, 'player', None)
    return bool(player is not None and not getattr(player, 'dead', False)
                and getattr(player, 'in_combat', False) and recovery_needed(state))


def why_no_potion(state):
    """What 'no potion now' means: 'not available' was read as none left, with 46 in the bags."""
    from wotlkbuddy.combat.consumables import HEALING_POTIONS
    stacks = [s for s in getattr(getattr(state, 'potion_inventory', None), 'stacks', ()) or ()
              if s.item in HEALING_POTIONS and s.quantity > 0]
    if not stacks:
        return 'none in the bags'
    count = sum(s.quantity for s in stacks)
    return f'{count} in the bags, ' + ('not needed yet or mid-cast' if any(s.ready for s in stacks) else 'cooling down')


def ladder_report(state) -> str:
    """One line describing the escape options available right now."""
    player = state.player
    health = 100 * player.health // max(1, player.max_health)
    potion = 'ready' if ready_healing_potion(state) is not None else why_no_potion(state)
    bandage = 'in bags' if bandage_slot(state) is not None else 'not available'
    target = state.combat_target
    entry = getattr(target, 'entry_id', None)
    attacker = ('caster, so no root' if entry is not None and mob_roles.holds_nova_for_casts(entry)
                else 'melee' if entry is not None else 'unknown')
    return (f'health {health}%; potion {potion}; bandage {bandage}; attacker {attacker}; '
            'root or control, back away, bandage only if the attacker stays controlled')


def announce(state, driver, log) -> None:
    """Log the ladder once per attacker while critical."""
    if driver is None or log is None:
        return
    key = state.player.target_guid
    if getattr(driver, '_survival_announced', None) == key:
        return
    from wotlkbuddy.questing.activity_priority_hud import priority_text
    log(priority_text('danger', detail=ladder_report(state)))
    try:
        driver._survival_announced = key
    except AttributeError:
        pass


def reset(driver) -> None:
    if driver is not None and getattr(driver, '_survival_announced', None) is not None:
        try:
            driver._survival_announced = None
        except AttributeError:
            pass


__all__ = ['critical', 'ladder_report', 'announce', 'reset',
           'RECOVERY_HEALTH', 'PROACTIVE_RECOVERY_HEALTH']
