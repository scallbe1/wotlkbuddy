"""Shared combat awareness for normal and recovery phases."""
from time import monotonic

from wotlkbuddy.questing.awareness import ObjectAwareness
from wotlkbuddy.live.world_position import (
    verified_live_position, verified_target_position, verified_nearby_creature_details)


FRAME_SECONDS=.3        # one telemetry frame's position is good this long


def per_frame(read,*,now=monotonic):
    """`read(state)`, once per telemetry frame.

    Each read checks itself with two samples 0.12 seconds apart. One Frost Nova
    decision asked five times about the same frame: 1.2 seconds per cast over
    76 casts, in a run whose six deaths were all lost by a cast or two
    (live 20261227-013107).
    """
    last=[None,0.,None]
    def once(state):
        sequence=getattr(state,'sequence',None)
        key=(state.player.guid,getattr(state.player,'target_guid',None),sequence)
        if isinstance(sequence,int) and last[0]==key and now()-last[1]<FRAME_SECONDS:
            return last[2]
        last[2]=read(state)
        last[0],last[1]=key,now()
        return last[2]
    return once


def bind_combat_awareness(driver, *, pid, cap, log):
    driver.combat_position=per_frame(lambda s: verified_live_position(s,pid=pid)[1])
    driver.target_position=per_frame(lambda s: verified_target_position(s,pid=pid))
    driver.control_range=lambda s: driver.combat_position(s).position.distance_to(driver.target_position(s))
    driver.awareness=ObjectAwareness(
        read=lambda state,center:verified_nearby_creature_details(
            state,pid=pid,center=center,radius=50 if state.player.in_combat else 80),
        capture=cap,driver=driver,log=log)
    driver.patrol_observe=lambda state,center:verified_nearby_creature_details(
        state,pid=pid,center=center,radius=80)
    from wotlkbuddy.combat.mob_roles import realm_names
    driver.awareness.names.update(realm_names())
    from wotlkbuddy.live.travel_blink import bind_travel_blink
    bind_travel_blink(driver)
    # This ID was observed from this character's spellbook in this session.
    # Never manufacture a learned spell or transfer another character's ID.
    learned=getattr(driver,'learned_control',None)
    if isinstance(learned,dict) and type(learned.get('Polymorph')) is int:
        driver.verified_polymorph_id=learned['Polymorph']


def validate_linked_memory(driver,state,map_id):
    """Keep only same-map active encounters; death ends all control claims."""
    memory=getattr(driver,'linked_combat_memory',None)
    if not isinstance(memory,dict):
        return
    if memory.get('map_id')!=map_id or state.player.dead or not state.player.in_combat:
        memory.clear()
    memory['map_id']=map_id


def bind_combat_clearance(driver,nav,map_id):
    """Shared mesh clearance for combat backsteps, including recovery."""
    from wotlkbuddy.questing.ranged_pull import combat_step_clear
    driver.direct_path_clear=lambda start,end:combat_step_clear(nav,map_id,start,end)
    driver.combat_way=lambda start,end:nav.find_path(map_id,start,end)


def with_navigation(args,use):
    """use(nav) with a navigation worker when the run has one, else use(None)."""
    from pathlib import Path
    dll=getattr(args,'nav_dll',None)
    python=getattr(args,'python32',None)
    if not dll or not python or not Path(dll).is_file() or not Path(python).is_file():
        return use(None)
    from wotlkbuddy.navigation.proxy import NavigationProxy
    with NavigationProxy(python,dll) as nav:
        return use(nav)


def settle_with_clearance(args,driver,map_id,settle,state):
    """Recover the existing encounter using the same short-step mesh checks.

    Missing navigation must never suppress stationary defensive combat.
    """
    from pathlib import Path
    from wotlkbuddy.navigation.proxy import NavigationProxy
    dll=getattr(args,'nav_dll',None)
    python=getattr(args,'python32',None)
    if not dll or not python or not Path(dll).is_file() or not Path(python).is_file():
        return settle(state)
    with NavigationProxy(python,dll) as nav:
        bind_combat_clearance(driver,nav,map_id)
        try:
            return settle(state)
        finally:
            driver.direct_path_clear=driver.combat_way=None


def clear_dead_encounter(args,state):
    if state.player.dead:
        record=getattr(args,'_hunt_memory',{}).get(state.player.guid,{})
        record.get('linked_combat_memory',{}).clear()
