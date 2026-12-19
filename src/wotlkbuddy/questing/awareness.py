"""Spatial discovery without repeated target cycling.

Template observations are planning hints, not attack authorization. Every
actual pull still requires an exact GUID and current client hostility/range.
"""
from dataclasses import replace
from time import monotonic, sleep as real_sleep

from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.combat import creature_entry_from_guid
from wotlkbuddy.live.world_position import passive_creature, observed_race_token, creature_relation


class ObjectAwareness:
    def __init__(self, *, read, capture, driver, log=lambda _:None,
                 sleep=real_sleep, now=monotonic, tracker=None):
        self.read=read
        self.capture=capture
        self.driver=driver
        self.log=log
        self.sleep=sleep
        self.now=now
        self.tracker=tracker
        self.names={}
        self.classified={}
        self.templates={}
        self.probed={}
        self.last_tab=float('-inf')
        self.owner=None
        from wotlkbuddy.live.faction_catalog import realm_factions
        catalog = realm_factions()
        if catalog is None:
            self.log('Faction resolution: legacy hints; realm FactionTemplate.dbc and Faction.dbc not loaded')
        else:
            self.log(f'Faction resolution: DBC catalog, {len(catalog.templates)} templates, '
                     f'{len(catalog.factions)} factions')

    def _guard(self,state,owner):
        if (state.truncated or state.player.dead or state.player.guid!=owner or
                self.driver.emergency_stop_requested() or not self.driver.wow_is_foreground()):
            raise LiveControlError('Creature awareness interrupted by player identity or input focus')

    def _fresh(self,state):
        from wotlkbuddy.live.frame_stall import await_frame, tracker
        owner=state.player.guid
        return await_frame(capture=self.capture, sequence=state.sequence,
                           guard=lambda frame:self._guard(frame,owner),
                           tracker=self.tracker or tracker(),
                           message='Creature awareness telemetry stalled',
                           sleep=self.sleep, first_wait=.10)

    def _observe(self,state,rows):
        from wotlkbuddy.questing.encounter import Enemy
        guid=state.player.target_guid
        mob=rows.get(guid)
        t=state.combat_target
        if not mob or not t or t.entry_id!=mob.entry or creature_entry_from_guid(guid)!=mob.entry:
            return
        if state.player.target_name:
            self.names[mob.entry]=state.player.target_name
        if t.reaction is None:
            return
        enemy=None
        if t.attackable and not t.dead and t.health>0 and 1<=t.reaction<=3:
            enemy=Enemy(guid,mob.entry,state.player.target_name,mob.position,
                        t.level,t.classification,t.health,getattr(t,'creature_type',''))
        stamp=self.now()
        self.classified[guid]=(stamp,mob.entry,mob.faction,enemy)
        # A matching entry AND known faction may indicate a potential add.
        # Never copy a friendly classification onto an unverified GUID.
        if mob.faction is not None:
            key=(mob.entry,mob.faction)
            if enemy is not None:
                self.templates[key]=(stamp,enemy)
            else:
                self.templates.pop(key,None)

    def acquire(self,state,guid,entry):
        """Try exact name, then at most one globally throttled Tab for this pull."""
        self._guard(state,state.player.guid)
        if state.player.in_combat or state.player.target_guid==guid:
            return state
        name=self.names.get(entry)
        select=getattr(self.driver,'target_objective_name',None)
        if name and callable(select) and select(name):
            self.log(f'Exact-name acquisition: {name} (entry {entry}), expected GUID {guid}')
            state=self._fresh(state)
            if state.player.in_combat or state.player.target_guid==guid:
                return state
            self.log(f'Exact-name acquisition not verified: selected {state.player.target_guid or "<none>"}; expected {guid}')
        stamp=self.now()
        if not retry_due(self,guid,stamp):
            return state
        if (isinstance(getattr(self.driver,'entrance_approach_guid',None),str)
                and stamp-getattr(self,'last_view_probe',float('-inf'))>=12):
            self.last_view_probe=stamp
            state=hover_acquire_guard(self,state,guid,entry)
            if state.player.in_combat or state.player.target_guid==guid:
                return state
        nearby_guard=any(getattr(self.driver,flag,False) is True for flag in
                         ('objective_clearance_active','clearing_before_patrol','forward_object_route'))
        interval=3. if nearby_guard else 12.
        if stamp-self.last_tab>=interval:
            self.last_tab=stamp
            self.log(f'Target acquisition fallback: Tab cycle for {entry} {guid}')
            # A same-name pack defeats exact-name selection; /targetenemy
            # cycles nearest enemies, so a few presses can still land on the
            # scanned GUID. Fail closed after the cycle budget, as before.
            for cycle in range(1,4):
                self.driver.chat('/targetenemy')
                state=self._fresh(state)
                if state.player.in_combat or state.player.target_guid==guid:
                    return state
                if cycle<3:
                    self.log(f'Tab cycle {cycle}: selected '
                             f'{state.player.target_guid or "<none>"}; expected {guid}, cycling')
        note_miss(self,guid,stamp)
        return state

    def survey(self,state,position,relevant=lambda _:True,*,probe=True):
        """Map nearby creatures; no Tab input, even if classification is missing."""
        self._guard(state,state.player.guid)
        owner=(state.player.guid,position.map_id)
        if owner!=self.owner:
            self.owner=owner
            self.classified.clear()
            self.templates.clear()
            self.probed.clear()
        stamp=self.now()
        self.classified={g:v for g,v in self.classified.items() if stamp-v[0]<=60}
        self.templates={k:v for k,v in self.templates.items() if stamp-v[0]<=60}
        rows={m.guid:m for m in self.read(state,position.position)
              if m.entry>0 and relevant(m)}
        self._observe(state,rows)
        race_token = observed_race_token(state)

        def exact(m):
            cached=self.classified.get(m.guid)
            return cached if cached and cached[1:3]==(m.entry,m.faction) else None

        def hint(m):
            return self.templates.get((m.entry,m.faction)) if m.faction is not None else None

        # One deliberate named probe at most, and never disturb a selected
        # hostile that is being assessed for a pull.
        select=getattr(self.driver,'target_objective_name',None)
        current=state.combat_target
        preserve=bool(state.player.target_guid and current and current.attackable and
                      not current.dead and current.reaction is not None and
                      1<=current.reaction<=3)
        if probe and not preserve and not state.player.in_combat and callable(select):
            for mob in sorted(rows.values(),key=lambda m:m.position.distance_to(position.position)):
                name=self.names.get(mob.entry)
                if (exact(mob) or hint(mob) or passive_creature(mob, race_token=race_token) or not name or
                        stamp-self.probed.get(mob.entry,float('-inf'))<20):
                    continue
                self.probed[mob.entry]=stamp
                if select(name):
                    state=self._fresh(state)
                    self._observe(state,rows)
                break

        enemies=[]
        unknown=[]
        inferred=0
        passive=0
        from wotlkbuddy.questing.encounter import Enemy
        attacker=attacking_entry(state)
        for mob in rows.values():
            cached=exact(mob)
            if cached is not None:
                enemy=cached[3]
            elif attacker is not None and mob.entry==attacker and mob.health:
                # A neutral creature that is fighting him is no bystander:
                # live 20261214-045115 the Rift Spawns (faction 7) beating
                # him were 'passive ignored', so no Frost Nova saw an
                # attacker in reach and he died casting Fireballs.
                enemy=Enemy(mob.guid,mob.entry,self.names.get(mob.entry,''),
                            mob.position,mob.level,'unknown',mob.health)
                inferred+=1
            elif passive_creature(mob, race_token=race_token):
                passive+=1
                continue
            else:
                template=hint(mob)
                if template is not None:
                    enemy=template[1]
                elif (creature_relation(mob, race_token=race_token) == 'hostile'
                      and mob.health is not None and mob.health>0):
                    # Live descriptor faction gives a planning hint without
                    # targeting. Do not cast until Lua confirms exact hostility.
                    enemy=Enemy(mob.guid,mob.entry,self.names.get(mob.entry,''),
                                mob.position,mob.level,'unknown',mob.health)
                else:
                    unknown.append(mob)
                    continue
                inferred+=1
            if enemy is not None:
                enemies.append(replace(enemy,guid=mob.guid,position=mob.position,
                                       health=mob.health if mob.health is not None else enemy.health,
                                       level=mob.level if mob.level is not None else enemy.level))
        # A repeat of the same census is console noise, not information: live
        # Arlan 20261217-020620 spent 136 of 1,108 lines (12%) restating five
        # objects and one hostile. Say it when it changes; otherwise keep the
        # heartbeat.
        summary=(len(rows), len(enemies), inferred, passive, len(unknown),
                 tuple(sorted(str(enemy.guid) for enemy in enemies)))
        if rows and (summary != getattr(self, '_last_aware_summary', None)
                     or monotonic() - getattr(self, '_last_aware_note', 0.)
                     >= 15.):
            self._last_aware_summary = summary
            self._last_aware_note = monotonic()
            self.log(f'Object awareness: {len(rows)} nearby objects, {len(enemies)-inferred} confirmed hostile, '
                     f'{inferred} potential faction/template hostile, {passive} passive ignored, '
                     f'{len(unknown)} unclassified; 0 scan Tabs')
        return state,tuple(enemies),tuple(unknown)


def attacking_entry(state):
    """The entry of the creature verified attacking him in this fight, or None."""
    t=state.combat_target
    if (not state.player.in_combat or t is None or t.attacks_player is not True
            or t.dead or not t.attackable or not getattr(t,'entry_id',0)):
        return None
    return t.entry_id


MISS_RETRY = 45.   # seconds before the camera views and Tab are tried again on one GUID


def retry_due(awareness,guid,stamp):
    """Camera views and Tab only once per GUID per MISS_RETRY seconds.

    Live 20261219-013549: a Rotting Ancestor on the ramp below could not be
    selected, and every scan step swung the camera through seven views with
    the cursor over eight points, then Tabbed, about eleven seconds each time,
    eight times in four minutes. The exact-name try (no camera, no cursor)
    still runs every time.
    """
    missed=getattr(awareness,'missed',None)
    if missed is None:
        missed=awareness.missed={}
    last=missed.get(guid)
    if last is None or stamp-last>=MISS_RETRY:
        return True
    if not getattr(awareness,'_miss_said',{}).get(guid)==last:
        awareness._miss_said={**getattr(awareness,'_miss_said',{}),guid:last}
        awareness.log(f'{guid} could not be selected {stamp-last:.0f}s ago (another floor or no line of '
                      f'sight); no camera sweep or Tab for it for {MISS_RETRY-(stamp-last):.0f}s')
    return False


def note_miss(awareness,guid,stamp):
    missed=getattr(awareness,'missed',None)
    if missed is None:
        missed=awareness.missed={}
    missed[guid]=stamp


def hover_acquire_guard(awareness,state,guid,entry):
    """Probe a few camera views for an exact living WorldFrame GUID.

    No blind click, no character steering and no attack authorization.
    Recheck measured player facing/location after every view change.
    """
    from math import pi
    from wotlkbuddy.live.control import TargetInterrupted
    driver=awareness.driver
    factory=getattr(driver,'corpse_mouse',None)
    locate=getattr(driver,'combat_position',None)
    if (not callable(factory) or not callable(locate)
            or getattr(state,'mouse_world_dead',None) is None
            or getattr(state,'spell_targeting',False)):
        return state
    mouse=factory()
    orbit=getattr(mouse,'orbit_view',None)
    if not callable(orbit):
        return state
    first=locate(state)
    tilt=getattr(mouse,'tilt_view',None)
    views=[(orbit,0)]
    if callable(tilt):
        # Indoor ramps need vertical viewing angles as well as yaw.
        # Try both pitches, restoring the starting pitch on total failure.
        views.extend(((tilt,65),(tilt,-100),(tilt,35)))
    views.extend(((orbit,80),(orbit,-160),(orbit,80)))
    for adjust,delta in views:
        awareness._guard(state,state.player.guid)
        if state.player.in_combat or getattr(state,'spell_targeting',False):
            return state
        if delta:
            adjust(delta)
            state=awareness._fresh(state)
            where=locate(state)
            turn=abs((where.facing_rad-first.facing_rad+pi)%(2*pi)-pi)
            if (where.map_id!=first.map_id or where.position.distance_to(first.position)>.5
                    or turn>.10):
                raise TargetInterrupted('Camera view change displaced character; fresh Detour replan required')
            if state.player.in_combat:
                return state
        points=((.50,.56),(.43,.61),(.57,.61),(.34,.50),(.66,.50))
        if callable(tilt):
            points+=((.50,.35),(.50,.45),(.50,.72))
        for x,y in points:
            mouse.move(x,y)
            state=awareness._fresh(state)
            if state.player.in_combat or getattr(state,'spell_targeting',False):
                return state
            if state.mouse_world_guid!=guid or state.mouse_world_dead is not False:
                continue
            state=awareness._fresh(state)
            if state.player.in_combat or getattr(state,'spell_targeting',False):
                return state
            if state.mouse_world_guid!=guid or state.mouse_world_dead is not False:
                continue
            mouse.left_click()
            state=awareness._fresh(state)
            if state.player.target_guid==guid and state.combat_target and state.combat_target.entry_id==entry:
                awareness.log(f'Camera sweep: exact living guard {guid} selected through WorldFrame')
                return state
    return state
