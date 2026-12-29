"""Live wiring for escort quests (see escort.py)."""
from time import sleep as real_sleep

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.escort import (EscortFailed, escort_memory, pending_escort,
                                        load_routes, run_escort, ESCORT_TRIES)
from wotlkbuddy.questing.ward import attackers


RESTED = .95
ESCORT_CAST_YARDS = 30.  # beyond this from the attacker he walks closer; within it he casts


def visit_rested(**visit):
    """npc_visit.visit_npc, and full health and mana first beside one who walks off when his quest is taken.

    Live 20261227-183637 he took Freedom to Ruul with two thirds of his mana,
    and the first three enemies came 37 seconds later.
    """
    from wotlkbuddy.combat.mage_supplies import maintain_mage_supplies
    from wotlkbuddy.questing.npc_visit import visit_npc
    there = visit_npc(**visit)
    if visit.get('object_giver') or visit.get('_waypoint') is not None or visit['npc_id'] not in load_routes():
        return there
    from wotlkbuddy.questing.escort_sweep import clear_the_way_for
    log = visit.get('log', lambda _: None)
    from wotlkbuddy.questing.escort_post import ambushes, find_post
    if visit['npc_id'] in ambushes() and visit.get('nav') is not None:
        from wotlkbuddy.live.world_position import verified_live_position
        find_post(visit['npc_id'], visit['nav'], verified_live_position(there, pid=visit.get('pid'))[1].map_id, log)
    if clear_the_way_for(visit['npc_id'], capture=visit['capture'], driver=visit['driver'], nav=visit.get('nav'),
                         pid=visit.get('pid'), log=log):
        there = visit_npc(**visit)
    if rested(there):
        return there
    log('Resting before he takes the escort')
    maintain_mage_supplies(capture=visit['capture'], driver=visit['driver'], log=log,
                           health_goal=RESTED, mana_goal=RESTED, restock=False)
    return visit_npc(**visit)


def rested(state):
    player, resources = state.player, state.resources
    return (player.health >= RESTED*max(1, player.max_health)
            and resources is not None and resources.mana >= RESTED*max(1, resources.max_mana))


def casting(state):
    return bool((getattr(state, 'current_cast_remaining_ms', 0) or 0)
                or (getattr(state, 'fireball_cast_remaining_ms', 0) or 0))


def into_view(path, target, hidden, least):
    """The start of `path`: at least `least` yards of it, and on to where nothing hides the target."""
    out, gone = [path[0]], 0.
    for a, b in zip(path, path[1:]):
        parts = max(1, int(a.distance_to(b)/2.))
        for i in range(1, parts+1):
            point = Vec3(*(p+(q-p)*i/parts for p, q in ((a.x, b.x), (a.y, b.y), (a.z, b.z))))
            gone += out[-1].distance_to(point)
            out.append(point)
            if gone >= least and point.distance_to(target) <= ESCORT_CAST_YARDS and not hidden(point, target):
                return out
    return out


def look_at(state, threat, *, cap, driver, log):
    """Tab finds only what is before him. Live 20261229-004432: his back to them after the
    Blink, 'could not be selected' for 17 seconds, and Piznik was dead."""
    from wotlkbuddy.questing.threat_scan import face_pick
    if state.player.target_guid == threat.guid:
        return state
    missed = getattr(driver.awareness, 'missed', None)
    if isinstance(missed, dict):
        missed.pop(threat.guid, None)
    return face_pick(state, threat.guid, (threat,), driver, lambda _, wait=.1: (real_sleep(wait), cap())[1], log,
                     driver.awareness)


def live_follow_kwargs(*, cap, driver, nav, pid, log):
    from wotlkbuddy.live.world_position import (verified_live_position,
                                                verified_nearby_creature_details)
    from wotlkbuddy.live.world_travel import follow_world_path, validate_nav_path
    from wotlkbuddy.questing.defense import defend_against_aggro
    from wotlkbuddy.combat.runtime import selected_action
    from wotlkbuddy.questing.encounter import Enemy

    if getattr(driver, 'awareness', None) is None:
        from wotlkbuddy.questing.combat_awareness import bind_combat_awareness
        bind_combat_awareness(driver, pid=pid, cap=cap, log=log)

    def position(state):
        return verified_live_position(state, pid=pid)[1]

    def observe():
        state = cap()
        return state, position(state)

    def census(state, where):
        return verified_nearby_creature_details(state, pid=pid, center=where.position, radius=50)

    def enemies(state, where):
        _, found, _ = driver.awareness.survey(state, where, probe=False)
        known = {e.guid for e in found}     # a neutral beast that attacks him is not in the survey
        return (*found, *(Enemy(m.guid, m.entry, driver.awareness.names.get(m.entry, ''), m.position, m.level,
                                'unknown', m.health, on_him=m.on_him, target=m.target)
                          for m in attackers(census(state, where)) if m.guid not in known))

    def walk(state, where, point, part=lambda path: path):
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            raise LiveControlError('Escape pressed or WoW lost focus during the escort')
        try:
            raw = nav.find_path(where.map_id, where.position, point)
            path = validate_nav_path(raw, where.position, point, max_distance=80, max_step=5) if raw else None
        except (LiveControlError, OSError, ValueError, RuntimeError, TimeoutError):
            path = None  # no usable short path this tick; look again
        if not path:
            real_sleep(.3)
            return
        follow_world_path(part(path), sample=observe, keyboard=driver.keyboard,
                          stop_requested=driver.emergency_stop_requested, expected_quest_id=None,
                          expected_map_id=where.map_id, max_seconds=15, arrival_yards=1.5,
                          progress=None, on_threat=None, on_aggro=None,
                          can_traverse=lambda a, b: nav.segment_clear(where.map_id, a, b))

    from wotlkbuddy.questing.sight import no_shot
    failed, unseen = {}, set()      # spells at each that never started; those it just happened with

    def approach(state, threat):
        """Round the corner to it. Live 20261228-030952, Gilthares Firebough: 46 Frostbolts
        in half a minute at a Marine behind one, not one of them cast, while he was beaten."""
        where = position(state)
        log(f'Escort: no line of sight to {threat.name or threat.entry}; walking until he sees it')
        walk(state, where, threat.position, lambda path: into_view(
            path, threat.position, lambda a, b: no_shot(where.map_id, a, b), 6.*max(1, failed.get(threat.guid, 0))))

    def engage(state, threat):
        where = position(state)
        if threat.guid in unseen or no_shot(where.map_id, where.position, threat.position):
            approach(state, threat)
            unseen.discard(threat.guid)
            state = cap()
            if state.player.in_combat:
                return
        state = look_at(state, threat, cap=cap, driver=driver, log=log)
        state = driver.awareness.acquire(state, threat.guid, threat.entry)
        if state.player.in_combat or state.player.target_guid != threat.guid:
            return
        if casting(state):
            real_sleep(.15)
            return
        ability = selected_action(state, opening=True)
        if ability is None:
            # No ready spell. Live 20261221-030551: during the Frostbolt's
            # cast (and its cooldown) this walked him at the worg, which broke
            # the cast; he ran up to every attacker. Only out of reach does he
            # close in; otherwise he waits for the spell.
            if position(state).position.distance_to(threat.position) > ESCORT_CAST_YARDS:
                walk(state, position(state), threat.position)
            else:
                real_sleep(.2)
            return
        face = getattr(driver, 'face_combat_target', None)
        if callable(face):
            state = face(state)        # the worg runs at Erland: turn to it before each cast
        driver.cast_action_spell(state, ability.spell_id)
        log(f'Escort: {ability.name} at {threat.name or threat.entry} via verified action key {ability.key}')
        real_sleep(.3)
        started = False
        for _ in range(12):            # stand still until the cast is out
            state = cap()
            if casting(state):
                started = True
            elif started or state.player.in_combat or _ >= 2:
                break
            real_sleep(.2)
        if started or state.player.in_combat:
            failed.pop(threat.guid, None)
        else:
            failed[threat.guid] = failed.get(threat.guid, 0)+1
            unseen.add(threat.guid)

    def defend(state):
        defend_against_aggro(initial=state, capture=cap, driver=driver, log=log)

    def halted():
        return driver.emergency_stop_requested() or not driver.wow_is_foreground()

    from wotlkbuddy.questing.escort_post import blink_there, post_finder, rest_at_post

    def to_post(state, where, spot):
        if blink_there(state, where, spot, driver=driver, nav=nav, cap=cap, log=log):
            state, where = observe()
        walk(state, where, spot)
    return dict(position=position, census=census, enemies=enemies, walk=walk,
                engage=engage, defend=defend, halted=halted, post=post_finder(position, cap, nav, log), to_post=to_post,
                rest=lambda state, npc: rest_at_post(state, npc, cap=cap, driver=driver, log=log,
                                                     attacked=lambda s: attackers(census(s, position(s)))))


def escort_visit(*, location, cap, driver, nav, db, pid, log):
    """Travel to the escort NPC from anywhere on this map, then open him."""
    from types import SimpleNamespace
    from wotlkbuddy.questing.quest_travel import visit_remote_quest_giver

    def visit(escort, profile=None):
        _, where = location()
        spawns = db.find(escort.npc_entry, where.map_id, 10)
        if not spawns:
            raise LiveControlError(f'No spawn of {escort.npc_name} ({escort.npc_entry}) on this map')
        spawn = min(spawns, key=lambda s: s.position.distance_to(where.position)).position
        giver = SimpleNamespace(name=escort.npc_name, entry=escort.npc_entry, position=spawn)
        log(f'Escort {escort.title!r}: {escort.npc_name} is '
            f'{where.position.distance_to(spawn):.0f}y away')
        return visit_remote_quest_giver(giver, location=location, driver=driver, nav=nav,
                                        visit=visit_rested, pid=pid, capture=cap, spawns=db, log=log)
    return visit


COMES_BACK = 360.           # seconds: Piznik and Kanati Greycloud are back after 300
HERE = 60.                  # yards from his place


def wait_for_him(escort, *, observe, census, defend, halted, log, sleep=real_sleep, now=None):
    """Stay until he stands there again. True when he does.

    Live 20261229-004432: thirteen minutes through a mine to Piznik, who died; two and a half
    minutes before he was back the mage left for a hand-in across the continent.
    """
    from time import monotonic
    from wotlkbuddy.questing.escort import nearest_npc
    now = now or monotonic
    state, where = observe()
    if where.position.distance_to(escort.route[0]) > HERE:
        return False
    started = now()
    log(f'Escort {escort.title!r}: waiting here for {escort.npc_name} to come back, up to {COMES_BACK/60:.0f} minutes')
    while now()-started < COMES_BACK:
        if halted():
            raise LiveControlError('Escape pressed or WoW lost focus while waiting')
        state, where = observe()
        if state.player.dead:
            return False
        if state.player.in_combat:
            defend(state)
        elif nearest_npc(census(state, where), escort.npc_entry, escort.route[0]) is not None:
            log(f'Escort {escort.title!r}: {escort.npc_name} is back')
            return True
        sleep(2.)
    return False


def nothing_to_do(profile, state, quest, map_id):
    """No plan for this quest here, or it waits for a level: an escort need not wait for it."""
    from wotlkbuddy.questing.kill_order import quest_comes_later
    from wotlkbuddy.questing.quest_ways import works
    definition = next((q for q in getattr(profile, 'quests', ()) if q.quest_id == quest.quest_id), None)
    return (definition is None or quest_comes_later(definition, quest, state.player.level)
            or not works(profile, state, quest, map_id))


def waiting_escort(args, *, profile, state, current, db):
    """The escort he would do next, or None."""
    from wotlkbuddy.questing.quest_metadata import metadata_for
    if getattr(args, 'only', 'objectives') not in ('all', 'objectives') or db is None:
        return None
    from wotlkbuddy.questing.quest_priority import active_deferrals
    memory = escort_memory(args)
    deferred = set(active_deferrals(state, getattr(args, '_quest_deferrals', None)))
    deferred |= {q.quest_id for q in state.quests if nothing_to_do(profile, state, q, current.map_id)}
    return pending_escort(state, current, metadata_for(db), memory, deferred=deferred)


def escort_at_hand(args, *, profile, state, current, db, journey):
    """The escort whose man stands here, when the hand-in to make first is a journey.

    Live 20261229-001606: Piznik five yards away with Gerenzo's Orders, and he left to hand in
    a letter 6779 yards off.
    """
    from wotlkbuddy.questing.quest_batching import CLOSE_BY
    escort = waiting_escort(args, profile=profile, state=state, current=current, db=db)
    near = escort is not None and escort.route[0].distance_to(current.position) <= journey/CLOSE_BY
    return escort if near else None


def maybe_run_escort(args, *, profile, state, current, location, cap, driver, nav, db, pid,
                     report, log):
    """Run a pending escort; True when this cycle was spent on it."""
    escort = waiting_escort(args, profile=profile, state=state, current=current, db=db)
    if escort is None:
        return False
    return run_live_escort(args, escort, profile=profile, state=state, location=location, cap=cap,
                           driver=driver, nav=nav, db=db, pid=pid, report=report, log=log)


def accepted_escort(quest_ids, db, routes=None):
    """The escort among quests just accepted at an NPC, or None."""
    from wotlkbuddy.questing.escort import escort_definition
    from wotlkbuddy.questing.quest_metadata import metadata_for
    records = getattr(metadata_for(db), 'records', None) or {}
    for quest_id in quest_ids or ():
        node = records.get(quest_id)
        escort = escort_definition(node, routes) if node is not None else None
        if escort is not None:
            return escort
    return None


def follow_accepted_escort(args, quest_ids, *, profile, location, cap, driver, nav, db, pid,
                           report, log, now=None):
    """An escort taken in an ordinary pickup starts walking at once: follow him now.

    Live: the quest catch-up took 'Escorting Erland' from Deathstalker Erland,
    who set off through the wolves while the session went back to other work.
    The escort failed behind him. Accepting the quest started the escort, so
    this counts as the first attempt and the follow begins immediately.
    """
    from time import monotonic
    escort = accepted_escort(quest_ids, db)
    if escort is None:
        return False
    state = cap()
    memory = escort_memory(args)
    key = (state.player.guid, escort.quest_id)
    memory[key] = memory.get(key, 0) + 1
    memory[('started', *key)] = (now or monotonic)()
    log(f'Escort {escort.title!r}: accepted at {escort.npc_name}, who starts walking now; '
        f'following him instead of moving on')
    return run_live_escort(args, escort, profile=profile, state=state, location=location, cap=cap,
                           driver=driver, nav=nav, db=db, pid=pid, report=report, log=log)


def run_live_escort(args, escort, *, profile, state, location, cap, driver, nav, db, pid,
                    report, log):
    memory = escort_memory(args)
    from wotlkbuddy.questing.goal_commitment import remember_goal
    remember_goal(args, state, escort.quest_id, 'escort', log)
    from wotlkbuddy.questing.quest_offers import accept_npc_offers
    follow = live_follow_kwargs(cap=cap, driver=driver, nav=nav, pid=pid, log=log)

    def observe():
        state = cap()
        return state, follow['position'](state)
    try:
        run_escort(escort, args=args, profile=profile, cap=cap, driver=driver, nav=nav, db=db,
                   pid=pid, log=log, visit=escort_visit(location=location, cap=cap, driver=driver,
                                                        nav=nav, db=db, pid=pid, log=log),
                   take=accept_npc_offers, follow_kwargs=follow,
                   comes_back=lambda: wait_for_him(escort, observe=observe, log=log,
                                                   **{k: follow[k] for k in ('census', 'defend', 'halted')}))
        report['escort'] = {'status': 'complete', 'quest_id': escort.quest_id}
    except EscortFailed as exc:
        report['escort'] = {'status': 'failed', 'quest_id': escort.quest_id, 'reason': str(exc)}
        if cap().player.in_combat or cap().player.dead:
            raise LiveControlError(str(exc)) from exc  # supervisor settles the fight or the corpse
    except LiveControlError as exc:
        key = (state.player.guid, escort.quest_id)
        log(f'Escort {escort.title!r} stopped: {exc}'
            + ('' if memory.get(key, 0) < ESCORT_TRIES else '; giving up on it this run'))
        raise
    return True
