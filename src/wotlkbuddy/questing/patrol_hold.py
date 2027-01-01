"""Let a patrol come to the pull instead of walking into its path.

Live 20261218-183533: Arlan walked up to 33 yards from Captain Melrache
while a Scarlet Friar patrol was 23 yards away; it walked into him, a
Neophyte joined, and he died. The patrol should have been pulled as it
walked past, from where he stood, with a step back if it was going to bring
company.

Before each advance the threat scan now looks for patrols (movement he has
seen, or a realm waypoint route) whose position or route lies within
HOLD_REACH of where he is about to walk. If there is one he stops and
watches it for up to HOLD_SECONDS:

* it comes into Fireball range and would fight alone (or with one partner):
  it becomes the next pull, and the scan pulls it from where he stands;
* it would bring more than that to where he stands: he steps back out of
  everyone's reach first;
* it walks away from his route: he carries on;
* it disappears or the hold times out: he carries on, and says so.
"""
from time import monotonic

HOLD_REACH = 25.
LOOK_YARDS = 50.
PULL_RANGE = 33.
HOLD_SECONDS = 20.
# A patrol two or more levels below him is watched only this long: live
# 20261221 (Rot Hide Brutes, 17, at 19) he stood 30 s for a 'clean pull' that
# never came, then fought the same brutes anyway. The operator: resolve these faster.
WEAKER_HOLD_SECONDS = 8.
AHEAD_YARDS = 35.
REHOLD_SECONDS = 25.


def route_ahead(origin, path, limit=AHEAD_YARDS):
    points, travelled, last = [], 0., origin
    for p in path:
        travelled += last.distance_to(p)
        if travelled > limit:
            break
        points.append(p)
        last = p
    return points or list(path[:1])


def reach_to_route(driver, map_id, mob, spots):
    from wotlkbuddy.questing.isolation import route_legs, floor_distance, floor_segment_gap
    gap = min(floor_distance(mob.position, p) for p in spots)
    for a, b in route_legs(driver, map_id, mob.entry):
        gap = min(gap, *(floor_segment_gap(p, a, b) for p in spots))
    return gap


def whole_fight(chosen, enemies, origin, *, player, driver, map_id):
    """Who comes when he pulls `chosen`, counted as the fight check counts it.

    Live 20261228-000131: Rocklance, a level 17 rare elite, was 'alone' here and
    'three would come' there, his two gray Kolkar left out. So he walked up to
    him three times, was refused three times, and had all three on him.
    """
    from wotlkbuddy.questing.fight_verdict import with_gray_helpers
    from wotlkbuddy.questing.isolation import forecast
    return with_gray_helpers(forecast(chosen, enemies, origin, player=player, driver=driver, map_id=map_id),
                             enemies, player)


def patrols_in_the_way(driver, map_id, enemies, origin, spots, player=None):
    from wotlkbuddy.questing.isolation import apart, is_patrol
    from wotlkbuddy.questing.encounter import gray_to
    from wotlkbuddy.questing.sight import in_view
    recent = getattr(driver, 'patrol_hold_released', None) or {}
    out = []
    for m in enemies:
        # A patrol on another floor cannot see him or come to him from there;
        # when he reaches its floor the scan there decides.
        if (m.position.distance_to(origin) > LOOK_YARDS or apart(m.position, origin)
                or not is_patrol(driver, map_id, m)
                or (player is not None and gray_to(player, m))
                or not in_view(map_id, (m,), (origin, *spots))
                or monotonic() - recent.get(m.guid, -1e9) < REHOLD_SECONDS):
            continue
        if reach_to_route(driver, map_id, m, (origin, *spots)) <= HOLD_REACH:
            out.append(m)
    return sorted(out, key=lambda m: m.position.distance_to(origin))


def release(driver, guid):
    memory = getattr(driver, 'patrol_hold_released', None)
    if not isinstance(memory, dict):
        memory = {}
        driver.patrol_hold_released = memory
    memory[guid] = monotonic()


def hold_seconds(player, patrol):
    level = getattr(patrol, 'level', None)
    mine = getattr(player, 'level', None)
    if isinstance(level, int) and isinstance(mine, int) and level <= mine - 2:
        return WEAKER_HOLD_SECONDS
    return HOLD_SECONDS


def pull_at_once(driver, state, patrol, enemies, origin, map_id, log):
    """In range, in sight, and with whoever joins it a fight he takes: open now.

    Live 20261222-170712: he stood in the keep watching a Raging Rot Hide 18
    yards off until it walked into him.
    """
    from wotlkbuddy.questing.isolation import engage_limit, remember_choice
    from wotlkbuddy.questing.sight import no_shot
    gap = patrol.position.distance_to(origin)
    if gap > PULL_RANGE or no_shot(map_id, origin, patrol.position):
        return False
    fight = whole_fight(patrol, enemies, origin, player=state.player, driver=driver, map_id=map_id)
    if fight.count > engage_limit(state.player, (patrol, *fight.joiners)):
        return False
    remember_choice(driver, patrol)
    log(f'Patrol {getattr(patrol, "name", None) or patrol.entry} {gap:.0f}y away in the open '
        f'({fight.count} in that fight); pulling it now, not waiting for it')
    return True


def hold_for_patrol(state, *, driver, player_position, path_ahead, fresh, log, now=monotonic):
    """Stop and let a nearby patrol come to a clean pull. Returns the newest state."""
    from wotlkbuddy.questing.isolation import (engage_limit, note_positions,
                                               remember_choice)
    from wotlkbuddy.questing.defense import note_opened
    from wotlkbuddy.questing.fight_verdict import fits
    awareness = getattr(driver, 'awareness', None)
    if (awareness is None or state.player.in_combat or not path_ahead
            or getattr(driver, 'hunt_travel_kind', None) == 'retreat'
            or getattr(driver, '_withdrawing_to_rest', False)):
        return state
    where = player_position
    origin, map_id = where.position, where.map_id
    spots = route_ahead(origin, list(path_ahead))
    try:
        state, enemies, _ = awareness.survey(state, where, probe=False)
    except Exception as exc:  # a failed read never stops travel by itself
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        return state
    note_positions(driver, enemies)
    waiting = patrols_in_the_way(driver, map_id, enemies, origin, spots, state.player)
    if not waiting or state.player.in_combat:
        return state
    patrol = waiting[0]
    from wotlkbuddy.questing.isolation import outclassed
    if outclassed(state.player, (patrol,)):
        # Live 20261219-024108: a level 10 Ancestor patrol 'would bring
        # company', and stepping back walked him 42 yards up out of the crypt.
        # A patrol this far below him is a fight he wins when it comes: no
        # holding, no stepping back; the camp boundary picks the pulls.
        return state
    name = getattr(patrol, 'name', None) or patrol.entry
    from wotlkbuddy.questing.elite_avoidance import far_above
    if far_above(state.player, patrol):
        return let_it_pass(state, patrol, driver=driver, where=where, spots=spots, fresh=fresh, log=log, now=now)
    from wotlkbuddy.questing.isolation import weaker
    gap = patrol.position.distance_to(origin)
    if weaker(state.player, patrol) and gap > PULL_RANGE + 8 and patrol.position.distance_to(spots[-1]) >= gap:
        # The operator 20261221: at the keep he kept stopping for Rot Hide Brutes
        # (16-17, he was 19) on their loops far behind him, and fought them
        # instead of going on. A weaker patrol that far off and not ahead
        # does not stop him; the next scan handles it if it comes close
        # (Melrache's friar was 23 yards away).
        return state
    from wotlkbuddy.combat.mob_roles import role_of
    if weaker(state.player, patrol) and role_of(patrol.entry) != 'healer':
        # The operator's climb (demo 20261221-182902) never waits for a patrol: he
        # opens within two seconds of stopping. When this fight is one he
        # takes with whoever comes along, the camp boundary pulls it as soon
        # as it is in reach; watching it adds nothing. A healer
        # patrol (Melrache's Scarlet Friars) is still waited for.
        now_fight = whole_fight(patrol, enemies, origin, player=state.player, driver=driver, map_id=map_id)
        if fits(state.player, (patrol, *now_fight.joiners)):
            return state
    if role_of(patrol.entry) != 'healer' and pull_at_once(driver, state, patrol, enemies, origin, map_id, log):
        return state
    log(f'Patrol ahead: {name} {patrol.guid} {patrol.position.distance_to(origin):.0f}y away '
        f'crosses where he is walking; holding here to pull it as it comes, not walking into it')
    # Company he does not take on: watched for the full time, not the short look a weaker one gets.
    first = whole_fight(patrol, enemies, origin, player=state.player, driver=driver, map_id=map_id)
    hold = (HOLD_SECONDS if first.count > engage_limit(state.player, (patrol, *first.joiners))
            else hold_seconds(state.player, patrol))
    deadline, last_gap, receding = now() + hold, None, 0
    while now() < deadline:
        state = fresh(state, .5)
        if not state.player.in_combat:
            state, enemies, _ = awareness.survey(state, where, probe=False)
        if state.player.in_combat:
            note_opened(driver, patrol.guid)     # the one he waited for has come
            return state
        note_positions(driver, enemies)
        current = next((e for e in enemies if e.guid == patrol.guid), None)
        if current is None:
            missing = getattr(driver, '_patrol_missing', 0) + 1
            driver._patrol_missing = missing
            if missing < 4:
                continue
            driver._patrol_missing = 0
            log(f'Patrol {name} out of sight for 2s; carrying on')
            release(driver, patrol.guid)
            return state
        driver._patrol_missing = 0
        gap = current.position.distance_to(origin)
        fight = whole_fight(current, enemies, origin, player=state.player, driver=driver, map_id=map_id)
        most = engage_limit(state.player, (current, *fight.joiners))
        if gap <= PULL_RANGE and fight.count <= most:
            remember_choice(driver, current)
            log(f'Patrol {name} {gap:.0f}y away and would fight '
                f'{"alone" if fight.count == 1 else f"with {fight.count - 1} other(s)"}; pulling it from here')
            return state
        approaching = last_gap is not None and gap < last_gap - .3
        # Live 20261219-010719: the crypt's Rotting Ancestor patrol walks its
        # loop among wandering Ancestors on the floors below. Seen 37-40 yards
        # off with company around it, he stepped back 40-50 yards each time,
        # four times, though it never came up to him. Step back only from a
        # patrol that is actually walking toward him.
        if fight.count > most and (gap <= SAFE_GAP or gap <= PULL_RANGE + 8 and approaching):
            withdraw = getattr(driver, 'withdraw_before_rest', None)
            log(f'Patrol {name} would bring company here ({", ".join(fight.reasons)}); '
                'stepping back before it arrives')
            if callable(withdraw):
                driver._withdrawing_to_rest = True
                try:
                    return withdraw(state)
                finally:
                    driver._withdrawing_to_rest = False
            return state
        receding = receding + 1 if last_gap is not None and gap > last_gap + .3 else 0
        last_gap = gap
        if receding >= 3 and reach_to_route(driver, map_id, current, spots) > HOLD_REACH:
            log(f'Patrol {name} walking away from his route ({gap:.0f}y); carrying on')
            release(driver, patrol.guid)
            return state
    log(f'Patrol {name}: no clean pull after {hold:.0f}s of watching; carrying on with defense armed')
    release(driver, patrol.guid)
    return state


def let_it_pass(state, patrol, *, driver, where, spots, fresh, log, now=monotonic):
    """One far above him: watch it from here, and be gone before it can see him. Never a pull."""
    from wotlkbuddy.questing.elite_avoidance import remember_patrol
    from wotlkbuddy.questing.isolation import note_positions
    from wotlkbuddy.questing.planned_route import elite_radius
    from wotlkbuddy.questing.patrol_walk import coming
    origin, map_id = where.position, where.map_id
    name = getattr(patrol, 'name', None) or patrol.entry
    reach = elite_radius(patrol.entry, map_id, state.player.level)
    log(f'{name} (level {patrol.level}) is far too strong and walks past here, '
        f'{patrol.position.distance_to(origin):.0f}y away; keeping out of its sight')
    deadline, current = now() + HOLD_SECONDS, patrol
    while current is not None:
        remember_patrol(driver, current.guid, current.position, map_id, entry=current.entry)
        if (current.position.distance_to(origin) <= reach + STEP_AWAY
                or coming(driver, map_id, current, origin, reach, within=AWAY_SECONDS)):
            withdraw = getattr(driver, 'withdraw_before_rest', None)
            if not callable(withdraw):
                return state
            driver._withdrawing_to_rest = True
            try:
                return withdraw(state)
            finally:
                driver._withdrawing_to_rest = False
        if reach_to_route(driver, map_id, current, spots) > reach or now() >= deadline:
            break       # its round does not cross his way; the route checks keep watching it
        state = fresh(state, .5)
        if state.player.in_combat:
            return state
        state, enemies, _ = driver.awareness.survey(state, where, probe=False)
        note_positions(driver, enemies)
        current = next((e for e in enemies if e.guid == patrol.guid), None)
    return state


STEP_AWAY = 8.        # yards: he leaves this long before it could notice him
AWAY_SECONDS = 12.
SAFE_GAP = 22.        # never walk this close to a live hostile he is not fighting
CAMP_HEALTH = .85     # every camp pull starts rested: a patrol may join mid-fight
CAMP_MANA = .75
WEAK_HEALTH = .60     # ...unless everything around is three or more levels below him
WEAK_MANA = .50


def camp_levels(player, mobs):
    """(health, mana) fractions to start the next pull with: the one fight check's table."""
    from wotlkbuddy.questing.fight_verdict import needs
    return needs(player, tuple(mobs))


STEP_AHEAD = 15.      # scans come every few yards; judge only the next stretch
BOUNDARY_WAIT = 30.
ALONE_WAIT = 12.      # for a pair that moves about to part: a wanderer walks every four to ten seconds
WEAK_GAP_TEXT = 'each 3+ levels below him'


def announce_plan(driver, state, enemies, origin, map_id, log, now):
    """Say the plan when the camp changes, not on every step of the walk."""
    key = tuple(sorted(e.guid for e in enemies))
    last = getattr(driver, 'camp_plan_said', None)
    if last and last[0] == key and now() - last[1] < 45:
        return
    driver.camp_plan_said = (key, now())
    log(camp_plan(driver, state, enemies, origin, map_id))


def camp_plan(driver, state, enemies, origin, map_id):
    """The camp in words: guards, patrols, and the order he will take them."""
    from wotlkbuddy.questing.isolation import describe, engage_limit, is_patrol, isolated_choice
    from wotlkbuddy.questing.encounter import gray_to
    from wotlkbuddy.questing.isolation import apart
    live = [e for e in enemies if not gray_to(state.player, e)]
    below = [e for e in live if apart(e.position, origin)]
    live = [e for e in live if not apart(e.position, origin)]
    guards = [e for e in live if not is_patrol(driver, map_id, e)]
    patrols = [e for e in live if is_patrol(driver, map_id, e)]
    near = lambda m: m.position.distance_to(origin)
    order, left = [], list(live)
    while left and len(order) < 8:
        # Nearest fight first: the walk meets the camp from this side.
        pick = next((p for p in (isolated_choice([m], origin, player=state.player, driver=driver,
                                                 map_id=map_id) and whole_fight(m, left, origin,
                                 player=state.player, driver=driver, map_id=map_id)
                                 for m in sorted(left, key=near))
                     if p and p.count <= engage_limit(state.player, (p.chosen, *p.joiners))), None)
        if pick is None:
            break
        order.append(f'{getattr(pick.chosen, "name", None) or pick.chosen.entry}'
                     + (' (patrol, as it passes)' if is_patrol(driver, map_id, pick.chosen) else '')
                     + (f' with {pick.count - 1} more' if pick.count > 1 else ''))
        gone = {pick.chosen.guid, *(j.guid for j in pick.joiners)}
        left = [e for e in left if e.guid not in gone]
    rest = (f'; then {len(left)} that cannot be split yet: '
            + ', '.join(describe(m, driver, map_id, origin) for m in left)) if left else ''
    return (f'Camp plan: {len(guards)} standing guard(s) '
            f'[{"; ".join(describe(m, driver, map_id, origin) for m in sorted(guards, key=near)) or "none"}], '
            f'{len(patrols)} patrol(s) '
            f'[{"; ".join(describe(m, driver, map_id, origin) for m in sorted(patrols, key=near)) or "none"}]; '
            f'{len(below)} on another floor (no line of sight; not counted); '
            f'order: {" -> ".join(order) or "none from here"}{rest}; rest to '
            f'{camp_levels(state.player, live)[0]:.0%} health / {camp_levels(state.player, live)[1]:.0%} '
            'mana out of reach between pulls')


def blockers(driver, state, enemies, origin, spots, map_id=None):
    """Live enemies that walking the next stretch would pull, outside the target group."""
    from wotlkbuddy.navigation.assist import call_yards, helps
    from wotlkbuddy.questing.encounter import gray_to
    from wotlkbuddy.questing.sight import visible_gap
    quest = set(getattr(driver, 'active_quest_entries', ()) or ())
    targets = [e for e in enemies if e.entry in quest]
    out = []
    for m in enemies:
        if gray_to(state.player, m) or m.entry in quest:
            continue
        if any(helps(m.entry, t.entry) and t.position.distance_to(m.position) <= call_yards(m.entry, t.entry) for t in targets):
            continue   # the objective's own guard: its pull plan (with a sheep) handles it
        # Behind a wall or under the floor of this stretch: not in the way.
        if visible_gap(map_id, m.position, (origin, *spots)) < SAFE_GAP:
            out.append(m)
    return out


PULL_REACH = 33.


def ready_for(state, group):
    """The fight check would take these now, should they all come."""
    from wotlkbuddy.questing.fight_verdict import bars, fits, limit_now, rested_for
    return (fits(state.player, group) and len(group) <= limit_now(state, group)
            and rested_for(state.player, state.resources, group, bars(state, group)))


def round_the_corner(state, driver, enemies, blocking, origin, spots, map_id, log, patient=False, tried=()):
    """Step to where he can see them when what waits there is a fight he takes.

    Indoors the operator opens from 3 to 23 yards, as soon as he comes round the
    corner. Standing before it, nothing can be pulled, so waiting there for
    'a pull of two or fewer' could only time out. tried: he could not open on these
    from here either. The wall data has no hills: live 20261229-205838 a lone Boiling
    Elemental behind a rise kept him stepping forward and back for 14 minutes.
    """
    from wotlkbuddy.questing.isolation import arrival, on_the_move
    from wotlkbuddy.questing.sight import no_shot
    if not blocking or not all(m.guid in tried or no_shot(map_id, origin, m.position) for m in blocking):
        return False
    close = arrival(enemies, spots[0], player=state.player, driver=driver, map_id=map_id) if spots else ()
    if patient and len(close) > 1 and on_the_move(driver, map_id, close):
        return False
    if close and not ready_for(state, close):
        return False
    log('Camp ahead: ' + ', '.join(getattr(m, 'name', None) or str(m.entry) for m in blocking)
        + ' round the corner, out of sight from here; '
        + (f'stepping out to fight {len(close)}' if close else 'taking the next step, outside their reach'))
    return True


def not_yet_in_reach(state, driver, enemies, blocking, origin, spots, map_id, log):
    """Walk on when nothing in the way can be pulled from here, but the next step is safe.

    Live 20261218-205950: a Neophyte 34 yards off (one past the pull range)
    stopped the walk for two minutes, and at the crypt the Ancestors on the
    floor below stopped it for twenty: none could be pulled from where he
    stood, so 'no pull of two or fewer from here' repeated until the route
    gave up. If every enemy in the way is out of Fireball range or on another
    floor, and the next waypoint is outside everyone's aggro reach, the step
    is taken and the next scan, closer or on their floor, picks the pull. Live
    20261226-225639: a lone Lurker 39 yards off that would notice him one step on
    is a fight he takes, so that step is taken too.
    """
    from wotlkbuddy.questing.isolation import apart, arrival
    if any(not apart(m.position, origin) and m.position.distance_to(origin) <= PULL_REACH
           for m in blocking):
        return False
    step = spots[0] if spots else origin
    close = arrival(enemies, step, player=state.player, driver=driver, map_id=map_id)
    if close and not ready_for(state, close):
        return False
    log('Camp ahead: ' + ', '.join(
        f'{getattr(m, "name", None) or m.entry} {m.position.distance_to(origin):.0f}y'
        + (' (another floor)' if apart(m.position, origin) else '') for m in blocking)
        + ' cannot be pulled from here; taking the next step, '
        + (f'ready for the {len(close)} who may notice' if close else 'outside their reach')+', to where they can')
    return True


def weak(player, mobs):
    """Enemies he walks past and fights if they come: a fight the one check takes,
    all of them on average more than three levels below him. Never three: those
    are taken one at a time (the operator, 20261222)."""
    from wotlkbuddy.questing.fight_verdict import fits
    from wotlkbuddy.questing.isolation import outclassed
    return len(mobs) <= 2 and fits(player, mobs) and outclassed(player, mobs)


def fair_pull(driver, state, reachable, enemies, origin, map_id):
    """The smallest pull here that the one fight check takes, or None."""
    from wotlkbuddy.questing.fight_verdict import fits
    from wotlkbuddy.questing.isolation import isolated_choice
    if not reachable:
        return None
    pick = isolated_choice(reachable, origin, player=state.player, driver=driver, map_id=map_id, fair=True)
    if pick is None:
        return None
    pick = whole_fight(pick.chosen, enemies, origin, player=state.player, driver=driver, map_id=map_id)
    return pick if fits(state.player, (pick.chosen, *pick.joiners)) else None


def camp_boundary(state, *, driver, player_position, path_ahead, fresh, log, now=monotonic):
    """Do not walk into a camp: pull what stands in the way one fight at a time.

    Live 20261218-190850: the corridor scan kept 'deferring' the Friar and the
    Vanguard as off the route and walked on until four Scarlets, two of them
    healers, were on him. Now any live enemy within SAFE_GAP of the next
    stretch stops the walk. The inventory names the enemy he can fight alone
    or in a pair from here and the scan pulls it; patrols are waited for; only
    a weak group (four or more levels below him) is walked past as before.
    """
    from wotlkbuddy.questing.isolation import (isolated_choice, may_come, note_positions, floor_distance,
                                               on_the_move, remember_choice)
    from wotlkbuddy.questing.fight_verdict import bars, limit_now, want_potions
    from wotlkbuddy.questing.patrol_walk import second_look
    from wotlkbuddy.live.control import LiveControlError
    awareness = getattr(driver, 'awareness', None)
    if (awareness is None or state.player.in_combat or not path_ahead
            or getattr(driver, 'hunt_travel_kind', None) == 'retreat'
            or getattr(driver, '_withdrawing_to_rest', False)):
        return state
    where = player_position
    origin, map_id = where.position, where.map_id
    spots = route_ahead(origin, list(path_ahead), STEP_AHEAD)
    deadline, announced, looked = now() + BOUNDARY_WAIT, False, False
    alone_by = now() + ALONE_WAIT
    while True:
        try:
            state, enemies, _ = awareness.survey(state, where, probe=False)
        except Exception as exc:
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            return state
        if state.player.in_combat:
            return state
        note_positions(driver, enemies)
        blocking = blockers(driver, state, enemies, origin, spots, map_id)
        if not blocking or weak(state.player, blocking):
            return state
        if not looked and second_look(driver, map_id, enemies, origin):
            looked, state = True, fresh(state, .6)
            continue
        tried = {g: n for g, (n, t) in (getattr(driver, 'camp_pull_failures', None) or {}).items()
                 if now() - t < 120}
        failed = {g for g, n in tried.items() if n >= 3}
        reachable = [e for e in enemies if floor_distance(e.position, origin) <= 33
                     and e.guid not in failed]
        limit = lambda group: limit_now(state, group)
        pick = isolated_choice(reachable, origin, player=state.player, driver=driver, map_id=map_id,
                               limit=limit) if reachable else None
        if pick is not None:
            # Forecast against everything seen, not only what is in range.
            pick = whole_fight(pick.chosen, enemies, origin, player=state.player, driver=driver, map_id=map_id)
        if not announced:
            announce_plan(driver, state, enemies, origin, map_id, log, now)
            announced = True
        res = state.resources
        # Rest for the fight he is about to take, not for everyone in the crypt.
        fight = (pick.chosen, *pick.joiners) if pick is not None else blocking
        maybe = may_come(pick, enemies, player=state.player, driver=driver, map_id=map_id) if pick is not None else ()
        need_hp, need_mana = bars(state, (*fight, *maybe))
        most = limit_now(state, fight)
        if (res is None or state.player.health < need_hp * state.player.max_health
                or res.mana < need_mana * res.max_mana):
            log(f'Camp ahead: {state.player.health}/{state.player.max_health} health, '
                f'{getattr(res, "mana", 0)}/{getattr(res, "max_mana", 0)} mana; resting out of '
                f'reach to {need_hp:.0%}/{need_mana:.0%} before the next pull')
            driver.pull_rest_goal = need_hp, need_mana
            raise LiveControlError('Unsafe encounter: resource-gated corridor pack; '
                                   'recover and re-approach same objective')
        if (pick is not None and 1 < pick.count+len(maybe) and pick.count <= most and now() < alone_by
                and on_the_move(driver, map_id, (*fight, *maybe))):
            state = fresh(state, .5)        # they stand together now; in a moment one stands alone
            if state.player.in_combat:
                return state
            continue
        if pick is None or pick.count > most:
            if round_the_corner(state, driver, enemies, blocking, origin, spots, map_id, log,
                                patient=now() < alone_by, tried=tried):
                driver.corner_step = tuple(m.guid for m in blocking)
                return state
            if not_yet_in_reach(state, driver, enemies, blocking, origin, spots, map_id, log):
                return state
        if pick is not None and pick.count <= most:
            remember_choice(driver, pick.chosen)
            driver.camp_pull_pending = pick.chosen.guid
            driver.camp_pull_step = (spots[0] if spots else origin, tuple(enemies))
            driver.camp_pull_map = map_id
            log(f'Camp ahead: not walking on with {len(blocking)} in the way; pulling '
                f'{getattr(pick.chosen, "name", None) or pick.chosen.entry} from here '
                f'({pick.count} in that fight)')
            return state
        trio = fair_pull(driver, state, reachable, enemies, origin, map_id) if pick is None else None
        if trio is not None:
            # Live 20261219-031047: 'no pull of 2 or fewer (Rotting Ancestor,
            # Rotting Ancestor)' at full health, one floor above Dargol, after
            # winning three such fights. The best pull on offer is clearly
            # weaker melee and he is rested for it (camp_levels): take it.
            need_hp, need_mana = camp_levels(state.player, (trio.chosen, *trio.joiners))
            if (state.player.health >= need_hp * state.player.max_health
                    and res.mana >= need_mana * res.max_mana):
                remember_choice(driver, trio.chosen)
                driver.camp_pull_pending = trio.chosen.guid
                driver.camp_pull_step = (spots[0] if spots else origin, tuple(enemies))
                driver.camp_pull_map = map_id
                log(f'Camp ahead: smallest pull here is {trio.count} melee, {WEAK_GAP_TEXT}; rested, '
                    f'pulling {getattr(trio.chosen, "name", None) or trio.chosen.entry} from here')
                return state
        moving = on_the_move(driver, map_id, enemies)
        if now() >= deadline or not moving:
            note_closed(driver, map_id, blocking, now=monotonic)
            want_potions(state, driver, pull_groups(reachable, enemies, origin, state.player, driver, map_id))
            raise LiveControlError(
                f'Unsafe encounter: camp ahead has no pull of {most} or fewer from here ('
                + ', '.join(getattr(m, 'name', None) or str(m.entry) for m in blocking) + ')')
        stood_back = wait_out_of_reach(state, enemies, origin, map_id, driver, log)
        if stood_back is not None:
            return stood_back
        state = fresh(state, .5)
        if state.player.in_combat:
            return state


def wait_out_of_reach(state, enemies, origin, map_id, driver, log):
    """Fall back the way he came before waiting for a pull, or None when he stands well.

    Live 20261224-180421: he waited 14 seconds for the group at Durnholde to
    part, 18 yards from a Shadow Mage, until a Watchman walked into him and
    both were on him.
    """
    from wotlkbuddy.questing.encounter import gray_to
    from wotlkbuddy.questing.isolation import floor_distance
    from wotlkbuddy.questing.safe_rest import aggro_radius
    from wotlkbuddy.questing.sight import walled
    back = getattr(driver, 'withdraw_before_rest', None)
    near = [m for m in enemies if not gray_to(state.player, m)
            and floor_distance(m.position, origin) < aggro_radius(state.player, m) + 6.
            and not walled(map_id, origin, m.position)]
    if not near or not callable(back):
        return None
    log(f'Camp ahead: {getattr(near[0], "name", None) or near[0].entry} '
        f'{near[0].position.distance_to(origin):.0f}y away could see him here; waiting farther back')
    driver._withdrawing_to_rest = True
    try:
        moved = back(state)
    finally:
        driver._withdrawing_to_rest = False
    after = driver.combat_position(moved).position if callable(getattr(driver, 'combat_position', None)) else origin
    return moved if moved.player.in_combat or after.distance_to(origin) > 2. else None


CLOSED_SECONDS = 600.


def note_closed(driver, map_id, blocking, *, now=monotonic):
    """No pull was possible past these: the next route plan goes round them."""
    closed = getattr(driver, 'closed_camps', None)
    if isinstance(closed, list):
        stamp = now()
        closed[:] = [c for c in closed if stamp - c[0] < CLOSED_SECONDS]
        closed.extend((stamp, map_id, m.position) for m in blocking)


def pull_groups(reachable, enemies, origin, player, driver, map_id):
    """The smallest fight on offer here, whoever comes along included."""
    from wotlkbuddy.questing.sight import no_shot
    fights = [whole_fight(m, enemies, origin, player=player, driver=driver, map_id=map_id)
              for m in reachable if not no_shot(map_id, origin, m.position)]
    best = min(fights, key=lambda f: f.count, default=None)
    return (best.chosen, *best.joiners) if best else ()


def herb_beside_the_way(driver, state):
    """Pick a herb he walks past; the walk is planned again from there."""
    look, target = getattr(driver, 'look_for_herbs', None), getattr(state, 'combat_target', None)
    if (not callable(look) or target is not None and target.attackable and not target.dead     # going for it
            or getattr(driver, '_withdrawing_to_rest', False)
            or getattr(driver, 'hunt_travel_kind', None) in ('retreat', 'elite_evacuation')
            or getattr(getattr(driver, 'hunt_terrain', None), 'entrance', None) is not None):
        return
    if look(state):
        from wotlkbuddy.live.control import LiveControlError
        driver.stepped_aside = True         # not a failed try at this trip (replans)
        raise LiveControlError('Threat scan changed player position; fresh Detour replan is required')


SAME_SPOT_YARDS, SAME_SPOT_TRIES = 5., 3


def replans(driver, count, where=None):
    """One more replan of a trip, unless he only stepped aside for a herb.

    Live 20261230-190338: twelve times half a minute from the same spot with the same answer, for a quest
    giver; the operator: 'just standing around now'. The third that has not moved him ends the trip.
    """
    if where is not None:
        spot, tries = getattr(driver, 'replanned_at', None) or (where, 0)
        tries = tries+1 if count and spot.distance_to(where) <= SAME_SPOT_YARDS else 1
        driver.replanned_at = (spot if tries > 1 else where), tries
        if tries > SAME_SPOT_TRIES:
            driver.replanned_at = None
            from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
            raise EncounterRouteUnavailable(f'No way on from here after {SAME_SPOT_TRIES} looks; encounter on the only way')
    aside = getattr(driver, 'stepped_aside', False) is True
    if aside:
        driver.stepped_aside = False
    return count if aside else count+1


def before_advance(driver, state, player_position, path_ahead, fresh, log):
    """Realm route gate, patrol hold, then the camp boundary: checks before a step."""
    driver.corner_step = ()
    driver.camp_pull_pending = None
    from wotlkbuddy.questing.isolation import note_trail
    note_trail(driver, player_position.map_id, player_position.position)
    from wotlkbuddy.questing.elite_avoidance import gate_realm_route
    gate_realm_route(driver, state, player_position, path_ahead)
    state = hold_for_patrol(state, driver=driver, player_position=player_position,
                            path_ahead=path_ahead, fresh=fresh, log=log)
    if state.player.in_combat:
        return state
    herb_beside_the_way(driver, state)
    return camp_boundary(state, driver=driver, player_position=player_position,
                         path_ahead=path_ahead, fresh=fresh, log=log)


def require_camp_pull(driver, state, log):
    """End of a threat scan: the camp pull it was told to make must have happened.

    Otherwise the walk would carry him into the camp (the old 'deferring pull
    and continuing Detour'). A kill of that enemy, or any fight, counts.
    """
    from wotlkbuddy.live.control import LiveControlError
    guid = getattr(driver, 'camp_pull_pending', None)
    if guid is None:
        return state
    driver.camp_pull_pending = None
    killed = {g for _, g, _ in getattr(state, 'recent_kills', ()) or ()}
    if guid in killed or getattr(driver, 'engaged_target_guid', None) == guid:
        return state
    driver.isolation_choice = None
    failures = getattr(driver, 'camp_pull_failures', None)
    if not isinstance(failures, dict):
        failures = {}
        driver.camp_pull_failures = failures
    count, _ = failures.get(guid, (0, 0.))
    failures[guid] = (count + 1, monotonic())
    step, blocking = getattr(driver, 'camp_pull_step', None) or (None, ())
    from wotlkbuddy.questing.isolation import arrival, step_fight_ok
    close = arrival(blocking, step, player=state.player, driver=driver,
                    map_id=getattr(driver, 'camp_pull_map', None)) if step is not None else ()
    # Live 20261219-031047: five times 'could not open ... not walking into
    # the camp' beside level 11 Ancestors, two floors above Dargol. A step
    # that brings a fight he would take as a pull anyway is taken.
    if step is not None and step_fight_ok(state.player, close):
        # Live 20261219-013549: the pick on the ramp below had no line of
        # sight, and 'could not open, not walking' repeated while the next
        # step down was outside everyone's reach and would have shown it.
        log(f'Camp ahead: could not open on {guid} from here (no line of sight?); taking the next '
            'step to see them' + (' (outside every enemy\'s reach)' if not close
                                  else f'; {len(close)} enemies may come, a fight he would take as a pull'))
        return state
    log(f'Camp ahead: could not open on {guid} from here; not walking into the camp')
    raise LiveControlError('Unsafe encounter: camp pull not made from this position; not advancing into the camp')
