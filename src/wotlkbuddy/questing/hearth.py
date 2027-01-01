"""Hearthstone rides to verified towns and innkeeper bind refreshes.

The stone is pressed with /use on its observed bag slot and every claim is
verified from telemetry: the bind map and cooldown come from the HS row, the
teleport from measured world position. Any doubt falls back to walking; the
ride never blocks a service trip.
"""
from __future__ import annotations

from pathlib import Path
from time import monotonic, sleep as real_sleep
from typing import Callable

from wotlkbuddy.live.codec import ClientTelemetry
from wotlkbuddy.live.capture import TransientFrameUnavailable
from wotlkbuddy.live.world_position import WorldPositionError
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_map_catalog import town_map
from wotlkbuddy.questing.activity_priority_hud import activity_priority

HEARTH_ITEM_ID = 6948
INN_OPTION_KINDS = frozenset({'inn', 'innkeeper'})
INN_OPTION_TEXT = 'Make this inn your home.'
RIDE_MIN_DISTANCE = 300.0     # 300 yd is ~50 s on foot vs ~15 s cast-and-land
RIDE_LANDING_RADIUS = 300.0   # measured distance to the town service that counts
RIDE_TIMEOUT_SECONDS = 30.0   # upper limit, not a fixed post-cast wait
BIND_TIMEOUT_SECONDS = 8.0
BIND_CONFIRM_TIMEOUT_SECONDS = 4.0
# 3.3.5 innkeepers confirm the bind in a second gossip step: "Would you
# like to set <inn> as your new home?" with Accept and Cancel options.
_BIND_CONFIRM_TEXTS = frozenset(('accept', 'yes'))
# Some clients render that same confirmation as a StaticPopup instead of a
# gossip menu, and StaticPopups are invisible to telemetry. Hidden template
# buttons click as no-ops, so tapping Accept on all four popup slots right
# after the inn gossip option is safe even when nothing (or only one thing)
# is on screen. Arbitrary /run Lua is rejected by the chat-command whitelist,
# which is why an earlier text-matching script here never reached the game.
_BIND_CONFIRM_POPUP_CLICKS = tuple(
    f'/click StaticPopup{i}Button1' for i in range(1, 5))
BIND_PROXIMITY_RADIUS = 140.0  # only bind when the innkeeper is already at hand


class HearthRideUnavailable(LiveControlError):
    """Stone bound elsewhere, on cooldown or teleport unseen: walk instead."""


INNKEEPERS_TSV = 'verified_town_innkeepers.tsv'


def _innkeeper_rows() -> tuple[tuple[int, str, str], ...]:
    """(entry, name, observed bind name or '') rows from the verified TSV."""
    path = Path(__file__).with_name(INNKEEPERS_TSV)
    if not path.is_file():
        return ()
    seen: set[int] = set()
    entries: list[tuple[int, str, str]] = []
    for line in path.read_text(encoding='utf-8').splitlines():
        if not line.strip() or line.startswith('#'):
            continue
        fields = line.split('\t')
        if len(fields) not in (4, 5):
            continue
        raw_id, name, role, source_url = fields[:4]
        bind_name = fields[4].strip() if len(fields) == 5 else ''
        if (not raw_id.isdecimal() or not source_url.startswith('https://')
                or role != 'inn' or not 1 <= len(name) <= 80 or len(bind_name) > 80):
            continue
        entry = int(raw_id)
        if not 0 < entry < 2**24 or entry in seen:
            continue
        seen.add(entry)
        entries.append((entry, name, bind_name))
    return tuple(entries)


def verified_innkeepers() -> tuple[tuple[int, str], ...]:
    """Realm-verified innkeeper identities, same TSV discipline as vendors."""
    return tuple((entry, name) for entry, name, _ in _innkeeper_rows())


def town_innkeeper(spawns, *, origin, map_id: int, radius: float):
    """Nearest verified innkeeper spawn around a service point, or None."""
    from wotlkbuddy.questing.npc_catalog import _verified_spawn
    best = None
    for entry, name in verified_innkeepers():
        point = _verified_spawn(spawns, entry=entry, map_id=map_id, origin=origin,
                                anchor=None, radius=radius)
        if point is None:
            continue
        distance = origin.distance_to(point)
        if best is None or distance < best[2]:
            best = (entry, name, distance, point)
    if best is None:
        return None
    return {'entry': best[0], 'name': best[1], 'position': best[3]}


def stone_slot(state: ClientTelemetry):
    """Exact (bag, slot) of the hearthstone from live bag telemetry, or None."""
    hearth=getattr(state,'hearth',None)
    bag,slot=getattr(hearth,'bag',-1),getattr(hearth,'slot',0)
    if 0<=bag<=4 and 1<=slot<=36:
        return bag,slot
    # Compatibility with older synthetic/legacy frames.
    for bag, slot, item_id, _capacity in getattr(state, 'bag_candidates', ()):
        if item_id == HEARTH_ITEM_ID:
            return bag, slot
    return None


def _frame_bind_matches(hearth, memory: dict, map_id: int) -> bool:
    """The frame must confirm the bind the memory holds: a map-id match,
    or (3.3.5) a town name that resolves to this map. A bind in an unknown
    town never proves this map, so no ride fires on a guess."""
    if hearth is None:
        return False
    if hearth.bind_map_id is not None:
        return hearth.bind_map_id == memory.get('bind_map') == map_id
    return _bind_town_map(hearth.bind_name or '') == map_id


def _ready(state: ClientTelemetry, memory: dict, map_id: int) -> bool:
    hearth = state.hearth
    return (bool(memory.get('bind_entry')) and hearth is not None
            and _frame_bind_matches(hearth, memory, map_id)
            and hearth.cooldown_remaining == 0
            and stone_slot(state) is not None)


def ride_hearthstone(*, dest, memory: dict, capture: Callable[[], ClientTelemetry],
                     driver, world_position, log: Callable[[str], None],
                     sleep: Callable[[float], None] = real_sleep,
                     now=monotonic, blocked_route=False, planned_bind=None, why='') -> ClientTelemetry:
    """Stone to the bound town, then verify arrival near the service point."""
    first = capture()
    guid = first.player.guid
    if (not guid or first.truncated or first.player.dead or first.player.in_combat):
        raise HearthRideUnavailable('Stone requires a safe living player snapshot')

    def guard(state: ClientTelemetry) -> None:
        if (state.truncated or state.player.guid != guid or state.player.dead or
                driver.emergency_stop_requested() or not driver.wow_is_foreground()):
            raise LiveControlError('Player identity, life state or focus changed during Hearthstone travel')

    guard(first)
    _actual, where = world_position(first)
    if where.map_id != memory.get('bind_map'):
        raise HearthRideUnavailable('Stone is not bound to this map')
    walking = where.position.distance_to(dest)
    if walking <= RIDE_MIN_DISTANCE and not blocked_route:
        raise HearthRideUnavailable(f'Only {walking:.0f}y to walk; stone skipped')
    if planned_bind is not None and (getattr(first.hearth,'bind_name','') or '').strip().casefold()!=planned_bind:
        raise HearthRideUnavailable('Verified home bind changed before casting')
    slot_info = stone_slot(first)
    ready=(_ready(first,memory,where.map_id) if planned_bind is None else
           first.hearth is not None and first.hearth.cooldown_remaining==0
           and (first.hearth.bind_map_id is None or first.hearth.bind_map_id==where.map_id))
    if slot_info is None or not ready:
        raise HearthRideUnavailable('Stone not bound, not off cooldown, or not in bags')
    bag, slot = slot_info
    log(f'Hearthstone: casting{f" ({why})" if why else ""} at bag {bag} slot {slot}; '
        f'{walking:.0f}y would otherwise be walked')
    driver.chat(f'/use {bag} {slot}')
    state = first
    pending_frame_error = None
    deadline = now() + RIDE_TIMEOUT_SECONDS
    while now() < deadline:
        sleep(.25)
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            raise LiveControlError('Escape or focus loss during Hearthstone loading')
        try:
            state = capture()
        except TransientFrameUnavailable as exc:
            if pending_frame_error is None:
                log('Hearthstone: waiting for loading screen to clear; no movement input')
            pending_frame_error = exc
            continue
        pending_frame_error = None
        guard(state)
        if state.sequence == first.sequence:
            continue
        try:
            actual, landed = world_position(state)
        except WorldPositionError as exc:
            # A dual position read can straddle the expected teleport.
            # Remain stationary and obtain a new complete GUID-matched sample.
            if str(exc) != 'World coordinates changed implausibly between samples':
                raise
            log('Hearthstone: transition crossed position sample; waiting for stable arrival')
            continue
        if actual != _actual:
            raise LiveControlError('WoW process changed during Hearthstone travel')
        remaining = landed.position.distance_to(dest)
        if state.player.in_combat:
            raise LiveControlError('Combat interrupted Hearthstone travel')
        displacement=landed.position.distance_to(where.position)
        planned_arrival=(planned_bind is not None and remaining<=100.
                         and displacement>5.
                         and (getattr(state.hearth,'cooldown_remaining',0) or 0)>0
                         and (getattr(state.hearth,'bind_name','') or '').strip().casefold()==planned_bind)
        legacy_arrival=(planned_bind is None and remaining<=RIDE_LANDING_RADIUS
                        and displacement>50 and remaining<walking-25)
        if landed.map_id==where.map_id and (planned_arrival or legacy_arrival):
            memory['last_ride'] = now()
            log(f'Hearthstone arrival verified: {remaining:.0f}y from service')
            return state
    if pending_frame_error is not None:
        raise LiveControlError('Hearthstone loading timeout: no verified live telemetry; refusing movement') from pending_frame_error
    # Either the stone never fired or it landed at another inn on this map.
    # Forget the bind point until a bind is observed again; walking resumes.
    memory.pop('bind_entry', None)
    if planned_bind is not None:
        memory['last_ride']=now()
        for name in ('anchor_name','anchor_map','anchor_position','anchor_entry'):
            memory.pop(name,None)
    raise HearthRideUnavailable('Teleport not observed inside the ride budget')


def _inn_option(state: ClientTelemetry):
    if not state.gossip_services_complete:
        raise HearthRideUnavailable('Complete gossip service telemetry unavailable')
    matches = [option for option in state.gossip_services
               if option.kind.lower() in INN_OPTION_KINDS
               or option.text.strip() == INN_OPTION_TEXT]
    if len(matches) != 1:
        raise HearthRideUnavailable(
            f'Expected one inn gossip option; observed '
            f'{[(o.index, o.kind, o.text) for o in state.gossip_services]!r}')
    return matches[0]


# A stone bound server-side in an earlier session is normal; an unbound
# stone while the character stands in town is the only case that walks to
# the innkeeper. Town-service visits refresh the bind on their way past,
# but a cycle with no merchant or trainer business would otherwise never
# bind at all — the stone stayed unbound beside Innkeeper Renee.
TOWN_BIND_RADIUS = 200.0
BIND_RETRY_SECONDS = 600.0

# The 3.3.5 client reports the home bind as a subzone name via
# GetBindLocation. Its continent comes from the realm's AreaTable DBC; a name
# that is unknown or used on several continents still counts as BOUND (never
# re-walk the innkeeper for it) but is never assumed as a ride destination.
def _bind_town_map(bind_name: str) -> int | None:
    return town_map(bind_name)


# An innkeeper's expected GetBindLocation string lives in the optional fifth
# column of the verified innkeeper TSV. It is observed live on the realm,
# never filled from prose: the inn's subzone, not the surrounding town, is
# what the client reports.
def _expected_bind_name(inn_entry: int) -> str | None:
    return next((bind.casefold() for entry, _, bind in _innkeeper_rows()
                 if entry == inn_entry and bind), None)


# A hearth is a way back to the quests. A town far below the character (Brill,
# level 5, for a level 17 mage questing in Silverpine) is not that.
LOW_TOWN_LEVEL_GAP = 8
# Nor is a capital far from any quest of his, unless the stone is not set at all.
FAR_CITIES = ('thunder bluff', 'silvermoon city')


def inn_too_low(inn_entry: int, player_level: int) -> int | None:
    """The inn town's level when it is too far below the character, else None."""
    from wotlkbuddy.live.world_map_catalog import town_level
    expected = _expected_bind_name(inn_entry)
    level = town_level(expected) if expected else None
    if level is None or level >= player_level - LOW_TOWN_LEVEL_GAP:
        return None
    return level


def bind_matches_inn(hearth, inn_entry: int) -> bool:
    """True when telemetry already reports this innkeeper's expected town.

    Lets town service skip a bind walk that would only re-bind the stone
    where it provably already is; an unknown inn has no expectation, so it
    keeps the old walk-on-suspicion behavior."""
    expected = _expected_bind_name(inn_entry)
    if expected is None or hearth is None:
        return False
    return (hearth.bind_name or '').strip().lower() == expected


def _bind_reported(hearth, baseline: str, map_id: int) -> bool:
    """True when telemetry now proves a home bind on this map.

    Proof is either a map-id match (modern clients) or, on 3.3.5, a
    non-empty town name that changed because we just set it; the inn we
    stood in defines the map, so no town lookup is needed after a bind."""
    if hearth is None:
        return False
    if hearth.bind_map_id == map_id:
        return True
    name = (hearth.bind_name or '').strip().lower()
    return bool(name) and name != baseline


def ensure_hearth_bound(*, cap, driver, nav, spawns, location, pid, log,
                        radius=TOWN_BIND_RADIUS, now=monotonic,
                        sleep=real_sleep):
    """Bind an unbound hearthstone whenever the character stands in town.

    Runs every cycle at zero cost once resolved: telemetry says the stone
    is bound, the memory remembers, and the phase stops touching it. Only
    an observed-unbound stone (telemetry row present, bind map absent)
    while a verified inn sits within ``radius`` triggers the walk. A stone
    with no telemetry row is never chased on a guess, and a failed bind
    throttles retries instead of raising into the quest loop.
    """
    memory = getattr(driver, 'hearth_memory', None)
    if memory is None:
        return False
    if memory.get('bind_entry') is not None:
        return False
    attempt = memory.get('bind_attempt')
    if attempt is not None and now() - attempt < BIND_RETRY_SECONDS:
        return False
    state, here = location()
    hearth = state.hearth
    if hearth is None:
        return False
    from wotlkbuddy.questing.hearth_travel import bound_anchor
    bound_anchor(state,here,memory,spawns)
    inn = town_innkeeper(spawns, origin=here.position, map_id=here.map_id,
                         radius=radius)
    bind_name = (hearth.bind_name or '').strip()
    expected = _expected_bind_name(inn['entry']) if inn else None
    if inn is not None and bind_name and (expected or '') in FAR_CITIES:
        inn = None      # live 20270101-181833: moved from Ratchet to Thunder Bluff because he started beside its inn
    low = inn_too_low(inn['entry'], state.player.level) if inn else None
    if low is not None:
        log(f'Hearthstone: {inn["name"]}\'s town is level {low}, too far below level '
            f'{state.player.level}; not binding there')
        inn = None
    if hearth.bind_map_id is not None or bind_name:
        if (inn is not None and expected is not None
                and bind_name.lower() != expected
                and hearth.bind_map_id != here.map_id):
            log(f'Hearthstone is bound to "{bind_name or "an unknown place"}"; '
                f'walking to {inn["name"]} (entry {inn["entry"]}) to set it '
                'next to the quests')
        else:
            # A bind verified against this innkeeper's expected town settles
            # town-service too: after_town_service skips its bind walk on a
            # matching bind_entry and must not re-walk Renee every trip.
            memory['bind_entry'] = ('known' if not (
                inn is not None and expected is not None and
                bind_name.lower() == expected) else inn['entry'])
            bound_map = (hearth.bind_map_id if hearth.bind_map_id is not None
                         else _bind_town_map(bind_name))
            if bound_map is not None:
                memory['bind_map'] = bound_map
                log(f'Hearthstone already bound to map {bound_map}'
                    + (f' ({bind_name})' if bind_name else '')
                    + '; no innkeeper walk needed')
            else:
                log(f'Hearthstone bound to "{bind_name}"; map not resolved, '
                    'no ride assumed; no innkeeper walk needed')
            return False
    if inn is None:
        return False
    log(f'Hearthstone unbound: walking to {inn["name"]} (entry '
        f'{inn["entry"]}) to set the hearthstone')
    return walk_and_bind(inn, here, memory, cap=cap, driver=driver, nav=nav, spawns=spawns,
                         pid=pid, log=log, now=now, sleep=sleep)


NEAR_INN = 400.         # a quest handed in this near an inn belongs to its town
OTHER_TOWN = 500.


def move_hearth_to_quests(*, profile, cap, driver, nav, spawns, location, pid, log,
                          now=monotonic, sleep=real_sleep):
    """Set the stone at the inn he is beside once more of his quests end here.

    Live 20261223-182326: he reached Tarren Mill and took four quests there with
    the stone still at the Sepulcher, 2,500 yards and a zone behind him; only
    an unset stone was ever set.
    """
    memory = getattr(driver, 'hearth_memory', None)
    if memory is None or now()-memory.get('bind_attempt', -BIND_RETRY_SECONDS) < BIND_RETRY_SECONDS:
        return False
    state, here = location()
    if state.hearth is None or state.player.in_combat or state.player.dead:
        return False
    inn = town_innkeeper(spawns, origin=here.position, map_id=here.map_id, radius=TOWN_BIND_RADIUS)
    if (inn is None or memory.get('bind_entry') == inn['entry'] or bind_matches_inn(state.hearth, inn['entry'])
            or inn_too_low(inn['entry'], state.player.level) is not None):
        return False
    from wotlkbuddy.questing.hearth_travel import bound_anchor
    from wotlkbuddy.questing.quest_batching import receiver_position
    bound = bound_anchor(state, here, memory, spawns)
    ends = [p for p in (receiver_position(profile, q.quest_id) for q in state.quests) if p is not None]
    ours = sum(p.distance_to(inn['position']) <= NEAR_INN for p in ends)
    theirs = sum(p.distance_to(bound[1]) <= NEAR_INN for p in ends) if bound else 0
    if ours < 2 or ours <= theirs or (bound and bound[1].distance_to(inn['position']) < OTHER_TOWN):
        return False
    log(f'Hearthstone: {ours} of his quests end near {inn["name"]}, {theirs} near '
        f'"{state.hearth.bind_name or "where it is set"}"; setting it here')
    return walk_and_bind(inn, here, memory, cap=cap, driver=driver, nav=nav, spawns=spawns,
                         pid=pid, log=log, now=now, sleep=sleep)


def walk_and_bind(inn, here, memory, *, cap, driver, nav, spawns, pid, log, now, sleep):
    """Walk to the inn and set the stone there; a failure waits, and never ends a run."""
    try:
        from wotlkbuddy.questing.npc_visit import visit_npc
        with activity_priority(driver, 'hearth',
                               here.position.distance_to(inn['position']), detail=inn['name']):
            visit_npc(npc_name=inn['name'], npc_id=inn['entry'], pid=pid,
                      capture=cap, driver=driver, nav=nav, spawns=spawns,
                      radius=BIND_PROXIMITY_RADIUS,
                      destination_hint=inn['position'], log=log)
            bind_hearth_at_innkeeper(npc_name=inn['name'], npc_id=inn['entry'],
                                     map_id=here.map_id, memory=memory,
                                     capture=cap, driver=driver, log=log,
                                     now=now, sleep=sleep)
    except Exception as exc:  # noqa: BLE001 - a failed bind must never end a run
        memory['bind_attempt'] = now()
        log(f'Hearthstone bind skipped: {exc}')
        return False
    log(f'Hearthstone bound at {inn["name"]}: bind map {here.map_id}')
    return True


def bind_hearth_at_innkeeper(*, npc_name: str, npc_id: int, map_id: int, memory: dict,
                             capture: Callable[[], ClientTelemetry], driver,
                             log: Callable[[str], None],
                             sleep: Callable[[float], None] = real_sleep,
                             now=monotonic) -> ClientTelemetry:
    """Set the stone at an innkeeper already in reach; memory remembers it."""
    first = capture()
    guid = first.player.guid
    if (not guid or first.truncated or first.player.dead or
            first.player.in_combat):
        raise HearthRideUnavailable('Safe out-of-combat player required at the inn')
    if memory.get('bind_entry') == npc_id:
        return first
    baseline = ((first.hearth.bind_name or '').strip().lower()
                if first.hearth is not None else '')
    from wotlkbuddy.questing.npc_visit import target_npc
    state = target_npc(npc_name, npc_id, guid, capture, driver, sleep, now, log)
    deadline = now() + BIND_TIMEOUT_SECONDS
    while (state.dialog is None or state.dialog.kind != 'gossip') and now() < deadline:
        if state.dialog is None or state.dialog.kind == 'none':
            driver.interact()
        sleep(.5)
        state = capture()
        if state.truncated or state.player.guid != guid or state.player.dead:
            raise HearthRideUnavailable('Telemetry changed while opening the innkeeper')
    if state.dialog is None or state.dialog.kind != 'gossip':
        raise HearthRideUnavailable(f'{npc_name}: no gossip frame opened')
    option = _inn_option(state)
    driver.chat(f'/run SelectGossipOption({option.index})')
    # Confirm either as a second gossip option (older behaviour) or as a
    # StaticPopup, which telemetry cannot see. A closed gossip frame with no
    # popup visible is indistinguishable from a shown one, so tap the popup
    # Accept slots only while the gossip frame is gone, and stop the moment
    # the hearthstone row itself reports the bind.
    popup_rounds = 0
    confirm_deadline = now() + BIND_CONFIRM_TIMEOUT_SECONDS
    while now() < confirm_deadline:
        sleep(.4)
        state = capture()
        if _bind_reported(state.hearth, baseline, map_id):
            break
        if (state.dialog is not None and state.dialog.kind == 'gossip' and
                state.gossip_services_complete and
                any(o.text.strip().lower() in _BIND_CONFIRM_TEXTS
                    for o in state.gossip_services)):
            accept = next(o for o in state.gossip_services
                          if o.text.strip().lower() in _BIND_CONFIRM_TEXTS)
            log(f'{npc_name}: confirming the new home bind')
            driver.chat(f'/run SelectGossipOption({accept.index})')
            break
        kind = state.dialog.kind if state.dialog is not None else 'none'
        if kind == 'none' and popup_rounds < 3:
            popup_rounds += 1
            for click in _BIND_CONFIRM_POPUP_CLICKS:
                driver.chat(click)
    bound_map = map_id
    deadline = now() + BIND_TIMEOUT_SECONDS
    while now() < deadline:
        fresh = capture()
        if (not fresh.truncated and _bind_reported(fresh.hearth, baseline,
                                                   bound_map)):
            state = fresh
            break
        sleep(.5)
        state = fresh
    driver.chat('/run CloseGossip()')
    if not _bind_reported(state.hearth, baseline, bound_map):
        raise HearthRideUnavailable(
            f'{npc_name}: bind not observed after selecting the inn option '
            f'(stone still reports "{baseline or "unbound"}")')
    memory['bind_entry'] = npc_id
    memory['bind_map'] = bound_map
    if getattr(state.hearth,'bind_name',None):
        memory['observed_bind_name']=state.hearth.bind_name.strip().casefold()
    log(f'{npc_name}: hearthstone now bound to map {bound_map} '
        f'({getattr(state.hearth, "bind_name", "") or "no name reported"})')
    return state
