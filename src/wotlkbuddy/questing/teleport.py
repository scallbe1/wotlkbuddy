"""Mage teleports: learned and stocked when he is in the city anyway, cast when that is quicker.

The operator 20261226: 'isn't there a portal thing he is supposed to buy too'.
Portal trainers teach them, each in its own city, so no Mage trainer visit ever
offered one. Each cast uses up a Rune of Teleportation.
"""
from functools import lru_cache
from pathlib import Path
from time import monotonic, sleep as real_sleep
from typing import NamedTuple

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError

RUNE, RUNE_PRICE = 17031, 1000
RUNES = 5                   # bought up to this many...
FEW_RUNES = 2               # ...once he has fewer than this
IN_TOWN_YARDS = 1000.       # the walk to a trainer or seller that is no special trip: the city around a landing
TELEPORT_SECONDS = 20.      # a 10 second cast and the loading screen
CAST_TIMEOUT = 45.
LANDED_YARDS = 100.
RETRY_SECONDS = 1800.
MONEY_KEPT = 5000           # copper left for repairs and flights


class Teleport(NamedTuple):
    team: str
    bit: int
    name: str
    spell: int
    level: int
    cost: int
    map_id: int
    landing: Vec3
    trainer: int
    trainer_name: str


def _rows(name):
    text = Path(__file__).with_name(name).read_text('utf-8')
    return [line.split('\t') for line in text.splitlines() if line and not line.startswith('#')]


@lru_cache(maxsize=1)
def teleports():
    return tuple(Teleport(r[0], int(r[1]), r[2], *map(int, r[3:7]), Vec3(*map(float, r[7:10])), int(r[10]), r[11])
                 for r in _rows('teleports.tsv'))


@lru_cache(maxsize=1)
def rune_sellers():
    return tuple((team, int(entry), name) for team, entry, name in _rows('rune_sellers.tsv'))


def team_of(state):
    from wotlkbuddy.live.faction_catalog import faction_of
    from wotlkbuddy.questing.quest_metadata import character_tokens
    return faction_of(character_tokens(state)[0])


CITY_HEIGHT = 80.           # yards: the Undercity lies under open country


def city_at(map_id, position, zone=None):
    """The capital this place belongs to, as its teleport's row, or None. zone: the name the game shows him.

    Live 20261231-071902: at the Scarlet camp, 640 yards from the landing and 95 above it, he 'was in the
    Undercity', and set out on 14 minutes of errands.
    """
    return next((t for t in teleports() if t.map_id == map_id and t.landing.distance_to(position) <= IN_TOWN_YARDS
                 and abs(t.landing.z-position.z) <= CITY_HEIGHT and (not zone or t.name.endswith(zone))), None)


def runes(state):
    """Runes in the bags; None when this frame does not say."""
    row = getattr(state, 'professions', None)
    return row.held.get(RUNE) if row is not None and row.teleports >= 0 else None


def knows(state, spell):
    return bool(state.professions.teleports >> (spell.bit-1) & 1)


def castable(state):
    """The teleports he knows and has a rune for."""
    if not runes(state) or state.player.dead or state.player.in_combat:
        return ()
    team = team_of(state)
    return tuple(t for t in teleports() if t.team == team and knows(state, t))


def cast(spell, *, capture, driver, position, log, now=monotonic, sleep=real_sleep):
    """Teleport and return the fresh (state, world) at the far end; position(state) -> (pid, world)."""
    from wotlkbuddy.live.capture import TransientFrameUnavailable
    from wotlkbuddy.live.world_position import WorldPositionError
    first = capture()
    if first.player.dead or first.player.in_combat or not runes(first):
        raise LiveControlError(f'{spell.name}: not a moment to cast it')
    log(f'{spell.name}: casting; {runes(first)} rune(s) in the bags')
    driver.chat(f'/cast {spell.name}')
    started, seen_casting = now(), False
    while now()-started < CAST_TIMEOUT:
        sleep(.5)
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            raise LiveControlError('Escape or focus loss during a teleport')
        try:
            state = capture()
            _, where = position(state)
        except (TransientFrameUnavailable, WorldPositionError):
            continue                # the loading screen
        if state.truncated or state.player.guid != first.player.guid:
            continue
        if state.player.dead or state.player.in_combat:
            raise LiveControlError(f'{spell.name}: a fight broke it off')
        if where.map_id == spell.map_id and where.position.distance_to(spell.landing) <= LANDED_YARDS:
            log(f'{spell.name}: arrived')
            return state, where
        casting = state.current_cast_name == spell.name
        seen_casting = seen_casting or casting
        if not casting and not seen_casting and now()-started > 4.:
            break                   # the client refused it
    raise LiveControlError(f'{spell.name}: did not arrive')


def _memory(driver):
    """What lasts for the run: the session's Hearthstone memory (the driver is new every phase)."""
    memory = getattr(driver, 'hearth_memory', None)
    return memory if isinstance(memory, dict) else {}


def _resting(driver, now):
    return now() < _memory(driver).get('teleport_retry', 0.)


def _go(spell, *, driver, log, now=monotonic, **kw):
    """(state, world) after the teleport, or None: then he goes on without it."""
    try:
        return cast(spell, driver=driver, log=log, now=now, **kw)
    except LiveControlError as exc:
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            raise
        _memory(driver)['teleport_retry'] = now()+RETRY_SECONDS
        log(f'{exc}; not trying again for {RETRY_SECONDS/60:.0f} minutes')
        return None


def quicker(state, world, destination, **kw):
    """Teleport first when that beats walking, flying and the Hearthstone. (state, world) or None."""
    return _quicker(state, world, destination, **kw) if castable(state) else None


def _quicker(state, world, destination, *, capture, driver, nav, world_position, log, spawns=None,
             now=monotonic, sleep=real_sleep, **_):
    from wotlkbuddy.questing.hearth_travel import (HEARTH_SECONDS, MIN_SAVING_SECONDS, RUN_YARDS_PER_SECOND,
                                                   STUCK_CYCLES, bound_anchor, travel_saving, tried_before)
    io = dict(capture=capture, driver=driver, position=world_position, log=log, now=now, sleep=sleep)
    memory, hearth = _memory(driver), getattr(state, 'hearth', None)
    ready = hearth is not None and hearth.cooldown_remaining == 0
    inn = bound_anchor(state, world, memory, spawns) if ready else None
    if inn is None and memory.get('stuck_cycles', 0) >= STUCK_CYCLES and tried_before(memory, destination):
        return leave_stuck_place(state, world, **io)
    if world.position.distance_to(destination)/RUN_YARDS_PER_SECOND <= TELEPORT_SECONDS+MIN_SAVING_SECONDS:
        return None
    spell = next((t for t in castable(state) if t.map_id == world.map_id), None)
    if spell is None or _resting(driver, now):
        return None
    compare = dict(state=state, driver=driver)
    saving = travel_saving(nav, world.map_id, world.position, spell.landing, destination, **compare)
    saving = None if saving is None else saving+HEARTH_SECONDS-TELEPORT_SECONDS
    if saving is None or saving <= MIN_SAVING_SECONDS:
        return None
    by_stone = inn and travel_saving(nav, world.map_id, world.position, inn[1], destination, **compare)
    if by_stone and by_stone+MIN_SAVING_SECONDS >= saving:
        return None                 # the stone is free
    log(f'{spell.name}: saves about {saving:.0f}s on the way there')
    return _go(spell, **io)


def to_map(state, map_id, *, driver, now=monotonic, **kw):
    """Cross to the other continent. True when he is there."""
    spell = next((t for t in castable(state) if t.map_id == map_id), None)
    return (spell is not None and not _resting(driver, now)
            and _go(spell, driver=driver, now=now, **kw) is not None)


def leave_stuck_place(state, world, *, driver, now=monotonic, **kw):
    """Out of a place he cannot get on from, with no Hearthstone to do it; not twice out of the same one."""
    spell = next((t for t in castable(state) if t.map_id == world.map_id), None)
    if (spell is None or _resting(driver, now) or spell.landing.distance_to(world.position) <= 200.
            or any(now()-when < RETRY_SECONDS and place.distance_to(world.position) <= 200.
                   for when, place in _memory(driver).get('teleport_left', ()))):
        return None
    left = [*_memory(driver).get('teleport_left', ())[-10:], (now(), world.position)]
    _memory(driver).update(teleport_left=left, stuck_cycles=0)
    kw['log'](f'{spell.name}: leaving a place he cannot get on from')
    return _go(spell, driver=driver, now=now, **kw)


def errand(state, world, *, nav, spawns, skip=()):
    """(npc entry, npc name, position, teleport to learn or None for runes): business he has right here."""
    from wotlkbuddy.questing.hearth_travel import walking_cost
    if runes(state) is None or state.resources is None:
        return None
    team, money = team_of(state), state.resources.money_copper-MONEY_KEPT
    wanted = [(t.trainer, t.trainer_name, t) for t in teleports() if t.team == team and not knows(state, t)
              and state.player.level >= t.level and money >= t.cost]
    if runes(state) < FEW_RUNES and money >= RUNES*RUNE_PRICE and any(
            t.team == team and knows(state, t) for t in teleports()):
        wanted += [(entry, name, None) for side, entry, name in rune_sellers() if side == team]
    near = sorted((lesson is None, s.position.distance_to(world.position), entry, name, s.position, lesson)
                  for entry, name, lesson in wanted if entry not in skip
                  for s in spawns.find(entry, world.map_id, 10))
    for _, straight, entry, name, place, lesson in near:
        if straight > IN_TOWN_YARDS:
            continue
        yards = walking_cost(nav, world.map_id, world.position, place)
        if yards is not None and yards <= IN_TOWN_YARDS:
            return entry, name, place, lesson
    return None


def in_the_city(*, cap, driver, location, pid, nav, db, log, visit=None, train=None, buy=None, now=monotonic):
    """Learn the teleport this city teaches and stock runes, never by a special trip. True when he did."""
    from wotlkbuddy.professions.catalog import Seller
    from wotlkbuddy.professions.craft import buy_vials
    from wotlkbuddy.questing.npc_visit import visit_npc
    from wotlkbuddy.questing.service_travel import visit_service_npc
    from wotlkbuddy.questing.training import train_available_mage_spells
    if db is None:
        return False
    done = False
    visit, train, buy = visit or visit_service_npc, train or train_available_mage_spells, buy or buy_vials
    left_out = _memory(driver).setdefault('teleport_skip', {})
    for _ in range(3):              # the lesson, the runes
        state, world = location()
        if state.player.dead or state.player.in_combat:
            return done
        found = errand(state, world, nav=nav, spawns=db, skip={e for e, until in left_out.items() if now() < until})
        if found is None:
            return done
        entry, name, place, lesson = found
        left_out[entry] = now()+RETRY_SECONDS     # one try, whatever comes of it
        log(f'{name}: teaches {lesson.name}, {lesson.cost} copper; learning it while he is here' if lesson
            else f'{name}: sells Runes of Teleportation; buying {RUNES-runes(state)}')

        def serve(result):
            if lesson:
                train(npc_name=name, npc_id=entry, capture=cap, driver=driver, log=log, max_spells=1,
                      name_filter=lambda spell, _: spell == lesson.name)
            else:
                buy({RUNE: RUNES-runes(state)}, Seller(entry, name), capture=cap, driver=driver, log=log)
            return result
        try:
            visit(npc_name=name, npc_id=entry, pid=pid, capture=cap, driver=driver, nav=nav, spawns=db,
                  visit=visit_npc, destination_hint=place, log=log, service=serve)
        except LiveControlError as exc:
            after = cap()
            if (after.player.dead or after.player.in_combat or driver.emergency_stop_requested()
                    or not driver.wow_is_foreground()):
                raise
            log(f'{name}: put off ({exc})')
        done = True
    return done
