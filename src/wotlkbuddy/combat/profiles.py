"""One registry for class-specific doctrine; no class-specific world data."""
from wotlkbuddy.combat.mage_profile import MAGE
from wotlkbuddy.combat.priest_profile import PRIEST

PROFILES = {p.class_token:p for p in (MAGE,PRIEST)}


def class_profile(token):
    return PROFILES.get((token or '').upper())
