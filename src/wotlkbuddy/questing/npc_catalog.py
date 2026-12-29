"""Source-driven local quest-giver, Mage trainer and merchant discovery.

Quest NPCs come from the loaded Horde QuestOrder. Trainers and merchants come
from its Vendor entries or the bounded local profile XML vendor catalog.
CreatureSpawns.db cross-checks NPC template IDs and WORLD positions; it does
not describe NPC services or class eligibility on its own.
"""
from __future__ import annotations

from functools import lru_cache

from dataclasses import dataclass
from pathlib import Path

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.profile import (
    QuestingProfile, VendorSpec, condition_value, load_vendor_catalog,
)
from wotlkbuddy.questing.worlddata import distance_world
from wotlkbuddy.live.codec import ClientTelemetry


@dataclass(frozen=True)
class NpcDestination:
    name: str
    entry: int
    position: Vec3
    distance: float
    source: str
    role: str


def _verified_spawn(spawns, *, entry: int, map_id: int, origin: Vec3,
                    anchor: Vec3 | None, radius: float) -> Vec3 | None:
    """Match a local spawn to the source XYZ, or require an unambiguous spawn."""
    points = [s.position for s in spawns.find(entry, map_id, 100)]
    if anchor is not None:
        close = [point for point in points
                 if distance_world(point, anchor) <= 40]
        if not close:
            # A server snapshot is authoritative over a stale profile hint.
            # Only relocate to a unique spawn cluster on the requested map.
            if getattr(spawns,'server_snapshot',False) is not True or not points:
                return None
            chosen=min(points,key=lambda p:distance_world(p,anchor))
            if any(distance_world(chosen,p)>10 for p in points):
                return None
            return chosen if distance_world(chosen,origin)<=radius else None
        chosen = min(close, key=lambda p: distance_world(p, anchor))
        return chosen if distance_world(chosen, origin) <= radius else None
    nearby = [point for point in points
              if distance_world(point, origin) <= radius]
    if not nearby:
        return None
    chosen = min(nearby, key=lambda p: distance_world(p, origin))
    # Without any source XYZ, several distant spawns of the same template
    # cannot be uniquely associated with a single NPC.
    if any(distance_world(chosen, p) > 10 for p in nearby):
        return None
    return chosen


def quest_giver_position(spawns, step, *, map_id, origin, radius):
    """Fill missing profile XYZ only for a catalog-backed creature starter."""
    if step.world_position is None:
        from wotlkbuddy.questing.quest_relations import load_quest_relations
        path = getattr(spawns, 'path', None)
        data_dir = Path(path).parent if isinstance(path, (str, Path)) else None
        catalog = load_quest_relations(data_dir)
        if not any(r.kind == 'creature' and r.role == 'starter' and r.entry == step.entry
                   for r in catalog.for_quest(step.quest_id)):
            return None
        # find() is capped. A full result could conceal a second local spawn
        # cluster, so it cannot establish an unambiguous destination.
        if len(spawns.find(step.entry, map_id, 100)) >= 100:
            return None
    return _verified_spawn(spawns, entry=step.entry, map_id=map_id, origin=origin,
                           anchor=step.world_position, radius=radius)


def _offer_block_reason(metadata,step,rule,telemetry,in_journal,completed):
    """Why the catalog declined this giver, in the log's words.

    One umbrella message made a run of skipped quests unanswerable: a giver
    missing from the relation index and a level gate looked identical.
    """
    from wotlkbuddy.questing.quest_metadata import nearby_offer_eligible,catalog_giver_matches
    if not catalog_giver_matches(metadata,step):
        return 'this giver is not the realm starter for that quest'
    if not nearby_offer_eligible(rule,telemetry,metadata=metadata,active=in_journal,
                                 done=completed):
        return 'realm level/race/class or an unverified chain or breadcrumb link'
    return None


def nearby_profile_quest_givers(
    *, profile: QuestingProfile, telemetry: ClientTelemetry, spawns,
    origin: Vec3, map_id: int, radius: float = 160, note=None,
) -> tuple[NpcDestination, ...]:
    """Find unresolved local pickups, preserving profile order and conditions.

    When ``note`` is given, a giver within ``radius`` that is skipped gets one
    line explaining why — silence here made questing logic unanswerable.
    """
    if not 30 <= radius <= 600:
        raise ValueError('Quest-giver discovery radius out of bounds')
    from wotlkbuddy.navigation.lift_links import on_this_level
    from wotlkbuddy.questing.group_quests import is_group_quest
    from wotlkbuddy.questing.quest_metadata import character_tokens,metadata_for
    race,cls=character_tokens(telemetry)
    metadata=metadata_for(spawns)
    in_journal = {q.quest_id for q in telemetry.quests}
    completed = {qid for qid, done in telemetry.quest_completions if done}
    names: dict[int, set[str]] = {}
    for step in profile.steps:
        if step.kind in ('pickup', 'turnin') and step.npc_name:
            names.setdefault(step.entry, set()).add(step.npc_name)
    results: list[NpcDestination] = []
    seen: set[int] = set()

    def _skip(step, reason):
        pos = step.world_position
        if (note is not None and pos is not None
                and distance_world(origin, pos) <= radius):
            note(f'Quest sweep: {step.npc_name} quest {step.quest_id} '
                 f'({step.name}) skipped: {reason}')

    for index, step in enumerate(profile.steps):
        if (step.kind != 'pickup' or not step.supported or step.entry <= 0
                or step.quest_id in in_journal or step.quest_id in completed
                or step.entry in seen or is_group_quest(step.quest_id)
                # Object givers arrive through profile_object_givers, which
                # uses the step's own coordinates; the creature-spawn path
                # below can never verify them and must not report them as
                # missing spawns.
                or getattr(step, 'giver_type', 'npc') == 'object'):
            continue
        # Profile order and upstream predecessor links are route hints, not
        # proof of live availability. Let the nearby NPC decide.
        rule=metadata.get(step.quest_id)
        # Without independent quest metadata retain the cautious fallback
        # for missing history; known world-data candidates can be probed.
        if rule is None and any(prior.kind == 'turnin' and prior.entry == step.entry
                and (prior.quest_id not in completed or prior.quest_id in in_journal)
                for prior in profile.steps[:index]):
            _skip(step, 'earlier quest from this giver not turned in yet (no quest metadata)')
            continue
        reason=_offer_block_reason(metadata,step,rule,telemetry,in_journal,completed)
        if reason is not None:
            _skip(step, reason)
            continue
        checks = [condition_value(
            expr, level=telemetry.player.level, race=race,
            class_name=cls, map_id=map_id, active_quests=in_journal,
            completed_quests=completed) for expr in step.conditions]
        if any(value is not True for value in checks):
            _skip(step, 'profile condition not met (class/race/quest chain)')
            continue  # Do not execute unknown/false profile conditions.
        candidates = names.get(step.entry, set())
        name = step.npc_name or (next(iter(candidates)) if len(candidates) == 1 else '')
        if not name or (step.npc_name and len(candidates) > 1):
            _skip(step, 'giver name ambiguous in profile')
            continue
        position = quest_giver_position(
            spawns, step, map_id=map_id, origin=origin, radius=radius)
        if position is None:
            _skip(step, 'no verified spawn of the giver nearby')
            continue
        if not on_this_level(position, origin):
            _skip(step, 'up or down a lift from here')
            continue
        seen.add(step.entry)
        results.append(NpcDestination(
            name, step.entry, position,
            distance_world(origin, position),
            ('profile name + quest relation + local spawn DB' if step.world_position is None
             else 'Horde QuestOrder'), 'quest'))
    return tuple(results)


def profile_object_givers(*, profile, telemetry: ClientTelemetry,
                          origin: Vec3, map_id: int, spawns=None) -> tuple[NpcDestination, ...]:
    """Unresolved pickups whose profile giver is a game object (wanted
    poster, keg, crate).

    Object givers carry their own coordinates in the profile step, so no
    spawn-database lookup is involved; every unresolved candidate is returned
    with its distance and the caller decides the sweep radius and logging.
    """
    if profile is None:
        return ()
    from wotlkbuddy.questing.quest_metadata import character_tokens, metadata_for
    race, cls = character_tokens(telemetry)
    metadata = metadata_for(spawns)
    in_journal = {q.quest_id for q in telemetry.quests}
    completed = {qid for qid, done in telemetry.quest_completions if done}
    results: list[NpcDestination] = []
    seen: set[int] = set()
    for index, step in enumerate(profile.steps):
        if (step.kind != 'pickup' or step.giver_type != 'object'
                or not step.supported or step.entry <= 0 or not step.npc_name
                or step.quest_id in in_journal or step.quest_id in completed
                or step.entry in seen):
            continue
        if any(prior.kind == 'turnin' and prior.entry == step.entry
               and (prior.quest_id not in completed
                    or prior.quest_id in in_journal)
               for prior in profile.steps[:index]):
            continue
        rule = metadata.get(step.quest_id)
        # The same test as for a person: a Wanted poster one level above him
        # (WANTED: Syndicate Personnel, 22 at level 21) is taken like any quest.
        if _offer_block_reason(metadata,step,rule,telemetry,in_journal,completed) is not None:
            continue
        checks = [condition_value(
            expr, level=telemetry.player.level, race=race,
            class_name=cls, map_id=map_id, active_quests=in_journal,
            completed_quests=completed) for expr in step.conditions]
        if any(value is not True for value in checks):
            continue
        if step.world_position is None:
            continue
        seen.add(step.entry)
        results.append(NpcDestination(
            step.npc_name, step.entry, step.world_position,
            distance_world(origin, step.world_position),
            'profile object step', 'object'))
    return tuple(sorted(results, key=lambda g: g.distance))


def _matching_kind(vendor: VendorSpec, role: str) -> bool:
    kind = vendor.kind.strip().lower()
    if role == 'train':
        return kind in ('train', 'trainer') and (
            vendor.train_class.strip().casefold() == 'mage')
    if role == 'repair':
        return kind == 'repair'
    if role == 'merchant':
        # Repair/food/general vendors can normally open merchant UI, but a
        # subsequent merchant-frame check is required before selling anything.
        return kind in (
            'repair', 'sell', 'vendor', 'food', 'drink',
            'general', 'general goods', 'reagent', 'ammo', 'trade')
    raise ValueError(f'Unsupported NPC service role {role!r}')


def _curated_vendor_identities() -> tuple[tuple[int, str, str], ...]:
    """Auditable NPC service identities; NO hardcoded positions or shortcuts.

    A catalog ID alone cannot authorize navigation or sales. The selected
    game's CreatureSpawns.db must independently corroborate a local, unique
    spawn on the current map; live NPC/merchant UI must then be verified.
    """
    path = Path(__file__).with_name('verified_vendor_services.tsv')
    if not path.is_file():
        return ()
    seen: set[int] = set()
    entries: list[tuple[int, str, str]] = []
    for line in path.read_text(encoding='utf-8').splitlines():
        if not line.strip() or line.startswith('#'):
            continue
        fields = line.split('\t')
        if len(fields) != 4:
            continue
        raw_id, name, role, source_url = fields
        if (not raw_id.isdecimal() or not source_url.startswith('https://')
                or role not in ('general', 'repair', 'food', 'vendor')
                or not 1 <= len(name) <= 80):
            continue
        entry = int(raw_id)
        if not 0 < entry < 2**24 or entry in seen:
            continue
        seen.add(entry)
        entries.append((entry, name, role))
    return tuple(entries)


@lru_cache(maxsize=1)
def seasonal_npc_entries() -> frozenset[int]:
    """Entries that only spawn during a world event: seen live, and all the realm lists."""
    lines = [line for name in ('seasonal_npcs.tsv', 'event_creatures.tsv')
             for line in Path(__file__).with_name(name).read_text(encoding='utf-8').splitlines()]
    entries = set()
    for line in lines:
        if line and not line.startswith('#'):
            entries.add(int(line.split('\t', 1)[0]))
    return frozenset(entries)


def realm_mage_trainers(race=''):
    """VendorSpecs for the realm's Mage trainers (tools/extract_mage_trainers.py).

    Trainers hostile to this character's race (realm faction catalog) are left
    out, and so is an entry spawned in many places (a generic event template),
    as an ambiguous spawn would be anyway.
    """
    import csv
    from collections import Counter
    path = Path(__file__).with_name('mage_trainers.tsv')
    if not path.is_file():
        return ()
    with path.open(encoding='utf-8', newline='') as stream:
        rows = list(csv.DictReader(stream, delimiter='\t'))
    spread = Counter(r['entry'] for r in rows)
    from wotlkbuddy.live.faction_catalog import realm_factions
    catalog = realm_factions() if race else None
    return tuple(VendorSpec(r['name'], int(r['entry']), 'Train',
                            Vec3(float(r['x']), float(r['y']), float(r['z'])), 'Mage')
                 for r in rows if spread[r['entry']] <= 3 and (
                     catalog is None or catalog.route_relation(int(r['faction']), None, race) != 'hostile'))


@lru_cache(maxsize=1)
def _realm_vendors():
    path = Path(__file__).with_name('realm_vendors.tsv')
    rows = [line.split('\t') for line in path.read_text(encoding='utf-8').splitlines() if line and line[0] != '#']
    return tuple((int(entry), name, int(faction)) for entry, name, faction in rows)


def realm_vendors(race):
    """VendorSpecs of all who keep a shop and are not against him (tools/extract_vendors.py)."""
    from wotlkbuddy.live.faction_catalog import realm_factions
    catalog = realm_factions() if race else None
    if catalog is None:
        return ()
    good = {faction: catalog.route_relation(faction, None, race) in ('friendly', 'neutral')
            or catalog.route_relation(faction, None, race) == 'unknown' and catalog.reputation_only(faction, None, race)
            for _, _, faction in _realm_vendors()}
    return tuple(VendorSpec(name, entry, 'Vendor', None) for entry, name, faction in _realm_vendors() if good[faction])


MAX_SERVICE_RADIUS = 8000    # yards; service_travel's widest search


def nearby_service_npcs(
    *, profile: QuestingProfile, spawns, origin: Vec3, map_id: int,
    role: str, profiles_root: str | None = None,
    radius: float = 600, race: str = '',
) -> tuple[NpcDestination, ...]:
    """Rank interchangeable merchants by distance across all known catalogs.

    Trainers/repair retain the profile preference; merchants always combine
    the available catalogs. The spawn DB
    confirms location; it never invents trainer/vendor identities.
    """
    if not 30 <= radius <= MAX_SERVICE_RADIUS:
        raise ValueError('Service search radius out of bounds')

    def candidates(vendors: tuple[VendorSpec, ...], source: str):
        found: dict[tuple[int, str], NpcDestination] = {}
        for spec in vendors:
            if (not spec.name or spec.entry <= 0 or not _matching_kind(spec, role)
                    or spec.entry in seasonal_npc_entries()):
                continue
            point = _verified_spawn(
                spawns, entry=spec.entry, map_id=map_id, origin=origin,
                anchor=spec.world_position, radius=radius)
            if point is None:
                continue
            key = (spec.entry, spec.name)
            candidate = NpcDestination(
                spec.name, spec.entry, point,
                distance_world(origin, point), source, role)
            if key not in found or candidate.distance < found[key].distance:
                found[key] = candidate
        return tuple(sorted(found.values(), key=lambda v: (
            v.distance, v.entry, v.name)))

    primary = candidates(profile.vendors, 'selected profile')
    if role == 'train':
        # Every Mage trainer the realm spawns, nearest first: the quest
        # profiles list only some (live 20261219-200007: at level 16 in the
        # Undercity, with four Mage trainers in its Magic Quarter, he walked
        # to Cain Firesong in Brill because only Brill's trainer was in a
        # profile). The profile entries still take part; distance decides.
        other = (candidates(load_vendor_catalog(profiles_root, selected_profile_path=profile.source_path),
                            'local profile XML vendor catalog') if profiles_root else ())
        realm = candidates(realm_mage_trainers(race), 'realm trainer list + local spawn DB')
        combined = {}
        for candidate in (*primary, *other, *realm):
            if candidate.entry not in combined or candidate.distance < combined[candidate.entry].distance:
                combined[candidate.entry] = candidate
        return tuple(sorted(combined.values(), key=lambda v: (v.distance, v.entry, v.name)))
    if primary and role != 'merchant':
        return primary
    other = ()
    if profiles_root:
        other = candidates(load_vendor_catalog(
            profiles_root, selected_profile_path=profile.source_path),
            'local profile XML vendor catalog')
        if other and role != 'merchant':
            return other
    if role == 'merchant':
        discovered = []
        for entry, name, service_kind in _curated_vendor_identities():
            # Catalog provides only vendor ID/type: live spawn DB supplies
            # the position, not guessed coordinates. Reject ambiguous
            # multiple-spawn matches or locations outside our search radius.
            location = _verified_spawn(
                spawns, entry=entry, map_id=map_id,
                origin=origin, anchor=None, radius=radius)
            if location is not None:
                discovered.append(NpcDestination(
                    name, entry, location, distance_world(origin, location),
                    'verified public 3.3.5a vendor service catalog + local spawn DB',
                    role))
        combined = {}
        for candidate in (*primary, *other, *discovered):
            key = candidate.entry
            if key not in combined or candidate.distance < combined[key].distance:
                combined[key] = candidate
        # The profiles name no merchant at all in Ratchet: he left with full bags.
        return (tuple(sorted(combined.values(), key=lambda v:(v.distance, v.entry, v.name)))
                or candidates(realm_vendors(race), 'realm vendor list + local spawn DB'))
    return ()
