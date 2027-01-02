"""Acquire live authorized hunt targets before falling back to static spawn search."""
from __future__ import annotations

from wotlkbuddy.live.codec import ClientTelemetry


def above_him(mob, state):
    """Levels a source creature stands above him; 0 at or below his level.

    The operator: surely there are lower level mages to kill. Live 20261221-043443:
    the nearest Dalaran gem carrier was a level 20 Wizard, picked three times
    over the level 13-15 Apprentices further along; three deaths.
    """
    level = getattr(mob, 'level', None)
    mine = getattr(state.player, 'level', None)
    if not isinstance(level, int) or not isinstance(mine, int):
        return 0
    return max(0, level - mine)


def select_quest_creature(s, ranked, where, *, driver, nav, log):
    """Select the best live quest creature, or the one of its kind the client picked instead.

    Selecting by name gives whichever stands nearest. Live 20261227-001248: that was
    a Befouled Water Elemental too, dropped 13 times in four minutes for being
    another one than planned. The fight check judges whichever he selected.
    """
    from wotlkbuddy.questing.hunt_height_staging import floats_above, target_height_reachable
    from wotlkbuddy.questing.rejected_encounters import recent_rejection
    def in_reach(mob):
        return (offered_here(driver,where,mob) or floats_above(s,where,mob.position)
                or target_height_reachable(nav,where,mob.position))
    live={m.guid:m for m in ranked}
    attempts=0
    for mob in ranked[:6]:
        if not in_reach(mob):
            log(f'Target approach blocked: {mob.entry} {mob.guid}; '
                f'height {mob.position.z-where.z:+.1f}y, no verified connected route')
            continue
        if attempts>=3:
            break
        attempts+=1
        s=driver.awareness.acquire(s,mob.guid,mob.entry)
        if s.player.in_combat:
            break
        got,t=live.get(s.player.target_guid),s.combat_target
        if got is None or not t or t.entry_id!=got.entry or not t.attackable or t.dead:
            continue
        if got is not mob and (above_him(got,s)>above_him(mob,s) or recent_rejection(driver,where,got)
                               or not in_reach(got)):
            continue
        log(f'Object-selected quest creature {got.entry} {got.guid}, '
            f'{got.position.distance_to(where.position):.1f}y, height {got.position.z-where.z:+.1f}y'
            + ('' if got is mob else f'; the client chose it over {mob.guid}, and it counts the same'))
        return s,True
    return s,False


def acquire_hunt_target(s: ClientTelemetry, *, driver, spec, allowed_sources,
                        unhittable_guids, force_spawn_search, world_position,
                        fresh, log, creature_entry_from_guid, terrain=None, nav=None) -> ClientTelemetry:
    """Preserve the object-awareness and bounded legacy targeting policies."""
    # Find a live target already on screen first. If none can be selected,
    # navigate near a verified nearby spawn constrained to profile hotspots.
    if not s.player.in_combat and not force_spawn_search:
        awareness=getattr(driver,'awareness',None)
        if awareness is not None:
            _,where=world_position(s)
            if terrain is not None and not terrain.anchors:
                terrain.remember(where)
            rows=awareness.read(s,where.position)
            possible=[m for m in rows if m.entry in allowed_sources and
                      m.guid not in unhittable_guids and
                      (getattr(m, 'health', None) is None or m.health > 0)]
            from wotlkbuddy.questing.hunt_height_staging import FLOOR_APPROACH_HEIGHT, floats_above
            from wotlkbuddy.questing.loners import loners_only
            from wotlkbuddy.questing.death_summons import look_for
            possible,only=look_for(s,allowed_sources,possible,where,log)
            possible=possible if only else loners_only(driver,s,where,possible,[m for m in rows if getattr(m,'health',None)!=0],log)
            memory=getattr(terrain,'entrance',None)
            if memory is not None and memory.map_id==where.map_id:
                tracked=next((m for m in possible if m.guid==memory.guid),None)
                if tracked and abs(tracked.position.z-where.z)>6 and not floats_above(s,where,tracked.position):
                    # Keep the measured quest destination, but do not target
                    # through intervening floors. Entrance planning reads the
                    # same live object and clears guards on the connected route.
                    if s.player.target_guid==tracked.guid:
                        driver.chat('/cleartarget')
                        s=fresh(s)
                    log('Entrance descent: retaining live objective location; clearing accessible route guards before targeting objective')
                    return s
            from wotlkbuddy.questing.rejected_encounters import recent_rejection
            from wotlkbuddy.navigation.realm_mesh import target_surface_penalty
            from wotlkbuddy.questing.live_hunt_density import (nearest_ally_yards,
                                                                nearby_threat_count)
            from wotlkbuddy.questing.death_summons import summoners_of
            from wotlkbuddy.questing.isolation import current_choice
            def rank(m):
                distance=m.position.distance_to(where.position)
                # A creature that only appears when another dies (Nightlash,
                # The Dead Fields) is the real source: when she shows up she
                # comes first, wherever she stands. Live 20261213-204710:
                # Tras saw her 49 yards off and went back to Rot Hide Mystics.
                # Otherwise choose a nearby viable source before chasing an
                # ideal maximum-range pull. The encounter survey still vetoes unsafe packs.
                # The two middle keys are the periphery, live 20261214-202406: all
                # three Ravenclaw Drudgers tied on crowd count, the tie fell to
                # distance, and the winner was the deepest mob on the terrace --
                # a climb into the camp, then a second drudger arriving. Take the
                # mob standing farthest from its own kind, and one on this floor
                # over one that has to be climbed to.
                return (not summoners_of(m.entry),m.guid!=current_choice(driver),recent_rejection(driver,where,m),
                        above_him(m,s),
                        nearby_threat_count(m,rows,s), -nearest_ally_yards(m,rows,s),
                        abs(m.position.z-where.position.z)>FLOOR_APPROACH_HEIGHT and not floats_above(s,where,m.position),
                        distance > 35,
                        target_surface_penalty(getattr(where,'map_id',None),m.position), distance)
            s,selected=select_quest_creature(s,sorted(possible,key=rank),where,driver=driver,nav=nav,log=log)
            if terrain is not None and not s.player.in_combat:
                terrain.scan(where,failed=not selected and any(m.entry in allowed_sources and m.guid not in unhittable_guids for m in rows))
            if not selected and not s.player.in_combat and s.player.target_guid:
                driver.chat('/cleartarget')
                s=fresh(s)
        else:
            # Profile names can avoid cycling unrelated neutral units. The
            # selected target must still pass the exact entry and GUID checks.
            select_name = getattr(driver, 'target_objective_name', None)
            if callable(select_name) and not (s.combat_target and
                    s.combat_target.entry_id in allowed_sources and
                    s.combat_target.attackable and not s.combat_target.dead):
                names = tuple(dict.fromkeys(source.name for source in spec.sources
                              if source.kind == 'mob' and source.entry in allowed_sources
                              and source.name))
                for name in names[:4]:
                    if not select_name(name):
                        continue
                    s = fresh(s)
                    if s.player.in_combat or (s.combat_target and
                            s.combat_target.entry_id in allowed_sources and
                            s.combat_target.attackable and not s.combat_target.dead and
                            creature_entry_from_guid(s.player.target_guid) == s.combat_target.entry_id):
                        break
            visited: set[str] = set()
            for _ in range(7):
                if s.player.in_combat:
                    break
                if s.player.target_guid in unhittable_guids:
                    log(f'Skipping previously blocked creature '
                        f'{s.player.target_guid}; exact GUID only')
                    driver.chat('/cleartarget')
                    s=fresh(s)
                if (s.combat_target and
                        s.combat_target.entry_id in allowed_sources and
                        s.combat_target.attackable and not s.combat_target.dead
                        and s.player.target_guid not in unhittable_guids):
                    break
                driver.chat('/targetenemy')
                s = fresh(s)
                if s.player.target_guid in visited:
                    break
                visited.add(s.player.target_guid)
    return s


def offered_here(driver,where,mob):
    """The entrance model offered a pull at this mob from where he stands."""
    offer=getattr(driver,'entrance_firing_offer',None)
    return (isinstance(offer,tuple) and len(offer)==4 and offer[1]==mob.guid
            and offer[2].distance_to(where.position)<=1)
