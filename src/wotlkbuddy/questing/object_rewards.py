"""Experimental, explicit opt-in gameobject receiver execution."""
from functools import wraps
from os import environ
from time import monotonic,sleep
from types import SimpleNamespace

from wotlkbuddy.questing.worlddata import MAP_YARDS
from wotlkbuddy.questing.turnin import (QuestTurninReport,select_mage_reward,
                                      select_vendor_reward,wait_for_turnin_frame)
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.xp_log import XP
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable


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


def describe_ui(state):
    dialog=getattr(state,'dialog',None)
    if dialog is None:
        return 'none'
    menu=[(o.source,o.index,o.title,o.complete) for o in getattr(state,'quest_menu',()) or ()]
    return f'{dialog.kind} id={dialog.quest_id} title={dialog.title!r} menu={menu!r}'


def menu_entry(state,step):
    """The single complete active-quest entry for this quest in an open greeting."""
    dialog=state.dialog
    if not dialog or dialog.kind not in ('gossip','greeting'):
        return None
    matches=[o for o in getattr(state,'quest_menu',()) or ()
             if o.source==dialog.kind and o.title==step.name]
    return matches[0] if len(matches)==1 else None


def select_from_menu(state,step,*,wait,guard,driver,log):
    chosen=menu_entry(state,step)
    wait(lambda s:menu_entry(s,step)==chosen)  # same entry in a second fresh frame
    if chosen.ui_button is not None:
        frame='GossipTitleButton' if chosen.source=='gossip' else 'QuestTitleButton'
        command=f'/click {frame}{chosen.ui_button}'
    else:
        api='SelectGossipActiveQuest' if chosen.source=='gossip' else 'SelectActiveQuest'
        command=f'/run {api}({chosen.index})'
    log(f'Object receiver lists {step.name!r}; choosing it ({command})')
    guard()
    driver.chat(command)
    return wait(lambda s:matching_panel(s,step,'progress') or matching_panel(s,step,'reward'))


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
            raise EncounterRouteUnavailable('Object reward dialogue or confirmation unavailable; '
                                            'last UI: '+describe_ui(last))
        return found
    def active(s):
        # The journal row must exist, but need not read complete: a quest that
        # finishes on delivery (Border Crossings at the Dalaran Crate) never
        # does, and the server only opens the reward panel when it can be
        # completed. Requiring it left the reward panel open until timeout.
        return any(q.quest_id==step.quest_id and q.title==step.name for q in s.quests)
    def panel(s):
        return matching_panel(s,step,'progress') or matching_panel(s,step,'reward')
    state=wait(lambda s:active(s) and (panel(s) or menu_entry(s,step) is not None))
    if not panel(state):
        # An object holding quests opens the quest greeting first, exactly as a
        # quest NPC does. Waiting only for the reward panel left the crate open
        # and the turn-in timed out every time.
        state=select_from_menu(state,step,wait=wait,guard=guard,driver=driver,log=log)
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
    done=wait(lambda s:not any(q.quest_id==step.quest_id for q in s.quests)
         and dict(s.quest_completions).get(step.quest_id) is True)
    log(f'Quest {step.quest_id} completion verified by server_history at the object; reward taken: '
        f'{XP.hand_in(stable,done)}gold and experience{" only" if not choice else ", and an item"}')
    return QuestTurninReport(owner.name,step.quest_id,step.npc_name,step.entry,
        'turned_in','Verified gameobject reward',True,True,True,True,
        completion_evidence='server_history')


def receiver_completes_objective(catalog,quest_id,entry):
    """True when the receiver object is the place this quest resolves.

    A quest with no tracked counters whose receiver is a gameobject completes
    on the spot -- quest 477 at the Dalaran Crate has no ender anywhere in the
    realm and is auto-complete -- so demanding a complete journal entry before
    walking there is a request that can never be satisfied, and the session
    circled 611 yards away from the crate for 16 cycles.
    """
    node=getattr(catalog,'records',{}).get(quest_id)
    if node is None:
        return False
    if 'no_numeric_objective' not in node.attrib.get('objectiveKinds',''):
        return False
    receiver=node.find('Receiver')
    return bool(receiver is not None and receiver.attrib.get('kind')=='gameobject'
                and int(receiver.attrib.get('entry',0))==entry)


def receiver_block_reason(state,*,quest_id,step,owner,driver,completes_on_delivery):
    """Why the object receiver cannot be attempted on this frame, or '' if it can.

    The old guard raised one message for seven conditions, which turned a
    livelock into a guess.
    """
    if state.truncated:
        return 'frame contents incomplete'
    if not owner or state.player.guid!=owner:
        return 'player identity changed'
    if state.player.dead:
        return 'player is dead'
    if state.player.in_combat:
        return 'combat started'
    if driver.emergency_stop_requested():
        return 'emergency stop requested'
    if not driver.wow_is_foreground():
        return 'WoW is not foreground'
    row=next((q for q in state.quests
              if q.quest_id==quest_id and q.title==step.name),None)
    if row is None:
        return f'quest {quest_id} is not in the journal'
    if not row.complete and not completes_on_delivery:
        return f'quest {quest_id} is not complete in the journal'
    return ''


def dispatch_object_delivery(npc_delivery):
    @wraps(npc_delivery)
    def dispatch(**kwargs):
        if enabled():
            steps=[s for s in kwargs['profile'].steps if s.kind=='turnin'
                   and s.quest_id==kwargs['quest_id'] and s.supported
                   and s.giver_type=='object' and s.world_position is not None]
            if len(steps)==1:
                from wotlkbuddy.questing.quest_metadata import metadata_for
                return execute_object_delivery(
                    steps[0],
                    completes_on_delivery=receiver_completes_objective(
                        metadata_for(kwargs.get('spawns')),kwargs['quest_id'],
                        steps[0].entry),
                    **kwargs)
        return npc_delivery(**kwargs)
    return dispatch


def accept_object_followup(step,report,*,profile,capture,driver,log,wait=sleep,tries=10):
    """Take the next quest the object offers right after the hand-in.

    Live 20261213-221914: handing in The Decrepit Ferry at the Corpse Laden
    Boat opened its follow-up at once; nothing took it, the next cycle closed
    the panel, and clicking the boat again opened nothing. An NPC hand-in
    already accepts its follow-up (turnin.py); an object hand-in now does too,
    for a quest the profile has the object give.
    """
    from dataclasses import replace
    from wotlkbuddy.questing.quest_offers import accept_npc_offers, matching_direct_offer
    state=None
    for _ in range(tries):
        state=capture()
        if state.dialog is not None and state.dialog.kind=='detail':
            break
        wait(.3)
    else:
        return report
    offer=matching_direct_offer(profile,state,step.entry,step.npc_name,confirmed_completed=(step.quest_id,))
    if offer is None:
        log(f'{step.npc_name} offered {state.dialog.title!r}, which no loaded profile has it give; not taking it')
        return report
    log(f'Follow-up quest opened automatically: {offer.name!r} ({offer.quest_id})')
    followup=accept_npc_offers(npc_name=step.npc_name,npc_id=step.entry,capture=capture,driver=driver,
        profile=profile,max_quests=1,accept_existing_detail=True,
        confirmed_completed=(step.quest_id,),object_giver=True,log=log)
    return replace(report,followup_quest_ids=tuple(followup))


CLICK_DRIFT_YARDS=2.5


def failed_clicks(driver,guid):
    """Screen points whose click on this object opened nothing."""
    memory=getattr(driver,'failed_object_clicks',None)
    if not isinstance(memory,dict):
        memory={}
        try:
            driver.failed_object_clicks=memory
        except AttributeError:
            return set()
    return memory.setdefault(guid,set())


def click_drift_watch(capture,world_position,clicked_from,driver):
    """Capture that stops him if the click walked him away from the object.

    With Click-to-Move on, a right click that lands past the object is a
    walk order to that spot (the Corpse Laden Boat: 45 yards into the lake).
    One tap of the backward key cancels the walk.
    """
    def watched():
        state=capture()
        try:
            _,where=world_position(state)
        except (LiveControlError,KeyError,ValueError,OSError):
            return state
        moved=where.position.distance_to(clicked_from)
        if moved>CLICK_DRIFT_YARDS:
            keyboard=getattr(driver,'keyboard',None)
            if keyboard is not None and hasattr(keyboard,'key_down'):
                from wotlkbuddy.live.control import _MOVEMENT_SCANCODES as MOVEMENT_KEYS
                keyboard.key_down(MOVEMENT_KEYS['backward'])
                sleep(.05)
                keyboard.key_up(MOVEMENT_KEYS['backward'])
            raise EncounterRouteUnavailable(f'The click at the object walked him {moved:.1f}y away '
                'instead of opening it (Click-to-Move; the click landed past the object); stopped')
        return state
    return watched


def execute_object_delivery(step,*,profile,quest_id,pid,capture,driver,nav,
                            spawns,max_seconds=450,log=lambda _:None,
                            world_position=None,travel=None,turnin=None,
                            observe_objects=None,mouse=None,
                            completes_on_delivery=False,block_reason=None,after_click=None):
    """Reuse the object route executor, then double-confirm exact GO and tooltip."""
    from wotlkbuddy.questing.gameobject_quests import (navigate_object_destination,
        approach_loaded_object,object_probe_range)
    from wotlkbuddy.live.world_position import verified_live_position
    from wotlkbuddy.live.gameobjects import verified_visible_gameobjects
    from wotlkbuddy.live.world_mouse import WorldObjectMouse,world_mouse_probe_points,steady_hover
    from wotlkbuddy.live.world_travel import follow_world_path
    world_position=world_position or (lambda s:verified_live_position(s,pid=pid))
    observe_objects=observe_objects or (lambda s:verified_visible_gameobjects(s,pid=pid,entry=step.entry))
    travel=travel or follow_world_path
    first=capture()
    owner=first.player.guid
    started=monotonic()
    def guard(s):
        # Callers that pick up a quest at the object pass their own reason:
        # the quest is not in the journal yet.
        reason=(block_reason(s,owner) if block_reason is not None else
                receiver_block_reason(s,quest_id=quest_id,step=step,owner=owner,driver=driver,
                                      completes_on_delivery=completes_on_delivery))
        if reason:
            raise LiveControlError(f'GameObject receiver unavailable: {reason}')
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
    if actual!=pid or world.position.distance_to(step.world_position)>MAP_YARDS:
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
    from wotlkbuddy.questing.gameobject_quests import face_object
    state=face_object(state,obj,capture=capture,driver=driver,world_position=world_position,
                      guard=guard,log=log)
    missed=failed_clicks(driver,obj.guid)
    for x,y in world_mouse_probe_points():
        if (x,y) in missed:
            continue  # the click there opened nothing last time
        guard(state)
        if state.dialog is None or state.dialog.kind!='none' or state.spell_targeting is not False:
            raise EncounterRouteUnavailable('Unexpected UI or targeting cursor before object receiver')
        mouse.move(x,y)
        state=fresh(fresh(state,.15),.15)  # the first new frame can predate the move
        if (state.mouse_world_name or '').casefold()!=step.npc_name.casefold():
            continue
        state=fresh(state,.15)
        if (state.mouse_world_name or '').casefold()!=step.npc_name.casefold():
            continue
        state,steady=steady_hover(state,step.npc_name,fresh=fresh)
        if not steady:
            continue  # a fading tooltip from the point before, not this one
        actual,at=world_position(state)
        confirmed=[o for o in observe_objects(state) if o.guid==obj.guid and o.entry==step.entry
                   and o.position.distance_to(obj.position)<=.5 and object_probe_range(o,at)]
        if actual!=pid or len(confirmed)!=1 or state.spell_targeting is not False or state.dialog.kind!='none':
            raise EncounterRouteUnavailable('Object receiver identity changed before click')
        guard(state)
        mouse.right_click()
        watched=click_drift_watch(capture,world_position,at.position,driver)
        if after_click is not None:
            return after_click(step,initial=state,capture=watched,driver=driver,log=log)
        try:
            report=reward_open_object(step,initial=state,capture=watched,driver=driver,log=log)
        except EncounterRouteUnavailable as exc:
            if 'unavailable; last UI: none' in str(exc) or 'walked him' in str(exc):
                missed.add((x,y))
                log(f'Object click at screen point ({x:.2f},{y:.2f}) opened nothing; '
                    'the next try clicks elsewhere on it')
            raise
        return accept_object_followup(step,report,profile=profile,capture=capture,driver=driver,log=log)
    raise EncounterRouteUnavailable('Exact gameobject receiver tooltip not verified')
