"""Find bounded profile-authorized quest hunt locations.

Static spawns and reference waypoints are search destinations, never proof
of a living or attackable target.
"""
from __future__ import annotations

from dataclasses import dataclass

from wotlkbuddy.questing.worlddata import MAP_YARDS, Spawn, nearest_objective_spawns as anywhere


@dataclass
class SpawnSearch:
    candidates: list[Spawn]
    reference_only: bool
    remote_camp: bool


def search_spawn_candidates(*, spawns, world, spec, allowed_sources, expected,
                            refresh_rounds, unhittable_positions, failed_navigation,
                            reference_search_points, collect_items, nearest_objective_spawns,
                            distant_objective_spawns, log, patrols=()) -> SpawnSearch:
    """Search exact local source IDs first, then distant profile/reference camps."""
    from wotlkbuddy.questing.death_summons import in_earshot, waiting
    came = waiting(allowed_sources)
    if came is not None:
        entry, p = came
        return SpawnSearch([Spawn(entry, world.map_id, p.x, p.y, p.z)], False, p.distance_to(world.position) > 360)
    nearby = []
    # Exact authorized source IDs, on the current map, are enough for a
    # bounded local search. XML hotspots are fallback destinations, not gates.
    for source_entry in allowed_sources:
        nearby.extend(nearest_objective_spawns(
            spawns, entry=source_entry, map_id=world.map_id,
            origin=world.position, hotspots=(),
            radius=360 if refresh_rounds==0 else 600,limit=40))
    nearby=[
        spawn for spawn in nearby
        if all(spawn.position.distance_to(blocked)>5.0
               for blocked in unhittable_positions)]
    # Exclude failed local routes before deciding whether a distant camp is needed.
    nearby=[p for p in in_earshot(allowed_sources, nearby) if (round(p.x),round(p.y),round(p.z)) not in failed_navigation]
    reference_only = False
    remote_camp = False
    if not nearby and spec.hotspots:
        for source_entry in allowed_sources:
            nearby.extend(distant_objective_spawns(spawns,entry=source_entry,
                map_id=world.map_id,origin=world.position,hotspots=spec.hotspots))
        nearby=[p for p in nearby if all(p.position.distance_to(b)>5 for b in unhittable_positions)
                and (round(p.x),round(p.y),round(p.z)) not in failed_navigation]
        if nearby:
            remote_camp=True
            nearest=min(p.position.distance_to(world.position) for p in nearby)
            log(f'Local scan empty; XML hotspot and same-map spawn DB identify distant quest camp {nearest:.1f}y away')
    if not nearby and spawns is not None and not failed_navigation:
        # Neither near him nor near a hotspot: wherever they stand on this map, the nearest first.
        nearby=[p for source_entry in allowed_sources
                for p in anywhere(spawns,entry=source_entry,map_id=world.map_id,origin=world.position,hotspots=(),
                                  radius=MAP_YARDS,limit=40,strategic=True)
                if all(p.position.distance_to(b)>5 for b in unhittable_positions)]
        nearby=sorted(nearby,key=lambda p:p.position.distance_to(world.position))[:40]
        if nearby:
            remote_camp=True
            log(f'None near him or the hotspots; the nearest stands {nearby[0].position.distance_to(world.position):.0f}y away')
    if not nearby and reference_search_points:
        # The public Classic reference is a *camp search waypoint*,
        # not a verified NPC spawn. Route there using Detour only when
        # the local DB cannot find any eligible nearby NPC source.
        # A target must STILL be live-identified by entry/GUID,
        # hostile, in Fireball range and credited in the journal.
        reference = [
            point for point in reference_search_points
            if (point.entry in allowed_sources and
                point.map_id == world.map_id and
                # 360y is the local *database* scan radius, not a
                # valid limit for travelling to a separately sourced
                # quest camp. Aarr's last verified spider-cave position
                # is ~450y from Samuel's camp. Keep this source-only
                # fallback bounded and still require a Detour route.
                point.position.distance_to(world.position) <= 600 and
                (not spec.hotspots or
                 min(point.position.distance_to(h)
                     for h in spec.hotspots)<=100) and
                all(point.position.distance_to(blocked)>5.0
                    for blocked in unhittable_positions))]
        if reference:
            nearby = reference
            reference_only = True
            nearest_reference = min(
                point.position.distance_to(world.position)
                for point in reference)
            log(f'No local creature spawn for {allowed_sources} '
                f'near player; navigating {nearest_reference:.1f}y '
                f'toward an externally sourced search area only '
                '(not verified NPC spawn). '
                'Live creature entry/GUID still required before combat')
        else:
            offsets = [
                f'{point.entry}: {point.position.distance_to(world.position):.1f}y'
                for point in reference_search_points
                if point.entry in allowed_sources
                and point.map_id == world.map_id]
            log('No eligible reference search area on this map '
                '(max 600y from player, within 100y of XML hotspot); '
                + (', '.join(offsets) if offsets else 'no matching NPC entry'))
    if (not nearby and spec.hotspots and not collect_items
            and not reference_search_points):
        # Explicitly supplied reference locations have their own entry,
        # geography and distance restrictions; do not bypass a rejected
        # reference by treating its XML hotspot as a generic search site.
        # Explicit XML search areas are not creature spawn proof. Use
        # them only as navigation targets, then require the live mob ID.
        nearby=[Spawn(expected,world.map_id,h.x,h.y,h.z) for h in spec.hotspots
            if 4<world.position.distance_to(h)<=MAP_YARDS and
            all(h.distance_to(b)>5 for b in unhittable_positions)]
        if nearby:
            remote_camp=True
            reference_only=True
            log('Exact spawn not found; using explicit XML objective hotspots as search locations only')
    # Patrol refreshes may reset visits, but not proven terrain failures.
    nearby = [p for p in nearby
              if (round(p.x), round(p.y), round(p.z)) not in failed_navigation]
    nearby=outside_patrols(nearby,patrols,log)
    nearby=rank_spawn_density(nearby,spawns,world,reference_only=reference_only,log=log)
    return SpawnSearch(nearby, reference_only, remote_camp)


def outside_patrols(candidates, patrols, log=lambda _:None):
    """Drop camp sites inside a known elite patrol's exclusion.

    Every route into such a site is refused by the patrol gate, so choosing it
    ends in 'no verified bypass of realm elite patrol'. Live: the Skittering
    Blood camp was planned at (1192,1875), 34y from the Son of Arugal's loop,
    while dozens of spiders sit 60-200y clear of it. Keep them all if every
    site is inside, so the normal refusal still explains itself.
    """
    if not patrols or not candidates:
        return candidates
    from wotlkbuddy.questing.elite_threats import gap
    clear = [c for c in candidates if gap(c.position, patrols) >= 0]
    if clear and len(clear) < len(candidates):
        log(f'Camp planning: {len(candidates)-len(clear)} of {len(candidates)} sites are inside '
            'a known elite patrol; choosing among the rest')
    return clear or candidates


def next_unvisited_spawn(candidates, recently_visited):
    """Limit attempts at a spawn to two until the next patrol refresh."""
    places = [(p, (round(p.x), round(p.y), round(p.z))) for p in candidates]
    return next((p for p, key in places if recently_visited.get(key, 0) < 2), None)


def rank_spawn_density(candidates, db, world, *, reference_only=False, log=lambda _:None):
    """Prefer isolated search destinations before entering a crowded camp.

    Static spawn rows are NOT evidence of current aggro or linked combat.
    Density only changes search order; live encounter and navmesh checks
    remain authoritative. Keep a distance fallback for legacy databases.
    """
    lookup=getattr(db,'nearby',None)
    if reference_only or not callable(lookup) or len(candidates)<2:
        return sorted(candidates,key=lambda p:p.position.distance_to(world.position))
    ranked=[]
    for spawn in candidates:
        center=spawn.position
        neighbors=lookup(world.map_id,center,24.)
        # Ignore the candidate's own spawn, but not a different creature
        # sharing the same coordinates. Deduplicate repeated database rows.
        close={(m.entry,m.x,m.y,m.z) for m in neighbors
               if abs(m.z-spawn.z)<=4 and m.position.distance_to(center)<=18
               and (m.entry,m.x,m.y,m.z)!=(spawn.entry,spawn.x,spawn.y,spawn.z)}
        # A modest distance premium is cheaper than a blocked pack/replan.
        distance=center.distance_to(world.position)
        ranked.append((distance+45*max(0,len(close)-1)+12*len(close),len(close),distance,spawn))
    ranked.sort(key=lambda item:item[:3])
    return [item[3] for item in ranked]
