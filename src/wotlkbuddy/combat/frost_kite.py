"""Compatibility import for the relocated Mage implementation."""
import sys
from wotlkbuddy.combat import mage_tactics as _implementation

sys.modules[__name__] = _implementation
