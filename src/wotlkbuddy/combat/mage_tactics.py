"""Bounded Frost Nova and backpedal using measured geometry and actual root.

Single-attacker kiting and bounded linked-fight roots share the same verified
ability and geometry checks. Never root a nearby sheep or unplanned pack.
"""
from math import cos, sin, hypot, isfinite
from time import monotonic, sleep as real_sleep

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.combat.area_burst import area_burst
from wotlkbuddy.combat.blink import FROZEN,blink_past
from wotlkbuddy.combat.cone_of_cold import cone_of_cold
from wotlkbuddy.combat.mage_extras import before_beat  # noqa: F401  class_runtime calls it first
from wotlkbuddy.combat.mob_roles import holds_nova_for_casts
from wotlkbuddy.combat.crowd_control import LinkedFight, reactive_control
from wotlkbuddy.combat.controlled_recovery import PROACTIVE_RECOVERY_HEALTH, recovery_needed, recover_rooted, bandage_slot, recover_controlled
from wotlkbuddy.live.control import LiveControlError, _MOVEMENT_SCANCODES


def needs_first_aid(state):
    return recovery_needed(state)


def nova_ready(state, driver):
    t=state.combat_target
    p=state.player
    if (state.truncated or p.dead or not p.in_combat or not p.target_guid or
            state.resources is None or state.resources.class_token.upper()!='MAGE'
            or not t or t.dead or not t.attackable or t.attacks_player is not True
            or t.max_health<=0 or p.max_health<=0
            # A neutral (yellow) creature hitting him is as much an attacker
            # as a red one: live 20261214-045115 a Rift Spawn took him from
            # full health to death while every Nova check refused reaction 4.
            or t.reaction not in (1,2,3,4) or FROZEN.intersection(state.target_auras)
            or 'Polymorph' in state.target_auras
            or state.current_cast_remaining_ms or state.fireball_cast_remaining_ms):
        return None
    fight=getattr(driver,'linked_fight',None)
    if isinstance(fight,LinkedFight) and (fight.primary is None or fight.secondary is None
            or (p.target_guid==fight.secondary.guid if fight.primary_dead
                else p.target_guid not in {fight.primary.guid, *(m.guid for m in fight.remaining)})):
        return None
    matches=[a for a in state.action_spells if a.name=='Frost Nova' and a.usable
             and a.cooldown_ms==0 and a.in_range is not False and a.key in '1234567890']
    return matches[0] if len(matches)==1 else None


# Mage profile: one measured backpedal, then use the remaining root window
# for damage. Six yards is a conservative ordinary melee spacing hint,
# not a guarantee about the combat reach of every creature.
KITE_SPACING = 6.
ROOTED_GROUP_SPACING = 8.   # out of melee reach of a rooted group
BLIZZARD_SPACING = 9.       # out of reach; his own Blizzard does not hurt him


def knows_blizzard(state):
    """On a 1-0 key, or anywhere else once the addon reports it ready to cast.

    Only the keys were looked at, so on button 11 it was never tried once. And the
    addon reports it only once his target is rooted, so three at once got a sheep
    and one Frostbolt at a time (live 20261228-000131, dead with 860 mana left).
    """
    from wotlkbuddy.combat.blizzard import BAR_SLOT
    return (BAR_SLOT.get(getattr(getattr(state, 'player', None), 'guid', None)) is not None or any(a.name == 'Blizzard' for a in getattr(state, 'action_spells', ()) or ())
            or bool(getattr(state, 'blizzard_observation', None)))
RECOVERY_SPACING = 9.
BACKPEDAL_SPEED = 4.5
# Steps on stairs: the target or the spot behind him can be a few steps up or down.
STEP_CLIMB = 3.5
STRAFE_SPEED = 7.
# Frost Nova roots everything within this radius, so geometry checks use it to
# separate the mobs the spell actually covers from mobs it cannot reach.
NOVA_RADIUS = 8.
# A rooted mob still swings at anything this close.
MELEE_REACH = 5.


def retreat_duration(distance,spacing=KITE_SPACING):
    return max(.35,min(1.,(spacing-distance+.4)/BACKPEDAL_SPEED))


NO_WAY_BACK='another enemy is in the way back'
WALLED_IN='the walking mesh is blocked behind him and to both sides'


def retreat_geometry(state,driver,*,initial=False,excluded=(),spacing=None):
    """Return measured origin/target/key for the first clear short retreat step.

    When there is none, driver.retreat_refusal says why (live 20261221-005353:
    'no verified retreat direction' three times on the shop stairs, no reason).
    """
    def refuse(reason):
        try:
            driver.retreat_refusal=reason
        except AttributeError:
            pass
        return None
    position=getattr(driver,'combat_position',None)
    awareness=getattr(driver,'awareness',None)
    clear=getattr(driver,'direct_path_clear',None)
    if not callable(position) or not callable(clear) or awareness is None:
        return refuse('no position, awareness or mesh check bound')
    try:
        where=position(state)
        origin=where.position
        if not isfinite(where.facing_rad):
            return refuse('facing unknown')
        _,enemies,unknown=awareness.survey(state,where,probe=False)
        # Enemies behind a wall or on another floor are not in his way (live
        # 20261222-170712: three of the four that refused the open sidestep).
        enemies,unknown=reachable_mobs(where,enemies,state.player.target_guid),reachable_mobs(where,unknown)
        selected=[e for e in enemies if e.guid==state.player.target_guid
                  and e.entry==state.combat_target.entry_id]
        if len(selected)!=1:
            return refuse(f'the target is {len(selected)} of the enemies seen around him')
        target=selected[0].position
        if initial and not needs_first_aid(state):
            group=sum(abs(e.position.z-origin.z)<=2 and
                      e.position.distance_to(origin)<=7 for e in enemies)>=2
            if not group and (state.player.health>.85*state.player.max_health
                    or state.combat_target.health<=.25*state.combat_target.max_health):
                return refuse('no need to kite')
        if abs(target.z-origin.z)>STEP_CLIMB:
            return refuse(f'the target is {target.z-origin.z:+.1f} yards above or below him')
        if not .5<=origin.distance_to(target)<= (7 if initial else 18):
            return refuse(f'the target is {origin.distance_to(target):.1f} yards away')
        fx,fy=cos(where.facing_rad),sin(where.facing_rad)
        dx,dy=target.x-origin.x,target.y-origin.y
        dot=dx*fx+dy*fy
        # Committing to a kite demands the target in front; re-planned pulses
        # only demand the front hemisphere, so a flank step can be continued.
        if dot<0 or (initial and dot<.80*hypot(dx,dy)):
            return refuse('the target is not in front of him')
        if spacing is None:
            spacing=RECOVERY_SPACING if needs_first_aid(state) else KITE_SPACING
        step=BACKPEDAL_SPEED*retreat_duration(origin.distance_to(target),spacing)+.4
        back=Vec3(origin.x-step*fx,origin.y-step*fy,origin.z)
        # Planning the first step happens before the Nova: every mob inside its
        # radius will be rooted with the target, so only mobs outside it count.
        back_separates=retreat_separates_group(state,driver,origin,back,enemies,unknown,
                                               nova_planned=initial)
        if initial and not back_separates:
            return refuse(NO_WAY_BACK)
        if back_separates and 'backward' not in excluded and clear(origin,back):
            return where,target,'backward'
        # Straight back is walled: a flank step may still separate. A crowd in
        # the retreat line already vetoed above; this is terrain, not company.
        for key,ux,uy in (('strafe-left',-fy,fx),('strafe-right',fy,-fx)):
            flank_step=STRAFE_SPEED*retreat_duration(origin.distance_to(target),spacing)+.4
            dest=Vec3(origin.x+flank_step*ux,origin.y+flank_step*uy,origin.z)
            if (key not in excluded and dest.distance_to(target)>origin.distance_to(target)+.25
                    and retreat_separates_group(state,driver,origin,dest,enemies,unknown,nova_planned=initial)
                    and clear(origin,dest)):
                return where,target,key
        return refuse(WALLED_IN if back_separates and not clear(origin,back) else NO_WAY_BACK)
    except (OSError,ValueError,RuntimeError,TimeoutError) as exc:
        return refuse(f'could not check ({exc})')


def reachable_mobs(where,mobs,keep=None):
    from wotlkbuddy.combat.retreat_room import in_play
    return tuple(m for m in mobs if m.guid==keep
                 or in_play(getattr(where,'map_id',None),m,where.position))


def way_out(state,driver,spacing=None):
    """(where, target position, Escape) when the plain steps back are blocked, or None."""
    from wotlkbuddy.combat.retreat_room import escape
    locate,awareness,clear=(getattr(driver,k,None) for k in
                            ('combat_position','awareness','direct_path_clear'))
    if not callable(locate) or awareness is None or not callable(clear) or state.combat_target is None:
        return None
    try:
        where=locate(state)
        if not isfinite(where.facing_rad):
            return None
        _,enemies,unknown=awareness.survey(state,where,probe=False)
        target=next((e for e in enemies if e.guid==state.player.target_guid),None)
        if (target is None or abs(target.position.z-where.position.z)>STEP_CLIMB
                or target.position.distance_to(where.position)>NOVA_RADIUS):
            return None
        way=escape(where,target.position,(*enemies,*unknown),clear,spacing or KITE_SPACING,
                   rooted_radius=NOVA_RADIUS)
    except (OSError,ValueError,RuntimeError,TimeoutError):
        return None
    return None if way is None else (where,target.position,way)


def leave_by(state,driver,*,spacing,fresh,log,sleep,still):
    """Take the way out of a tight place; None when there is none."""
    from wotlkbuddy.combat.retreat_room import describe,run_clear,take_escape
    found=way_out(state,driver,spacing)
    if found is None:
        return run_clear(state,driver=driver,fresh=fresh,log=log,sleep=sleep,still=still)
    log(f'Frost retreat: no room straight back ({getattr(driver,"retreat_refusal","blocked")}); '
        +describe(found[2]))
    return take_escape(state,found[2],driver=driver,fresh=fresh,log=log,sleep=sleep,still=still)


def retreat_separates_group(state,driver,origin,dest,enemies,unknown,*,nova_planned=False):
    """Allow planned adds only if each short step increases separation."""
    fight=getattr(driver,'linked_fight',None)
    # Only the selected root is confirmed. Avoid closing on a stair
    # arrival even if its horizontal distance is inside the blast.
    rooted='Frost Nova' in state.target_auras
    allowed={state.player.target_guid}
    if isinstance(fight,LinkedFight) and fight.primary is not None and fight.secondary is not None:
        allowed.update(m.guid for m in fight.remaining)
        allowed.add(fight.secondary.guid)
    for mob in (*enemies,*unknown):
        if mob.guid==state.player.target_guid:
            continue
        before,after=mob.position.distance_to(origin),mob.position.distance_to(dest)
        if min(before,after)>16:
            continue
        if rooted and abs(mob.position.z-origin.z)>2 and after<before:
            return False
        if rooted and before<=NOVA_RADIUS:
            continue
        # Before the Nova: a mob inside its radius (a yard of margin, it can
        # still shuffle) will be rooted with the target, so it is no reason to
        # hold the spell -- unless the step walks back into its melee reach.
        if (nova_planned and before<=NOVA_RADIUS-1.
                and (after>=before or after>MELEE_REACH)):
            continue
        # After an emergency root, getting off the rooted group matters more
        # than keeping every distant mob farther away: only a step into
        # another mob's melee reach is refused.
        if getattr(driver,'nova_emergency',False) is True and after>MELEE_REACH+2.:
            continue
        # Unplanned melee adds need not belong to a sheep encounter.
        reactive=not isinstance(fight,LinkedFight) and mob in enemies
        emergency=needs_first_aid(state) and mob in enemies
        if (mob.guid not in allowed and not (reactive or emergency)) or after<=before+.25:
            return False
    return True


def nova_geometry(state,driver):
    """For a linked fight, protect the healer and confirm the active group."""
    fight=getattr(driver,'linked_fight',None)
    if not isinstance(fight,LinkedFight):
        plain=retreat_geometry(state,driver,initial=True)
        if plain is not None or getattr(driver,'retreat_refusal',None) not in (NO_WAY_BACK,WALLED_IN):
            return plain
        found=way_out(state,driver)      # a corner: root them and leave sideways or round
        return None if found is None else (*found[:2],found[2].key)
    if fight.primary is None or fight.secondary is None or fight.primary_dead:
        return None
    locate=getattr(driver,'combat_position',None)
    awareness=getattr(driver,'awareness',None)
    if not callable(locate) or awareness is None:
        return None
    try:
        where=locate(state)
        _,enemies,unknown=awareness.survey(state,where,probe=False)
        origin=where.position
        inside=lambda m: m.position.distance_to(origin)<=NOVA_RADIUS
        # Frost Nova roots every creature inside its own radius, so a mob in
        # the cluster is the reason to cast, not a reason to hold it. Only a
        # mob just outside the root, which the spell cannot help with, vetoes.
        if any(m.position.distance_to(origin)<=12 and not inside(m) for m in unknown):
            return None
        by_guid={m.guid:m for m in enemies}
        sheep=by_guid.get(fight.secondary.guid)
        primary=by_guid.get(state.player.target_guid)
        if (sheep is None or primary is None
                or (not inside(sheep) and sheep.position.distance_to(origin)<=12)
                or abs(primary.position.z-origin.z)>2
                or not .5<=primary.position.distance_to(origin)<=7):
            return None
        # Frost Nova damages everything it roots, and any damage ends a
        # polymorph. While the cage is still counted open it is the reason the
        # fight is winnable, so a sheep standing in the blast radius is a reason
        # to hold the Nova: breaking it returns a mob that has been regenerating
        # health for the whole window.
        if inside(sheep) and monotonic()<fight.expires:
            return None
        allowed={fight.primary.guid,*(m.guid for m in fight.remaining)}
        if any(m.guid not in allowed and not inside(m)
               and m.position.distance_to(origin)<=12 for m in enemies):
            return None
        return where,primary.position
    except (OSError,ValueError,RuntimeError,TimeoutError):
        return None


EMERGENCY_HEALTH=.60


def ready_icy_veins(state):
    """Only use a verified digit binding after the opener has left the cast bar."""
    if (state.truncated or state.player.dead or not state.resources
            or state.resources.class_token!='MAGE' or state.actionbar_page!=1
            or state.spell_targeting is not False or state.current_cast_remaining_ms
            or state.fireball_cast_remaining_ms or 'Icy Veins' in state.player_auras):
        return None
    matches=[a for a in state.action_spells if a.name=='Icy Veins' and a.spell_id==12472
             and a.usable and a.cooldown_ms==0 and 1<=a.slot<=10]
    return matches[0] if len(matches)==1 else None


def haste_pair_opener(state,driver,fresh,log,why='the two-guard fight'):
    cast=getattr(driver,'cast_icy_veins',None)
    if not callable(cast) or getattr(driver,'linked_fight',None) is not None:
        return state
    action=ready_icy_veins(state)
    if action is None:
        return state
    cast(state,action.spell_id)
    current=fresh(state,.15)
    if 'Icy Veins' in current.player_auras:
        log(f'Icy Veins active for {why}')
    else:
        log(f'Icy Veins requested for {why}, aura not yet confirmed')
    return current


def haste_hard_fight(state,*,driver,fresh,log):
    """Icy Veins (20 seconds of faster casts) when two are on him or he is losing.

    Only a pair pulled as gate guards ever used it: never once in the 18 runs
    after he learned it, not even in 20261223-172959, where he died to the
    second Dalaran mage three quarters dead with it ready.
    """
    from wotlkbuddy.questing.defense import seen_attackers
    t=state.combat_target
    if (not state.player.in_combat or t is None or t.dead or t.attacks_player is not True
            or t.health<=.25*max(1,t.max_health)):
        return state
    alive=set(seen_attackers(driver))-{g for _,g,_ in getattr(state,'recent_kills',()) or ()}
    if len(alive)>=2:
        return haste_pair_opener(state,driver,fresh,log,'two attackers')
    if state.player.health<EMERGENCY_HEALTH*max(1,state.player.max_health):
        return haste_pair_opener(state,driver,fresh,log,'a fight he is losing')
    return state


def emergency_nova(state,driver):
    """Root melee attackers standing on the mage, whatever the step plan says.

    Live: two Moonrage Gluttons in melee, a third arriving and a sheep 8-12 y
    away. Every planned retreat was vetoed by one of them, so the ready Frost
    Nova was never cast and the mage died at full mana. Rooting everything in
    reach and walking away from the rooted group is the mage's answer; only a
    sheep inside the blast (Nova damage breaks Polymorph) holds it.
    """
    locate=getattr(driver,'combat_position',None)
    awareness=getattr(driver,'awareness',None)
    if not callable(locate) or awareness is None or state.combat_target is None:
        return None
    try:
        where=locate(state)
        origin=where.position
        _,enemies,_=awareness.survey(state,where,probe=False)
    except (OSError,ValueError,RuntimeError,TimeoutError):
        return None
    reach=NOVA_RADIUS-1.
    melee=[e for e in enemies if not holds_nova_for_casts(e.entry)
           and abs(e.position.z-origin.z)<=2 and e.position.distance_to(origin)<=reach]
    hurt=state.player.health<EMERGENCY_HEALTH*state.player.max_health
    if not (len(melee)>=2 or (melee and hurt)):
        return None
    fight=getattr(driver,'linked_fight',None)
    # With two more on him, throwers too (live 20270102-000545), the sheep is no longer worth the Nova: live
    # 20261224-192410 he kept it at 100 health with three on him, and died.
    if (isinstance(fight,LinkedFight) and fight.secondary is not None and monotonic()<fight.expires
            and len([e for e in enemies if e.guid!=fight.secondary.guid and getattr(e,'on_him',None) is True])<2):
        sheep=next((e for e in enemies if e.guid==fight.secondary.guid),None)
        if sheep is not None and sheep.position.distance_to(origin)<=NOVA_RADIUS+1:
            return None
    primary=next((e for e in melee if e.guid==state.player.target_guid),melee[0])
    return where,primary.position


def only_one_on_him(state,driver,log):
    """One melee attacker: a root and a few steps give him time to bandage."""
    from wotlkbuddy.combat.crowd_control import others_on_him
    return (state.combat_target is not None and not holds_nova_for_casts(state.combat_target.entry_id)
            and getattr(driver,'linked_fight',None) is None and not others_on_him(state,driver,log))


def bandage_instead(state,driver,log):
    """Frost Nova, back up and bandage before a potion goes (the operator 20261225).

    Live 20261225-133830: four potions in ten minutes on single bears, one of
    them a second before the ready Nova. A Heavy Wool Bandage heals 301, the
    potion 160. Never in the water, nor when the root did not hold this one: live
    20261229-220038 the potion waited for that until he had 30 of 665 health.
    """
    if (getattr(state,'swimming',None) is True
            or state.player.target_guid in (getattr(driver,'root_did_not_hold',None) or ())):
        return False
    return (bandage_slot(state) is not None and only_one_on_him(state,driver,log)
            and (bool(FROZEN.intersection(state.target_auras)) or nova_ready(state,driver) is not None))


def nova_waits(state,driver,log):
    """Against one of his level or above the Nova is kept for the bandage, not for a free bolt.

    Only while the enemy is more than half alive. After that the fight ends
    inside the root, and one that is rooted cannot run for its friends.
    """
    target=state.combat_target
    level=getattr(target,'level',None)
    if (level is None or level<state.player.level or needs_first_aid(state)
            or target.health<=.5*target.max_health
            or bandage_slot(state) is None or not only_one_on_him(state,driver,log)
            or melee_hostile_in_nova(state,driver)):
        return False
    if getattr(driver,'nova_kept_for',None)!=state.player.target_guid:
        driver.nova_kept_for=state.player.target_guid
        log(f'Frost Nova kept: at {PROACTIVE_RECOVERY_HEALTH:.0%} health it buys a bandage, '
            'or the enemy at half health gets it')
    return True


def same_target(state,owner,target_guid,entry):
    t=state.combat_target
    return (not state.truncated and not state.player.dead and state.player.in_combat
            and state.player.guid==owner and state.player.target_guid==target_guid
            and t is not None and t.entry_id==entry and not t.dead and t.attackable
            and t.health>0)


def same_rooted_target(state,owner,target_guid,entry,driver):
    return (same_target(state,owner,target_guid,entry)
            and bool(FROZEN.intersection(state.target_auras)))


def backward_pulse(driver,sleep,duration=.45,direction='backward'):
    if driver.emergency_stop_requested() or not driver.wow_is_foreground():
        raise LiveControlError('Frost retreat interrupted')
    scancode=_MOVEMENT_SCANCODES[direction]
    driver.keyboard.key_down(scancode)
    try:
        sleep(duration)
    finally:
        driver.keyboard.key_up(scancode)


def melee_hostile_in_nova(state, driver, *, radius=NOVA_RADIUS):
    """True when a hostile other than the current target is inside the root
    AND a root stops it -- a melee creature.

    The caster veto below is about the cast he is standing in, and there it is
    right: a root stops feet and not spells. Applied without exception it also
    cancelled the one tool that keeps a second attacker from walking into a
    caster's fight.  Live 20261215-145927 held Frost Nova in every fight of the
    run -- twelve holds, zero casts -- while he died inside the patrols in
    front of the keep.  A caster plus a melee mob is the good cast: the root
    takes the melee mob out of the fight and the damage goes to the caster.
    Two casters are not, and stay held.
    """
    locate = getattr(driver, 'combat_position', None)
    awareness = getattr(driver, 'awareness', None)
    if not callable(locate) or awareness is None:
        return False
    try:
        where = locate(state)
        _, enemies, unknown = awareness.survey(state, where, probe=False)
        origin = where.position
    except (OSError, RuntimeError, ValueError, TimeoutError, TypeError):
        return False
    return any(m.position.distance_to(origin) <= radius
               and getattr(m, 'guid', None) != state.player.target_guid
               and not holds_nova_for_casts(m.entry)
               for m in list(enemies) + list(unknown))


def leave_frozen(state,*,driver,fresh,log,sleep,now):
    """A Frostbolt froze the target (Frostbite): get out of its reach once, then cast.

    The operator 20261224: when that happens, back up out of melee range. Only
    that one is held, so with another melee beside him the steps gain nothing.
    """
    t,locate=state.combat_target,getattr(driver,'combat_position',None)
    if (t is None or t.dead or t.attacks_player is not True or not callable(locate)
            or getattr(driver,'awareness',None) is None or holds_nova_for_casts(t.entry_id)
            or t.health<=.25*max(1,t.max_health) or melee_hostile_in_nova(state,driver)):
        return state
    _,close=melee_distances(state,driver)
    if close.get(state.player.target_guid,99.)>KITE_SPACING:
        return state
    log('Frostbite froze it: getting out of its reach')
    return finish_rooted_retreat(state,driver=driver,fresh=fresh,log=log,sleep=sleep,now=now)


def blinked_clear(state,*,driver,fresh,log):
    """(state, True) when Blink took him out of a frozen enemy's reach; no steps back then."""
    driver.blinked_away=False
    if getattr(driver,'linked_fight',None) is not None:
        return state,False
    state=blink_past(state,driver=driver,fresh=fresh,log=log)
    return state,driver.blinked_away is True


def frost_kite(state,*,driver,fresh,log,sleep=real_sleep,now=monotonic):
    """Cast once, confirm root, and use the opening for recovery or damage."""
    if needs_first_aid(state) and 'Frost Nova' in state.target_auras:
        return finish_rooted_retreat(state,driver=driver,fresh=fresh,log=log,sleep=sleep,now=now)
    if 'Frostbite' in state.target_auras and 'Frost Nova' not in state.target_auras:
        return leave_frozen(state,driver=driver,fresh=fresh,log=log,sleep=sleep,now=now)
    cast=getattr(driver,'cast_frost_nova',None)
    if not callable(cast):
        return state
    action=nova_ready(state,driver)
    if action is None:
        return state
    if (holds_nova_for_casts(state.combat_target.entry_id)
            and not melee_hostile_in_nova(state,driver)):
        # A root stops feet and not casting. Both Novas cast at the Dalaran
        # Apprentices bought the apprentice another Fireball in return, at the
        # cost of a global cooldown.  Emergency escape still uses the root:
        # against a caster that is the one thing a root does -- it cannot
        # follow while he walks back out of range.  And so does any fight with
        # a second hostile inside the radius, which is the case the veto used
        # to erase along with it.
        if getattr(driver,'frost_nova_held_for_caster',None)!=state.combat_target.entry_id:
            driver.frost_nova_held_for_caster=state.combat_target.entry_id
            log('Frost Nova held: the attacker casts, and a root will not stop it')
        return state
    stamp=now()
    previous=getattr(driver,'last_frost_kite',None)
    # The spell's own cooldown gates readiness; this only prevents an
    # immediate second cast when a root could not be confirmed. Fifteen
    # seconds idled the spell through most of a multi-mob fight.
    if isinstance(previous,(int,float)) and stamp-previous<9:
        return state
    # The operator 20261221: even against one melee enemy, Frost Nova and a few
    # steps back cut the damage he takes; with more than one it matters more.
    # (Replaces the 20261220 rule that chain-cast through a lone melee.)
    planned=nova_geometry(state,driver)
    if not planned and not emergency_nova(state,driver) or planned and nova_waits(state,driver,log):
        return state
    owner,target_guid=state.player.guid,state.player.target_guid
    entry=state.combat_target.entry_id
    state=fresh(state)
    if (state.player.guid!=owner or state.player.target_guid!=target_guid
            or nova_ready(state,driver)!=action
            or not (nova_geometry(state,driver) or emergency_nova(state,driver))):
        return state
    if not planned:
        log('Frost Nova: emergency root, melee attackers in reach; backing off the rooted group')
    driver.last_frost_kite=stamp
    cast(state,action.spell_id)
    log('Frost Nova: verified close attacker; waiting for root aura')
    linked=isinstance(getattr(driver,'linked_fight',None),LinkedFight)
    for _ in range(5):
        state=fresh(state,.15)
        if (state.player.guid!=owner or state.player.target_guid!=target_guid
                or state.player.dead or not state.player.in_combat):
            return state
        if same_rooted_target(state,owner,target_guid,entry,driver):
            break
    else:
        # The aura is read from the selected target only; with two bears on
        # either side the selected one can be outside the nova while the
        # other is rooted at his elbow (live 20261213-031527: he stood still
        # and ate both bears' attacks until he died). Step back anyway and
        # let measured separation say whether they were rooted.
        return measured_melee_retreat(state,driver=driver,fresh=fresh,log=log,sleep=sleep)
    if linked:
        # Only the selected root is confirmed. Do not assume all adds rooted.
        log('Linked fight: Frost Nova confirmed; preserving sheep and checking retreat geometry')
    if not same_rooted_target(state,owner,target_guid,entry,driver):
        return state
    driver.nova_emergency=not planned
    try:
        state=finish_rooted_retreat(state,driver=driver,fresh=fresh,log=log,sleep=sleep,now=now)
    finally:
        driver.nova_emergency=False
    return off_the_group(state,driver=driver,fresh=fresh,log=log,sleep=sleep,
                         still=lambda s:same_rooted_target(s,owner,target_guid,entry,driver))


def off_the_group(state,*,driver,fresh,log,sleep,still):
    """Two or more of them rooted and he is still in reach of one: run, whatever the steps back gave."""
    from wotlkbuddy.combat.retreat_room import OUT_OF_REACH,run_clear
    if not still(state) or state.current_cast_remaining_ms:
        return state
    try:
        close=melee_distances(state,driver)[1]
    except (OSError,ValueError,RuntimeError,TimeoutError):
        return state
    if len(close)<2 or min(close.values())>=OUT_OF_REACH:
        return state
    return run_clear(state,driver=driver,fresh=fresh,log=log,sleep=sleep,still=still) or state


def two_at_his_side(state,driver,others):
    """Frost Nova before a sheep: two are on top of him, and at least two of all are fighters.

    With three or more any two at his side will do. A sheep takes one of them away for
    2.5 seconds of blows, and then the Nova may not be cast beside it (live 20261228-221810:
    630 health to 276 before he froze anyone).
    """
    beside=melee_distances(state,driver)[1].keys()
    entries={e.guid:e.entry for e in others}
    if state.combat_target is not None:
        entries[state.player.target_guid]=state.combat_target.entry_id
    at_side=[entry for guid,entry in entries.items() if guid in beside]
    return len(at_side)>=2 and (len(others)>=2 or not any(holds_nova_for_casts(entry) for entry in at_side))


def melee_distances(state,driver):
    where=driver.combat_position(state)
    _,enemies,_=driver.awareness.survey(state,where,probe=False)
    return where,{e.guid:where.position.distance_to(e.position) for e in enemies
                  if where.position.distance_to(e.position)<NOVA_RADIUS}


def measured_melee_retreat(state,*,driver,fresh,log,sleep):
    """Back away from the attackers beside him while the gap measurably grows."""
    if not callable(getattr(driver,'combat_position',None)) or getattr(driver,'awareness',None) is None:
        log('Frost Nova root not confirmed; no position data to retreat by')
        return state
    where,close=melee_distances(state,driver)
    if not close:
        return state
    clear=getattr(driver,'direct_path_clear',None)
    back=Vec3(where.position.x-2.7*cos(where.facing_rad),where.position.y-2.7*sin(where.facing_rad),
              where.position.z)
    if callable(clear) and not clear(where.position,back):
        moved=leave_by(state,driver,spacing=KITE_SPACING,fresh=fresh,log=log,sleep=sleep,
                       still=lambda s:s.player.in_combat and not s.player.dead)
        if moved is not None:
            return moved
    for _ in range(3):
        backward_pulse(driver,sleep,.6)
        state=fresh(state,.12)
        if state.player.dead or not state.player.in_combat:
            return state
        _,after=melee_distances(state,driver)
        followed=[g for g,d in close.items() if g in after and after[g]<=d+.5]
        if followed:
            log('Frost retreat: an attacker kept up (not rooted); fighting from here')
            driver.root_did_not_hold=frozenset(followed)
            return state
        log(f'Frost retreat: stepped back from {len(close)} rooted attacker(s)')
        if not after:
            return state
        close=after
    return state


def finish_rooted_retreat(state,*,driver,fresh,log,sleep,now):
    """Increase separation using measured pulses, then recover if critical."""
    owner,target_guid=state.player.guid,state.player.target_guid
    if state.combat_target is None:
        return state
    entry=state.combat_target.entry_id
    recovering=needs_first_aid(state) and 'Frost Nova' in state.target_auras
    spacing=RECOVERY_SPACING if recovering else KITE_SPACING
    # A second attacker makes an early bandage unsafe. Create room
    # for Blizzard while both roots can still be verified.
    linked=getattr(driver,'linked_fight',None) is not None
    if ('Frost Nova' in state.target_auras and state.player.health>=.45*state.player.max_health
            and melee_hostile_in_nova(state,driver,radius=12.)):
        recovering=False
        # Twelve yards is room for Blizzard. Without it (learned at 20), the
        # second backward step from 8 to 12 yards only cost about 1.3 s of
        # casting per Nova (live 20261220-122215: 'Frost Nova check' 2.7-3.7 s
        # before the next Frostbolt); out of melee reach is enough.
        spacing=BLIZZARD_SPACING if knows_blizzard(state) and not linked else ROOTED_GROUP_SPACING
        log(f'Frost Nova on target with nearby melee, backing up to {spacing:.0f} yards while the root holds')

    def valid(s):
        # After a Blink the distance protects the bandage, not only the root.
        held=(same_target(s,owner,target_guid,entry) if clear_of_it
              else same_rooted_target(s,owner,target_guid,entry,driver))
        if (not held or driver.emergency_stop_requested() or not driver.wow_is_foreground()):
            return False
        where=driver.combat_position(s)
        _,enemies,unknown=driver.awareness.survey(s,where,probe=False)
        selected=next((e for e in enemies if e.guid==target_guid and e.entry==entry),None)
        return bool(selected is not None and not holds_nova_for_casts(selected.entry)
            and where.position.distance_to(selected.position)>=7.
            and all(e.guid==target_guid or where.position.distance_to(e.position)>14.
                    for e in (*enemies,*unknown))
            and not (recovering and others_on_him(s,driver)))    # no bandage under fire

    from wotlkbuddy.combat.crowd_control import others_on_him
    from wotlkbuddy.combat.retreat_room import OUT_OF_REACH
    failed=set()
    successful,separation=0,0.
    # For a Blizzard they stay in front of him; a Blink would turn his back to them.
    state,clear_of_it=((state,False) if spacing==BLIZZARD_SPACING and not recovering
                       else blinked_clear(state,driver=driver,fresh=fresh,log=log))
    recovering=recovering or clear_of_it and needs_first_aid(state)
    for _ in range(0 if clear_of_it else 4):
        if not same_rooted_target(state,owner,target_guid,entry,driver):
            return state
        geometry=retreat_geometry(state,driver,excluded=failed,spacing=spacing)
        if geometry is None:
            if successful and separation>=OUT_OF_REACH:
                break
            moved=leave_by(state,driver,spacing=spacing,fresh=fresh,log=log,sleep=sleep,
                           still=lambda s:same_rooted_target(s,owner,target_guid,entry,driver))
            if moved is not None:
                state=moved
                break
            log('Frost retreat skipped: no verified retreat direction ('
                +str(getattr(driver,'retreat_refusal','reason unknown'))+')')
            break
        where,target,key=geometry
        distance=where.position.distance_to(target)
        # On a target switch the same Nova may have only seconds left.
        # If already outside melee reach, spend that time on healing.
        if distance>=spacing or (recovering and distance>=7. and bandage_slot(state) and valid(state)):
            break
        duration=retreat_duration(distance,spacing)
        backward_pulse(driver,sleep,duration,key)
        state=fresh(state,.12)
        if not same_rooted_target(state,owner,target_guid,entry,driver):
            return state
        after=driver.combat_position(state)
        separation=after.position.distance_to(target)
        moved=after.position.distance_to(where.position)
        speed=BACKPEDAL_SPEED if key=='backward' else STRAFE_SPEED
        limit=speed*duration+1.
        ground=hypot(after.position.x-where.position.x,after.position.y-where.position.y)
        if after.map_id!=where.map_id:
            log('Frost retreat stopped: position changed map')
            return state
        # A slope is not a clip. Backing up a hill gains height legitimately, so
        # reject only a climb larger than the ground covered, which is what a
        # teleport or a wall penetration actually looks like.
        if abs(after.position.z-where.position.z)>max(1.,ground):
            log(f'Frost retreat stopped: height change {after.position.z-where.position.z:+.1f}y '
                f'is more than the {ground:.1f}y travelled along the ground')
            return state
        if moved>limit:
            log(f'Frost retreat stopped: unexpected displacement {moved:.1f}y, expected <= {limit:.1f}y')
            return state
        if moved<.3 or separation<=distance+.25:
            failed.add(key)
            if successful and separation>=OUT_OF_REACH:
                break       # it cannot hit him from here: cast, the root is running
            log(f'Frost retreat {key}: movement or separation not confirmed; checking another direction')
            continue
        successful+=1
        log(f'Frost retreat: verified separation {distance:.1f}->{separation:.1f}y')
        if separation>=(7. if recovering else spacing) or successful>=(3 if spacing>KITE_SPACING and not recovering else 2):
            break
    if spacing>=BLIZZARD_SPACING and not recovering:
        from wotlkbuddy.combat.blizzard import try_blizzard
        return try_blizzard(state,driver,fresh,log)
    if recovering:
        state=recover_rooted(state,driver=driver,fresh=fresh,log=log,valid=valid,now=now,
                             stamp=('blink',now()) if clear_of_it else None)
    return state


def sheep_for_first_aid(state,*,driver,fresh,log,now=monotonic):
    """Control the sole verified attacker to create a safe healing window."""
    from wotlkbuddy.combat.crowd_control import control_action, control_rules, exact_hostile, while_it_lands
    if (not needs_first_aid(state) or bandage_slot(state) is None
            or state.player.dead or not state.player.in_combat
            or isinstance(getattr(driver,'linked_fight',None),LinkedFight)
            or not state.combat_target or state.combat_target.attacks_player is not True):
        return state
    awareness=getattr(driver,'awareness',None)
    locate=getattr(driver,'combat_position',None)
    if awareness is None or not callable(locate):
        return state
    stamp=now()
    previous=getattr(driver,'last_healing_sheep',None)
    if isinstance(previous,(int,float)) and stamp-previous<15:
        return state
    where=locate(state)
    state,enemies,unknown=awareness.survey(state,where,probe=False)
    nearby=[m for m in enemies if m.position.distance_to(where.position)<=30]
    if (len(nearby)!=1 or any(m.position.distance_to(where.position)<=30 for m in unknown)
            or not exact_hostile(state,nearby[0])):
        return state
    enemy=nearby[0]
    for rule in control_rules(state,driver):
        if control_action(state,enemy,rule,driver) is None:
            continue
        face=getattr(driver,'face_combat_target',None)
        if callable(face):
            state=face(state)
        driver.chat('/stopattack')
        state=fresh(state)
        action=control_action(state,enemy,rule,driver)
        if (action is None or not state.player.in_combat
                or state.combat_target.attacks_player is not True or bandage_slot(state) is None):
            return state
        driver.last_healing_sheep=stamp
        log(f'Polymorph recovery: controlling sole verified attacker at HP {state.player.health}/{state.player.max_health}')
        if getattr(action,'named_fallback',False):
            driver.chat('/cast Polymorph')
        else:
            driver.cast_action_spell(state,action.spell_id)
        for state in while_it_lands(state,fresh):
            if not exact_hostile(state,enemy) or state.player.dead:
                return state
            if rule.aura in state.target_auras:
                driver.linked_fight=LinkedFight(enemy,enemy,rule,monotonic()+rule.duration+2,
                                               primary_dead=True)
                state,_=recover_controlled(state,driver=driver,fresh=fresh,log=log)
                return state
        return state
    return state


def back_off_behind_control(state, *, driver, fresh, log, sleep=real_sleep,
                            now=monotonic, step_yards=4.):
    """Carry a controlled fight toward safer ground while the cage holds.

    A caged creature cannot follow, so a backward step costs nothing for the
    duration of the control window, and every yard moves the attacker still
    coming at us away from the enemies that keep joining the fight. The step is
    verified against the client's own position and refused when it would close
    on another hostile, cross an unclear path, or leave the pursuing attacker
    outside spell range.
    """
    fight = getattr(driver, 'linked_fight', None)
    locate = getattr(driver, 'combat_position', None)
    awareness = getattr(driver, 'awareness', None)
    clear = getattr(driver, 'direct_path_clear', None)
    t = state.combat_target
    if (not isinstance(fight, LinkedFight) or fight.primary_dead
            or fight.secondary is None or now() >= fight.expires
            or not state.player.in_combat or state.player.dead
            or state.player.target_guid in (None, fight.secondary.guid)
            or t is None or not t.attackable or t.dead
            or t.attacks_player is not True or t.fireball_in_range is not True
            or state.current_cast_remaining_ms or state.fireball_cast_remaining_ms
            or not callable(locate) or awareness is None or not callable(clear)):
        return state
    stamp = now()
    previous = getattr(driver, 'last_control_backoff', None)
    if isinstance(previous, (int, float)) and stamp - previous < 1.5:
        return state
    where = locate(state)
    origin = where.position
    if not isfinite(where.facing_rad):
        return state
    _, enemies, unknown = awareness.survey(state, where, probe=False)
    chosen = next((e for e in enemies if e.guid == state.player.target_guid), None)
    if chosen is None or not 8 <= origin.distance_to(chosen.position) <= 20:
        return state
    if abs(chosen.position.z - origin.z) > 2:
        return state
    fx, fy = cos(where.facing_rad), sin(where.facing_rad)
    dx, dy = chosen.position.x - origin.x, chosen.position.y - origin.y
    # Backing up is only safe from an attacker already in front of us; the
    # spell range guard above keeps the step inside what we can still hit.
    if dx * fx + dy * fy < .80 * hypot(dx, dy):
        return state
    dest = Vec3(origin.x - step_yards * fx, origin.y - step_yards * fy, origin.z)
    if not retreat_separates_group(state, driver, origin, dest, enemies, unknown):
        return state
    if any(e.guid != chosen.guid and abs(e.position.z - origin.z) <= 6
           and e.position.distance_to(dest) < 24
           and e.position.distance_to(dest) < e.position.distance_to(origin)
           for e in enemies):
        return state
    if not clear(origin, dest):
        return state
    driver.last_control_backoff = stamp
    before = origin.distance_to(chosen.position)
    backward_pulse(driver, sleep, .8)
    state = fresh(state, .12)
    actual = locate(state)
    after = actual.position.distance_to(chosen.position)
    if (actual.map_id == where.map_id and abs(actual.z - where.z) <= 1
            and .3 <= actual.position.distance_to(origin) <= 5 and after > before + .25):
        log(f'Control back-off: verified separation {before:.1f}->{after:.1f}y '
            'behind the cage')
    else:
        log('Control back-off: step not confirmed; holding the measured position')
    return state


def reactive_control_and_kite(state,*,driver,fresh,log,sleep=real_sleep):
    from wotlkbuddy.questing.defense import timed   # named in 'Cast pace' lines
    from wotlkbuddy.combat.crowd_control import others_on_him
    from wotlkbuddy.combat.counterspell import counter_heal
    state=counter_heal(state,driver=driver,fresh=fresh,log=log)[0]
    others=others_on_him(state,driver,log)
    # Two at his side: Frost Nova, away from them, and Blizzard on the lot.
    # A sheep holds one of them, and both spells would wake it.
    crowd=(bool(others) and knows_blizzard(state) and nova_ready(state,driver) is not None
           and two_at_his_side(state,driver,others))
    if others and not crowd:
        state=timed('area spells',area_burst)(state,driver=driver,fresh=fresh,log=log)
        if driver.area_cast:
            return state
    if crowd and len(others)>=2:
        state=haste_pair_opener(state,driver,fresh,log,f'{len(others)+1} attackers')
    elif len(others)>=2:
        state=cone_of_cold(state,driver=driver,fresh=fresh,log=log)     # Nova is not ready: slow them, then Blink
        state=timed('Blink check',blink_past)(state,driver=driver,fresh=fresh,log=log)
    if others and not crowd:
        # First the second attacker: Nova and the steps back skip this check
        # for as long as his target is frozen, and a caster shoots on.
        state=timed('sheep check',reactive_control)(state,driver=driver,fresh=fresh,log=log)
    before=getattr(driver,'last_frost_kite',None)
    state=timed('Frost Nova check',frost_kite)(state,driver=driver,fresh=fresh,log=log,sleep=sleep)
    if (getattr(driver,'last_frost_kite',None)!=before
            or 'Frost Nova' in state.target_auras):
        return state
    state=timed('sheep check',reactive_control)(state,driver=driver,fresh=fresh,log=log)
    if others:
        state=cone_of_cold(state,driver=driver,fresh=fresh,log=log)
    state=timed('Blink check',blink_past)(state,driver=driver,fresh=fresh,log=log)
    state=timed('Icy Veins check',haste_hard_fight)(state,driver=driver,fresh=fresh,log=log)
    state=timed('backing off',back_off_behind_control)(state,driver=driver,fresh=fresh,log=log,sleep=sleep)
    return timed('bandage check',sheep_for_first_aid)(state,driver=driver,fresh=fresh,log=log)


def healer_pair(enemies):
    """Mage doctrine: exactly one healer and one damage opponent."""
    from wotlkbuddy.combat.crowd_control import is_healer
    if len(enemies)!=2:
        return None
    healers=[enemy for enemy in enemies if is_healer(enemy)]
    if len(healers)!=1:
        return None
    healer=healers[0]
    damage=next(enemy for enemy in enemies if enemy.guid!=healer.guid)
    return damage,healer


def isolate_opening_pull(state,*,driver,fresh,log,guid,entry,sleep=real_sleep):
    """One measured backward step after an isolated melee opener lands."""
    locate=getattr(driver,'combat_position',None)
    awareness=getattr(driver,'awareness',None)
    clear=getattr(driver,'direct_path_clear',None)
    t=state.combat_target
    if (not state.player.in_combat or state.player.dead or state.player.target_guid!=guid
            or not t or t.entry_id!=entry or t.dead or not t.attackable
            or t.attacks_player is not True or state.current_cast_remaining_ms
            or state.fireball_cast_remaining_ms or not callable(locate)
            or awareness is None or not callable(clear)):
        return state
    where=locate(state)
    origin=where.position
    _,enemies,unknown=awareness.survey(state,where,probe=False)
    chosen=next((e for e in enemies if e.guid==guid and e.entry==entry),None)
    if chosen is None or holds_nova_for_casts(chosen.entry) or not isfinite(where.facing_rad):
        return state
    dx,dy=chosen.position.x-origin.x,chosen.position.y-origin.y
    fx,fy=cos(where.facing_rad),sin(where.facing_rad)
    if (not 7<=origin.distance_to(chosen.position)<=30
            or abs(chosen.position.z-origin.z)>2 or dx*fx+dy*fy<.80*hypot(dx,dy)):
        return state
    dest=Vec3(origin.x-4*fx,origin.y-4*fy,origin.z)
    if unknown or not retreat_separates_group(state,driver,origin,dest,enemies,unknown):
        return state
    # Do not move toward a different potential aggro source on our floor.
    if any(e.guid!=guid and abs(e.position.z-origin.z)<=6
           and e.position.distance_to(dest)<24
           and e.position.distance_to(dest)<e.position.distance_to(origin)
           for e in enemies):
        return state
    if not clear(origin,dest):
        return state
    backward_pulse(driver,sleep,.8)
    state=fresh(state,.12)
    actual=locate(state)
    if (actual.map_id==where.map_id and abs(actual.z-where.z)<=1
            and .3<=actual.position.distance_to(origin)<=5
            and actual.position.distance_to(chosen.position)>origin.distance_to(chosen.position)+.25):
        log('Isolated ranged pull: verified short retreat away from additional guards')
    else:
        log('Isolated ranged pull: retreat not confirmed; defending from measured position')
    return state

