"""Verified, class-extensible control of a two-enemy encounter.

The damage rotation never selects a control spell. The caller authorizes a
specific pair from a live census; control must be observed on its exact GUID.
"""
from dataclasses import dataclass
from types import SimpleNamespace
from time import monotonic, sleep

from wotlkbuddy.combat.find_attacker import let_go
from wotlkbuddy.combat import mob_roles
from wotlkbuddy.combat.tactics import (CONTROL_RULES, ControlRule,  # noqa: F401 - re-exported
                                        control_rules, declared_intents)
def recovery_needed(state):
    from wotlkbuddy.combat.controlled_recovery import recovery_needed as needed
    return needed(state)





@dataclass
class LinkedFight:
    primary: object
    secondary: object
    rule: ControlRule
    expires: float
    primary_dead: bool = False
    prior_kills: frozenset = frozenset()
    remaining: tuple = ()
    rest_attempted: bool = False
    bandage_attempted: bool = False
    opening_aggro: bool = False
    primary_seen: float | None = None


# Roles come from mob_roles.tsv, compiled from the realm by
# tools/build_mob_roles.py: which creature casts a heal, which casts a
# hostile spell, and how far each one detects.


SHEEPABLE=frozenset(kind for r in CONTROL_RULES['MAGE'] if r.spell=='Polymorph' for kind in r.creature_types)


def is_healer(enemy):
    return mob_roles.is_healer(enemy.entry)


def is_caster(enemy):
    """True for healers and ranged casters: any mob that interrupts a
    fight's rhythm by healing or casting."""
    return mob_roles.is_caster(enemy.entry)


def casts_at_range(enemy):
    """Worth sheeping or killing first for its spells (not a melee mob with a curse)."""
    return mob_roles.casts_at_range(enemy.entry)


def sheep_pair(player, enemies):
    """(the one to sheep, the one to kill first) when these two, both below his level, are the whole fight.

    The operator 20261227: without a strong potion he may take two at once, but only
    rested and with one of them sheeped first. First done for a Dalaran Conjuror and its
    Voidwalker (live 20261223-215429). A healer goes to sleep before a caster, a caster
    before a fighter, and of two fighters the one with more health.
    """
    if len(enemies)!=2 or any(type(getattr(e,'level',None)) is not int or not 0<e.level<player.level
                              or getattr(e,'classification','') not in ('normal','unknown') for e in enemies):
        return None
    ranged=[e for e in enemies if casts_at_range(e)] or list(enemies)
    if len(ranged)==2:
        able=[e for e in ranged if mob_roles.creature_type(e.entry) in SHEEPABLE]
        if casts_at_range(ranged[0]) and len(able)<2:
            return None         # controlled_pack_order may pick the one that cannot be
        ranged=able
    if not ranged or mob_roles.creature_type(ranged[0].entry) not in SHEEPABLE:
        return None
    asleep=max(ranged,key=lambda e:(is_healer(e),getattr(e,'health',0) or 0,e.guid))
    return asleep,next(e for e in enemies if e is not asleep)


def polymorph_ready(state):
    return any(a.name=='Polymorph' and a.cooldown_ms==0 for a in getattr(state,'action_spells',()))


def healer_order(enemies, chosen):
    """Control one healer (preferred) or caster; kill order is any second
    healer, remaining casters, then melee."""
    control=sorted((e for e in enemies if casts_at_range(e)),
                   key=lambda e:(not is_healer(e),e.guid==chosen.guid,e.guid))
    if not control or len(enemies) not in (2,3):
        return None
    escort=control[0]
    active=sorted((e for e in enemies if e.guid!=escort.guid),
                  key=lambda e:(not is_healer(e),not casts_at_range(e),
                                e.guid!=chosen.guid,e.guid))
    return active[0],escort,tuple(active[1:])


def controlled_pack_order(enemies,chosen,quest_entries=()):
    """Prefer healer/caster control; otherwise split a genuine melee trio."""
    ordered=healer_order(enemies,chosen)
    if ordered is not None:
        return ordered
    if len(enemies)!=3:
        return None
    # Operator rule for a melee trio around a quest target (Captain Melrache
    # and two Scarlet Bodyguards): sheep a bodyguard, Nova the other two when
    # they arrive, kill the quest target first, then the rest. Caging the
    # target itself only delayed the kill that is the whole point of the pull.
    control=max(enemies,key=lambda e:(e.entry not in quest_entries and e.guid!=chosen.guid,
                                    e.health,e.level or 0,e.guid))
    active=sorted((e for e in enemies if e.guid!=control.guid),
                  key=lambda e:(e.entry not in quest_entries,e.guid!=chosen.guid,
                                e.health,e.level or 0,e.guid))
    return active[0],control,tuple(active[1:])


def controlled_damage_target(state,driver,plan,original_guid):
    """Only accept an intentional retarget backed by a confirmed control plan."""
    fight=getattr(driver,'linked_fight',None)
    if (not isinstance(fight,LinkedFight) or fight.primary_dead or
            fight.primary is None or fight.secondary is None or
            monotonic()>=fight.expires or plan is None or not plan.allowed or
            plan.reason!='verified crowd-controlled escort'):
        return None
    guids={enemy.guid for enemy in plan.enemies}
    if (original_guid not in guids or fight.primary.guid not in guids or
            fight.secondary.guid not in guids or not exact_hostile(state,fight.primary)):
        return None
    return fight.primary


def exact_hostile(state, enemy):
    t=state.combat_target
    return bool(state.player.target_guid==enemy.guid and t and
                t.entry_id==enemy.entry and t.attackable and not t.dead and
                t.health>0 and t.reaction is not None and 1<=t.reaction<=3)


def control_candidate(state,enemy,rules):
    """Skip known immune creature types before touching the current target."""
    kind=getattr(enemy,'creature_type','') or mob_roles.creature_type(enemy.entry)
    target=state.combat_target
    if target is not None and target.entry_id==enemy.entry:
        kind=getattr(target,'creature_type','') or kind
    return not kind or any(kind in rule.creature_types for rule in rules)


def control_worthy(target):
    """A polymorphed creature regenerates its health, so caging a wounded
    enemy hands back the damage just dealt and restarts the fight. Only a
    target observed at full health may be controlled; an unreadable health
    pair fails closed, because a wasted sheep costs more than one more cast.
    """
    try:
        health = int(getattr(target, 'health', 0) or 0)
        maximum = int(getattr(target, 'max_health', 0) or 0)
    except (TypeError, ValueError):
        return False
    # A healer is caged to stop the heals, not to bank damage: whatever it
    # regains is cheaper than every heal it would cast on the others. Live
    # 20261218-183533: a wounded Scarlet Friar could not be sheeped and kept
    # healing the Neophyte until Arlan died.
    entry = getattr(target, 'entry_id', None) or getattr(target, 'entry', None)
    if maximum > 0 and health > 0 and isinstance(entry, int) and mob_roles.is_healer(entry):
        return health >= HEALER_MIN_HEALTH * maximum or mob_roles.heals_itself(entry)
    # A scratch is not banked damage. Live 20261220-122215: every add was
    # first hit by the emergency Frost Nova (about 20 of 273), and from then
    # on 'not castable' each time: not one Polymorph went off in 45 minutes
    # while two Moonrage melee hit him.
    return maximum > 0 and health >= CONTROL_MIN_HEALTH * maximum


CONTROL_MIN_HEALTH = .75
HEALER_MIN_HEALTH = .75      # one that heals others with a ward only; one with a healing spell is caged at any health


def control_action(state, enemy, rule, driver=None):
    if (not exact_hostile(state,enemy) or
            getattr(state.combat_target,'creature_type','') not in rule.creature_types or
            state.combat_target.classification!='normal' or
            state.combat_target.level is None or
            not 0<state.combat_target.level or
            not control_worthy(state.combat_target) or
            getattr(state,'current_cast_remaining_ms',0) or
            rule.aura in state.target_auras):
        return None
    bound=[a for a in state.action_spells if a.name==rule.spell]
    if bound:
        return next((a for a in bound if a.usable and a.in_range is True and a.cooldown_ms==0),None)
    # Only a positively resolved spellbook ID can authorize a named fallback.
    # This is not a generic chat-casting fallback for unknown damage spells.
    spell_id=getattr(driver,'verified_polymorph_id',None)
    measure=getattr(driver,'control_range',None)
    if rule.spell!='Polymorph' or type(spell_id) is not int or spell_id<=0 or not callable(measure):
        return None
    try:
        if not 0<measure(state)<=25 or state.resources.mana<60:
            return None
    except (OSError,RuntimeError,ValueError):
        return None
    return SimpleNamespace(spell_id=spell_id,named_fallback=True)


def control_rejection(state,enemy,rules,driver):
    """Expose which live observation prevented an opening sheep."""
    if not exact_hostile(state,enemy):
        return f'exact escort GUID not acquired (selected {state.player.target_guid or "none"})'
    t=state.combat_target
    if not any(getattr(t,'creature_type','') in r.creature_types for r in rules):
        return f'creature type {getattr(t,"creature_type","unknown") or "unknown"} not eligible'
    if t.classification!='normal' or t.level is None or not 0<t.level:
        return f'escort level/classification {t.level}/{t.classification}'
    if not control_worthy(t):
        return f'escort at {t.health}/{t.max_health} health; damage it instead of re-sheeping'
    if getattr(state,'current_cast_remaining_ms',0):
        return 'another spell is casting'
    if any(r.aura in state.target_auras for r in rules):
        return 'escort already controlled'
    bound=[a for a in state.action_spells if any(a.name==r.spell for r in rules)]
    if bound:
        return f'bound action readiness {[(a.name,a.usable,a.in_range,a.cooldown_ms) for a in bound]}'
    measure=getattr(driver,'control_range',None)
    if callable(measure):
        try:
            return f'learned fallback distance {measure(state):.1f}y (limit 25y); mana {state.resources.mana} (minimum 60)'
        except (OSError,RuntimeError,ValueError):
            return 'live escort distance unavailable'
    return 'no verified fallback range or bound action'


def select_exact(state, enemy, *, driver, fresh, max_tabs=4):
    """Bounded selection; never use name or Tab as authorization to cast."""
    if state.player.target_guid==enemy.guid:
        return state
    select=getattr(driver,'target_objective_name',None)
    awareness=getattr(driver,'awareness',None)
    names=getattr(awareness,'names',{})
    name=enemy.name or names.get(enemy.entry,'')
    if name and callable(select) and select(name):
        state=fresh(state)
        if state.player.target_guid==enemy.guid:
            return state
    for _ in range(max_tabs):
        driver.chat('/targetenemy')
        state=fresh(state)
        if state.player.target_guid==enemy.guid:
            break
        if state.player.dead:
            break
    return state


def back_to(state,enemy,*,driver,fresh):
    """The enemy he was hurting, after a look at another one.

    Names cannot tell two Watchmen apart. Live 20261225-174857 he came out of
    a sheep still on the fresh one and left a Rogue at a third of its health.
    """
    if state.player.target_guid!=enemy.guid and state.player.in_combat:
        driver.chat('/targetlasttarget')
        state=fresh(state)
    return select_exact(state,enemy,driver=driver,fresh=fresh,max_tabs=3)


def while_it_lands(state,fresh):
    """Frames until a sheep has had its time: as long as the cast bar runs, and a moment after.

    Twenty frames were counted instead. A hit on him pushes the cast back past
    that, so live 20261225 none of five was seen to land; he took each for a
    miss and hit the sheep.
    """
    waited,cast=0,False
    for _ in range(120):
        state=fresh(state,.12)
        yield state
        if getattr(state,'current_cast_remaining_ms',0):
            waited,cast=0,True
        else:
            waited+=1
        if waited>=(10 if cast else 20) or state.player.dead:
            return


def verified_uncontrolled_pair(state,plan,chosen,escort,escort_snapshot):
    """Resolve unknown escort classification without relaxing the combat budget."""
    from wotlkbuddy.questing.encounter import Enemy, PullPlan
    if (not plan.allowed or len(plan.enemies)!=2 or escort.classification!='unknown'
            or not exact_hostile(escort_snapshot,escort) or not exact_hostile(state,chosen)
            or state.player.dead or state.player.in_combat
            or getattr(state,'current_cast_remaining_ms',0) or state.resources is None):
        return None
    primary=state.combat_target
    secondary=escort_snapshot.combat_target
    if (any(t.classification!='normal' or t.level is None or
            not 0<t.level<=state.player.level-1 for t in (primary,secondary))
            or state.player.health<.95*state.player.max_health
            or state.resources.mana<.90*state.resources.max_mana
            or primary.health+secondary.health>2.5*state.player.max_health):
        return None
    verified=tuple(Enemy(e.guid,e.entry,e.name,e.position,t.level,t.classification,t.health)
                   for e,t in ((chosen,primary),(escort,secondary)))
    return PullPlan(True,verified,'verified normal weaker pair; high resources')


MELEE_ADD_YARDS = 8.  # a melee enemy this close during a fight is fighting him
LINK_YARDS = 12.  # a guard farther than this from the objective is not his escort


def linked_pack(chosen, enemies):
    """The objective and the enemies standing with it, not the whole camp.

    Live 20261217-232720: every guard on the operator's corridor was dead, and
    Captain Vachon with the Friar beside him stood 26.7 yards away, but the
    pack judged included the Scarlets on the far side of the tower ring.
    """
    from wotlkbuddy.navigation.assist import helps
    return tuple(e for e in enemies
                 if e.guid == chosen.guid or helps(e.entry, chosen.entry) and e.position.distance_to(chosen.position) <= LINK_YARDS)


def named_objective(driver, chosen, quest_entries):
    named = getattr(driver, 'named_objective', None)
    return (chosen.entry in quest_entries and isinstance(named, tuple) and len(named) == 2
            and named[0] == chosen.entry)


def prepare_healer_pull(state,plan,chosen,*,driver,awareness,quest_entries,log):
    """Healer pack: verified control first; a required pair he can bear opens anyway."""
    if named_objective(driver,chosen,quest_entries):
        # Judge and sheep the named creature's own escort, not the whole camp:
        # unseen guards across the ring (no level read yet) refused the pull
        # before any Polymorph was tried (live 20261217-232720).
        from wotlkbuddy.questing.encounter import PullPlan
        plan=PullPlan(plan.allowed,linked_pack(chosen,plan.enemies),plan.reason)
    state,result=controlled_healer_pull(state,plan,chosen,driver=driver,awareness=awareness,
                                        quest_entries=quest_entries,log=log)
    if result is None or result.allowed or state.player.in_combat or state.player.dead:
        return state,result
    from wotlkbuddy.questing.encounter import PullPlan, repeated_pack_refusal
    pack=linked_pack(chosen,plan.enemies)
    linked=PullPlan(False,pack,plan.reason)
    names=', '.join(f'{e.name or e.entry} (level {e.level})' for e in pack)
    if not (required_pair_bearable(state,linked,chosen,driver,quest_entries)
            or required_trio_bearable(state,linked,chosen,driver,quest_entries)):
        log(f'Healer pack at {chosen.name or chosen.entry}: {names} (of {len(plan.enemies)} seen) '
            'is not a fight he can take without control here; not opening')
        return state,result
    # A named creature he has walked up to is not left for a second visit:
    # the first refusal is remembered as a rejected encounter and the next
    # approach is deferred on sight, so 'twice' never comes.
    if (not named_objective(driver,chosen,quest_entries) and chosen.entry not in quest_entries
            and not repeated_pack_refusal(driver,pack)):
        return state,result
    # Live 20261217-212543 (second run): Captain Vachon and the Friar beside
    # him in clear sight at 28 yards, full health and mana, and the pull was
    # refused for the rest of the run because the sheep could never be set up
    # first (the Friar's GUID would not select, or the wall hid her). Once in
    # combat she comes to him, and reactive control sheeps her then.
    log(f'Opening on {chosen.name or chosen.entry} with reactive control: {names}; '
        f'{len(plan.enemies)-len(pack)} farther guards are not part of this pull')
    # The failed Polymorph left the escort selected, and the engagement then
    # saw 'target moved' and started over, seven times in a minute (live
    # 20261217-234833: 'Target not in line of sight' on the Friar each time).
    # Select the objective again so the attack -- and its step-to-a-firing-
    # spot recovery when the wall blocks the shot -- runs on him.
    if awareness is not None and state.player.target_guid!=chosen.guid:
        state=select_exact(state,chosen,driver=driver,fresh=awareness._fresh,max_tabs=4)
        if state.player.in_combat:
            return state,None
    return state,PullPlan(True,pack,'required pack; reactive control')


def required_pair_bearable(state,plan,chosen,driver,quest_entries):
    """One or two normal enemies for a required objective, whose health he can outlast."""
    player,resources=state.player,state.resources
    required=(chosen.entry in quest_entries or
              isinstance(getattr(driver,'entrance_approach_guid',None),str))
    return bool(required and 1<=len(plan.enemies)<=2 and resources is not None
        and player.health>=.95*player.max_health and resources.mana>=.90*resources.max_mana
        and all(e.classification in ('normal','unknown') and e.level is not None
                and 0<e.level and e.health>0 for e in plan.enemies)
        and sum(e.health for e in plan.enemies)<=2.5*player.max_health)


def required_trio_bearable(state,plan,chosen,driver,quest_entries):
    """The quest target and two weaker guards, with a Polymorph to cage one.

    Live 20261218-202500: the camp was cleared, then Captain Melrache and his
    two level-8 Scarlet Bodyguards were refused as 'three-enemy pack requires
    verified control' because the opening sheep had no line of sight, and the
    quest was parked. Opening on Melrache lets the bodyguards come to him;
    reactive control sheeps one as it arrives and Frost Nova holds the other.
    """
    from wotlkbuddy.questing.encounter import gray_to
    player,resources=state.player,state.resources
    escorts=[e for e in plan.enemies if e.guid!=chosen.guid]
    rules=control_rules(state,driver)
    polymorph=bool(rules) and (any(a.name==r.spell for a in state.action_spells for r in rules)
                               or type(getattr(driver,'verified_polymorph_id',None)) is int)
    return bool(chosen.entry in quest_entries and len(plan.enemies)==3 and polymorph
        and resources is not None and player.health>=.95*player.max_health
        and resources.mana>=.90*resources.max_mana
        and not any(is_healer(e) for e in escorts)
        and all(e.classification in ('normal','unknown') and e.level is not None
                and 0<e.level and e.health>0 for e in plan.enemies)
        and all(gray_to(player,e) or e.level<=player.level-3 for e in escorts)
        and sum(e.health for e in plan.enemies)<=3.0*player.max_health)


def control_gate_reason(state,plan,ordered,required,awareness):
    """Why the sheep-first pull was not even tried, in words for the log."""
    player,resources=state.player,state.resources
    if not ordered:
        return 'no healer or escort to control in this pack'
    if not required:
        return 'not a required objective or corridor guard'
    if awareness is None or resources is None or player.dead or player.in_combat:
        return 'no live observation'
    if player.health<.95*player.max_health or resources.mana<.90*resources.max_mana:
        return f'health {player.health}/{player.max_health}, mana {resources.mana}/{resources.max_mana} below 95%/90%'
    odd=[f'{e.name or e.entry} (level {e.level}, {e.classification})' for e in plan.enemies
         if e.classification not in ('normal','unknown') or e.level is None
         or not 0<e.level or e.health<=0]
    return f'{len(plan.enemies)} in the pack, not all ordinary and at most a level above him: {", ".join(odd)}'


def controlled_healer_pull(state,plan,chosen,*,driver,awareness,quest_entries,log):
    """Only authorize a healer pack with verified control and bounded active damage."""
    from dataclasses import replace
    from wotlkbuddy.questing.encounter import PullPlan
    denied=PullPlan(False,plan.enemies,'healer pack requires verified control' if any(casts_at_range(e) for e in plan.enemies) else 'three-enemy pack requires verified control')
    from wotlkbuddy.combat.class_runtime import combat_tactics
    tactics=combat_tactics(state)
    from wotlkbuddy.questing.fight_verdict import relies_on_sheep
    pair=tactics.healer_pair(plan.enemies) if tactics is not None else None
    ordered=(*pair,()) if pair else controlled_pack_order(plan.enemies,chosen,quest_entries)
    player,resources=state.player,state.resources
    required=(chosen.entry in quest_entries or
              getattr(driver,'assessing_travel_corridor',False) is True or
              isinstance(getattr(driver,'entrance_approach_guid',None),str) or
              sheep_pair(player,plan.enemies) is not None or relies_on_sheep(player,plan.enemies))
    if (not ordered or not required or player.dead or player.in_combat
            or resources is None or awareness is None or player.health<.95*player.max_health
            or resources.mana<.90*resources.max_mana
            or any(e.classification not in ('normal','unknown') or e.level is None
                   or not 0<e.level or e.health<=0 for e in plan.enemies)):
        log('Healer pull not set up: '+control_gate_reason(state,plan,ordered,required,awareness))
        return state,denied
    rules=control_rules(state,driver)
    if not rules:
        return state,denied
    fresh=awareness._fresh
    verified=[]
    for enemy in plan.enemies:
        if enemy.classification=='unknown' and enemy.entry!=mob_roles.VOIDWALKER:
            state=select_exact(state,enemy,driver=driver,fresh=fresh,max_tabs=4)
            if state.player.in_combat:
                return state,None
            if state.player.dead or not exact_hostile(state,enemy):
                log(f'Healer pull: exact pack member not verified: {enemy.guid}')
                return state,denied
            t=state.combat_target
            if t.classification!='normal' or t.level is None or not 0<t.level:
                return state,denied
            enemy=replace(enemy,classification=t.classification,level=t.level,health=t.health)
        verified.append(enemy)
    pair=tactics.healer_pair(verified) if tactics is not None else None
    primary,escort,remaining=(*pair,()) if pair else controlled_pack_order(verified,chosen,quest_entries)
    if sum(e.health for e in (primary,*remaining))>2.5*player.max_health:
        return state,denied
    state=select_exact(state,escort,driver=driver,fresh=fresh,max_tabs=4)
    if state.player.in_combat:
        return state,None
    if state.player.dead or state.player.health<.95*state.player.max_health or state.resources.mana<.90*state.resources.max_mana:
        return state,denied
    for rule in rules:
        state=step_into_range(state,escort,rule,driver,fresh,log)
        if state.player.in_combat:
            return state,None
        if control_action(state,escort,rule,driver) is not None:
            if pair:
                log('Mage healer-pair tactic: Polymorph healer, Frostbolt DPS, Nova when close, one backstep, Fireball/Fire Blast, recover, finish healer')
            log(f'Controlled pack: sheep {escort.entry} {escort.guid}; kill {primary.entry} {primary.guid} first; remaining {[e.guid for e in remaining]}')
            verified_plan=PullPlan(plan.allowed,tuple(verified),plan.reason)
            return cast_control(state,primary,escort,rule,verified_plan,denied,
                                driver=driver,fresh=fresh,log=log,remaining=remaining)
    log('Healer pull deferred: '+control_rejection(state,escort,rules,driver))
    return state,denied


def prepare_linked_pull(state, plan, chosen, *, driver, awareness, quest_entries, log):
    """Attempt control on a required objective or verified travel-corridor pair."""
    from wotlkbuddy.questing.encounter import PullPlan
    if any(casts_at_range(e) for e in plan.enemies) or len(plan.enemies)==3:
        return prepare_healer_pull(state,plan,chosen,driver=driver,awareness=awareness,
                                   quest_entries=quest_entries,log=log)
    denied=PullPlan(False,plan.enemies,'prefer isolated enemy; nearby linked group')
    on_entrance=isinstance(getattr(driver,'entrance_approach_guid',None),str)
    on_corridor=getattr(driver,'assessing_travel_corridor',False) is True
    required=chosen.entry in quest_entries
    asleep=(sheep_pair(state.player,plan.enemies) or (None,))[0]
    if (len(plan.enemies)!=2 or not (required or on_entrance or on_corridor or asleep)
            or state.player.in_combat or state.resources is None):
        log(f'Linked pull deferred: {len(plan.enemies)} linked enemies; required entries {quest_entries}; primary {chosen.entry}')
        return state,denied
    rules=control_rules(state,driver)
    ready_names={a.name for a in state.action_spells}
    if not rules or not (any(r.spell in ready_names for r in rules) or type(getattr(driver,'verified_polymorph_id',None)) is int):
        log(f'Linked pull deferred: no supported bound control spell; observed actions {sorted(ready_names)}')
        return state,denied
    if (state.player.health<.95*state.player.max_health or
            state.resources.mana<.85*state.resources.max_mana or
            any(e.level is None or not 0<e.level<=state.player.level+2 or
                e.classification in ('elite','worldboss')
                for e in plan.enemies) or chosen.classification!='normal'):
        log(f'Linked pull deferred: HP {state.player.health}/{state.player.max_health}, mana {state.resources.mana}/{state.resources.max_mana}; enemies {[(e.entry,e.level,e.classification) for e in plan.enemies]}')
        return state,denied
    escort=asleep or next(e for e in plan.enemies if e.guid!=chosen.guid)
    chosen=next(e for e in plan.enemies if e.guid!=escort.guid)
    if not control_candidate(state,escort,rules):
        return state,plan if plan.allowed else denied
    log(f'Linked pull: evaluating {escort.name or escort.entry} {escort.guid} for control before damage; primary {chosen.entry}; corridor={on_corridor}')
    fresh=awareness._fresh
    state=select_exact(state,escort,driver=driver,fresh=fresh)
    if state.player.in_combat:
        return state,None
    for rule in rules:
        state=step_into_range(state,escort,rule,driver,fresh,log)
        if state.player.in_combat:
            return state,None
        action=control_action(state,escort,rule,driver)
        if action is None:
            continue
        return cast_control(state,chosen,escort,rule,plan,denied,
                            driver=driver,fresh=fresh,log=log)
    log('Linked pull: escort not verified as eligible for ready crowd control: '+control_rejection(state,escort,rules,driver))
    escort_snapshot=state
    state=select_exact(state,chosen,driver=driver,fresh=fresh,max_tabs=3)
    verified=verified_uncontrolled_pair(state,plan,chosen,escort,escort_snapshot)
    if verified is not None:
        log('Linked pull: escort classification verified; approved weaker pair without crowd control')
        return state,verified
    return state,denied


def describe_control_opening(state,primary,escort,rule,driver,action,log):
    locate=getattr(driver,'combat_position',None)
    if callable(locate):
        try:
            where=locate(state)
            origin=where.position
            log(f'Pull geometry: map {where.map_id}; caster XYZ '
                f'({origin.x:.2f},{origin.y:.2f},{origin.z:.2f}); '
                f'primary {primary.entry} XYZ ({primary.position.x:.2f},{primary.position.y:.2f},{primary.position.z:.2f}); '
                f'escort {escort.entry} XYZ ({escort.position.x:.2f},{escort.position.y:.2f},{escort.position.z:.2f}); '
                f'{rule.spell} range={getattr(action,"in_range",None)}; '
                f'distances primary={origin.distance_to(primary.position):.1f}y escort={origin.distance_to(escort.position):.1f}y; spell LOS unverified')
        except (OSError,RuntimeError,ValueError,AttributeError,TypeError):
            log('Pull geometry: measured coordinates unavailable; spell LOS unverified')
    return getattr(state,'ui_error',None)


def describe_control_failure(state,baseline,escort,log):
    error=getattr(state,'ui_error',None)
    if (isinstance(baseline,tuple) and isinstance(error,tuple) and
            len(error)==len(baseline)==3 and error[0]!=baseline[0] and error[1]==escort.guid):
        log(f'Linked pull client error for {escort.guid}: {error[2]}')
    else:
        log('Linked pull: no fresh matching client error; cause of missing aura unverified')


FIREBALL_REACH = 34.   # yards he can damage from: Fireball's 35, less a yard of drift


def beyond_reach(state, enemy, driver):
    """How far `enemy` is when it is beyond Fireball range of him, or a wall is known to hide it; else None."""
    locate=getattr(driver,'combat_position',None)
    if not callable(locate):
        return None
    try:
        where=locate(state)
        distance=where.position.distance_to(enemy.position)
    except (OSError,RuntimeError,ValueError,AttributeError,TypeError):
        return None
    from wotlkbuddy.questing.sight import no_shot
    return distance if distance>FIREBALL_REACH or no_shot(getattr(where,'map_id',None),where.position,enemy.position) else None


def cast_control(state, primary, escort, rule, plan, denied, *, driver, fresh, log, remaining=()):
    from wotlkbuddy.questing.encounter import PullPlan
    face=getattr(driver,'face_combat_target',None)
    if callable(face):
        state=face(state)
    if state.player.in_combat or state.player.dead:
        return state,None
    far=beyond_reach(state,primary,driver)
    if far is not None:
        # Live 20261221-010933, Beren's Peril: he sheeped the Dalaran
        # Apprentice 22 yards off to kill a Dalaran Protector 47 yards off,
        # which never came; three minutes of 'outside Fireball range'.
        log(f'Linked pull: {primary.name or primary.entry}, the one to kill first, is {far:.0f} yards '
            f'away, beyond Fireball range or out of sight; not sheeping {escort.name or escort.entry} for it')
        if beyond_reach(state,escort,driver) is None and exact_hostile(state,escort):
            log(f'Linked pull: pulling {escort.name or escort.entry} alone; '
                f'{primary.name or primary.entry} is fought if it comes')
            return state,PullPlan(True,(escort,),'the planned first kill is out of reach; the near one alone')
        return state,denied
    driver.chat('/stopattack')
    state=fresh(state)
    action=control_action(state,escort,rule,driver)
    if state.player.in_combat or action is None:
        return state,None if state.player.in_combat else denied
    cast=getattr(driver,'cast_action_spell',None)
    if not callable(cast):
        return state,denied
    baseline=describe_control_opening(state,primary,escort,rule,driver,action,log)
    log(f'Linked pull: casting {rule.spell} on escort {escort.entry} {escort.guid}')
    if getattr(action,'named_fallback',False):
        log('Polymorph: verified learned spell fallback (hotbar placement unconfirmed)')
        driver.chat('/cast Polymorph')
    else:
        cast(state,action.spell_id)
    for _ in range(32):
        state=fresh(state)
        if state.player.target_guid!=escort.guid:
            break
        if rule.aura in state.target_auras:
            driver.linked_fight=LinkedFight(primary,escort,rule,monotonic()+rule.duration+2,
                prior_kills=frozenset(getattr(state,'recent_kills',())),remaining=remaining)
            log('Tactical plan: '+'; '.join(declared_intents(state,driver)))
            log(f'Crowd control confirmed on {escort.guid}; priority target {primary.guid}')
            driver.linked_fight.opening_aggro=state.player.in_combat
            # Selecting a GUID is observational only. If sheep starts combat,
            # the planned primary must actually be attacking before it can
            # be authorized for damage; otherwise ordinary defense takes over.
            state=select_exact(state,primary,driver=driver,fresh=fresh)
            if exact_hostile(state,primary):
                if not state.player.in_combat and callable(face):
                    state=face(state)
                if exact_hostile(state,primary):
                    if not state.player.in_combat:
                        return state,PullPlan(True,plan.enemies,'verified crowd-controlled escort')
                    driver.linked_fight.opening_aggro=True
                    if linked_target_authorized(state,driver):
                        log('Control triggered combat; planned primary verified as actual attacker')
                        return state,PullPlan(True,plan.enemies,'verified crowd-controlled escort')
                    # Polymorph itself starts combat with the sheep. The planned
                    # primary is exactly selected by GUID and hostile, so open on
                    # it as planned. Waiting for it to attack first left the
                    # fight with no attacker to answer: 20 s of Tab cycling while
                    # the sheep ran down, at the Dalaran camp.
                    driver.linked_fight.opening_aggro=False  # damage on the planned primary is authorized
                    log('Control triggered combat; opening on the exactly selected planned primary')
                    return state,PullPlan(True,plan.enemies,'verified crowd-controlled escort; planned primary opened')
            if state.player.in_combat:
                if (state.combat_target is None or state.combat_target.attacks_player is not True) and not others_on_him(state,driver):
                    # Live 20261224-203318: nobody but the sheep was in the fight, and he
                    # stood by for 30 s until it woke up and two more came with it.
                    state=select_exact(state,escort,driver=driver,fresh=fresh)
                    if exact_hostile(state,escort):
                        from wotlkbuddy.questing.defense import note_opened
                        driver.linked_fight=None
                        note_opened(driver,escort.guid)
                        log(f'{primary.name or primary.entry} cannot be selected from here; fighting '
                            f'{escort.name or escort.entry}, the only one that has noticed him')
                        return state,None
                driver.linked_fight.opening_aggro=True
                log('Control triggered combat: planned primary not verified attacking; defend actual attackers only')
                return state,None
            return state,denied
    describe_control_failure(state,baseline,escort,log)
    if not state.player.in_combat and escort_out_of_sight_and_apart(state,baseline,primary,escort,remaining):
        # Live 20261217-212543 below Captain Vachon: the Scarlet Friar stood
        # on the tower's walled ring 12 yards away and the Zealot 23 yards
        # from her in the open. Polymorph failed 'Target not in line of
        # sight' every time, so the pair was refused and nothing was ever
        # cleared. A wall that stops a sheep stops her seeing him too, and
        # she is too far from the Zealot to join: the Zealot is a pull of
        # his own.
        state=select_exact(state,primary,driver=driver,fresh=fresh)
        if exact_hostile(state,primary) and not state.player.in_combat:
            log(f'Linked pull: {escort.name or escort.entry} is behind a wall and '
                f'{escort.position.distance_to(primary.position):.0f} yards from '
                f'{primary.name or primary.entry}; pulling {primary.name or primary.entry} alone')
            return state,PullPlan(True,(primary,),'escort out of sight and apart')
    log(f'Linked pull: {rule.spell} not confirmed; no planned damage pull')
    driver.missed_sheep=escort.guid
    return state,None if state.player.in_combat else denied


ESCORT_APART_YARDS = 15.  # an out-of-sight escort this far from the primary does not join its pull


def escort_out_of_sight_and_apart(state,baseline,primary,escort,remaining):
    error=getattr(state,'ui_error',None)
    blocked=(isinstance(error,tuple) and len(error)==3 and error[1]==escort.guid
             and 'line of sight' in str(error[2]).lower()
             and not (isinstance(baseline,tuple) and len(baseline)==3 and baseline[0]==error[0]))
    try:
        return blocked and all(other.position.distance_to(primary.position)>=ESCORT_APART_YARDS
                               for other in (escort,*remaining))
    except AttributeError:
        return False


def refresh_expired_control(state,fight,*,driver,fresh,log):
    """Re-sheep a verified attacking controlled enemy, then restore focus."""
    driver.linked_fight=None
    if (fight.primary_dead or fight.primary is None or fight.secondary is None
            or not state.player.in_combat or state.player.dead
            or fight.secondary is None):
        return state
    state=select_exact(state,fight.secondary,driver=driver,fresh=fresh,max_tabs=3)
    if not state.player.in_combat or state.player.dead:
        return state
    if exact_hostile(state,fight.secondary) and fight.rule.aura in state.target_auras:
        fight.expires=monotonic()+2.
        driver.linked_fight=fight
        return select_exact(state,fight.primary,driver=driver,fresh=fresh,max_tabs=3)
    if (exact_hostile(state,fight.secondary)
            and state.combat_target.attacks_player is True
            and control_action(state,fight.secondary,fight.rule,driver) is not None):
        log('Pack control expired; attempting verified re-sheep before resuming damage')
        state=reactive_cast(state,fight.primary,fight.secondary,fight.rule,
            driver=driver,fresh=fresh,log=log,remaining=fight.remaining)
        renewed=getattr(driver,'linked_fight',None)
        if isinstance(renewed,LinkedFight):
            renewed.opening_aggro=fight.opening_aggro
        return state
    return select_exact(state,fight.primary,driver=driver,fresh=fresh,max_tabs=3)


def linked_focus(state, *, driver, fresh, log):
    """Preserve the controlled GUID until the priority enemy is killed."""
    fight=getattr(driver,'linked_fight',None)
    if not isinstance(fight,LinkedFight):
        return state,False
    let_go(state,fight,driver,log,monotonic())
    if monotonic()>=fight.expires and not fight.primary_dead:
        if fight.opening_aggro:
            # Recontrol an actual attacker, not an unrelated planned pull.
            current=next((m for m in (fight.primary,*fight.remaining)
                          if exact_hostile(state,m) and state.combat_target.attacks_player is True),None)
            if current is None:
                driver.linked_fight=None
                return state,False
            fight.remaining=tuple(m for m in (fight.primary,*fight.remaining)
                                  if m.guid!=current.guid)
            fight.primary=current
        state=refresh_expired_control(state,fight,driver=driver,fresh=fresh,log=log)
        return state,linked_target_authorized(state,driver)
    if (state.player.target_guid==fight.primary.guid and state.combat_target
            and (state.combat_target.dead or state.combat_target.health==0)) or any(
                g==fight.primary.guid and (serial,g,name) not in fight.prior_kills
                for serial,g,name in getattr(state,'recent_kills',())):
        fight.primary_dead=True
    if fight.primary_dead and fight.remaining:
        fight.primary,*rest=fight.remaining
        fight.remaining=tuple(rest)
        fight.primary_dead=False
        log(f'Priority enemy dead; keeping escort controlled, next target {fight.primary.guid}')
    if not fight.primary_dead:
        if fight.opening_aggro and state.player.in_combat:
            # A sheep can pull its own group. A planned GUID alone is not
            # permission to initiate a second encounter during defense. An
            # escort that is already swinging at us is not a second
            # encounter: control it now rather than trading blows until we
            # are hurt enough to want the window, and only while it is at
            # full health (control_action), since a sheep heals its target.
            rule = getattr(fight, 'rule', None)
            if rule is not None and not exact_hostile(state, fight.secondary):
                state = select_exact(state, fight.secondary, driver=driver,
                                     fresh=fresh, max_tabs=2)
            if (rule is not None and state.player.in_combat
                    and exact_hostile(state, fight.secondary)
                    and state.combat_target.attacks_player is True
                    and control_action(state, fight.secondary, rule, driver) is not None):
                log(f'Opening crowd control: {rule.spell} on verified attacker before trading blows')
                state = reactive_cast(state, fight.primary, fight.secondary, rule,
                                      driver=driver, fresh=fresh, log=log,
                                      remaining=fight.remaining)
                return state, False
            return state,linked_target_authorized(state,driver)
        if not exact_hostile(state,fight.primary):
            state=select_exact(state,fight.primary,driver=driver,fresh=fresh,max_tabs=3)
        if exact_hostile(state,fight.primary):
            return state,True
        # Do not authorize damage on a still-controlled escort. Another
        # genuinely attacking enemy can be handled by ordinary defense.
        return state,False
    # Do not switch away from a third enemy that is actually attacking.
    t=state.combat_target
    if (t and t.attacks_player is True and not t.dead and
            state.player.target_guid!=fight.secondary.guid):
        return state,False
    # Any other verified attacker still alive comes before the caged escort:
    # turning on the sheep while a free caster kept casting killed the mage.
    other=free_attacker(state,fight,driver)
    if other is not None:
        state=select_exact(state,other,driver=driver,fresh=fresh,max_tabs=3)
        if exact_hostile(state,other):
            log(f'Uncontrolled attacker {other.guid} still active; killing it before the '
                f'{fight.rule.spell} escort')
            return state,True
    if not exact_hostile(state, fight.secondary):
        state=select_exact(state, fight.secondary, driver=driver, fresh=fresh, max_tabs=3)
    if exact_hostile(state, fight.secondary):
        hurt=recovery_needed(state)
        controlled=(state.player.target_guid==fight.secondary.guid and
                    fight.rule.aura in state.target_auras)
        if hurt and controlled:
            return state,False
        if hurt and control_action(state, fight.secondary, fight.rule, driver) is not None:
            log(f'Critical health: recontrolling {fight.rule.spell} escort instead of cleanup')
            driver.chat('/stopattack')
            state=fresh(state)
            action=control_action(state, fight.secondary, fight.rule, driver)
            if action is not None:
                if getattr(action,'named_fallback',False):
                    driver.chat('/cast Polymorph')
                else:
                    driver.cast_action_spell(state,action.spell_id)
                for state in while_it_lands(state,fresh):
                    if state.player.target_guid!=fight.secondary.guid:
                        break
                    if fight.rule.aura in state.target_auras:
                        fight.expires=monotonic()+fight.rule.duration+2.0
                        log('Escort recontrolled; recover before cleanup')
                        break
            return state,False
        if hurt and state.combat_target.attacks_player is True:
            log(f'The {fight.rule.spell} escort is awake and on him; an ordinary fight again')
            driver.linked_fight=None
            return state, False
        if hurt:
            # No cage left to reapply and health already spent. Walking into a
            # fresh mob is a second pull, not a cleanup: hold the damage so the
            # recovery window can be used first, and take the escort after.
            log('Escort still live at low health; holding damage to recover '
                'rather than cleaning up')
            return state, False
        log(f'Priority enemy defeated; releasing {fight.rule.spell} escort for cleanup; '
            'an ordinary fight from here')
        # Live 20261225-202600: the plan outlived the sheep. It held Frost Nova,
        # Blink, Icy Veins and the next Polymorph back from this enemy and from
        # the two that joined it, and he died with all of them ready.
        from wotlkbuddy.questing.defense import note_opened
        driver.linked_fight=None
        note_opened(driver,fight.secondary.guid)
        return state, True
    return state,False


def free_attacker(state,fight,driver):
    """A verified attacker of this encounter, alive and not the caged escort."""
    from wotlkbuddy.combat.find_attacker import on_him
    attackers=(set(getattr(driver,'_encounter_attackers',None) or ())
               |set(getattr(driver,'_seen_attackers',None) or ())|on_him(state,driver))
    awareness=getattr(driver,'awareness',None)
    locate=getattr(driver,'combat_position',None)
    if not attackers or awareness is None or not callable(locate):
        return None
    excluded={fight.secondary.guid,fight.primary.guid}
    killed={g for _,g,_ in getattr(state,'recent_kills',())}
    candidates=[g for g in attackers if g not in excluded and g not in killed]
    if not candidates:
        return None
    try:
        where=locate(state)
        _,enemies,_=awareness.survey(state,where,probe=False)
    except (OSError,ValueError,RuntimeError,TimeoutError):
        return None
    live=[e for e in enemies if e.guid in candidates and getattr(e,'health',1)>0]
    return min(live,key=lambda e:e.position.distance_to(where.position),default=None)


def linked_target_authorized(state,driver):
    fight=getattr(driver,'linked_fight',None)
    if not isinstance(fight,LinkedFight):
        return False
    enemy=fight.secondary if fight.primary_dead else fight.primary
    return exact_hostile(state,enemy) and (not fight.opening_aggro or fight.primary_dead
        or getattr(state.combat_target,'attacks_player',None) is True)


def protected_control_target(state, driver):
    fight=getattr(driver,'linked_fight',None)
    return (isinstance(fight,LinkedFight) and (not fight.primary_dead or
            recovery_needed(state)) and
            state.player.target_guid==fight.secondary.guid and
            fight.rule.aura in state.target_auras)


def fleeing_target(state,guid,entry):
    t=state.combat_target
    return bool(guid and state.player.target_guid==guid and t and
                t.entry_id==entry and t.attackable and not t.dead and
                t.reaction is not None and 1<=t.reaction<=3 and
                0<t.health<=.25*max(1,t.max_health))


def sheep_the_healer(state,primary,candidates,rules,*,driver,fresh,log):
    """Two or more enemies and one heals: sheep the healer, kill the rest.

    Operator rule. Live 20261218-175956 controlled the Scarlet Neophyte and
    tried to kill the Friar while the Friar healed; 20261218-183533 could not
    sheep the wounded Friar at all and flipped between the two until dead.
    Returns None when there is no healer plus a non-healer attacker.
    """
    everyone=(primary,*candidates)
    healers=[e for e in everyone if is_healer(e)]
    others=[e for e in everyone if not is_healer(e)]
    if not healers or not others:
        return None
    healer=primary if is_healer(primary) else healers[0]
    # A sheep heals to the full. Live 20261230-205519, three times: a Grimtotem Stomper at 392 of 684 sheeped,
    # and a fresh Geomancer begun on. The wounded one is killed, and the fresh one may be sheeped.
    target=getattr(state,'combat_target',None)
    if target is not None and healer.guid==state.player.target_guid and not control_worthy(target):
        return None
    # Keep the current target when it is the one to kill: switching costs a cast.
    order=sorted(others,key=lambda e:(e.guid!=primary.guid,casts_at_range(e)))
    for damage in order:
        if damage.guid!=state.player.target_guid:
            state=select_exact(state,damage,driver=driver,fresh=fresh,max_tabs=3)
            if not state.player.in_combat:
                return state
        if not exact_hostile(state,damage):
            continue
        state=select_exact(state,healer,driver=driver,fresh=fresh,max_tabs=3)
        if not state.player.in_combat:
            return state
        for rule in rules:
            state,action=control_when_ready(state,healer,rule,driver,fresh,log)
            if action is not None:
                log(f'Healer in the fight: sheeping {getattr(healer,"name",None) or healer.entry} '
                    f'{healer.guid}; killing {getattr(damage,"name",None) or damage.entry} {damage.guid} first')
                return reactive_cast(state,damage,healer,rule,driver=driver,fresh=fresh,log=log,
                    remaining=tuple(e for e in others if e.guid!=damage.guid))
        log(f'Healer in the fight but Polymorph is not usable on it now '
            f'({control_rejection(state,healer,rules,driver)}); killing {damage.guid} and retrying the sheep')
        return select_exact(state,damage,driver=driver,fresh=fresh,max_tabs=3)
    return None


def reactive_healer_pull(state,primary,candidates,rules,*,driver,fresh,log):
    """Do not sheep DPS while a verified healer or caster sustains the fight."""
    handled=sheep_the_healer(state,primary,candidates,rules,driver=driver,fresh=fresh,log=log)
    if handled is not None:
        return handled
    if casts_at_range(primary) and control_worthy(state.combat_target):
        # Verify an actual second attacker before controlling the current target.
        for damage in sorted(candidates,key=lambda e:(casts_at_range(e),is_healer(e)))[:2]:
            state=select_exact(state,damage,driver=driver,fresh=fresh,max_tabs=3)
            if not state.player.in_combat:
                return state
            if not exact_hostile(state,damage) or state.combat_target.attacks_player is not True:
                continue
            state=select_exact(state,primary,driver=driver,fresh=fresh,max_tabs=3)
            if not state.player.in_combat:
                return state
            for rule in rules:
                state,action=control_when_ready(state,primary,rule,driver,fresh,log)
                if action is not None and state.combat_target.attacks_player is True:
                    log(f'Reactive healer priority: control {primary.guid}; kill {damage.guid}')
                    return reactive_cast(state,damage,primary,rule,driver=driver,fresh=fresh,
                        log=log,remaining=tuple(e for e in candidates if casts_at_range(e)
                                                and e.guid not in (primary.guid,damage.guid)))
            log('Healer control unavailable; focus the uncontrolled healer '
                f'({control_rejection(state,primary,rules,driver)})')
            return back_to(state,primary,driver=driver,fresh=fresh)
        return back_to(state,primary,driver=driver,fresh=fresh)
    for control_mob in sorted((e for e in candidates if casts_at_range(e)),
                              key=lambda e:not is_healer(e)):
        state=select_exact(state,control_mob,driver=driver,fresh=fresh,max_tabs=3)
        if not state.player.in_combat:
            return state
        if exact_hostile(state,control_mob) and state.combat_target.attacks_player is True:
            for rule in rules:
                state,action=control_when_ready(state,control_mob,rule,driver,fresh,log)
                if action is not None:
                    log(f'Reactive healer priority: control {control_mob.guid}; kill {primary.guid}')
                    return reactive_cast(state,primary,control_mob,rule,driver=driver,fresh=fresh,
                        log=log,remaining=tuple(e for e in candidates if casts_at_range(e)
                                                and e.guid not in (primary.guid,control_mob.guid)))
    return back_to(state,primary,driver=driver,fresh=fresh)


def uncounted(on_him,driver,log):
    """Who came that the fight check had not counted, and where they stood at the pull: what its reach is judged by."""
    chosen,counted,stood=getattr(driver,'pulled',None) or (None,(),{})
    more=[e for e in on_him if e.guid not in counted and e.guid in stood]
    if chosen in stood and any(e.guid==chosen for e in on_him) and more:
        log('Came along uncounted: '+', '.join(f'{e.name or e.entry} {stood[e.guid].distance_to(stood[chosen]):.0f}y'
            ' from the one he pulled' for e in more))


def others_on_him(state,driver,log=lambda _:None):
    """Enemies besides his target that have him as theirs, a sheep he made excepted.

    Live 20261224-180421, Durnholde Keep: a Shadow Mage 18 yards off shot him
    from 412 health to nothing in 15 seconds while he fought, froze and
    bandaged against one Watchman; nothing told him who was hitting him.
    """
    awareness,locate=getattr(driver,'awareness',None),getattr(driver,'combat_position',None)
    if awareness is None or not callable(locate) or not state.player.in_combat:
        return ()
    try:
        where=locate(state)
        _,enemies,_=awareness.survey(state,where,probe=False)
    except (OSError,ValueError,RuntimeError,TimeoutError,AttributeError):
        return ()
    fight=getattr(driver,'linked_fight',None)
    held=fight.secondary.guid if isinstance(fight,LinkedFight) and fight.secondary is not None else None
    on_him=[e for e in enemies if getattr(e,'on_him',None) is True and e.health>0]
    seen=frozenset(e.guid for e in on_him)
    from wotlkbuddy.questing.lost_fights import note_attacker, share
    for e in on_him:
        note_attacker(state.player.guid,e.entry,e.level,guid=e.guid,health=share(state.player))
    if len(on_him)>1 and seen!=getattr(driver,'_on_him_said',None):
        log('On him now: '+', '.join(f'{e.name or e.entry} L{e.level} {e.position.distance_to(where.position):.0f}y'
            f'{" (casts)" if casts_at_range(e) else ""}{" (sheeped)" if e.guid==held else ""}' for e in on_him))
        uncounted(on_him,driver,log)
    driver._on_him_said=seen
    return tuple(e for e in on_him if e.guid not in (state.player.target_guid,held))


def reactive_control(state, *, driver, fresh, log):
    """Control a verified additional attacker, preserving the original damage target."""
    awareness=getattr(driver,'awareness',None)
    locate=getattr(driver,'combat_position',None)
    t=state.combat_target
    if (not state.player.in_combat or not t or t.dead or
            (t.attacks_player is not True and not mob_roles.is_healer(t.entry_id)) or
            (t.health<=.25*max(1,t.max_health) and not recovery_needed(state)) or
            not callable(locate) or awareness is None):
        return state
    if isinstance(getattr(driver,'linked_fight',None),LinkedFight):
        return state  # one enemy is already caged; that fight runs its own plan
    rules=control_rules(state,driver)
    if not rules or not (any(a.name==r.spell for a in state.action_spells for r in rules)
                         or type(getattr(driver,'verified_polymorph_id',None)) is int):
        say_once(driver,'no-rule',log,'Reactive control: no Polymorph rule or verified Polymorph button; '
                 'extra attackers are fought, not controlled')
        return state
    now=monotonic()
    known=frozenset(e.guid for e in others_on_him(state,driver,log))
    last=getattr(driver,'last_reactive_control_scan',None)
    if isinstance(last,(int,float)) and now-last<(2 if known else 5):
        return state
    driver.last_reactive_control_scan=now
    state,enemies,_=awareness.survey(state,locate(state),probe=False)
    primary=next((e for e in enemies if e.guid==state.player.target_guid),None)
    if primary is None or not exact_hostile(state,primary):
        return state
    # A nearby inferred unit is merely a candidate, not an authorized attacker.
    origin=locate(state).position
    # Live 20261223-233932: the opening sheep on a Conjuror 32 yards off missed.
    # It cast at him from there for 50 seconds, too far to be looked at again,
    # and killed him with its own health untouched.
    missed=getattr(driver,'missed_sheep',None)
    candidates=sorted((e for e in enemies if e.guid!=primary.guid and
                        e.position.distance_to(origin)<=(FIREBALL_REACH if e.guid==missed or e.guid in known else 25)),
                       key=lambda e:e.position.distance_to(origin))
    # Don't probe unknown melee adds for sheep while fighting an immune
    # target. Known eligible adds and caster threats still qualify.
    immune=not control_candidate(state,primary,rules)
    candidates=[e for e in candidates if control_candidate(state,e,rules)
                and (not immune or getattr(e,'creature_type','') or casts_at_range(e))]
    # Only an enemy at his side, or a caster, is checked: an attacking melee
    # add stands in melee, and selecting idle neighbours every five seconds
    # in a single-target fight would only cost casts.
    # Where the client says whom each one targets, that decides.
    candidates=[e for e in candidates if e.guid in known or getattr(e,'on_him',None) is None and (
        casts_at_range(e) or e.position.distance_to(origin)<=MELEE_ADD_YARDS)]
    # The operator: once an enemy is targeted, switch only to sheep an add. A
    # neighbour already found idle is not selected again for a while: every
    # check is a target swap and frames lost from the fight.
    idle=getattr(driver,'reactive_idle',None)
    if not isinstance(idle,dict):
        idle=driver.reactive_idle={}
    tries=getattr(driver,'sheep_tries',None)
    if not isinstance(tries,dict):
        tries=driver.sheep_tries={}
    candidates=[e for e in candidates if now-idle.get(e.guid,-1e9)>IDLE_RECHECK_SECONDS]
    if not candidates:
        if len(enemies)>1:
            say_once(driver,'no-candidate',log,f'Reactive control: {len(enemies)-1} other enemies seen, '
                     'none at his side (or casting) that Polymorph can hold')
        return state
    for e in candidates:
        tries[e.guid]=tries.get(e.guid,0)+1
        if tries[e.guid]>=3:        # out of sight or immune: fight on, look again later
            idle[e.guid],tries[e.guid]=now,0
    # A wounded caster cannot be sheeped (it would heal), so one of the others is.
    if casts_at_range(primary) and control_worthy(state.combat_target) or any(casts_at_range(e) for e in candidates):
        return reactive_healer_pull(state,primary,candidates,rules,driver=driver,fresh=fresh,log=log)
    for escort in candidates[:2]:
        state=select_exact(state,escort,driver=driver,fresh=fresh,max_tabs=2)
        if not state.player.in_combat:
            return state
        if exact_hostile(state,escort) and state.combat_target.attacks_player is True:
            for rule in rules:
                state,action=control_when_ready(state,escort,rule,driver,fresh,log)
                if action is not None:
                    return reactive_cast(state,primary,escort,rule,driver=driver,fresh=fresh,log=log)
            say_once(driver,f'refused-{escort.guid}',log,f'Reactive control: {escort.name or escort.entry} '
                     f'is attacking but Polymorph is not castable on it now: '
                     f'{control_rejection(state,escort,rules,driver) or "not ready"}')
        else:
            idle[escort.guid]=now
            say_once(driver,f'unattached-{escort.guid}',log,f'Reactive control: {escort.name or escort.entry} '
                     'nearby is not attacking him (or could not be selected); not controlling it')
    return back_to(state,primary,driver=driver,fresh=fresh)


# Live 20261219-200007: three Moonrage melee on a level 16 mage. Polymorph
# was "not castable now" because he was always mid-cast or inside the global
# cooldown when the five-second scan looked, so it never went off and he died.
# A short wait for the cast or global cooldown to end is cheaper than a free
# attacker for the rest of the fight.
CONTROL_WAIT_SECONDS=3.5
GCD_MS=1600
IDLE_RECHECK_SECONDS=15.


def busy_only(state,escort,rule):
    """True when Polymorph is blocked only by his own cast or the global cooldown."""
    if not exact_hostile(state,escort) or rule.aura in state.target_auras:
        return False
    if getattr(state,'current_cast_remaining_ms',0):
        return True
    bound=[a for a in state.action_spells if a.name==rule.spell]
    return any(a.usable and a.in_range is True and 0<a.cooldown_ms<=GCD_MS for a in bound)


SHEEP_STEPS=5           # .4 s each: up to about 14 yards, from Fireball's range to Polymorph's 30


def step_into_range(state,enemy,rule,driver,fresh,log):
    """Walk the last yards into Polymorph range instead of giving the sheep up.

    Live 20261223-172959: a Dalaran Watcher and Wizard 31 yards off, Polymorph
    ready but out of its 30-yard range; he opened with Fireball (35), both
    shot him, and he died with the second one at 40 health. The same reason
    ended 23 earlier sheep.
    """
    def far(s):
        return (exact_hostile(s,enemy) and not getattr(s,'current_cast_remaining_ms',0)
                and any(a.name==rule.spell and a.usable and a.in_range is False for a in s.action_spells))
    face=getattr(driver,'face_combat_target',None)
    if not callable(face) or not far(state):
        return state
    from wotlkbuddy.combat.close_in import STEP_SECONDS,target_and_others
    from wotlkbuddy.combat.mage_tactics import backward_pulse
    me,at,_=target_and_others(state,driver)
    clear=getattr(driver,'direct_path_clear',None)
    if (me is None or at is None or me.distance_to(at)>30+7*STEP_SECONDS*SHEEP_STEPS
            or callable(clear) and clear(me,at) is not True):
        return state
    log(f'Polymorph is out of range at {me.distance_to(at):.0f} yards; stepping forward to sheep it')
    fighting=state.player.in_combat
    for _ in range(SHEEP_STEPS):
        state=face(state)
        backward_pulse(driver,sleep,STEP_SECONDS,'forward')
        state=fresh(state)
        if not far(state) or state.player.in_combat!=fighting:
            break
    return state


def control_when_ready(state,escort,rule,driver,fresh,log=lambda _:None):
    """Control action for the escort, waiting out a cast or global cooldown
    and stepping into range first."""
    if driver is not None:
        state=step_into_range(state,escort,rule,driver,fresh,log)
    action=control_action(state,escort,rule,driver)
    deadline=monotonic()+CONTROL_WAIT_SECONDS
    while (action is None and busy_only(state,escort,rule) and monotonic()<deadline
           and state.player.in_combat and not state.player.dead):
        state=fresh(state,.12)
        action=control_action(state,escort,rule,driver)
    return state,action


def say_once(driver,key,log,text):
    """Explain a control decision once per fight (the operator: logging must explain everything)."""
    said=getattr(driver,'_reactive_said',None)
    if not isinstance(said,set):
        said=set()
        driver._reactive_said=said
    if key not in said:
        said.add(key)
        log(text)


def reactive_cast(state,primary,escort,rule,*,driver,fresh,log,remaining=()):
    face=getattr(driver,'face_combat_target',None)
    if callable(face):
        state=face(state)
    if not exact_hostile(state,escort) or not state.player.in_combat:
        return back_to(state,primary,driver=driver,fresh=fresh)
    driver.chat('/stopattack')
    state=fresh(state)
    action=control_action(state,escort,rule,driver)
    if action is not None and state.player.in_combat and (state.combat_target.attacks_player is True or is_healer(escort)):
        log(f'Reactive crowd control: {rule.spell} on additional attacker {escort.guid}')
        if getattr(action,'named_fallback',False):
            driver.chat('/cast Polymorph')
        else:
            driver.cast_action_spell(state,action.spell_id)
        for state in while_it_lands(state,fresh):
            if state.player.target_guid!=escort.guid:
                break
            if rule.aura in state.target_auras:
                driver.linked_fight=LinkedFight(primary,escort,rule,monotonic()+rule.duration+2,
                    prior_kills=frozenset(getattr(state,'recent_kills',())),
                    remaining=remaining)
                log('Reactive crowd control confirmed; finishing original attacker')
                break
    return back_to(state,primary,driver=driver,fresh=fresh)

