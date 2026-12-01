"""Temporary quest deferral based on observed capabilities and rejected packs."""
from wotlkbuddy.horde.hunt_routes import EncounterRouteUnavailable


class CapabilityBlockedEncounter(EncounterRouteUnavailable):
    """A required group exceeds the current combat capabilities."""

    def __init__(self, message, *, blockers=()):
        super().__init__(message)
        self.blockers=tuple(blockers)


def capability_signature(state):
    # Stable learned/bound abilities, not transient cooldown, range or mana.
    return tuple(sorted({(a.name,a.spell_id) for a in getattr(state,'action_spells',())
                         if a.spell_id>0 and a.key in ('1','2','3','4','5','6','7','8','9','0')}))


def capability_blocked(state,plan,allowed_sources):
    """Only defer a required single-source linked encounter after live rejection.

    Never declare a learned spell sufficient to beat a pack. The ordinary
    encounter assessment must independently approve every subsequent pull.
    """
    if plan is None or plan.allowed or len(allowed_sources)!=1 or len(plan.enemies)<2:
        return False
    if not any(e.entry in allowed_sources for e in plan.enemies):
        return False
    reason=plan.reason.lower()
    if 'health or mana too low' in reason or 'resource-gated' in reason:
        return False
    # A one-entry objective can still have many spawns. Only the caller
    # with verified exhausted alternatives may turn this into deferral.
    return True
