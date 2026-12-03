"""Bounded in-combat First Aid while the last attacker is confirmed controlled."""
from time import monotonic

from wotlkbuddy.horde.first_aid import BANDAGE_IDS

RECOVERY_HEALTH=.35
CHANNEL_SECONDS=8
CONTROL_MARGIN=3.


def controlled_last(state,fight):
    from wotlkbuddy.combat.crowd_control import exact_hostile
    return bool(fight is not None and fight.primary_dead and not fight.remaining
                and state.player.in_combat and not state.player.dead
                and exact_hostile(state,fight.secondary)
                and fight.rule.aura in state.target_auras)


def isolated(state,fight,driver):
    """Read-only census: other nearby living hostiles or unknowns veto rest."""
    locate=getattr(driver,'combat_position',None)
    survey=getattr(getattr(driver,'awareness',None),'survey',None)
    if not callable(locate) or not callable(survey):
        return False
    origin=locate(state)
    observed,enemies,unknown=survey(state,origin,probe=False)
    if observed.sequence!=state.sequence or not controlled_last(observed,fight):
        return False
    if not any(e.guid==fight.secondary.guid and e.health>0 for e in enemies):
        return False
    return not any(e.guid!=fight.secondary.guid and e.health>0
                   and e.position.distance_to(origin.position)<=30 for e in enemies) and not any(
                       m.position.distance_to(origin.position)<=30
                       and (m.health is None or m.health>0) for m in unknown)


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


def recovery_valid(state,fight,driver,owner):
    return (not state.truncated and state.player.guid==owner
            and not driver.emergency_stop_requested() and driver.wow_is_foreground()
            and controlled_last(state,fight))


def observe_bandage(state,fight,driver,fresh,log,*,now):
    """No attacks or target changes during the channel; inspect each fresh frame."""
    before=state
    previous=state
    deadline=now()+CHANNEL_SECONDS
    for _ in range(16):
        state=fresh(previous,.5)
        if (not recovery_valid(state,fight,driver,before.player.guid)
                or state.player.health<previous.player.health
                or not isolated(state,fight,driver)):
            log('Controlled recovery interrupted: aura, health or nearby threat changed')
            # Do not stop a later unrelated cast, or send input on focus loss.
            if (not state.truncated and state.player.guid==before.player.guid
                    and not state.player.dead and driver.wow_is_foreground()
                    and not driver.emergency_stop_requested()):
                driver.chat('/stopcasting')
            return state
        previous=state
        if now()>=deadline or state.player.health>=state.player.max_health:
            break
    log(f'Controlled First Aid: observed HP {before.player.health}->{state.player.health}')
    return state


def recover_controlled(state,*,driver,fresh,log,now=monotonic):
    """Return (state, handled). A held sheep never triggers a blind Tab loop."""
    fight=getattr(driver,'linked_fight',None)
    if (fight is None or not controlled_last(state,fight)
            or state.player.health>=RECOVERY_HEALTH*max(1,state.player.max_health)):
        return state,False
    if not recovery_valid(state,fight,driver,state.player.guid) or not isolated(state,fight,driver):
        return state,False
    # Existing expires includes a 2-second control-expiry grace; subtract
    # that plus margin before starting a full channel.
    chosen=bandage_slot(state)
    if (chosen is None or getattr(fight,'bandage_attempted',False)
            or fight.expires-now()<CHANNEL_SECONDS+CONTROL_MARGIN+2):
        # No food/water in combat. Preserve control, let mana regenerate,
        # and observe until combat clears or the aura actually expires.
        return fresh(state,.75),True
    owner=state.player.guid
    driver.chat('/stopattack')
    confirmed=fresh(state,.25)
    if (not recovery_valid(confirmed,fight,driver,owner)
            or confirmed.player.health<state.player.health
            or bandage_slot(confirmed)!=chosen
            or not isolated(confirmed,fight,driver)
            or fight.expires-now()<CHANNEL_SECONDS+CONTROL_MARGIN+2):
        return confirmed,True
    bag,slot,item,_=chosen
    fight.bandage_attempted=True
    log(f'Controlled First Aid: self-bandaging with item {item} at HP '
        f'{confirmed.player.health}/{confirmed.player.max_health}')
    driver.chat(f'/use [target=player] {bag} {slot}')
    return observe_bandage(confirmed,fight,driver,fresh,log,now=now),True
