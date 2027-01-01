"""Post-resurrection retreat, sustain and verified rebuffing."""
from time import monotonic, sleep as real_sleep
from wotlkbuddy.questing.resurrection_site import local_reclaim_threats,plan_rest_site
from wotlkbuddy.questing.defense import defend_against_aggro
from wotlkbuddy.questing.activity_priority import show_activity_priority
from wotlkbuddy.combat.mage_supplies import HEALING_WINDOW_SECONDS,maintain_mage_supplies
from wotlkbuddy.live.control import LiveControlError, SupplyInterrupted
from wotlkbuddy.live.world_travel import follow_world_path, validate_nav_path


from wotlkbuddy.combat.mage_buffs import restore_self_buff, maintain_travel_buffs  # noqa: F401 - re-exported

# Recovery goals: enough to fight with, not a full bar before moving.
HEALTH_GOAL = .90
MANA_GOAL = .85
SUPPLY_ROUNDS = 4


def take_prepared_reclaim_exit(state,where,*,driver,nav,hazards,sample,defend,log):
    """Use the prevalidated escape immediately, before resting or buffing."""
    path=getattr(driver,'reclaim_escape_path',())
    driver.reclaim_escape_path=()
    if not isinstance(path,(list,tuple)) or len(path)<2 or state.player.in_combat:
        return
    if path[0].distance_to(where.position)>1.5:
        return
    from wotlkbuddy.questing.resurrection_site import clearance
    initial=local_reclaim_threats(nav,where.map_id,where.position,hazards)
    if (local_reclaim_threats(nav,where.map_id,path[-1],hazards) or
            any(h not in initial for p in path[1:]
                for h in local_reclaim_threats(nav,where.map_id,p,hazards)) or
            any(clearance(p,hazards)<clearance(where.position,hazards)-1 for p in path[1:])):
        log('Prepared reclaim escape changed; replanning from current position')
        return
    log('Reclaim fallback: moving immediately along prepared escape before recovery')
    report=follow_world_path(path,sample=sample,keyboard=driver.keyboard,
        stop_requested=driver.emergency_stop_requested,expected_quest_id=None,
        expected_map_id=where.map_id,max_seconds=90,progress=log,on_aggro=defend,
        can_traverse=lambda a,b:nav.segment_clear(where.map_id,a,b))
    if report.stopped_reason!='complete':
        if any(x in report.stopped_reason for x in ('height/floor','No forward progress','Movement diverged','Measured movement disagrees')):
            log('Prepared escape blocked; reassessing measured position')
        else:
            raise LiveControlError('Post-reclaim retreat interrupted: '+report.stopped_reason)


def missing_self_buffs(state,buff_attempts):
    """Known self-buffs this Mage is missing, in the order to re-cast them."""
    buffs=state.mage_buffs
    missing=[]
    if buffs:
        if buffs.knows_frost_armor and not buffs.armor_active:
            missing.append(('Frost Armor','armor_active'))
        if (buffs.knows_intellect and not buffs.intellect_active
                and buff_attempts.get('intellect_active',0)<3):
            missing.append(('Arcane Intellect','intellect_active'))
    return missing


def food_heals_while_moving(state,guid,driver):
    """True while a meal just eaten is still restoring health.

    The food aura keeps healing while he walks, so standing in a safe spot for
    its full duration buys nothing: the health arrives either way and the quest
    loop can travel toward the next pull instead. A half-health floor keeps a
    partial heal from sending him back into a camp while badly hurt.
    """
    record=(getattr(driver,'mage_supply_healing',None) or {}).get((guid,'food'))
    if record is None or monotonic()-record[0]>HEALING_WINDOW_SECONDS:
        return False
    return state.player.health>=.5*max(1,state.player.max_health)


def round_of_supplies(state, rounds, *, short, capture, driver, log, sleep, defend,
                      limit=SUPPLY_ROUNDS):
    """One consumable round toward the recovery goals.

    Resurrection recovery restores resources and buffs, not optional reserves:
    `restock=False` here means eat and drink what is in the bags, never shop.
    Returns the state, the round count, and whether a round was used, which the
    caller reads as 're-measure before doing anything else'.
    """
    if not short or rounds >= limit:
        return state, rounds, False
    rounds += 1
    supply = state.mage_supplies
    if rounds == 1 and supply:
        for kind in ('food', 'water'):
            if getattr(supply, 'knows_conjure_' + kind) is not True:
                log(f'Conjure {kind.title()} not verified as learned; cannot cast it')
    try:
        state = maintain_mage_supplies(capture=capture, driver=driver, log=log,
            sleep=sleep, health_goal=HEALTH_GOAL, mana_goal=MANA_GOAL, restock=False)
    except LiveControlError:
        state = capture()
        if not state.player.in_combat:
            raise
        defend(state)
        return state, rounds, True
    # Convert raw cloth in every rest window, not only the post-combat one.
    # That conversion is called from 'Combat cleared; restoring health and mana
    # before movement', which never fired in the level 17 run 20261209-132051:
    # he finished his fights at full health, so 15 linen stayed raw, the
    # bandage policy had nothing to heal with, and he walked 505 yards for
    # potions.  A rejected craft command must never end the rest, let alone the
    # run, so a ValueError is a log line and craft_all_cloth declines on its own
    # when combat, a panel, or the bag space says no.
    from wotlkbuddy.questing.first_aid import craft_all_cloth
    try:
        state = craft_all_cloth(state, driver=driver, log=log,
            fresh=lambda previous, delay=.6: (sleep(delay), capture())[1],
            guid=state.player.guid, name=state.player.name)
    except ValueError as craft_error:
        log(f'First aid: cloth conversion skipped: {craft_error}')
    # Allow natural regen between attempts when consumables unavailable.
    sleep(1)
    return state, rounds, True


def supply_deficit_remains(state):
    """Whether mana is still short of the recovery goal.

    A buff is paid for out of the same pool the goal measures.  In one run
    Arcane Intellect cost 92 mana and grew the pool from 720 to 825, which
    moved the 85% target after the consumable budget was already spent, and he
    stood for 25 seconds regenerating what one water restores in eight.  A
    deficit the recovery loop created itself re-arms the drinks; the bounded
    attempt loop, not the drink count, is what limits the episode.
    """
    resources = state.resources
    return (resources is not None and
            resources.mana < MANA_GOAL * max(1, resources.max_mana))


from wotlkbuddy.questing.shore import land_route, safe_crossing


def way_back_out(nav, where, driver, rejected):
    """A route to the most recent dry ground he walked on, or None.

    He swam in from somewhere: that ground was dry, reachable and needed no
    bank search. Live 20261220-045740 looked for a 'safe shore' every three
    seconds for three minutes and drowned, with the way in right behind him.
    """
    from wotlkbuddy.questing.resurrection_site import water_check
    from wotlkbuddy.questing.shore import dry_bank, shore_path
    anchors = getattr(getattr(driver, 'hunt_terrain', None), 'anchors', ()) or ()
    wet = water_check(where.map_id)
    for anchor in reversed(list(anchors)):
        map_id, point = (anchor if isinstance(anchor, tuple) and len(anchor) == 2 else (where.map_id, anchor))
        if (map_id != where.map_id or point.distance_to(where.position) > 150
                or any(point.distance_to(p) < 5 for p in rejected) or not dry_bank(point, wet)):
            continue
        path = shore_path(nav, where, point)
        if path:
            return path
    return None


def swim_to_land(where, *, nav, sample, driver, log, read_hazards, rejected):
    """Replan around moving enemies and verify leaving the water from telemetry."""
    def guard():
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            raise LiveControlError('Shore search interrupted by Escape or loss of focus')

    def around(state, pos):
        """Each enemy with the distance at which it notices him; a flat 26 yards left no bank in a pool of them."""
        from wotlkbuddy.questing.resurrection_site import hazards_of
        from wotlkbuddy.questing.safe_rest import live_threats
        return (hazards_of(state.player, pos.map_id, live_threats(state, pos, driver), driver)
                or tuple(read_hazards(state, pos.position)))

    def scan(state, pos, upcoming):
        threats = around(state, pos)
        if not safe_crossing((pos.position, *upcoming), threats):
            raise LiveControlError('Shore approach blocked by a patrol')
        return state

    state, where = sample()
    if state.player.in_combat or state.swimming is not True:
        return
    hazards = around(state, where)
    path = land_route(nav, where, hazards, rejected=rejected, guard=guard)
    if path is None:
        path = way_back_out(nav, where, driver, rejected)
        if path is not None:
            log('No clear bank found; swimming back out the way he came in')
    if path is None:
        # Nothing to gain by floating here. Live 20261223-172959: full health and
        # mana beside the Vile Fin island, and this was raised every four seconds
        # until the operator used his hearthstone.
        log('No safe shore within 96 yards; swimming on instead of waiting in the water')
        return False
    log(f'Swimming to a clear bank {path[-1].distance_to(where.position):.0f} yards away')
    report = follow_world_path(path, sample=sample, keyboard=driver.keyboard,
        stop_requested=driver.emergency_stop_requested, expected_quest_id=None,
        expected_map_id=where.map_id, max_seconds=90, progress=log, arrival_yards=1.,
        on_threat=scan, threat_check_yards=5.,
        can_traverse=lambda a, b: nav.segment_clear(where.map_id, a, b))
    state, pos = sample()
    if state.player.in_combat:
        return
    if state.swimming is not False:
        rejected.append(path[-1])
        log(f'Still swimming after {report.stopped_reason}; checking another bank')
    else:
        log('Dry ground verified; checking for nearby enemies before resting')


def leave_deep_water(where, *, sample, driver, log):
    """Straight out of the deep ocean, before anything else: there is half a minute left at best. True when he was in it."""
    from wotlkbuddy.navigation.deep_water import way_out
    out = way_out(where.map_id, where.position)
    if out is None:
        return False
    log(f'In the deep ocean, where he dies of fatigue; swimming out of it, {out.distance_to(where.position):.0f} yards')
    path = validate_nav_path((where.position, out), where.position, out, max_step=18.)
    follow_world_path(path, sample=sample, keyboard=driver.keyboard, stop_requested=driver.emergency_stop_requested,
                      expected_quest_id=None, expected_map_id=where.map_id, max_seconds=90, progress=log, arrival_yards=3.)
    return True


def approaching_rest_threat(origin,before,after):
    """Position-only hazard feeds cannot identify a patrol by name.
    Require a closer arrival, or an immediate threat inside melee range.
    """
    for enemy in after:
        distance=origin.distance_to(enemy)
        if distance<=8:
            return True
        previous=min(before,key=enemy.distance_to,default=None)
        if previous is None or enemy.distance_to(previous)>5 or origin.distance_to(previous)>distance+.45:
            return True
    return False


def rescan_rest_site(where,local,sample,read_hazards,nav,sleep):
    sleep(.45)
    state,latest=sample()
    if state.player.in_combat or latest.map_id!=where.map_id or latest.position.distance_to(where.position)>1:
        return state,latest,(),None
    hazards=tuple(read_hazards(state,latest.position))
    current=local_reclaim_threats(nav,latest.map_id,latest.position,hazards)
    threats=current if approaching_rest_threat(latest.position,local,current) else ()
    return state,latest,hazards,threats


def recover_and_buff(*, initial, sample, driver, nav, read_hazards,
                     route_hints=(), log=lambda _:None, sleep=real_sleep):
    guid=initial.player.guid
    def capture():
        state,pos=sample()
        if driver.emergency_stop_requested():
            raise LiveControlError('Post-resurrection recovery interrupted: Escape pressed')
        if not driver.wow_is_foreground():
            raise LiveControlError('Post-resurrection recovery interrupted: WoW lost foreground focus')
        if state.player.guid!=guid:
            raise LiveControlError('Post-resurrection recovery interrupted: character GUID changed')
        if state.player.dead:
            raise LiveControlError('Post-resurrection recovery interrupted: character died again')
        if state.truncated:
            raise LiveControlError('Post-resurrection recovery interrupted: truncated telemetry')
        if state.resources is None:
            raise LiveControlError('Post-resurrection recovery interrupted: resource telemetry missing')
        return state
    def defend(state):
        return defend_against_aggro(initial=state,capture=capture,
                                     driver=driver,log=log,sleep=sleep)
    prepared=getattr(driver,'reclaim_escape_path',())
    if isinstance(prepared,(list,tuple)) and prepared:
        state,where=sample()
        capture()
        take_prepared_reclaim_exit(state,where,driver=driver,nav=nav,
            hazards=tuple(read_hazards(state,where.position)),sample=sample,defend=defend,log=log)
    reclaim=bool(route_hints or prepared)
    retreat_attempts=0
    supply_rounds=0
    buff_attempts={}
    rejected_banks = []
    for attempt in range(45):
        state=capture()
        if state.player.in_combat:
            state=defend(state)
            supply_rounds=0
            continue
        show_activity_priority(driver, 'resources')
        state,where=sample()
        if getattr(state,'swimming',None) is True:
            if leave_deep_water(where,sample=sample,driver=driver,log=log):
                continue
            if len(rejected_banks) >= 5:
                raise SupplyInterrupted('Five shore approaches failed; fresh navigation required')
            if (state.player.health>=HEALTH_GOAL*state.player.max_health and not supply_deficit_remains(state)
                    or swim_to_land(where,nav=nav,sample=sample,driver=driver,log=log,
                                    read_hazards=read_hazards,rejected=rejected_banks) is False):
                return state   # nothing to rest for, or nowhere to: carry on with the trip
            continue
        hazards=tuple(read_hazards(state,where.position))
        local=local_reclaim_threats(nav,where.map_id,where.position,hazards)
        if local and not reclaim and retreat_attempts<3:
            state,where,hazards,local=rescan_rest_site(where,local,sample,read_hazards,nav,sleep)
            if local is None:
                continue
        if local and retreat_attempts<3:
            retreat_attempts+=1
            path=plan_rest_site(nav,where.map_id,where.position,hazards,
                                route_hints=route_hints,short=not reclaim)
            if path:
                log(f'Retreating before recovery: {where.position.distance_to(path[-1]):.1f}y '
                    f'away from {len(local)} nearby potential attackers')
                report=follow_world_path(path,sample=sample,keyboard=driver.keyboard,
                    stop_requested=driver.emergency_stop_requested,
                    expected_quest_id=None,expected_map_id=where.map_id,
                    max_seconds=90,progress=log,on_aggro=defend,
                    can_traverse=lambda a,b:nav.segment_clear(where.map_id,a,b))
                if report.stopped_reason!='complete':
                    if any(x in report.stopped_reason for x in ('height/floor','No forward progress','Movement diverged','Measured movement disagrees')):
                        log('Retreat terrain changed; re-evaluating actual position')
                        continue
                    raise LiveControlError('Post-reclaim retreat interrupted: '+report.stopped_reason)
                continue
            log('No verified safer retreat yet; rechecking local patrols')
            sleep(.5)
            continue
        if local:
            # A single unavoidable nearby creature need not block recovery.
            # Never proactively pull it; react if it attacks while resting.
            log(f'{len(local)} could notice him here and there is no better place; recovering in place')
        hp=state.player.health/max(1,state.player.max_health)
        mana=state.resources.mana/max(1,state.resources.max_mana)
        buffs=state.mage_buffs
        missing=missing_self_buffs(state,buff_attempts)
        state,supply_rounds,used=round_of_supplies(state,supply_rounds,
            short=(hp<HEALTH_GOAL or mana<MANA_GOAL),capture=capture,driver=driver,
            log=log,sleep=sleep,defend=defend)
        if used:
            continue
        if missing and mana>=.45:
            name,field=missing[0]
            buff_attempts[field]=buff_attempts.get(field,0)+1
            if buff_attempts[field]>3:
                raise SupplyInterrupted(f'Could not verify self-buff {name} after three attempts; '
                    f'mana {state.resources.mana}/{state.resources.max_mana}; holding position')
            log(f'Restoring buff: {name} (attempt {buff_attempts[field]}/3)')
            state=restore_self_buff(state=state,capture=capture,driver=driver,
                                    name=name,field=field,sleep=sleep,log=log)
            if not getattr(state.mage_buffs,field,False):
                log(f'{name} not yet verified on player; reassessing mana, cooldown and nearby threats')
                supply_rounds=0
            elif supply_deficit_remains(state):
                supply_rounds=0
            continue
        if hp>=HEALTH_GOAL and mana>=MANA_GOAL and not missing:
            if buffs and buffs.knows_intellect and not buffs.intellect_active:
                log('Recovery complete: resources and armor restored; Arcane Intellect deferred after retries')
            else:
                log('Recovery complete: health, mana and learned buffs restored; resume questing')
            return state
        if mana>=MANA_GOAL and not missing and food_heals_while_moving(state,guid,driver):
            log(f'Food is still healing: HP {state.player.health}/{state.player.max_health}; resuming questing')
            return state
        log(f'Waiting for recovery: HP {state.player.health}/{state.player.max_health}, '
            f'mana {state.resources.mana}/{state.resources.max_mana}, missing buffs {[name for name,_ in missing]}')
        sleep(2)
    raise SupplyInterrupted('Post-resurrection resources not restored within recovery budget')
