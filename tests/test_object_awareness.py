from dataclasses import replace
from types import SimpleNamespace as NS

import pytest
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.world_position import NearbyCreature
from wotlkbuddy.questing.awareness import ObjectAwareness
from wotlkbuddy.questing.threat_scan import scan_and_clear_hostiles
from wotlkbuddy.live.control import LiveControlError
from test_horde_combat_v019 import snap

G1='0xF13000079500058F'
G2='0xF130000795000606'
G3='0xF1300005F500057B'
ENTRY=1941

def setup(rows, targets=()):
    s=snap()
    state=[replace(s,player=replace(s.player,target_guid='',target_name=''))]
    queue=iter(targets)
    commands=[]
    def capture():
        return state[0]
    def target(guid):
        old=state[0]
        row=next((m for m in rows if m.guid==guid),None)
        t=replace(s.combat_target,entry_id=row.entry if row else 0,
                  health=137,reaction=2,attackable=True,dead=False)
        state[0]=replace(old,sequence=old.sequence+1,combat_target=t,
             player=replace(old.player,target_guid=guid,target_name='Rot Hide Graverobber'))
    def chat(c):
        commands.append(c)
        if c=='/targetenemy':
            target(next(queue,state[0].player.target_guid))
    def select(name):
        commands.append('/targetexact '+name)
        target(G1)
        return True
    driver=NS(chat=chat,target_objective_name=select,wow_is_foreground=lambda:True,
              emergency_stop_requested=lambda:False)
    awareness=ObjectAwareness(read=lambda s,p:rows,capture=capture,driver=driver,
                              sleep=lambda _:None)
    where=NS(position=Vec3(0,0,0),map_id=0,z=0,player_guid=s.player.guid)
    return state,commands,awareness,where,driver

def test_empty_spatial_scan_requires_no_tab_targeting():
    state,commands,awareness,where,_=setup(())
    _,enemies,unknown=awareness.survey(state[0],where)
    assert enemies==unknown==()
    assert commands==[]

def test_known_name_acquires_discovered_guid_without_tab():
    mob=NearbyCreature(G1,ENTRY,Vec3(32,0,0),137,14)
    state,commands,awareness,where,_=setup((mob,))
    awareness.names[ENTRY]='Rot Hide Graverobber'
    _,enemies,unknown=awareness.survey(state[0],where)
    assert [e.guid for e in enemies]==[G1] and not unknown
    assert commands==['/targetexact Rot Hide Graverobber']

def test_same_template_adds_are_mapped_without_tab():
    rows=(NearbyCreature(G1,ENTRY,Vec3(32,0,0),137,14),
          NearbyCreature(G2,ENTRY,Vec3(33,2,0),137,14))
    state,commands,awareness,where,_=setup(rows)
    awareness.names[ENTRY]='Rot Hide Graverobber'
    _,enemies,unknown=awareness.survey(state[0],where)
    assert {e.guid for e in enemies}=={G1,G2} and not unknown
    assert commands==['/targetexact Rot Hide Graverobber']
    for _ in range(20):
        awareness.survey(state[0],where)
    assert commands==['/targetexact Rot Hide Graverobber']

def test_unclassified_object_is_retained_not_guessed_hostile():
    rows=(NearbyCreature(G1,ENTRY,Vec3(32,0,0),137,14),
          NearbyCreature(G3,1525,Vec3(24,2,0),120,9999))
    state,commands,awareness,where,_=setup(rows,(G1,))
    awareness.names[ENTRY]='Rot Hide Graverobber'
    _,enemies,unknown=awareness.survey(state[0],where)
    assert [e.guid for e in enemies]==[G1]
    assert [m.guid for m in unknown]==[G3]
    assert commands==['/targetexact Rot Hide Graverobber']

def test_unclassified_route_hazard_stops_before_advance():
    rows=(NearbyCreature(G3,1525,Vec3(23,0,0),120,9999),)
    state,commands,awareness,where,driver=setup(rows)
    driver.awareness=awareness
    with pytest.raises(LiveControlError,match='unclassified nearby object'):
        scan_and_clear_hostiles(initial=state[0],player_position=where,
            path_ahead=(Vec3(30,0,0),),capture=lambda:state[0],driver=driver,
            target_position=lambda s:Vec3(23,0,0),sleep=lambda _:None,
            detection_yards=35,corridor_yards=18)
    assert commands==[]


def test_acquisition_fallback_is_one_tab_then_cooldown():
    rows=(NearbyCreature(G1,ENTRY,Vec3(32,0,0),137,14),
          NearbyCreature(G2,ENTRY,Vec3(33,2,0),137,14))
    state,commands,awareness,where,_=setup(rows,(G1,G2))
    clock=[0.]
    awareness.now=lambda:clock[0]
    for _ in range(20):
        awareness.acquire(state[0],G2,ENTRY)
    # One cycle budget lands on G2 (G1 is cycled through first); the
    # 12s throttle then keeps later attempts command-free, and once G2
    # is selected acquire() returns without any input at all.
    assert commands==['/targetenemy']*2
    clock[0]=12.
    result=awareness.acquire(state[0],G2,ENTRY)
    assert result.player.target_guid==G2
    assert commands==['/targetenemy']*2


def test_tab_cycle_reaches_scanned_guid_among_same_names():
    # 2026-11-28 live defect: two same-name Scarlet Zealots defeated exact
    # name selection, one Tab missed the scanned GUID, and the whole route
    # was abandoned as an unsafe pack. Cycling must reach the expected GUID.
    rows=(NearbyCreature(G1,ENTRY,Vec3(32,0,0),137,14),
          NearbyCreature(G2,ENTRY,Vec3(33,2,0),137,14))
    state,commands,awareness,where,_=setup(rows,(G1,G2))
    awareness.names[ENTRY]='Rot Hide Graverobber'
    result=awareness.acquire(state[0],G2,ENTRY)
    assert result.player.target_guid==G2
    assert commands==['/targetexact Rot Hide Graverobber',
                      '/targetenemy','/targetenemy']


def test_tab_cycle_budget_exhausts_and_fails_closed():
    rows=(NearbyCreature(G1,ENTRY,Vec3(32,0,0),137,14),
          NearbyCreature(G2,ENTRY,Vec3(33,2,0),137,14))
    state,commands,awareness,where,_=setup(rows,(G1,G1,G1,G1))
    result=awareness.acquire(state[0],G2,ENTRY)
    assert result.player.target_guid==G1
    assert commands==['/targetenemy']*3


def test_passive_encounter_survey_never_changes_target():
    rows=(NearbyCreature(G1,ENTRY,Vec3(32,0,0),137,9999),)
    state,commands,awareness,where,_=setup(rows)
    awareness.names[ENTRY]='Rot Hide Graverobber'
    _,enemies,unknown=awareness.survey(state[0],where,probe=False)
    assert enemies==() and len(unknown)==1
    assert commands==[]


def test_rat_and_turkey_do_not_block_navigation():
    rows=(NearbyCreature('0xF1300080340062CB',32820,Vec3(6,0,0),8,7,1),
          NearbyCreature('0xF130000FEB0005A1',4075,Vec3(15,0,0),8,31,1))
    state,commands,awareness,where,driver=setup(rows)
    driver.awareness=awareness
    _,enemies,unknown=awareness.survey(state[0],where)
    assert not enemies and not unknown
    result=scan_and_clear_hostiles(initial=state[0],player_position=where,
        path_ahead=(Vec3(30,0,0),),capture=lambda:state[0],driver=driver,
        target_position=lambda s:Vec3(0,0,0),sleep=lambda _:None,
        detection_yards=35,corridor_yards=18)
    assert result==state[0]
    assert commands==[]


def test_live_rothide_faction_is_passive_discovery_not_attack_permission():
    rows=(NearbyCreature(G1,ENTRY,Vec3(32,0,0),137,70,7),)
    state,commands,awareness,where,_=setup(rows)
    _,enemies,unknown=awareness.survey(state[0],where,probe=False)
    assert len(enemies)==1 and enemies[0].guid==G1
    assert enemies[0].level==7 and enemies[0].classification=='unknown'
    assert not unknown and not commands


def test_unknown_behind_player_does_not_block_retreat():
    rows=(NearbyCreature(G3,1525,Vec3(-6,0,0),120,9999),)
    state,commands,awareness,where,driver=setup(rows)
    driver.awareness=awareness
    result=scan_and_clear_hostiles(initial=state[0],player_position=where,
        path_ahead=(Vec3(15,0,0),),capture=lambda:state[0],driver=driver,
        target_position=lambda s:Vec3(0,0,0),sleep=lambda _:None,
        detection_yards=35,corridor_yards=18)
    assert result==state[0] and not commands


def test_undercity_friendly_npcs_do_not_block_merchant_route():
    rows = (NearbyCreature('0xF13000090A000587', 2314, Vec3(11.7, 0, 0), 100, 68, 5),
            NearbyCreature('0xF130000854000590', 2132, Vec3(21.8, 0, 0), 100, 68, 25))
    state, commands, awareness, where, driver = setup(rows)
    driver.awareness = awareness
    _, enemies, unknown = awareness.survey(state[0], where)
    assert enemies == unknown == ()
    result = scan_and_clear_hostiles(
        initial=state[0], player_position=where, path_ahead=(Vec3(5.65, 0, 0),),
        capture=lambda: state[0], driver=driver, target_position=lambda s: Vec3(0, 0, 0),
        sleep=lambda _: None, detection_yards=35, corridor_yards=18)
    assert result == state[0]
    assert commands == []


@pytest.mark.parametrize('race, expected', [
    ('Scourge', True), ('Undead', True), ('Orc', True), ('Tauren', True),
    ('Human', False), ('Dwarf', False), ('', False)])
def test_undercity_friendly_hint_requires_horde_identity(race, expected):
    from wotlkbuddy.live.world_position import passive_creature
    npc = NearbyCreature('0xF13000090A000587', 2314, Vec3(11.7, 0, 0), 100, 68, 5)
    assert passive_creature(npc, race_token=race) is expected


def test_exact_hostility_overrides_faction_hint():
    row = NearbyCreature(G1, ENTRY, Vec3(12, 0, 0), 137, 68)
    state, commands, awareness, where, _ = setup((row,))
    s = state[0]
    state[0] = replace(s, player=replace(s.player, target_guid=G1, target_name='Hostile'),
                       combat_target=replace(s.combat_target, entry_id=ENTRY,
                                             health=137, reaction=2, attackable=True, dead=False))
    _, enemies, unknown = awareness.survey(state[0], where)
    assert [e.guid for e in enemies] == [G1] and not unknown
    assert not commands


def test_friendly_undercity_and_horde_generic_do_not_block_trainer_route():
    rows = (NearbyCreature('0xF13000875E0059DA', 34654, Vec3(8.3, 0, 0), 100, 714, 35),
            NearbyCreature('0xF1300006D1000571', 1745, Vec3(19.6, 0, 0), 100, 71, 22),
            NearbyCreature('0xF1300006D0000599', 1744, Vec3(19.6, 2, 0), 100, 71, 24),
            NearbyCreature('0xF1300006CA000572', 1738, Vec3(21.1, 0, 0), 100, 71, 21))
    state, commands, awareness, where, driver = setup(rows)
    driver.awareness = awareness
    _, enemies, unknown = awareness.survey(state[0], where)
    assert enemies == unknown == ()
    result = scan_and_clear_hostiles(
        initial=state[0], player_position=where, path_ahead=(Vec3(25, 0, 0),),
        capture=lambda: state[0], driver=driver, target_position=lambda s: Vec3(0, 0, 0),
        sleep=lambda _: None, detection_yards=35, corridor_yards=18)
    assert result == state[0] and not commands


@pytest.mark.parametrize('faction', [71, 83, 714, 1215])
@pytest.mark.parametrize('race, expected', [('Scourge', True), ('Human', False), ('', False)])
def test_trainer_route_faction_hints_require_horde_identity(faction, race, expected):
    from wotlkbuddy.live.world_position import passive_creature
    mob = NearbyCreature(G1, ENTRY, Vec3(12, 0, 0), 100, faction)
    assert passive_creature(mob, race_token=race) is expected


@pytest.mark.parametrize('faction', [71, 83, 714, 1215])
def test_live_hostile_reaction_overrides_trainer_route_faction_hint(faction):
    row = NearbyCreature(G1, ENTRY, Vec3(12, 0, 0), 137, faction)
    state, commands, awareness, where, _ = setup((row,))
    s = state[0]
    state[0] = replace(s, player=replace(s.player, target_guid=G1, target_name='Hostile'),
                       combat_target=replace(s.combat_target, entry_id=ENTRY,
                                             health=137, reaction=2, attackable=True, dead=False))
    _, enemies, unknown = awareness.survey(state[0], where)
    assert [e.guid for e in enemies] == [G1] and not unknown
    assert not commands


def test_venya_marthand_is_friendly_and_not_a_route_hazard():
    from wotlkbuddy.questing.npc_visit import patrol_hazard_positions
    rows = (NearbyCreature('0xF130001623003B50',5667,Vec3(24.1,0,0),100,83,10),
            NearbyCreature('0xF130000854000590',2132,Vec3(21,0,0),100,68,25))
    state, commands, awareness, where, driver = setup(rows)
    driver.awareness = awareness
    assert patrol_hazard_positions(awareness,state[0],where) == []
    result = scan_and_clear_hostiles(initial=state[0],player_position=where,
        path_ahead=(Vec3(30,0,0),),capture=lambda:state[0],driver=driver,
        target_position=lambda s:Vec3(0,0,0),sleep=lambda _:None,
        detection_yards=35,corridor_yards=18)
    assert result == state[0] and not commands


def test_patrol_wait_keeps_unknown_and_exact_hostile_hazards():
    from wotlkbuddy.questing.npc_visit import patrol_hazard_positions
    rows = (NearbyCreature(G1,ENTRY,Vec3(12,0,0),137,83),
            NearbyCreature(G3,1525,Vec3(24,0,0),120,9999))
    state, commands, awareness, where, _ = setup(rows)
    s = state[0]
    state[0] = replace(s,player=replace(s.player,target_guid=G1,target_name='Hostile'),
        combat_target=replace(s.combat_target,entry_id=ENTRY,health=137,
                              reaction=2,attackable=True,dead=False))
    assert patrol_hazard_positions(awareness,state[0],where) == [m.position for m in rows]
    assert not commands


def test_realm_neutral_predator_does_not_force_route_detours():
    # Actual realm creature_template entry 1508 uses FactionTemplate 32.
    row=NearbyCreature('0xF1300005E4083D10',1508,Vec3(23,0,0),55,32,1)
    state,commands,awareness,where,driver=setup((row,))
    driver.awareness=awareness
    result=scan_and_clear_hostiles(initial=state[0],player_position=where,
        path_ahead=(Vec3(30,0,0),),capture=lambda:state[0],driver=driver,
        target_position=lambda s:row.position,sleep=lambda _:None,
        detection_yards=35,corridor_yards=18)
    assert result==state[0] and not commands


def test_neutral_predator_live_hostility_still_overrides_template():
    row=NearbyCreature('0xF1300005E4083D10',1508,Vec3(23,0,0),55,32,1)
    state,commands,awareness,where,_=setup((row,))
    s=state[0]
    state[0]=replace(s,player=replace(s.player,target_guid=row.guid,target_name='Young Scavenger'),
        combat_target=replace(s.combat_target,entry_id=row.entry,health=55,
                              reaction=2,attackable=True,dead=False))
    _,enemies,unknown=awareness.survey(state[0],where)
    assert [e.guid for e in enemies]==[row.guid] and not unknown
    assert not commands


def test_frostwolf_emissaries_do_not_block_horde_delivery():
    rows = (NearbyCreature('0xF130003B02054620', 15106, Vec3(10.6, 0, 0), 100, 1215, 55),
            NearbyCreature('0xF130003B0205461A', 15106, Vec3(10.9, 0, 0), 100, 1215, 55))
    state, commands, awareness, where, driver = setup(rows)
    driver.awareness = awareness
    _, enemies, unknown = awareness.survey(state[0], where)
    assert enemies == unknown == ()
    result = scan_and_clear_hostiles(
        initial=state[0], player_position=where, path_ahead=(Vec3(25, 0, 0),),
        capture=lambda: state[0], driver=driver, target_position=lambda s: Vec3(0, 0, 0),
        sleep=lambda _: None, detection_yards=35, corridor_yards=18)
    assert result == state[0] and not commands


def test_live_awareness_uses_realm_name_for_first_scarlet_guard_acquisition():
    from wotlkbuddy.questing.combat_awareness import bind_combat_awareness
    guid='0xF1300006040C8D1D'
    state,commands,_,_,driver=setup((NearbyCreature(guid,1540,Vec3(24,0,0),180,10),))
    def select(name):
        assert name=='Scarlet Vanguard'
        commands.append('/targetexact '+name)
        old=state[0]
        state[0]=replace(old,sequence=old.sequence+1,
            player=replace(old.player,target_guid=guid,target_name=name),
            combat_target=replace(old.combat_target,entry_id=1540,health=180,
                                  reaction=2,attackable=True,dead=False))
        return True
    driver.target_objective_name=select
    bind_combat_awareness(driver,pid=42,cap=lambda:state[0],log=lambda _:None)
    driver.awareness.sleep=lambda _:None
    out=driver.awareness.acquire(state[0],guid,1540)
    assert out.player.target_guid==guid
    assert commands==['/targetexact Scarlet Vanguard']
