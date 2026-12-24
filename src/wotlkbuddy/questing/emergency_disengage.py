"""Prefer verified escape movement to damage casts against overwhelming attackers."""
from math import cos,sin
from time import monotonic,sleep as real_sleep

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy
from wotlkbuddy.live.control import _MOVEMENT_SCANCODES,LiveControlError


SHOOT_FROM=10.   # yards: out of its reach, with room to spare when the root ends


def escape_candidates(where,selected,enemies,unknown):
    """Score short forward/strafe/back steps by increasing threat separation."""
    origin=where.position
    fx,fy=cos(where.facing_rad),sin(where.facing_rad)
    directions=(('forward',fx,fy,7.),('strafe-left',-fy,fx,7.),
                ('strafe-right',fy,-fx,7.),('backward',-fx,-fy,4.5))
    choices=[]
    for key,dx,dy,speed in directions:
        duration=.65
        dest=Vec3(origin.x+dx*(speed*duration+.5),origin.y+dy*(speed*duration+.5),origin.z)
        gain=dest.distance_to(selected.position)-origin.distance_to(selected.position)
        if gain<1.:
            continue
        # Do not flee toward another nearby enemy or unclassified object.
        if any(m.guid!=selected.guid and abs(m.position.z-origin.z)<=5
               and dest.distance_to(m.position)<min(18.,origin.distance_to(m.position))-.25
               for m in (*enemies,*unknown)):
            continue
        choices.append((gain,key,duration,dest))
    return sorted(choices,reverse=True)


def root_if_ready(state,driver,selected,where,fresh,log):
    """Root the attacker, reporting whether he is rooted.

    A run is only a run if the thing chasing him has stopped: live
    Arlan 20261216-212928 spent 32 seconds and 24.9 yards 'escaping' a level
    11 at level 8 with no Frost Nova learned (it arrives at 10), because the
    step below did not ask whether the root existed.
    """
    from wotlkbuddy.combat.blink import FROZEN
    rooted=bool(FROZEN.intersection(getattr(state,'target_auras',())))
    if (where.position.distance_to(selected.position)>7. or rooted or
            getattr(state,'current_cast_remaining_ms',0) or
            getattr(state,'fireball_cast_remaining_ms',0)):
        return state,rooted
    cast=getattr(driver,'cast_frost_nova',None)
    if not callable(cast):
        return state,rooted
    actions=[a for a in getattr(state,'action_spells',()) if a.name=='Frost Nova'
             and a.usable and a.cooldown_ms==0 and a.in_range is not False
             and a.key in '1234567890']
    if len(actions)!=1:
        return state,rooted
    from wotlkbuddy.combat.crowd_control import LinkedFight
    if isinstance(getattr(driver,'linked_fight',None),LinkedFight):
        return state,rooted  # Do not break existing control of other attackers.
    try:
        cast(state,actions[0].spell_id)
    except LiveControlError as exc:
        # Live 20261213-152034: this refusal aborted the whole defence every
        # two seconds; at full mana he cast nothing at a level 23 lion and died.
        log(f'Emergency escape: Frost Nova not cast ({exc}); stepping away anyway')
        return state,rooted
    log('Emergency escape: Frost Nova attempted; moving away rather than resuming damage')
    return fresh(state,.18),True


def escape_observation(state,driver):
    locate=getattr(driver,'combat_position',None)
    awareness=getattr(driver,'awareness',None)
    if not callable(locate) or awareness is None:
        return None
    where=locate(state)
    _,enemies,unknown=awareness.survey(state,where,probe=False)
    selected=next((m for m in enemies if m.guid==state.player.target_guid
                   and m.entry==state.combat_target.entry_id),None)
    return (where,selected,enemies,unknown) if selected is not None else None


def verified_escape_step(state,driver,observation,*,fresh,log,sleep):
    where,selected,enemies,unknown=observation
    clear=getattr(driver,'direct_path_clear',None)
    if not callable(clear) or not getattr(driver,'keyboard',None):
        return state,False
    for _,key,duration,dest in escape_candidates(where,selected,enemies,unknown):
        try:
            if not clear(where.position,dest):
                continue
        except (OSError,ValueError,RuntimeError,TimeoutError):
            continue
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            raise LiveControlError('Emergency escape interrupted')
        scan=_MOVEMENT_SCANCODES[key]
        driver.keyboard.key_down(scan)
        try:
            sleep(duration)
        finally:
            driver.keyboard.key_up(scan)
        newer=fresh(state,.08)
        if not newer.player.in_combat:
            return newer,True
        after=driver.combat_position(newer)
        if (after.map_id!=where.map_id or abs(after.z-where.z)>2. or
                not .3<=after.position.distance_to(where.position)<=7. or
                after.position.distance_to(selected.position)<where.position.distance_to(selected.position)+.25):
            log('Emergency escape: movement/separation not confirmed; re-evaluate terrain')
            return newer,False
        return newer,True
    return state,False


def disengage_if_overmatched(state,*,driver,fresh,log,sleep=real_sleep):
    """One measured escape step per defensive loop, with emergency healing retained."""
    from wotlkbuddy.questing.defense import verified_attacker
    if not verified_attacker(state) or not unwinnable_enemy(state.player,state.combat_target):
        return state,False
    if not callable(getattr(driver,'direct_path_clear',None)):
        return state,False
    observation=escape_observation(state,driver)
    if observation is None:
        return state,False
    where,selected,_,_=observation
    from wotlkbuddy.questing.hunt_routes import remember_pack
    remember_pack(driver,[selected.position],monotonic())
    memory=getattr(driver,'emergency_escape',None)
    if not isinstance(memory,dict) or memory.get('guid')!=selected.guid:
        memory={'guid':selected.guid,'failed':0,'steps':0}
        driver.emergency_escape=memory
        log(f'Emergency escape: {selected.name or selected.entry}, {selected.health} HP; prioritizing disengagement')
        driver.chat('/stopattack')
        if (getattr(state,'current_cast_remaining_ms',0) or
                getattr(state,'fireball_cast_remaining_ms',0)):
            driver.chat('/stopcasting')
        state=fresh(state,.08)
        if not state.player.in_combat:
            return state,True
        if not verified_attacker(state) or state.player.target_guid!=selected.guid:
            return state,True
        observation=escape_observation(state,driver)
        if observation is None:
            return state,True
    state,rooted=root_if_ready(state,driver,selected,where,fresh,log)
    if rooted and where.position.distance_to(selected.position)>=SHOOT_FROM:
        # The operator: Frost Nova, back up a few steps, then shoot. Live
        # 20261223-190419: he walked off for the whole root twice, 18 seconds
        # without a cast, never got away, and died to a bear with 417 health left.
        return state,False
    if not rooted:
        # Your rule: root, then run the other way. Without the root the step
        # only spreads the same damage over more seconds, so the defensive
        # ladder keeps fighting the fight it has instead of pretending.
        log('Emergency escape held: no root on the attacker; '
            'running without one only spreads the damage')
        return state,False
    if not state.player.in_combat or not verified_attacker(state):
        return state,True
    observation=escape_observation(state,driver)
    if observation is None:
        return state,True
    state,moved=verified_escape_step(state,driver,observation,fresh=fresh,log=log,sleep=sleep)
    memory['steps']+=1
    memory['failed']=0 if moved else memory['failed']+1
    if not state.player.in_combat:
        log('Emergency escape: combat ended; original route must be reassessed')
        return state,True
    if memory['failed']>=2:
        log('Emergency escape blocked by terrain or no measured progress; defensive fallback')
        return state,False
    return state,True
