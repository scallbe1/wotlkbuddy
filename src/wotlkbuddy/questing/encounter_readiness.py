"""Temporary quest deferral based on observed capabilities and rejected packs."""
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable


class CapabilityBlockedEncounter(EncounterRouteUnavailable):
    """A required group exceeds the current combat capabilities."""

    def __init__(self, message, *, blockers=()):
        super().__init__(message)
        self.blockers=tuple(blockers)


def capability_signature(state):
    # Stable learned/bound abilities, not transient cooldown, range or mana.
    return tuple(sorted({(a.name,a.spell_id) for a in getattr(state,'action_spells',())
                         if a.spell_id>0 and a.key in ('1','2','3','4','5','6','7','8','9','0')}))

