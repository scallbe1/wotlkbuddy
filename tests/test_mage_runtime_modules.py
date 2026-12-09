from types import SimpleNamespace as NS
from unittest.mock import Mock

from wotlkbuddy.combat.class_runtime import (
    live_class_runtime, combat_tactics, apply_tactics, finish_exchange)
from wotlkbuddy.combat import mage_startup, mage_tactics, mage_supplies, mage_control_rest
from wotlkbuddy.combat import frost_kite, control_rest
from wotlkbuddy.questing import sustain, session_startup


def test_runtime_is_distinct_from_static_profile_and_supports_only_mage():
    assert live_class_runtime('mage') is mage_startup
    assert live_class_runtime('PRIEST') is None
    assert live_class_runtime(None) is None
    assert combat_tactics(NS(resources=NS(class_token='MAGE'))) is mage_tactics
    assert mage_startup.supplies() is mage_supplies


def test_legacy_imports_share_one_implementation():
    assert frost_kite.frost_kite is mage_tactics.frost_kite
    assert sustain.maintain_mage_supplies is mage_supplies.maintain_mage_supplies
    assert sustain.SupplyCombatInterrupted is mage_supplies.SupplyCombatInterrupted
    assert control_rest.finish_defensive_exchange is mage_control_rest.finish_defensive_exchange
    assert session_startup.prepare_travel_resources is mage_startup.prepare_travel_resources


def test_combat_dispatch_selects_existing_mage_tactics(monkeypatch):
    state=NS(resources=NS(class_token='MAGE'))
    normal=Mock(return_value=state)
    reactive=Mock(return_value=state)
    finish=Mock(return_value=state)
    monkeypatch.setattr(mage_tactics,'frost_kite',normal)
    monkeypatch.setattr(mage_tactics,'reactive_control_and_kite',reactive)
    monkeypatch.setattr(mage_control_rest,'finish_defensive_exchange',finish)
    assert apply_tactics(state,driver='driver') is state
    assert apply_tactics(state,reactive=True,driver='driver') is state
    assert finish_exchange(state,driver='driver') is state
    normal.assert_called_once_with(state,driver='driver')
    reactive.assert_called_once_with(state,driver='driver')
    finish.assert_called_once_with(state,driver='driver')
    priest=NS(resources=NS(class_token='PRIEST'))
    assert apply_tactics(priest,driver='driver') is priest
    assert finish_exchange(priest,driver='driver') is priest
    assert normal.call_count==reactive.call_count==finish.call_count==1


def test_startup_uses_existing_resource_thresholds():
    state=NS(player=NS(health=70,max_health=100),
             resources=NS(mana=45,max_mana=100))
    assert not mage_startup.needs_resource_recovery(state)
    state.resources.mana=44
    assert mage_startup.needs_resource_recovery(state)
