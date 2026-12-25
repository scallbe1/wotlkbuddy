"""Class-independent emergency potion policy with one shared combat allowance."""
from time import monotonic

from wotlkbuddy.live.potion_telemetry import HEALTH_RANKS,MANA_RANKS

HEALING_POTIONS=frozenset(HEALTH_RANKS)
MANA_POTIONS=frozenset(MANA_RANKS)
HEALTH_THRESHOLD=.50
MANA_THRESHOLD=.20
MANA_HEALTH_FLOOR=.60
# A confirmed drink is limited by the client-reported stack cooldown. This
# floor covers telemetry that cannot report that cooldown, so one ambiguous
# frame cannot burn a stack, while a real 15-minute potion cooldown is enforced
# by the client rather than remembered here.
REPEAT_FLOOR_SECONDS=15.
# Below half health a potion is considered, but not spent on a fight that the
# measured damage race says is already won: live, two potions went at ~43%
# health on mobs one Fire Blast from dead. Below this floor it always drinks.
ALWAYS_DRINK_BELOW=.25
TRACE_SECONDS=10.
MIN_TRACE_SECONDS=3.
UNCONFIRMED_RETRY_SECONDS=120.


def safe_for_potion(state):
    player=state.player
    return (not getattr(state,'truncated',True) and not player.dead and player.in_combat
            and player.health>0 and not getattr(state,'merchant_open',False)
            and not getattr(state,'loot_open',False)
            and not getattr(state,'trainer_open',False)
            and not getattr(state,'spell_targeting',False)
            and not getattr(state,'current_cast_remaining_ms',0)
            and not getattr(state,'fireball_cast_remaining_ms',0))


def ready_healing_potion(state):
    """Compatibility with the legacy verified healing-slot observation."""
    supplies=getattr(state,'mage_supplies',None)
    player=state.player
    if (not safe_for_potion(state) or player.health>HEALTH_THRESHOLD*max(1,player.max_health)
            or not supplies):
        return None
    bag,slot,item,qty=(getattr(supplies,'potion_bag',-1),
        getattr(supplies,'potion_slot',0),getattr(supplies,'potion_item_id',0),
        getattr(supplies,'potion_quantity',0))
    if 0<=bag<=4 and 1<=slot<=36 and item in HEALING_POTIONS and qty>0:
        return bag,slot,item,qty
    return None


def potion_choice(state):
    if not safe_for_potion(state):
        return None
    obs=getattr(state,'potion_inventory',None)
    if obs is None:
        legacy=ready_healing_potion(state)
        return ('health',legacy) if legacy else None
    if not obs.bag_complete:
        return None
    player=state.player
    hp=player.health/max(1,player.max_health)
    resources=getattr(state,'resources',None)
    if hp<=HEALTH_THRESHOLD:
        kind,ranks='health',HEALTH_RANKS
    elif (hp>=MANA_HEALTH_FLOOR and obs.uses_mana and resources is not None
          and resources.max_mana>0 and resources.mana<=MANA_THRESHOLD*resources.max_mana):
        kind,ranks='mana',MANA_RANKS
    else:
        return None
    candidates=[s for s in obs.stacks if s.item in ranks and s.ready and s.quantity>0
                and s.level<=player.level and 0<=s.bag<=4 and 1<=s.slot<=36]
    if not candidates:
        return None
    best=max(candidates,key=lambda s:(ranks.index(s.item),s.quantity,-s.bag,-s.slot))
    return kind,(best.bag,best.slot,best.item,best.quantity)


def combat_memory(driver):
    # Normal and supervised recovery drivers share this owner-scoped record.
    memory=getattr(driver,'linked_combat_memory',None)
    if isinstance(memory,dict):
        return memory
    memory=getattr(driver,'potion_combat_memory',None)
    if not isinstance(memory,dict):
        memory={}
        driver.potion_combat_memory=memory
    return memory


def mark_potion_combat_end(state,driver):
    if not getattr(state,'truncated',True) and not state.player.in_combat:
        combat_memory(driver).pop('potion_attempt',None)


def winning_without_potion(state, memory, now):
    """True when the target dies before health falls to ALWAYS_DRINK_BELOW.

    Uses the last few seconds of this fight: health lost per second against
    damage dealt per second to the current target.
    """
    player=state.player
    target=getattr(state,'combat_target',None)
    guid=getattr(player,'target_guid',None)
    if target is None or not guid or getattr(target,'dead',False):
        return False
    trace=memory.setdefault('hp_trace',[])
    trace.append((now,player.health,guid,target.health))
    trace[:]=[s for s in trace if now-s[0]<=TRACE_SECONDS]
    same=[s for s in trace if s[2]==guid]
    if len(same)<2 or same[-1][0]-same[0][0]<MIN_TRACE_SECONDS:
        return False
    span=same[-1][0]-same[0][0]
    incoming=max(0.,(same[0][1]-same[-1][1])/span)
    outgoing=(same[0][3]-same[-1][3])/span
    if outgoing<=0:
        return False
    seconds_to_kill=target.health/outgoing
    floor=ALWAYS_DRINK_BELOW*max(1,player.max_health)
    return player.health-incoming*seconds_to_kill*1.25>floor


def emergency_heal(state, *, driver, fresh, log, now=monotonic):
    """Compatibility name: health first, mana only with healthy player.

    The client must report a ready slot. Only an ambiguous use is retried
    lazily; a confirmed use is limited by the client-reported stack cooldown.
    Legacy addons can still provide verified healing only.
    """
    if not state.player.in_combat:
        mark_potion_combat_end(state,driver)
        memory=combat_memory(driver)
        memory.pop('hp_trace',None); memory.pop('potion_saved_logged',None)
        return state
    selected=potion_choice(state)
    if selected is None:
        winning_without_potion(state,combat_memory(driver),now())  # keep the trace current
    memory=combat_memory(driver)
    owner=state.player.guid
    # A confirmed drink is governed by the client's own potion cooldown, which
    # reaches us as the per-stack `ready` flag inside potion_choice. Only an
    # unconfirmed drink is suppressed, so an ambiguous use cannot burn a second
    # potion while a genuinely available stack is being withheld.
    unconfirmed=memory.get('potion_attempt')==owner
    elapsed=now()-getattr(driver,'last_healing_potion_attempt',float('-inf'))
    if (not owner or selected is None or elapsed<REPEAT_FLOOR_SECONDS
            or (unconfirmed and elapsed<UNCONFIRMED_RETRY_SECONDS)):
        return state
    if selected[0]=='health' and winning_without_potion(state,memory,now()):
        if not memory.get('potion_saved_logged'):
            memory['potion_saved_logged']=True
            log('Health potion held: the measured damage race wins this fight above 25% health')
        return state
    if selected[0]=='health' and state.player.health>ALWAYS_DRINK_BELOW*max(1,state.player.max_health):
        from wotlkbuddy.combat.class_runtime import heals_without_potion
        if heals_without_potion(state,driver,log):
            if memory.get('bandage_first_logged')!=state.player.target_guid:
                memory['bandage_first_logged']=state.player.target_guid
                log('Health potion held: root it, back up and bandage first')
            return state
    confirmed=fresh(state,.10)
    if (confirmed.player.guid!=owner or potion_choice(confirmed)!=selected
            or driver.emergency_stop_requested() or not driver.wow_is_foreground()):
        return confirmed
    kind,(bag,slot,item,qty)=selected
    memory['potion_attempt']=owner
    driver.last_healing_potion_attempt=now()
    before=confirmed.player.health if kind=='health' else confirmed.resources.mana
    log(f'Emergency {kind} potion: using item {item} from bag {bag} slot {slot}; resource {before}')
    driver.chat(f'/use {bag} {slot}')
    observed=fresh(confirmed,.20)
    after=observed.player.health if kind=='health' else observed.resources.mana
    if after>before:
        memory.pop('potion_attempt',None)
        log(f'Emergency {kind} potion: observed resource {before}->{after}')
    else:
        log(f'Emergency {kind} potion: benefit not yet confirmed; no repeat until the client reports a ready stack')
    mark_potion_combat_end(observed,driver)
    return observed
