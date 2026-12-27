"""Bounded in-combat First Aid while the last attacker is confirmed controlled."""
from time import monotonic

from wotlkbuddy.questing.first_aid import BANDAGE_IDS

RECOVERY_HEALTH=.40
PROACTIVE_RECOVERY_HEALTH=.60
CHANNEL_SECONDS=8
CONTROL_MARGIN=3.
# The cage-expiry grace LinkedFight.expires already includes.
EXPIRY_GRACE=2.
# Bandages heal every second of the channel, so a part channel still heals.
# Start one whenever the cage has this long left; stop it a second before
# the cage breaks so the next cast is ready when the mob wakes.
MIN_CHANNEL_SECONDS=3.
STOP_BEFORE_BREAK=1.


def controlled_last(state,fight):
    from wotlkbuddy.combat.crowd_control import exact_hostile
    return bool(fight is not None and fight.primary_dead and not fight.remaining
                and state.player.in_combat and not state.player.dead
                and exact_hostile(state,fight.secondary)
                and fight.rule.aura in state.target_auras)


def recovery_note(fight,reason,log):
    """Report the actual decision once per transition, not every frame."""
    if getattr(fight,'last_recovery_note',None)!=reason:
        fight.last_recovery_note=reason
        log(f'Controlled recovery: {reason}')


def wait_without_damage(state,fight,driver,fresh,log,*,owner):
    """Nearby red names alone do not establish active incoming attacks."""
    for _ in range(2):
        observed=fresh(state,.5)
        if not recovery_valid(observed,fight,driver,owner):
            recovery_note(fight,'control or player identity changed',log)
            return observed,False
        if observed.player.health<state.player.health:
            recovery_note(fight,'incoming damage detected; reassess active attackers',log)
            return observed,False
        state=observed
    return state,True


def bandage_slot(state):
    supply=getattr(state,'mage_supplies',None)
    if (supply is None or getattr(state,'recently_bandaged',None) is not False
            or getattr(state,'current_cast_remaining_ms',0)
            or getattr(state,'fireball_cast_remaining_ms',0)
            or getattr(state,'spell_targeting',False)
            or getattr(state,'merchant_open',False) or getattr(state,'loot_open',False)
            or getattr(state,'trainer_open',False)):
        return None
    bag,slot,item,qty=(supply.bandage_bag,supply.bandage_slot,
                       supply.bandage_item_id,supply.bandage_quantity)
    if 0<=bag<=4 and 1<=slot<=36 and item in BANDAGE_IDS and qty>0:
        return bag,slot,item,qty
    return None



def recovery_needed(state):
    """Use a safe healing window before reaching critical health, if ready."""
    hp=getattr(state.player,'health',None)
    maximum=getattr(state.player,'max_health',None)
    if hp is None or not maximum:
        return False
    return (hp<RECOVERY_HEALTH*maximum or
            (hp<PROACTIVE_RECOVERY_HEALTH*maximum and bandage_slot(state) is not None))


def recovery_valid(state,fight,driver,owner):
    return (not state.truncated and state.player.guid==owner
            and not driver.emergency_stop_requested() and driver.wow_is_foreground()
            and controlled_last(state,fight))


def channel_window(fight,now):
    """Seconds of bandage channel that fit before the cage breaks."""
    return min(CHANNEL_SECONDS,fight.expires-now()-EXPIRY_GRACE-STOP_BEFORE_BREAK)


def observe_bandage(state,fight,driver,fresh,log,*,now,valid=None,max_ticks=16,
                    seconds=CHANNEL_SECONDS):
    """No attacks or target changes during the channel; inspect each fresh frame."""
    before=state
    previous=state
    deadline=now()+seconds
    valid=valid or (lambda s:recovery_valid(s,fight,driver,before.player.guid))
    for _ in range(max_ticks):
        state=fresh(previous,.5)
        if (not valid(state)
                or state.player.health<previous.player.health):
            log('Controlled recovery interrupted: aura, identity or health changed; health '
                f'{before.player.health}->{state.player.health}')
            # Do not stop a later unrelated cast, or send input on focus loss.
            if (not state.truncated and state.player.guid==before.player.guid
                    and not state.player.dead and driver.wow_is_foreground()
                    and not driver.emergency_stop_requested()):
                driver.chat('/stopcasting')
            return state
        previous=state
        if now()>=deadline or state.player.health>=state.player.max_health:
            break
    if (max_ticks<16 or seconds<CHANNEL_SECONDS) and valid(state):
        driver.chat('/stopcasting')
    log(f'Controlled First Aid: observed HP {before.player.health}->{state.player.health}')
    return state


def recover_controlled(state,*,driver,fresh,log,now=monotonic):
    """Return (state, handled). A held sheep never triggers a blind Tab loop."""
    fight=getattr(driver,'linked_fight',None)
    if (fight is None or not controlled_last(state,fight)
            or not recovery_needed(state)):
        return state,False
    owner=state.player.guid
    if not recovery_valid(state,fight,driver,owner):
        return state,False
    # A finished bandage is not a per-encounter allowance. bandage_slot()
    # already refuses while the Recently Bandaged aura is up, so a second
    # channel is permitted the moment the first one is genuinely over.
    # A part channel heals: never skip a bandage at low health just because
    # the cage will not last the full eight seconds.
    chosen=bandage_slot(state)
    if chosen is None or channel_window(fight,now)<MIN_CHANNEL_SECONDS:
        if getattr(state,'recently_bandaged',None) is None:
            reason='Recently Bandaged telemetry missing; update addon'
        elif getattr(state,'recently_bandaged',None) is True:
            reason='Recently Bandaged active'
        elif chosen is not None:
            reason='Polymorph about to break; too little time to bandage'
        else:
            reason='no eligible bandage slot or player is casting'
        recovery_note(fight,reason,log)
        # Preserve the sheep during a stable recovery window, but yield to
        # normal defensive acquisition if another enemy actually damages us.
        return wait_without_damage(state,fight,driver,fresh,log,owner=owner)
    driver.chat('/stopattack')
    confirmed,stable=wait_without_damage(state,fight,driver,fresh,log,owner=owner)
    if not stable:
        return confirmed,False
    seconds=channel_window(fight,now)
    if bandage_slot(confirmed)!=chosen or seconds<MIN_CHANNEL_SECONDS:
        recovery_note(fight,'bandage slot or control time changed before use',log)
        return confirmed,True
    recovery_note(fight,'health stable for one second; attempting First Aid despite nearby potential hostiles',log)
    bag,slot,item,_=chosen
    fight.bandage_attempted=True
    part='' if seconds>=CHANNEL_SECONDS else f' for {seconds:.0f}s before Polymorph breaks'
    log(f'Controlled First Aid: self-bandaging with item {item} at HP '
        f'{confirmed.player.health}/{confirmed.player.max_health}{part}')
    driver.chat(f'/use [target=player] {bag} {slot}')
    return observe_bandage(confirmed,fight,driver,fresh,log,now=now,seconds=seconds),True


def recover_rooted(state,*,driver,fresh,log,valid,now=monotonic,stamp=None):
    """Take a short First Aid window after verified root and separation.

    Nova is not an eight-second guaranteed channel. Cancel on damage or
    control loss. stamp names the opening when it was not a Frost Nova.
    """
    if not recovery_needed(state):
        return state
    chosen=bandage_slot(state)
    if chosen is None or not valid(state):
        return state
    stamp=stamp or getattr(driver,'last_frost_kite',None)
    if stamp is None or getattr(driver,'last_root_bandage',None)==stamp:
        return state
    driver.chat('/stopattack')
    confirmed=fresh(state,.35)
    hit=confirmed.player.health<state.player.health
    if hit or not valid(confirmed) or bandage_slot(confirmed)!=chosen:
        log('Rooted First Aid: not now ('+(f'hit again, health {state.player.health}->{confirmed.player.health}' if hit
            else 'the bandage is not ready' if bandage_slot(confirmed)!=chosen
            else 'the enemy came loose or another one is near')+'); continuing defense')
        return confirmed
    driver.last_root_bandage=stamp
    bag,slot,item,_=chosen
    log(f'Rooted First Aid: self-bandaging with item {item} at HP '
        f'{confirmed.player.health}/{confirmed.player.max_health}')
    driver.chat(f'/use [target=player] {bag} {slot}')
    return observe_bandage(confirmed,None,driver,fresh,log,now=now,valid=valid,max_ticks=15)


def waits_for_first_aid(state):
    """Before a pull: only when he would go in without anything to heal with.

    Live 20261227-013107: five waits of 25-43 seconds, some of them at full
    health with healing potions in the bags. The operator: no idle time.
    """
    from wotlkbuddy.questing.fight_verdict import healing_potions
    if getattr(state,'recently_bandaged',None) is not True or state.player.in_combat:
        return False
    return state.player.health<.9*state.player.max_health or not healing_potions(state)


def wait_first_aid_ready(state,*,fresh,log,driver=None):
    """Use the live Recently Bandaged aura, not a guessed elapsed timer.

    Only hold out of combat, and only before a pull: never while a quest
    corpse waits to be looted or while walking back to rest (live
    20261219-051805: he stood 25s beside Captain Dargol's unlooted corpse).
    fresh's existing identity/focus guards remain active. An incoming
    attacker immediately takes precedence.
    """
    if state.player.in_combat or getattr(state,'recently_bandaged',None) is not True:
        return state
    if driver is not None:
        from wotlkbuddy.questing.encounter_loot import quest_loot_pending
        if quest_loot_pending(driver):
            log('First Aid cooldown: not waiting; a quest corpse is still to be looted')
            return state
        if (getattr(driver,'_withdrawing_to_rest',False)
                or getattr(driver,'hunt_travel_kind',None)=='retreat'):
            return state
    log('First Aid cooldown: holding current position until Recently Bandaged expires')
    for _ in range(65):
        state=fresh(state,1.)
        if state.player.in_combat or state.player.dead:
            return state
        if getattr(state,'recently_bandaged',None) is False:
            log('First Aid ready; resuming current objective')
            return state
    from wotlkbuddy.live.control import SupplyInterrupted
    raise SupplyInterrupted('Recently Bandaged still active or telemetry unavailable; holding before next pull')

