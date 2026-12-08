"""Experimental, explicit opt-in gameobject receiver execution."""
from functools import wraps
from os import environ
from time import monotonic,sleep
from types import SimpleNamespace

from wotlkbuddy.horde.turnin import (QuestTurninReport,select_mage_reward,
                                      select_vendor_reward,wait_for_turnin_frame)
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.horde.hunt_routes import EncounterRouteUnavailable


def enabled():
    """Object receivers are ordinary turn-ins, not a trial feature.

    The executor refuses to click unless the realm confirms the object relation,
    the profile supplies its coordinates, the panel names this quest, journal
    completion holds, no payment is required and the reward choice is identified,
    so the cautious default was withholding the live evidence it waited for.
    Set WOTLKBUDDY_OBJECT_REWARDS=0 only to fall back to deferring them.
    """
    return environ.get('WOTLKBUDDY_OBJECT_REWARDS','1')!='0'


def matching_panel(state,step,kind):
    dialog=state.dialog
    return bool(dialog and dialog.kind==kind and
                dialog.quest_id in (0,step.quest_id) and dialog.title in ('',step.name)
                and (dialog.quest_id==step.quest_id or dialog.title==step.name))


def reward_open_object(step,*,initial,capture,driver,log,now=monotonic,pause=sleep):
    """Only call after the exact GO click in this invocation; require named UI."""
    owner=initial.player
    last=initial
    def guard():
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            raise LiveControlError('Object reward interrupted by Escape or focus')
    def wait(pred):
        nonlocal last
        found,last=wait_for_turnin_frame(pred,last=last,player=owner,capture=capture,
            guard=guard,sleep=pause,now=now,timeout=10,log=log)
        if found is None:
            raise EncounterRouteUnavailable('Object reward dialogue or confirmation unavailable')
        return found
    def active(s):
        return any(q.quest_id==step.quest_id and q.title==step.name and q.complete for q in s.quests)
    state=wait(lambda s:active(s) and (matching_panel(s,step,'progress') or matching_panel(s,step,'reward')))
    if matching_panel(state,step,'progress'):
        wait(lambda s:active(s) and matching_panel(s,step,'progress'))
        guard()
        driver.chat('/run CompleteQuest()')
        state=wait(lambda s:active(s) and matching_panel(s,step,'reward'))
    stable=wait(lambda s:True)
    if (not active(stable) or not matching_panel(stable,step,'reward')
            or stable.dialog.reward_choices!=state.dialog.reward_choices
            or stable.reward_choices!=state.reward_choices or stable.dialog.required_money!=0
            or state.dialog.required_money!=0 or stable.dialog.reward_choices is None):
        raise EncounterRouteUnavailable('Object reward panel not stable or requires unknown payment')
    choice=0
    if stable.dialog.reward_choices:
        selected=select_mage_reward(stable.reward_choices,stable.dialog.reward_choices)
        selected=selected or select_vendor_reward(stable.reward_choices,stable.dialog.reward_choices)
        if selected is None:
            raise EncounterRouteUnavailable('Object reward choices unverified')
        choice=selected.index
    guard()
    driver.chat(f'/run GetQuestReward({choice})')
    wait(lambda s:not any(q.quest_id==step.quest_id for q in s.quests)
         and dict(s.quest_completions).get(step.quest_id) is True)
    log(f'GameObject reward verified by server history: quest {step.quest_id}')
    return QuestTurninReport(owner.name,step.quest_id,step.npc_name,step.entry,
        'turned_in','Verified gameobject reward',True,True,True,True,
        completion_evidence='server_history')


def dispatch_object_delivery(npc_delivery):
    @wraps(npc_delivery)
    def dispatch(**kwargs):
        if enabled():
            steps=[s for s in kwargs['profile'].steps if s.kind=='turnin'
                   and s.quest_id==kwargs['quest_id'] and s.supported
                   and s.giver_type=='object' and s.world_position is not None]
            if len(steps)==1:
                return execute_object_delivery(steps[0],**kwargs)
        return npc_delivery(**kwargs)
    return dispatch


def execute_object_delivery(step,*,profile,quest_id,pid,capture,driver,nav,
                            spawns,max_seconds=450,log=lambda _:None,
                            world_position=None,travel=None,turnin=None,
                            observe_objects=None,mouse=None):
    """Reuse the object route executor, then double-confirm exact GO and tooltip."""
    from wotlkbuddy.horde.gameobject_quests import (navigate_object_destination,
        approach_loaded_object,object_probe_range)
    from wotlkbuddy.live.world_position import verified_live_position
    from wotlkbuddy.live.gameobjects import verified_visible_gameobjects
    from wotlkbuddy.live.world_mouse import WorldObjectMouse,world_mouse_probe_points
    from wotlkbuddy.live.world_travel import follow_world_path
    world_position=world_position or (lambda s:verified_live_position(s,pid=pid))
    observe_objects=observe_objects or (lambda s:verified_visible_gameobjects(s,pid=pid,entry=step.entry))
    travel=travel or follow_world_path
    first=capture()
    owner=first.player.guid
    started=monotonic()
    def guard(s):
        if (s.truncated or s.player.guid!=owner or s.player.dead or s.player.in_combat
                or not owner or not any(q.quest_id==quest_id and q.title==step.name and q.complete for q in s.quests)
                or driver.emergency_stop_requested() or not driver.wow_is_foreground()):
            raise LiveControlError('Unsafe or incomplete gameobject receiver state')
    def fresh(s,delay=.2):
        for _ in range(8):
            sleep(delay)
            newer=capture()
            guard(newer)
            if newer.sequence!=s.sequence:
                return newer
        raise LiveControlError('GameObject receiver telemetry stalled')
    def navigate(s,point):
        return navigate_object_destination(s,point,pid=pid,world_position=world_position,
            capture=capture,guard=guard,driver=driver,nav=nav,travel=travel,
            goal=SimpleNamespace(quest_id=quest_id),started=started,max_seconds=max_seconds,
            now=monotonic,sleep=sleep,log=log,fresh=fresh)
    guard(first)
    actual,world=world_position(first)
    if actual!=pid or world.position.distance_to(step.world_position)>4000:
        raise EncounterRouteUnavailable('GameObject receiver outside verified delivery radius')
    state=navigate(first,step.world_position)
    actual,world=world_position(state)
    candidates=[o for o in observe_objects(state) if o.entry==step.entry
                and o.position.distance_to(step.world_position)<=15]
    if actual!=pid or len(candidates)!=1:
        raise EncounterRouteUnavailable('Exact gameobject receiver instance not uniquely loaded')
    obj=candidates[0]
    if not object_probe_range(obj,world):
        state,ready=approach_loaded_object(state,obj,world,navigate=navigate,
            world_position=world_position,pid=pid,capture=capture,guard=guard,log=log)
        if not ready:
            raise EncounterRouteUnavailable('Object receiver interaction range not verified')
    mouse=mouse or WorldObjectMouse(pid=pid)
    for x,y in world_mouse_probe_points():
        guard(state)
        if state.dialog is None or state.dialog.kind!='none' or state.spell_targeting is not False:
            raise EncounterRouteUnavailable('Unexpected UI or targeting cursor before object receiver')
        mouse.move(x,y)
        state=fresh(state,.15)
        if (state.mouse_world_name or '').casefold()!=step.npc_name.casefold():
            continue
        state=fresh(state,.15)
        if (state.mouse_world_name or '').casefold()!=step.npc_name.casefold():
            continue
        actual,at=world_position(state)
        confirmed=[o for o in observe_objects(state) if o.guid==obj.guid and o.entry==step.entry
                   and o.position.distance_to(obj.position)<=.5 and object_probe_range(o,at)]
        if actual!=pid or len(confirmed)!=1 or state.spell_targeting is not False or state.dialog.kind!='none':
            raise EncounterRouteUnavailable('Object receiver identity changed before click')
        guard(state)
        mouse.right_click()
        return reward_open_object(step,initial=state,capture=capture,driver=driver,log=log)
    raise EncounterRouteUnavailable('Exact gameobject receiver tooltip not verified')
