from types import SimpleNamespace as NS
from wotlkbuddy.questing.hunt_terrain import attach_hunt_memory
from wotlkbuddy.questing.combat_awareness import bind_combat_awareness
from wotlkbuddy.questing.aggro_recovery import recoverable_aggro_error
from wotlkbuddy.combat.mage_hotbar import reconcile_mage_hotbar
from wotlkbuddy.live.control import LiveControlError
import pytest


def test_recovery_awareness_restores_only_same_character_learned_control():
    memory={}
    original=NS()
    attach_hunt_memory(original,'A',memory)
    original.learned_control['Polymorph']=118
    recovery=NS()
    attach_hunt_memory(recovery,'A',memory)
    bind_combat_awareness(recovery,pid=1,cap=lambda:None,log=lambda _:None)
    assert recovery.verified_polymorph_id==118
    assert callable(recovery.control_range)
    assert recovery.awareness.driver is recovery
    other=NS()
    attach_hunt_memory(other,'B',memory)
    bind_combat_awareness(other,pid=1,cap=lambda:None,log=lambda _:None)
    assert not hasattr(other,'verified_polymorph_id')


@pytest.mark.parametrize('combat,focus,recoverable',[(True,True,True),(True,False,False)])
def test_hotbar_guard_distinguishes_combat_from_focus_loss(combat,focus,recoverable):
    state=NS(truncated=False,player=NS(guid='A',dead=False,in_combat=combat))
    driver=NS(emergency_stop_requested=lambda:False,wow_is_foreground=lambda:focus)
    with pytest.raises(LiveControlError) as exc:
        reconcile_mage_hotbar(capture=lambda:state,driver=driver)
    assert recoverable_aggro_error(exc.value) is recoverable


def test_active_linked_fight_survives_driver_replacement_but_not_death_or_map_change():
    from wotlkbuddy.questing.interaction import KeyboardQuestInput
    from wotlkbuddy.questing.combat_awareness import validate_linked_memory
    from wotlkbuddy.combat.crowd_control import LinkedFight, CONTROL_RULES
    memory={}
    first=object.__new__(KeyboardQuestInput)
    attach_hunt_memory(first,'A',memory)
    live=NS(player=NS(dead=False,in_combat=True))
    validate_linked_memory(first,live,0)
    plan=LinkedFight(NS(guid='melee'),NS(guid='healer'),CONTROL_RULES['MAGE'][0],100.)
    first.linked_fight=plan
    recovery=object.__new__(KeyboardQuestInput)
    attach_hunt_memory(recovery,'A',memory)
    validate_linked_memory(recovery,live,0)
    assert recovery.linked_fight is plan
    other=object.__new__(KeyboardQuestInput)
    attach_hunt_memory(other,'B',memory)
    assert other.linked_fight is None
    validate_linked_memory(recovery,live,1)
    assert first.linked_fight is None
    recovery.linked_fight=plan
    validate_linked_memory(recovery,NS(player=NS(dead=True,in_combat=False)),1)
    assert recovery.linked_fight is None


def test_recovery_provides_mesh_clearance_and_releases_worker(monkeypatch,tmp_path):
    from unittest.mock import Mock
    from wotlkbuddy.questing.combat_awareness import settle_with_clearance
    from wotlkbuddy.navigation import proxy
    from wotlkbuddy.game.types import Vec3
    dll=tmp_path/'Navigation.dll'
    python=tmp_path/'python.exe'
    dll.touch()
    python.touch()
    driver=NS()
    nav=Mock()
    nav.segment_clear.return_value=True
    worker=Mock()
    worker.__enter__=Mock(return_value=nav)
    worker.__exit__=Mock(return_value=False)
    monkeypatch.setattr(proxy,'NavigationProxy',lambda *args:worker)
    from wotlkbuddy.questing import ranged_pull
    clearance=Mock(return_value=True)
    monkeypatch.setattr(ranged_pull,'ranged_approach_clear',clearance)
    state=object()
    start,end=Vec3(0,0,0),Vec3(-2,0,0)
    def settle(current):
        assert current is state
        assert driver.direct_path_clear(start,end)
        return current
    assert settle_with_clearance(NS(nav_dll=dll,python32=python),driver,0,settle,state) is state
    clearance.assert_called_once_with(nav,0,start,end)
    assert driver.direct_path_clear is None
    worker.__exit__.assert_called_once()
