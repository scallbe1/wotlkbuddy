"""Rest where nothing will walk into the drink.

Live 20261218-175956: near Captain Melrache there were two static guards and
two patrols. Arlan killed one guard, then sat down to eat and drink where the
fight ended, 15-20 yards from the camp. A patrol walked into him, pulled the
second patrol and the guard, and he died fighting three Scarlets at once.

Before any rest, every live hostile within REST_SCAN yards is counted. A
weaker enemy (ordinary, not above his level) only matters inside its own aggro
radius plus a few yards; anything stronger matters inside REST_CLEARANCE. If
any is that close he first walks back along ground he has already crossed (or
a validated route away from them) to the nearest spot clear of all of them and
of remembered patrol paths, and rests there.
"""
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.elite_avoidance import far_above, unwinnable_enemy

REST_SCAN = 60.
REST_CLEARANCE = 32.   # detection (about 18y) plus a patrol's stride
FAR_ENOUGH = 45.       # live 20261223-060120: 88 yards out of the keep to eat, and three more fights
STRONG_MARGIN = 14.    # one far above him: gone well before it could notice him (patrol_hold.STEP_AWAY)
FAR_BELOW = 5          # levels: an elite this far under him is a fight like others
REACH_MARGIN = 4.      # yards beyond a weaker enemy's own aggro radius


def aggro_radius(player, mob):
    """Where this enemy notices him: realm detection less one yard per level he is above it.

    AzerothCore Creature::GetAggroRange: detection_range plus (creature level
    minus player level), never under 5. A level 11 Ravenclaw Slave notices a
    level 16 mage at 13 yards, not 32.
    """
    from wotlkbuddy.combat import mob_roles
    detection = mob_roles.detection_yards(mob.entry) or mob_roles.default_detection_yards()
    level = getattr(mob, 'level', None)
    if not isinstance(level, int) or level <= 0:
        return detection
    return max(5., detection + level - player.level)


def weaker(player, mob):
    """An enemy he fights whenever it comes: ordinary, not above his level."""
    level = getattr(mob, 'level', None)
    return (isinstance(level, int) and 0 < level <= player.level
            and getattr(mob, 'classification', 'normal') in ('normal', 'unknown')
            and not unwinnable_enemy(player, mob))


def clearance(player, mob):
    """How far to rest from this enemy: just outside its reach if weaker, else REST_CLEARANCE or more."""
    if far_above(player, mob):
        return max(REST_CLEARANCE, aggro_radius(player, mob) + STRONG_MARGIN)
    return aggro_radius(player, mob) + REACH_MARGIN if weaker(player, mob) else REST_CLEARANCE


def floor_distance(a, b):
    from wotlkbuddy.questing.isolation import floor_distance as gap
    return gap(a, b)


def live_threats(state, where, driver):
    scan = getattr(driver, 'rest_threats', None)
    if not callable(scan):
        return ()
    from wotlkbuddy.live.world_position import observed_race_token, passive_creature
    race = observed_race_token(state)
    try:
        rows = scan(state, where.position, REST_SCAN)
    except Exception as exc:  # a failed scan must never block the rest itself
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        return ()
    return tuple(m for m in rows if getattr(m, 'health', 1) and not passive_creature(m, race_token=race))


def rest_spot(state, where, threats, *, driver, nav, log):
    """A validated (map_id, point, path) clear of every threat, or None."""
    from wotlkbuddy.questing.hunt_terrain import retreat_candidates
    from wotlkbuddy.questing.hunt_routes import path_avoids_pack
    from wotlkbuddy.questing.elite_avoidance import patrol_path_clear, remembered_patrols
    from wotlkbuddy.live.world_travel import validate_nav_path
    points = [m.position for m in threats]
    anchors = getattr(getattr(driver, 'hunt_terrain', None), 'anchors', ())
    patrols = remembered_patrols(driver, where.map_id)
    for map_id, point in retreat_candidates(list(anchors), state, where, driver, nav, log):
        if map_id != where.map_id or not 6 <= where.position.distance_to(point) <= FAR_ENOUGH:
            continue
        if any(floor_distance(point, m.position) < clearance(state.player, m) for m in threats):
            continue
        try:
            path = validate_nav_path(nav.find_path(map_id, where.position, point),
                                     where.position, point, max_distance=120, max_step=9)
        except (OSError, ValueError, RuntimeError, TimeoutError, LiveControlError):
            continue
        if path and path_avoids_pack(path, points, radius=15) and patrol_path_clear(path, patrols):
            return map_id, point, path
    return None


def patrol_due(driver, where, mob, player, seconds=30.):
    """Its realm route brings it into sight of him before the meal is over."""
    from wotlkbuddy.questing.patrol_walk import coming
    return coming(driver, getattr(where, 'map_id', None), mob, where.position,
                  aggro_radius(player, mob) + 1., within=seconds) is not None


def away_from(strong, state, where, *, location, driver, nav, log):
    """Out of sight of what is far above him, whatever else stands around; no meal beside its path."""
    from wotlkbuddy.live.world_travel import follow_world_path
    from wotlkbuddy.questing.capture_session import smooth_walk
    from wotlkbuddy.questing.elite_avoidance import remember_patrol, remembered_patrols
    from wotlkbuddy.questing.elite_evacuation import evacuation_path
    for m in strong:
        remember_patrol(driver, m.guid, m.position, where.map_id, entry=m.entry)
    names = ', '.join(f'{m.entry} (level {m.level}) at {m.position.distance_to(where.position):.0f}y' for m in strong)
    path = evacuation_path(nav, where, remembered_patrols(driver, where.map_id), guard=lambda: None,
                           anchors=tuple(getattr(getattr(driver, 'hunt_terrain', None), 'anchors', ())))
    if path is None:
        log(f'Too strong for him: {names}; no way out of its sight found from here')
        return state
    log(f'Too strong for him: {names}; going {where.position.distance_to(path[-1]):.0f}y away, out of its sight')
    kind = getattr(driver, 'hunt_travel_kind', None)
    driver.hunt_travel_kind = 'elite_evacuation'
    try:
        report = follow_world_path(path, sample=location, max_seconds=60,
                                   **smooth_walk(driver=driver, nav=nav, map_id=where.map_id, log=log))
    finally:
        driver.hunt_travel_kind = kind
    reason = getattr(report, 'stopped_reason', 'complete')
    if reason != 'complete':
        log(f'The walk out of its sight stopped ({reason})')
    return location()[0]


def elite_rounds(driver, where, player):
    """Where an elite he has met walks past this place, as if it stood there.

    Live 20270101-023137: Rocklance (a rare elite, 1158 health to his 302) goes round the Stagnant Oasis. He
    sat down to eat on its round, out of sight of it, and it killed him there twice in fifteen minutes.
    """
    from types import SimpleNamespace as NS
    from wotlkbuddy.navigation.crowd_model import load_crowd
    from wotlkbuddy.questing.isolation import route_legs
    found = []
    for guid, entry in (getattr(driver, 'elite_entries', None) or {}).items():
        kind = load_crowd()[0].get(entry)
        if kind is None or kind.rank == 0 or kind.minlevel < player.level-FAR_BELOW:
            continue
        points = [p for leg in route_legs(driver, getattr(where, 'map_id', None), entry) or () for p in leg]
        found += [NS(guid=guid, entry=entry, name='', position=p, level=kind.maxlevel, classification='elite', health=None)
                  for p in points if p.distance_to(where.position) <= REST_SCAN]
    return tuple(found)


def withdraw_to_rest(state, *, location, driver, nav, log):
    """Walk out of reach of every live hostile before sitting down."""
    if state.player.in_combat or state.player.dead or nav is None:
        return state
    from wotlkbuddy.questing.sight import walled
    _, where = location()
    if getattr(state, 'swimming', None) is True:
        # No food, water or bandage in the water. Live 20261229-213958: he stood in the gully's
        # pool at 144 of 665 health, five meals were put off 'until ashore', and he pulled the next one.
        from wotlkbuddy.questing.recovery_rest import swim_to_land
        swim_to_land(where, nav=nav, sample=location, driver=driver, log=log, rejected=[],
                     read_hazards=lambda s, _: tuple(m.position for m in live_threats(s, where, driver)))
        state, where = location()
        if state.player.in_combat or state.player.dead:
            return state
    rounds = elite_rounds(driver, where, state.player)
    threats = (*live_threats(state, where, driver), *rounds)
    near = [m for m in threats
            if (floor_distance(m.position, where.position) < clearance(state.player, m)
                and not walled(getattr(where, 'map_id', None), where.position, m.position))
            or m not in rounds and patrol_due(driver, where, m, state.player)]
    if not near:
        weak = [m for m in threats if floor_distance(m.position, where.position) < REST_CLEARANCE]
        if weak:
            # Live 20261219-024108 (the Agamand crypt) and 20261220-040351
            # (Ivar's house): after each easy fight he walked 26-50 yards
            # back to drink because weaker enemies stood 13-30 yards off.
            # They notice him only inside their own aggro radius.
            log(f'Rest: {len(weak)} weaker enemies nearby, all outside their own reach; '
                'resting here, defense armed')
        return state
    names = ', '.join(f'{m.entry} at {m.position.distance_to(where.position):.0f}y' for m in near)
    strong = [m for m in near if m not in rounds and (far_above(state.player, m) or unwinnable_enemy(state.player, m))]
    if strong:
        return away_from(strong, state, where, location=location, driver=driver, nav=nav, log=log)
    from wotlkbuddy.questing.isolation import quiet_trail
    back = quiet_trail(driver, getattr(where, 'map_id', None), where.position, threats,
                       lambda m: clearance(state.player, m))
    # Back the way he came first: it is cleared, and on the way (live
    # 20261222-170712: no spot found in the keep, so he drank in the open 12
    # yards from two Raging Rot Hides, and died there).
    spot = ((where.map_id, back[-1], tuple(back)) if back
            else rest_spot(state, where, threats, driver=driver, nav=nav, log=log))
    if spot is None:
        log(f'Rest: {len(near)} live hostile(s) within {REST_CLEARANCE:.0f}y ({names}) and no '
            'validated spot clear of them; resting here with defense armed')
        return state
    _, point, path = spot
    log(f'Rest: {len(near)} live hostile(s) within {REST_CLEARANCE:.0f}y ({names}); walking '
        f'{where.position.distance_to(point):.0f}y back to rest out of their reach')
    from wotlkbuddy.live.world_travel import follow_world_path
    from wotlkbuddy.questing.capture_session import smooth_walk
    report = follow_world_path(path, sample=location, max_seconds=60,
                               **smooth_walk(driver=driver, nav=nav, map_id=where.map_id, log=log))
    reason = getattr(report, 'stopped_reason', 'complete')
    if reason != 'complete':
        log(f'Rest: walk out of reach stopped ({reason}); resting where he stands')
    return location()[0]


def quest_corpse_first(state, driver, capture):
    """Loot a quest kill's corpse before any meal, walk or rest.

    The operator: 'you absolutely need to loot a named mob's body before doing
    anything else.' Live 20261220-043231: Ivar the Foul died, the next cycle
    ate and drank first, and the head despawned with the corpse.
    """
    from wotlkbuddy.questing.encounter_loot import QUEST_LOOT_HEALTH, quest_loot_pending
    drain = getattr(driver, 'drain_encounter_loot', None)
    sync = getattr(driver, 'sync_kills', None)
    if callable(sync) and getattr(state, 'recent_kills', None) is not None:
        sync(state)      # a kill seen only in the combat log is a corpse too
    if (not callable(drain) or getattr(driver, '_draining_quest_corpse', False)
            or state.player.in_combat or state.player.dead or not quest_loot_pending(driver)
            or state.player.health < QUEST_LOOT_HEALTH * max(1, state.player.max_health)):
        return state
    driver._draining_quest_corpse = True
    try:
        drain(state)
    finally:
        driver._draining_quest_corpse = False
    return capture()


def withdraw_now(state, driver, capture):
    """Out of the water and out of reach, by the walk the run has bound."""
    withdraw = getattr(driver, 'withdraw_before_rest', None)
    if not callable(withdraw) or getattr(driver, '_withdrawing_to_rest', False):
        return state
    driver._withdrawing_to_rest = True
    try:
        withdraw(state)
    finally:
        driver._withdrawing_to_rest = False
    return capture()


def before_meal(state, driver, health_goal, mana_goal, capture):
    """Loot a quest corpse first, then withdraw when this meal will sit him down."""
    state = quest_corpse_first(state, driver, capture)
    res = state.resources
    hungry = state.player.health < health_goal*max(1, state.player.max_health)
    thirsty = res is not None and res.mana < mana_goal*max(1, res.max_mana)
    return withdraw_now(state, driver, capture) if hungry or thirsty else state


def hostiles_within(driver, state, yards):
    """Live hostile creatures within `yards` of him (empty when unreadable)."""
    locate = getattr(driver, 'rest_location', None)
    if not callable(locate):
        return ()
    try:
        _, where = locate()
    except Exception as exc:
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        return ()
    return tuple(m for m in live_threats(state, where, driver)
                 if floor_distance(m.position, where.position) <= yards)


def camp_ready(driver, state, log):
    """Near live hostiles, 'enough for the next fight' means rested for a camp pull.

    Live 20261218-204542: after a Friar he had 171 of 591 mana, called it
    enough, walked on and was face-pulled by her partner. Within REST_SCAN of
    a live hostile he rests to the camp-pull level before moving on.
    """
    from wotlkbuddy.questing.patrol_hold import camp_levels
    near = hostiles_within(driver, state, REST_SCAN)
    res = state.resources
    if not near or res is None:
        return True
    # The next pull is one of them, not all at once: rest for the toughest
    # single one. Live 20261221: 'resting to 90% health / 85% mana' after
    # nearly every fight because four camp mobs stood within 60 yards; the operator
    # fights the next one at a quarter of his mana (demo 20261221-125252).
    need_hp, need_mana = max(camp_levels(state.player, (m,)) for m in near)
    if (state.player.health >= need_hp * state.player.max_health
            and res.mana >= need_mana * res.max_mana):
        return True
    log(f'{len(near)} live hostile(s) within {REST_SCAN:.0f}y; resting to '
        f'{need_hp:.0%} health / {need_mana:.0%} mana before moving on '
        f'(now {state.player.health}/{state.player.max_health}, {res.mana}/{res.max_mana})')
    return False
