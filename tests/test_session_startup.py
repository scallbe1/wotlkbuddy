"""Startup validation before any character input."""
from argparse import Namespace
from dataclasses import replace
from unittest.mock import Mock

import pytest

from test_horde_combat_v019 import snap
from wotlkbuddy.horde import session_startup
from wotlkbuddy.live.control import LiveControlError


@pytest.mark.parametrize("invalid", ["dead", "truncated", "wrong_class", "missing_resources"])
def test_invalid_character_never_constructs_input_driver(monkeypatch, invalid):
    state = snap()
    if invalid == "dead":
        state = replace(state, player=replace(state.player, dead=True))
    elif invalid == "truncated":
        state = replace(state, truncated=True)
    elif invalid == "wrong_class":
        state = replace(state, resources=replace(state.resources, class_token="PRIEST"))
    else:
        state = replace(state, resources=None)
    driver = Mock()
    monkeypatch.setattr(session_startup, "KeyboardQuestInput", driver)
    with pytest.raises(LiveControlError, match="verified living Undead Mage"):
        session_startup.prepare_phase(Namespace(), cap=lambda: state, log=Mock())
    driver.assert_not_called()


def test_continuous_character_setup_only_repeats_on_changed_bindings_or_level(monkeypatch):
    from types import SimpleNamespace as NS
    from wotlkbuddy.horde import knowledge_audit
    monkeypatch.setattr(knowledge_audit,'startup_audit',Mock())
    args=Namespace(_session_identity={'guid':'mage'})
    state=NS(player=NS(guid='mage',level=14,dead=False),truncated=False,
             action_spells=(NS(spell_id=145,key=2,name='Fireball'),))
    runtime=NS(prepare_character=Mock(return_value=state))
    driver=NS(missing_essential_spells=set(),missing_frost_spells=set())
    for _ in range(3):
        session_startup.prepare_character_if_changed(args,state,runtime,cap=lambda:state,
                                                    driver=driver,log=Mock())
    runtime.prepare_character.assert_called_once()
    state.player.level=15
    session_startup.prepare_character_if_changed(args,state,runtime,cap=lambda:state,
                                                driver=driver,log=Mock())
    assert runtime.prepare_character.call_count==2
    state.action_spells=(NS(spell_id=205,key=5,name='Frostbolt'),)
    session_startup.prepare_character_if_changed(args,state,runtime,cap=lambda:state,
                                                driver=driver,log=Mock())
    assert runtime.prepare_character.call_count==3
