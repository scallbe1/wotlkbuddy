"""Conservative pre-pull assessment based on live, classified hostile units."""
from dataclasses import dataclass
from math import hypot
from time import monotonic, sleep as real_sleep
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.combat import creature_entry_from_guid

@dataclass(frozen=True)
class Enemy:
    guid:str
    entry:int
    name:str
    position:Vec3
    level:int|None
    classification:str
    health:int
    creature_type:str=''
    on_him:bool|None=None     # it has him as its target (read from the client); None: unknown

@dataclass(frozen=True)
class PullPlan:
    allowed:bool
    enemies:tuple[Enemy,...]
    reason:str


def weak_approach_strength(player,enemies):
    """Strength assessment independent of temporary health and mana shortages."""
    return (1<=len(enemies)<=4 and not getattr(player,'dead',False)
            and all(m.classification in ('normal','unknown')
                    and m.level is not None and 0<m.level<=player.level-3
                    and 0<m.health<=player.max_health for m in enemies)
            and sum(m.health for m in enemies)<=3.5*player.max_health)


def manageable_corridor_budget(player,resources,enemies,*,approach=False):
    """The one fight check would take them now.

    With approach, up to four weak possible arrivals allow walking closer with
    defense armed: the pull itself still goes through fight_verdict.decide,
    which clears them one at a time when they are too many together. He must
    be rested for the largest fight he would take from them.
    """
    from wotlkbuddy.questing.fight_verdict import takes,rested_for,fight_limit
    enemies=tuple(enemies)
    if approach and len(enemies)>fight_limit(player,enemies) and weak_approach_strength(player,enemies):
        return rested_for(player,resources,enemies[:fight_limit(player,enemies)])
    return takes(player,resources,enemies)


def weaker_pack(player,pack):
    """One or two ordinary enemies, each at least three levels below."""
    return (1<=len(pack)<=2 and all(
        m.classification=='normal' and m.level is not None
        and 0<m.level<=player.level-3 and 0<m.health<=player.max_health for m in pack)
        and sum(m.health for m in pack)<=1.8*player.max_health)


def trivial_pack(player,pack):
    """Every enemy is an ordinary gray mob, and together they are small."""
    return (1<=len(pack)<=3 and all(
        m.classification in ('normal','unknown') and m.level is not None
        and 0<m.level<=player.level-(7 if m.classification=='unknown' else 6)
        and 0<m.health<=.80*player.max_health for m in pack)
        and sum(m.health for m in pack)<=2.5*player.max_health)


# AzerothCore CreatureFamilyAssistanceRadius is 10y, measured with the two
# bodies' combat reach. 13y counted a fourth Moonrage at Grimson the Pale's
# cave as linked and the pull was abandoned.
ASSIST_YARDS=11.5


def gray_level(level):
    """Highest mob level that is gray (no XP, no proximity aggro) in 3.3.5."""
    if level<=5:
        return 0
    if level<=39:
        return level-5-level//10
    if level<=59:
        return level-1-level//5
    return level-9


def gray_to(player,mob):
    level=getattr(mob,'level',None)
    return (isinstance(level,int) and 0<level<=gray_level(player.level)
            and getattr(mob,'classification','normal') in ('normal','unknown'))


def assess_encounter(player, resources, position, chosen, enemies, quest_entries=()):
    """Estimate proximity-linked adds; do not claim exact server aggro rules."""
    from wotlkbuddy.navigation.assist import assist_radius, helps
    # Mobs answer a call for help from the creature being attacked, not from
    # every helper: count those near the target or near the mage, without
    # chaining. Chaining turned Ivar the Foul plus the two Ravenclaw Slaves at
    # his side into 'five linked enemies' by hopping slave to slave 18-22 y
    # out, and the quest was abandoned. A floor apart (4+ y of height) is not
    # the same room.
    group={chosen.guid:chosen}
    for mob in enemies:
        if mob.guid in group:
            continue
        # A gray mob never attacks on sight, so walking past one does not
        # add it. Live 20261212-035834: two gray Ravenclaw Slaves near the
        # mage, plus the two at Ivar's side, made 'four linked enemies'.
        close_to_player=(mob.position.distance_to(position)<=15
                         and not gray_to(player,mob))
        # A creature that flees for help (realm SmartAI) brings every friend
        # within its assistance radius, not only those at its side.
        reach=max(ASSIST_YARDS,assist_radius(chosen.entry)) if not gray_to(player,mob) else ASSIST_YARDS
        close_to_target=(helps(mob.entry,chosen.entry) and abs(mob.position.z-chosen.position.z)<=4 and
            hypot(mob.position.x-chosen.position.x,mob.position.y-chosen.position.y)<=reach)
        if close_to_player or close_to_target:
            group[mob.guid]=mob
    pack=tuple(group.values())
    return pack_verdict(player,resources,pack)


def pack_verdict(player,resources,pack):
    """Allowed or not by the one fight check's rules (fight_verdict)."""
    from wotlkbuddy.questing.fight_verdict import fits,fight_limit,needs
    from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy
    hp=player.health/max(1,player.max_health)
    mana=resources.mana/max(1,resources.max_mana)
    if any(unwinnable_enemy(player,m) for m in pack):
        return PullPlan(False,pack,'rare/elite or stronger enemy in linked group')
    if len(pack)>3:
        return PullPlan(False,pack,'too many potential attackers')
    if len(pack)>fight_limit(player,pack):
        if any(m.level is None or m.level<=0 for m in pack):
            return PullPlan(False,pack,'unknown enemy level in multi-pull')
        return PullPlan(False,pack,f'{len(pack)} together is more than he takes at once '
                        f'(level advantages {[player.level-m.level for m in pack]})')
    if not fits(player,pack):
        return PullPlan(False,pack,'linked group exceeds conservative Mage combat budget')
    hp_need,mana_need=needs(player,pack)
    if hp<hp_need or mana<mana_need:
        return PullPlan(False,pack,f'health or mana too low for a fresh pull (needs {hp_need:.0%} '
                        f'health and {mana_need:.0%} mana, has {hp:.0%} and {mana:.0%})')
    if trivial_pack(player,pack):
        return PullPlan(True,pack,'gray enemies only; resources cover them')
    if weaker_pack(player,pack):
        return PullPlan(True,pack,'one or two clearly weaker enemies; resources cover them')
    if len(pack)==1:
        return PullPlan(True,pack,'isolated target')
    return PullPlan(True,pack,f'{len(pack)} enemies he takes together; resources cover them')


SHEEP_FIRST_ESCORT_YARDS = 22.


def pull_is_required(driver, chosen, quest_entries):
    """True when the bot must beat this specific enemy now: quest, corridor, entrance."""
    return bool(chosen.entry in quest_entries or
                getattr(driver, 'assessing_travel_corridor', False) is True or
                isinstance(getattr(driver, 'entrance_approach_guid', None), str))


def arriving_escort(chosen, enemies):
    """A confirmed hostile close enough to a chosen primary to join the fight.

    The linked-group estimate uses conservative server aggro radii (~15 yards);
    a mob at up to 22 yards still runs to its ally mid-fight. For the opening
    decision only, such a mob is an escort worth controlling before damage.
    """
    from wotlkbuddy.combat.crowd_control import is_caster, is_healer
    from wotlkbuddy.navigation.assist import helps

    def flat(m):
        return hypot(m.position.x - chosen.position.x,
                     m.position.y - chosen.position.y)
    pool = [m for m in enemies if m.guid != chosen.guid and m.health > 0 and helps(m.entry, chosen.entry) and
            abs(m.position.z - chosen.position.z) <= 6 and
            flat(m) <= SHEEP_FIRST_ESCORT_YARDS]
    if not pool:
        return None
    pool.sort(key=lambda m: (not is_healer(m), not is_caster(m), flat(m)))
    return pool[0]


def control_pack_members(seeds,enemies):
    """Polymorph can aggro allies of the escort, not only allies of the damage target."""
    from wotlkbuddy.navigation.assist import helps
    group={e.guid:e for e in seeds}
    changed=True
    while changed:
        changed=False
        for e in enemies:
            if e.guid in group or e.health<=0:
                continue
            if any(helps(e.entry,m.entry) and abs(e.position.z-m.position.z)<=6 and
                   hypot(e.position.x-m.position.x,e.position.y-m.position.y)<=13
                   for m in group.values()):
                group[e.guid]=e
                changed=True
    return tuple(group.values())


def repeated_pack_refusal(driver, pack):
    """True on the second and later consecutive refusal at the identical pack.

    A refusal that stops navigation with no alternative strands the session:
    three Dalaran apprentices by the Dalaran Crate refused escort control 38
    times in 3.5 minutes, so the mage neither fought, advanced, nor opened the
    quest object behind them.  The first refusal keeps the caution; the second
    opens the fight and leaves the adds to reactive crowd control, which the
    log already proves works ('Reactive crowd control: Polymorph on additional
    attacker').  Keyed by creature identity so a camp that gains or loses a
    mob starts cautious again.
    """
    key = tuple(sorted(e.guid for e in pack))
    seen = getattr(driver, 'sheep_first_refusals', None)
    if seen is None:
        seen = set()
        driver.sheep_first_refusals = seen
    if key in seen:
        return True
    seen.clear()
    seen.add(key)
    return False


def pack_is_winnable(state, pack):
    """Whether a twice-refused pack may still be opened with reactive control.

    Two ordinary mobs a level below with resources to spare, yes. Three only
    when none casts, each is at least three levels below, and health and mana
    are nearly full: Frost Nova cannot hold a caster, and a pack of three
    Dalaran Apprentices at 74% mana (two more joined) killed a level 17 mage.
    """
    from wotlkbuddy.combat.crowd_control import is_caster
    resources = state.resources
    if (resources is None or not pack or len(pack) > 3
            or not all(e.classification == 'normal' and e.level for e in pack)):
        return False
    player = state.player
    if len(pack) == 3:
        return bool(not any(is_caster(e) for e in pack)
                    and player.level >= max(e.level for e in pack) + 3
                    and player.health >= .95 * player.max_health
                    and resources.mana >= .85 * resources.max_mana)
    return bool(sum(map(is_caster, pack)) <= 1
                and player.level >= max(e.level for e in pack) + 1
                and player.health >= .80 * player.max_health
                and resources.mana >= .60 * resources.max_mana)


def sheep_first_pull(state, plan, chosen, enemies, driver, awareness,
                     quest_entries, log, unknown=()):
    """Open a required isolated pull by controlling the escort that will join it.

    Polymorph first (a healer is the preferred sheep), then damage the primary:
    the fight starts one-enemy-down instead of reacting to the add mid-cast.
    A healer-linked pair must not fall back to an uncontrolled damage pull.
    """
    from wotlkbuddy.combat.crowd_control import (
        prepare_linked_pull, select_exact, exact_hostile, control_candidate, control_rules)
    from wotlkbuddy.combat.class_runtime import combat_tactics
    resources = state.resources
    escort = arriving_escort(chosen, enemies)
    if escort is None:
        return state, plan
    from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy
    if unwinnable_enemy(state.player,escort):
        return state,PullPlan(False,(*plan.enemies,escort),'rare/elite or stronger enemy arriving as escort')
    primary = plan.enemies[0]
    pack=control_pack_members((primary,escort),enemies)
    if len(pack)>2 or any(m.guid not in {e.guid for e in pack} and
                          any(m.position.distance_to(e.position)<=16 for e in pack)
                          for m in unknown):
        reason='escort control would expand the linked group'
        if repeated_pack_refusal(driver,pack) and pack_is_winnable(state,pack):
            log(f'Sheep-first declined twice at the same pack of {len(pack)}; opening the fight '
                'with reactive control rather than stopping the route again')
            return state,PullPlan(True,pack,reason+'; repeated refusal, reactive control')
        log(f'Sheep-first rejected: escort has additional potential linked allies; complete pack {[(e.entry,e.guid) for e in pack]}')
        return state,PullPlan(False,pack,reason)
    tactics=combat_tactics(state)
    mandatory_control=bool(tactics is not None and tactics.healer_pair((primary,escort)))
    if not mandatory_control and not control_candidate(state,escort,control_rules(state,driver)):
        return state,plan
    if not mandatory_control and (resources is None or
            state.player.health < .95 * state.player.max_health or
            resources.mana < .85 * resources.max_mana):
        return state, plan
    log(f'Sheep-first pull: escort {escort.entry} {escort.guid} arriving for '
        f'{primary.entry}; controlling it before damage')
    widened = PullPlan(True, (primary, escort), 'isolated target with arriving escort')
    controlled, control_plan = prepare_linked_pull(
        state, widened, primary, driver=driver, awareness=awareness,
        quest_entries=quest_entries, log=log)
    if control_plan is not None and control_plan.allowed:
        return controlled, control_plan
    player = getattr(controlled, 'player', None)
    if player is None or player.dead or player.in_combat:
        return controlled, None
    if mandatory_control:
        log('Mage healer-pair tactic: control not confirmed; reposition or restore resources before damage')
        return controlled,control_plan or PullPlan(False,widened.enemies,'healer pack requires verified control')
    controlled = select_exact(controlled, primary, driver=driver,
                              fresh=awareness._fresh, max_tabs=3)
    if exact_hostile(controlled, primary):
        log('Sheep-first opener unavailable; opening with damage as isolated target')
        return controlled, plan
    return controlled, None


def neutral_quest_target(state,quest_entries):
    """A yellow creature may be pulled only as an exact authorized quest source."""
    target=state.combat_target
    return bool(target and target.entry_id in quest_entries and target.attackable
                and not target.dead and target.health>0 and target.reaction==4
                and creature_entry_from_guid(state.player.target_guid)==target.entry_id)


def guard_group(player,chosen,enemies,origin,*,health_ratio=1.,departed=()):
    """Only count immediate arrivals. Include anyone already near aggro range."""
    from wotlkbuddy.combat import mob_roles
    from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy
    from wotlkbuddy.navigation.assist import assist_radius
    from wotlkbuddy.questing.pull_windows import distant_floor
    assist=max(14.,assist_radius(chosen.entry))
    group=[chosen]
    for mob in enemies:
        if mob.guid==chosen.guid:
            continue
        if not unwinnable_enemy(player,mob) and distant_floor(mob,origin,chosen):
            continue
        reach=max(20.,(mob_roles.detection_yards(mob.entry) or 20.)+2)
        if (mob.position.distance_to(origin)<=reach or
                hypot(mob.position.x-chosen.position.x,mob.position.y-chosen.position.y)<=(16 if mob.guid in departed else assist)):
            group.append(mob)
    if len(group)>2 or any(unwinnable_enemy(player,m) or m.classification not in ('normal','unknown')
            or not m.level or not 0<m.level<=player.level or not m.health
            or not 0<m.health<=health_ratio*player.max_health for m in group):
        return ()
    return tuple(group)


def nova_guard_group(state,chosen,enemies,origin,*,departed=()):
    """Small HP margin only for a rested mage with a verified melee guard or pair."""
    from wotlkbuddy.combat.mob_roles import holds_nova_for_casts,known_capabilities
    from wotlkbuddy.questing.threat_scan import heal_reserve
    p,r=state.player,state.resources
    if (getattr(r,'class_token',None)!='MAGE' or p.health<.95*p.max_health or
            r.mana<.9*r.max_mana or not heal_reserve(state) or
            not any(a.name=='Frost Nova' and a.usable and a.cooldown_ms==0
                    for a in getattr(state,'action_spells',()))):
        return ()
    from wotlkbuddy.questing.pull_windows import distant_floor
    from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy
    group=guard_group(p,chosen,enemies,origin,health_ratio=1.05,departed=departed)
    if not group or any(m.level>p.level-3 or m.classification!='normal'
            or not known_capabilities(m.entry) or holds_nova_for_casts(m.entry)
            or abs(m.position.z-origin.z)>3 for m in group):
        return ()
    if any(m.guid not in {g.guid for g in group} and
           (unwinnable_enemy(p,m) or not all(distant_floor(m,origin,g) for g in group)) and
           (m.position.distance_to(origin)<22 or
            min(m.position.distance_to(g.position) for g in group)<16) for m in enemies):
        return ()
    return group


def survey_spatial_pull(*,initial,driver,awareness,position,chosen_guid,
                        player_position,target_position,quest_entries,log,sleep):
    """Assess exact spatial targets and independent pull windows."""
    state,enemies,unknown=awareness.survey(initial,position,probe=False)
    if state.player.in_combat:
        return state,None
    chosen=next((m for m in enemies if m.guid==chosen_guid),None)
    if chosen is None:
        if state.player.target_guid==chosen_guid and neutral_quest_target(state,quest_entries):
            target=state.combat_target
            try:
                chosen=Enemy(chosen_guid,target.entry_id,state.player.target_name,
                    target_position(state),target.level,target.classification,target.health)
            except (OSError,ValueError,RuntimeError):
                return state,PullPlan(False,(),'neutral quest target position unavailable')
            log('Encounter: exact neutral quest source; assessing nearby hostile adds')
        else:
            return state,PullPlan(False,(),'selected enemy absent from verified spatial census')
    state=awareness.acquire(state,chosen.guid,chosen.entry)
    if state.player.in_combat:
        return state,None
    t=state.combat_target
    if (state.player.target_guid!=chosen_guid or not t or t.dead or
            not t.attackable or t.reaction is None or
            not (1<=t.reaction<=3 or neutral_quest_target(state,quest_entries))):
        return state,PullPlan(False,(),'could not verify exact hostile after spatial survey')
    try:
        chosen=Enemy(chosen.guid,chosen.entry,chosen.name,target_position(state),
                     t.level,t.classification,t.health)
    except (OSError,ValueError,RuntimeError):
        return state,PullPlan(False,(),'target position unavailable after spatial survey')
    if neutral_quest_target(state,quest_entries):
        # The exact neutral quest target is not a red escort: the ordinary
        # strength budget, never neutral adds.
        plan=assess_encounter(state.player,state.resources,position.position,chosen,enemies,quest_entries)
        log(f'Neutral quest encounter: {"PULL" if plan.allowed else "AVOID"}: {plan.reason}')
        return state,plan
    return decide_and_open(state,chosen,enemies,unknown,driver=driver,awareness=awareness,
        position=position,player_position=player_position,quest_entries=quest_entries,
        log=log,sleep=sleep)


def decide_and_open(state,chosen,enemies,unknown,*,driver,awareness,position,player_position,
                    quest_entries,log,sleep):
    """The one fight verdict; a patrol gets one watch; a taken fight opens with control."""
    from wotlkbuddy.questing.fight_verdict import decide, label, note_wait
    verdict=decide(state,chosen,enemies,position,driver,unknown=unknown,log=log)
    if verdict.kind=='wait' and not unknown:
        from wotlkbuddy.questing.pull_windows import time_guard_pull
        state,current=time_guard_pull(state,chosen,enemies,position,awareness=awareness,
            player_position=player_position,sleep=sleep,log=log,departed=set())
        if state.player.in_combat:
            return state,None
        if current is not None:
            verdict=decide(state,chosen,current,player_position(state),driver,log=log)
            enemies=current
    if verdict.kind=='wait':
        note_wait(driver,chosen,verdict)
    from wotlkbuddy.questing.pull_windows import strays, watch_for_gap
    if verdict.kind=='avoid' and not unknown and len(verdict.group)>1 and strays(driver,verdict.group):
        state,better,current=watch_for_gap(state,chosen,position,driver=driver,awareness=awareness,
            player_position=player_position,sleep=sleep,log=log,now=monotonic)
        if state.player.in_combat:
            return state,None
        if better is not None:
            verdict,enemies=better,current
            chosen=verdict.group[0]
    log(f'Fight check for {label(chosen)}: {verdict.kind.upper().replace("_"," ")}: {verdict.reason}')
    plan=verdict.plan()
    if verdict.kind!='take':
        return state,plan
    return open_with_control(state,plan,chosen,enemies,driver=driver,awareness=awareness,
                             quest_entries=quest_entries,log=log,unknown=unknown)


def open_with_control(state,plan,chosen,enemies,*,driver,awareness,quest_entries,log,unknown=()):
    """Sheep a healer or caster first; a taken fight is never turned down here.

    The one exception is a healer that must be sheeped (The operator: sheep the healer
    among two or more) and could not be: that waits for another look.
    """
    from wotlkbuddy.combat.crowd_control import (casts_at_range, is_healer, prepare_linked_pull,
                                                 select_exact, exact_hostile)
    if len(plan.enemies)>=2 and not any(is_healer(m) or casts_at_range(m) for m in plan.enemies):
        return state,plan   # melee: Frost Nova and reactive Polymorph handle the second one
    if len(plan.enemies)>=2:
        controlled,control=prepare_linked_pull(state,plan,chosen,driver=driver,awareness=awareness,
                                               quest_entries=quest_entries,log=log)
    elif pull_is_required(driver,chosen,quest_entries):
        controlled,control=sheep_first_pull(state,plan,chosen,enemies,driver,awareness,
                                            quest_entries,log,unknown=unknown)
    else:
        return state,plan
    if control is None or controlled.player.in_combat or controlled.player.dead:
        return controlled,control
    from wotlkbuddy.combat.crowd_control import summoner_and_voidwalker
    from wotlkbuddy.questing.fight_verdict import healing_potions, note_potion_need
    if (summoner_and_voidwalker(state.player,plan.enemies) and healing_potions(controlled)==0
            and not (control.allowed and control.reason.startswith('verified crowd-controlled escort'))):
        log('Fight check: no healing potion and the summoner is not sheeped; not taking it with its Voidwalker')
        note_potion_need(controlled,driver)
        return controlled,PullPlan(False,plan.enemies,'healer pack requires verified control')
    if control.allowed:
        return controlled,control
    if any(is_healer(m) for m in (*plan.enemies,*control.enemies)):
        log('Fight check: the healer has to be sheeped first and control was not confirmed; looking again')
        return controlled,PullPlan(False,control.enemies,'healer pack requires verified control')
    if not exact_hostile(controlled,chosen):
        controlled=select_exact(controlled,chosen,driver=driver,fresh=awareness._fresh,max_tabs=3)
        if not exact_hostile(controlled,chosen):
            return controlled,None
    log('Fight check: no opening sheep; taking the fight with reactive control armed')
    return controlled,plan


def survey_pull(*,initial,capture,driver,player_position,target_position,quest_entries=(),
                log=lambda _:None,sleep=real_sleep):
    """Survey red targets around the current firing position; restore exact GUID."""
    guid=initial.player.guid
    chosen_guid=initial.player.target_guid
    position=player_position(initial)
    state=initial
    awareness=getattr(driver,'awareness',None)
    if awareness is not None:
        return survey_spatial_pull(initial=initial,driver=driver,awareness=awareness,
            position=position,chosen_guid=chosen_guid,player_position=player_position,
            target_position=target_position,quest_entries=quest_entries,log=log,sleep=sleep)
    observed={}
    seen=set()
    def fresh(before):
        for _ in range(12):
            sleep(.10)
            s=capture()
            if (s.truncated or s.player.dead or s.player.guid!=guid or
                    driver.emergency_stop_requested() or not driver.wow_is_foreground()):
                raise LiveControlError('Encounter assessment interrupted')
            if s.sequence!=before.sequence:
                return s
        raise LiveControlError('Encounter assessment telemetry stalled')
    for _ in range(14):
        if state.player.in_combat:
            return state,None
        t=state.combat_target
        tg=state.player.target_guid
        if tg and tg in seen:
            break
        if tg:
            seen.add(tg)
        if (tg and t and t.attackable and not t.dead and t.health>0 and
                t.reaction is not None and 1<=t.reaction<=3 and
                creature_entry_from_guid(tg)==t.entry_id):
            try:
                where=target_position(state)
                if where.distance_to(position.position)<=48 and abs(where.z-position.z)<=8:
                    observed[tg]=Enemy(tg,t.entry_id,state.player.target_name,where,
                                       t.level,t.classification,t.health)
            except (OSError,ValueError,RuntimeError):
                pass
        driver.chat('/targetenemy')
        state=fresh(state)
    if state.player.in_combat:
        return state,None
    chosen=observed.get(chosen_guid)
    if chosen is None:
        return state,PullPlan(False,(),'selected enemy not verified in survey')
    for _ in range(16):
        if state.player.target_guid==chosen_guid:
            break
        driver.chat('/targetenemy')
        state=fresh(state)
        if state.player.in_combat:
            return state,None
    if state.player.target_guid!=chosen_guid or not state.combat_target or state.combat_target.dead:
        return state,PullPlan(False,(),'could not reselect exact enemy')
    # Refresh chosen position after cycling; do not plan around a stale patrol location.
    try:
        chosen=Enemy(chosen.guid,chosen.entry,chosen.name,target_position(state),
            state.combat_target.level,state.combat_target.classification,state.combat_target.health)
    except (OSError,ValueError,RuntimeError):
        return state,PullPlan(False,(),'target position changed or unavailable')
    plan=assess_encounter(state.player,state.resources,position.position,chosen,
                          tuple(observed.values()),quest_entries)
    details=', '.join(f'{m.name or m.entry} L{m.level if m.level is not None else "?"}'
        f' {"quest" if m.entry in quest_entries else "non-objective"}'
        f' {m.position.distance_to(position.position):.1f}y' for m in plan.enemies)
    log(f'Encounter assessment: {len(observed)} red enemies mapped; '
        f'{len(plan.enemies)} likely linked: {details}; player L{state.player.level}, '
        f'HP {state.player.health}/{state.player.max_health}, mana {state.resources.mana}/{state.resources.max_mana}; '
        f'{"PULL" if plan.allowed else "AVOID"}: {plan.reason}')
    return state,plan

