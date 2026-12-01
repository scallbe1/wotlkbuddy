"""Compatibility import for Mage controlled-encounter recovery."""
import sys
from wotlkbuddy.combat import mage_control_rest as _implementation

sys.modules[__name__] = _implementation
