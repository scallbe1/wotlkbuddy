from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.horde.gameobject_quests import approach_loaded_object, object_probe_range
from wotlkbuddy.horde.hunt_session import wire_hunt_services
from wotlkbuddy.horde.combat import next_collect_objective
from test_gameobject_close_range_v033 import Simulated
from test_marla_prerequisite_v032 import ItemGame, profile, collect_samuel_remains


def test_arrival_within_five_yards_probes_instead_of_repeating_noop_approach():
    game=Simulated()
    game.x=100.5  # 4.5y: previously >4.1, but already within staging arrival tolerance.
    result,logs=game.run()
    assert result.objectives_complete
    assert game.count==6
    assert game.clicks[0][0]!=game.clicks[-1][0]
    assert any('[GATHER]' in line for line in logs)


def test_approach_without_progress_does_not_repeat_forever():
    obj=NS(entry=1,guid=2,position=Vec3(10,0,0))
    world=NS(position=Vec3(0,0,0),x=0,y=0,z=0,map_id=0)
    state=object()
    navigate=Mock(return_value=state)
    notes=[]
    result,ready=approach_loaded_object(state,obj,world,navigate=navigate,
        world_position=lambda s:(77,world),pid=77,capture=lambda:state,
        guard=lambda s:None,log=notes.append)
    assert result is state and not ready
    navigate.assert_called_once()
    assert any('outside probe range' in line for line in notes)
    assert not object_probe_range(obj,world)


def test_marla_shared_loot_callback_cannot_replace_inventory_journal():
    game=ItemGame()
    def hunt(**kw):
        adapted=kw['capture']()
        driver=NS(drain_encounter_loot=Mock(return_value=game.capture()))
        service=wire_hunt_services(capture=kw['capture'],driver=driver,
            guid=adapted.player.guid,quest_id=kw['quest_id'],started=0,max_seconds=900,
            now=lambda:0,sleep=Mock(),log=Mock(),pid=77,nav=Mock(),
            target_xyz=Mock(),world_position=Mock(),travel=Mock(),collect_items=True)
        state=service.drain_travel_corpses(adapted)
        assert state.quests[0].objectives[0].kind=='item'
        selected=next_collect_objective(kw['profile'],state,kw['quest_id'])
        assert selected[0].entry==16333
        game.count=1
        return NS(objectives_complete=True)
    result=collect_samuel_remains(profile=profile(),pid=77,capture=game.capture,
        driver=game,nav=object(),spawns=object(),hunt=hunt,sleep=lambda _:None)
    assert result.objectives_complete
