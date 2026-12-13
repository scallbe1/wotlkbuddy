"""Live wiring for summon quests (see summon_quests.py)."""
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.summon_quests import (SUMMON_TRIES, SummonFailed, fight_summoned,
                                              object_quest_dialog, pending_summon, run_summon)


def object_block_reason(driver):
    def reason(state, owner):
        if state.truncated:
            return 'frame contents incomplete'
        if not owner or state.player.guid != owner:
            return 'player identity changed'
        if state.player.dead:
            return 'player is dead'
        if state.player.in_combat:
            return 'combat started'
        if driver.emergency_stop_requested():
            return 'emergency stop requested'
        if not driver.wow_is_foreground():
            return 'WoW is not foreground'
        return ''
    return reason


def maybe_run_summon(args, *, profile, state, current, location, cap, driver, nav, db, pid,
                     report, log):
    """Run a pending summon quest; True when this cycle was spent on it."""
    if getattr(args, 'only', 'objectives') not in ('all', 'objectives'):
        return False
    from wotlkbuddy.questing.quest_metadata import metadata_for
    from wotlkbuddy.questing.quest_priority import active_deferrals
    memory = getattr(args, '_summon_memory', None)
    if not isinstance(memory, dict):
        memory = {}
        try:
            args._summon_memory = memory
        except AttributeError:
            pass
    deferred = active_deferrals(state, getattr(args, '_quest_deferrals', None))
    plan = pending_summon(state, current, metadata_for(db), memory, deferred=deferred)
    if plan is None:
        return False
    from wotlkbuddy.questing.goal_commitment import remember_goal
    remember_goal(args, state, plan.quest_id, 'summon', log)
    key = (state.player.guid, plan.quest_id)
    from wotlkbuddy.questing.object_rewards import execute_object_delivery
    from wotlkbuddy.questing.profile import OrderStep
    from wotlkbuddy.questing.escort_session import live_follow_kwargs

    def take_at_object(quest):
        step = OrderStep('turnin', quest_id=quest.quest_id, name=quest.title, entry=quest.object_entry,
                         npc_name=quest.object_name, world_position=quest.position, giver_type='object')
        return execute_object_delivery(step, profile=profile, quest_id=quest.quest_id, pid=pid,
                                       capture=cap, driver=driver, nav=nav, spawns=db, log=log,
                                       block_reason=object_block_reason(driver),
                                       after_click=object_quest_dialog)

    live = live_follow_kwargs(cap=cap, driver=driver, nav=nav, pid=pid, log=log)

    def fight(plan):
        return fight_summoned(plan, cap=cap, log=log, **{k: live[k] for k in
                              ('position', 'census', 'walk', 'engage', 'defend')})
    try:
        run_summon(plan, cap=cap, driver=driver, log=log, take_at_object=take_at_object, fight=fight)
        report['summon_quest'] = {'status': 'complete', 'quest_id': plan.quest_id}
    except SummonFailed as exc:
        # Only a summon that really failed counts against the quest; a trip
        # interrupted on the way is just tried again (live 20261213-161158:
        # two interrupted walks to the Crate of Candles used up both tries
        # and he went back to Hillsbrad).
        memory[key] = memory.get(key, 0) + 1
        report['summon_quest'] = {'status': 'failed', 'quest_id': plan.quest_id, 'reason': str(exc)}
        log(f'Summon quest {plan.title!r}: {exc}; '
            + ('trying again next cycle' if memory[key] < SUMMON_TRIES else 'giving up on it this run'))
        latest = cap()
        if latest.player.in_combat or latest.player.dead:
            raise LiveControlError(str(exc)) from exc
    return True
