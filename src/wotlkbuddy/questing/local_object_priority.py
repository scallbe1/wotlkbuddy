"""Finish a verified nearby quest object before optional town service travel."""
from wotlkbuddy.live.world_position import WorldPositionError
from wotlkbuddy.live.gameobjects import verified_visible_gameobjects

COLLECTION_PRIORITY_YARDS=30.
MAX_FLOOR_DIFFERENCE=4.


def finish_local_object_first(args,profile,location,driver,pid,log,
                              *,observe=None,select=None):
    """Re-evaluate from live evidence, not a hardcoded quest or stale position."""
    if (getattr(args,'only',None)!='objectives'
            or not getattr(args,'_continuous_training_check',False)
            or getattr(driver,'missing_essential_spells',getattr(driver,'missing_frost_spells',None))):
        return False
    state,where=location()
    if (state.truncated or not state.player.guid or state.player.dead
            or state.player.in_combat or state.resources is None
            or state.resources.free_bag_slots<=2
            or state.player.health<.8*state.player.max_health
            or state.resources.mana<.65*state.resources.max_mana
            or not driver.wow_is_foreground() or driver.emergency_stop_requested()):
        return False
    if select is None:
        from wotlkbuddy.questing.quest_batching import local_batch_plan
        from wotlkbuddy.questing.session_objectives import select_objective
        select=lambda:local_batch_plan(args,profile,state,where) or select_objective(args,profile,state,where)
    mode,goal,*_=select()
    if mode!='gameobject' or goal is None:
        return False
    from wotlkbuddy.questing.quest_priority import active_deferrals
    if goal.quest_id in active_deferrals(state,getattr(args,'_quest_deferrals',None)):
        return False
    observe=observe or verified_visible_gameobjects
    try:
        objects=observe(state,pid=pid,entry=goal.object_id)
    except (WorldPositionError,OSError,ValueError):
        return False
    candidates=[o for o in objects if o.entry==goal.object_id
                and abs(o.position.z-where.position.z)<=MAX_FLOOR_DIFFERENCE
                and o.position.distance_to(where.position)<=COLLECTION_PRIORITY_YARDS]
    if not candidates:
        return False
    nearest=min(candidates,key=lambda o:o.position.distance_to(where.position))
    log(f'Quest {goal.quest_id}: {goal.object_name} is {nearest.position.distance_to(where.position):.1f}y away; finish local collection before optional trainer/First Aid/hearth service')
    return True
