from types import SimpleNamespace
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.encounter import Enemy,assess_encounter

def mob(g,x,level=5,kind='normal',entry=1506):
    return Enemy(g,entry,g,Vec3(x,0,0),level,kind,75)

def test_linked_named_nonobjective_enemy_changes_pull_decision():
    p=SimpleNamespace(level=6,health=100,max_health=100)
    r=SimpleNamespace(mana=100,max_mana=100)
    # A gold elite standing beside the target joins the pull and changes it.
    a,b,c=mob('a',20),mob('b',29),mob('named',30,kind='elite',entry=1667)
    plan=assess_encounter(p,r,Vec3(0,0,0),a,(a,b,c),(1506,))
    assert not plan.allowed and len(plan.enemies)==3


def test_helpers_are_counted_near_the_target_not_chained_mob_to_mob():
    # Live: Ivar the Foul with two Ravenclaw Slaves beside him became 'five
    # linked enemies' by hopping slave to slave 18-22 y out.
    p=SimpleNamespace(level=18,health=362,max_health=362)
    r=SimpleNamespace(mana=966,max_mana=966)
    ivar=Enemy('ivar',1971,'Ivar the Foul',Vec3(1277.4,1286.3,53.0),13,'normal',273)
    slaves=tuple(Enemy(f's{i}',1866,'Ravenclaw Slave',Vec3(x,y,52.8),12,'normal',247)
                 for i,(x,y) in enumerate(((1283.1,1279.4),(1272.4,1277.5),(1282.7,1268.6),(1277.0,1264.2))))
    plan=assess_encounter(p,r,Vec3(1310.0,1290.0,53.0),ivar,(ivar,*slaves),(1971,))  # 32.7 y out, as logged
    assert {e.guid for e in plan.enemies}=={'ivar','s0','s1'}
    # Live 20261212-035834: from the south door, a gray slave 14 y from the
    # mage made it 'four linked enemies'. Gray mobs do not attack on sight.
    plan=assess_encounter(p,r,Vec3(1262.67,1263.35,52.55),ivar,(ivar,*slaves),(1971,))
    assert {e.guid for e in plan.enemies}=={'ivar','s0','s1'}
    # A mob that is not gray still counts when the mage walks right past it.
    green=Enemy('g',1866,'Ravenclaw Slave',Vec3(1277.0,1264.2,52.8),13,'normal',247)
    plan=assess_encounter(p,r,Vec3(1262.67,1263.35,52.55),ivar,(ivar,*slaves[:2],green),(1971,))
    assert 'g' in {e.guid for e in plan.enemies}

def test_three_substantially_weaker_quest_enemies_allowed_at_full_resources():
    p=SimpleNamespace(level=9,health=150,max_health=150)
    r=SimpleNamespace(mana=100,max_mana=100)
    a,b,c=mob('a',20),mob('b',29),mob('c',39)
    assert assess_encounter(p,r,Vec3(0,0,0),a,(a,b,c),(1506,)).allowed
    p.health=50
    assert not assess_encounter(p,r,Vec3(0,0,0),a,(a,b,c),(1506,)).allowed

def test_single_quest_enemy_separate_from_other_pack():
    p=SimpleNamespace(level=6,health=100,max_health=100)
    r=SimpleNamespace(mana=100,max_mana=100)
    a,b,c=mob('a',20),mob('b',40),mob('c',49)
    assert assess_encounter(p,r,Vec3(0,0,0),a,(a,b,c),(1506,)).allowed


def test_level_eleven_approves_observed_five_seven_seven_pack():
    from wotlkbuddy.questing.encounter import Enemy
    from wotlkbuddy.questing.fight_verdict import decide, takes
    from types import SimpleNamespace as NS
    p=NS(level=11,health=192,max_health=192,dead=False,in_combat=False,target_guid='a')
    r=NS(mana=520,max_mana=520)
    a=Enemy('a',1935,'a',Vec3(20,0,0),5,'normal',102)
    b=Enemy('b',1934,'b',Vec3(24,0,0),7,'unknown',137)
    c=Enemy('c',1934,'c',Vec3(27,0,0),7,'unknown',137)
    state=NS(player=p,resources=r)
    assert takes(p,r,(a,b,c))
    v=decide(state,a,(a,b,c),NS(position=Vec3(0,0,0),map_id=None),NS())
    assert v.kind=='take' and len(v.group)==3


def test_weak_corridor_budget_rejects_elites_unknown_levels_and_large_groups():
    # The one fight check (fight_verdict.takes) for every caller.
    from wotlkbuddy.questing.fight_verdict import takes
    from dataclasses import replace
    p=SimpleNamespace(level=11,health=192,max_health=192)
    r=SimpleNamespace(mana=520,max_mana=520)
    a,b,c=mob('a',20,level=7),mob('b',22,level=7),mob('c',25,level=8)
    assert takes(p,r,(a,b,c))                                  # three clearly weaker
    assert not takes(p,r,(a,b,replace(c,classification='elite')))
    assert not takes(p,r,(a,b,replace(c,level=None)))
    assert not takes(p,r,(a,b,c,mob('d',27,level=7)))          # never four
    r.mana=300                                                 # 58%: three need 65%
    assert not takes(p,r,(a,b,c))
    assert takes(p,r,(a,b))                                    # a weaker pair needs 45%


def test_weak_corridor_acquisition_failure_does_not_force_detour(monkeypatch):
    from wotlkbuddy.questing import threat_scan
    from wotlkbuddy.live.control import LiveControlError
    state=object()
    def fail(*a,**k):
        raise LiveControlError('Unsafe encounter: could not acquire exact discovered hostile GUID')
    monkeypatch.setattr(threat_scan,'acquire_corridor_target',fail)
    args=dict(awareness=object(),driver=object(),fresh=lambda s:s,max_targets=7,
              pack_positions=[],log=lambda _:None)
    assert threat_scan.acquire_travel_target(state,[(20,'a',1935)],weak=True,**args)==(state,None,None)
    import pytest
    with pytest.raises(LiveControlError):
        threat_scan.acquire_travel_target(state,[(20,'a',1935)],weak=False,**args)


def test_an_unselectable_caster_pack_holds_instead_of_becoming_a_pull(monkeypatch):
    # The camp death: two Dalaran Apprentices, two empty Tab cycles, and the
    # advance that followed them.  Nothing controls a caster without a
    # selection, so the first failure costs a replan; the second one cannot
    # stop travel forever.
    from wotlkbuddy.questing import threat_scan
    from wotlkbuddy.live.control import LiveControlError, TargetInterrupted
    import pytest
    state = object()
    def fail(*a, **k):
        raise LiveControlError('Unsafe encounter: could not acquire exact discovered hostile GUID')
    monkeypatch.setattr(threat_scan, 'acquire_corridor_target', fail)
    notes = []
    args = dict(awareness=object(), driver=SimpleNamespace(), fresh=lambda s: s,
                max_targets=7, pack_positions=[], log=notes.append)
    with pytest.raises(TargetInterrupted):
        threat_scan.acquire_travel_target(state, [(20, 'a', 1867)], weak=True, **args)
    assert any('holding for a fresh approach' in note for note in notes)
    assert threat_scan.acquire_travel_target(state, [(20, 'a', 1867)],
                                            weak=True, **args) == (state, None, None)
    assert any('advancing with reactive defense' in note for note in notes)
    # A caster outside its own aggro circle is no reason to stop walking.
    notes.clear()
    assert threat_scan.acquire_travel_target(state, [(40, 'b', 1867)],
                                             weak=True, **args) == (state, None, None)
    assert not any('holding for a fresh approach' in note for note in notes)


def test_weaker_pack_behind_geometry_can_advance_only_with_accounted_units():
    from wotlkbuddy.questing.threat_scan import weaker_corridor
    state=SimpleNamespace(player=SimpleNamespace(level=11,health=192,max_health=192),
                          resources=SimpleNamespace(mana=520,max_mana=520))
    enemies=(mob('a',12),mob('b',22))
    positions=[e.position for e in enemies]
    assert weaker_corridor(state,enemies,(),positions)
    assert not weaker_corridor(state,enemies,(object(),),positions)
    assert not weaker_corridor(state,enemies,(),positions[:1])
    # With measured geometry, a nearby omitted unit must still count.
    origin=Vec3(0,0,0)
    assert weaker_corridor(state,enemies,(),positions[:1],origin=origin)
    assert not weaker_corridor(state,(enemies[0],mob('b',22,kind='elite')),(),
                              positions[:1],origin=origin)
    assert weaker_corridor(state,(enemies[0],mob('far',-32)),(),
                           positions[:1],origin=origin)


def test_neutral_duskbat_is_authorized_only_for_active_quest_source():
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing.encounter import survey_pull
    guid='0xF130000611000601'
    p=NS(guid='player',target_guid=guid,target_name='Greater Duskbat',level=11,
         health=192,max_health=192,in_combat=False)
    r=NS(mana=520,max_mana=520)
    target=NS(entry_id=1553,attackable=True,dead=False,health=75,reaction=4,
              level=6,classification='normal')
    s=NS(player=p,resources=r,combat_target=target)
    where=NS(position=Vec3(0,0,0),z=0)
    awareness=NS(survey=lambda *a,**k:(s,(),()),acquire=lambda *a:s)
    args=dict(initial=s,capture=lambda:s,driver=NS(awareness=awareness),
        player_position=lambda _:where,target_position=lambda _:Vec3(28,0,0))
    _,plan=survey_pull(**args,quest_entries=(1553,1554))
    assert plan.allowed and plan.enemies[0].guid==guid
    _,plan=survey_pull(**args,quest_entries=())
    assert not plan.allowed
    target.reaction=5
    _,plan=survey_pull(**args,quest_entries=(1553,1554))
    assert not plan.allowed


def test_neutral_objective_still_assesses_nearby_hostile_pack():
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing.encounter import survey_pull
    guid='0xF130000611000601'
    p=NS(guid='player',target_guid=guid,target_name='Greater Duskbat',level=11,
         health=192,max_health=192,in_combat=False)
    s=NS(player=p,resources=NS(mana=520,max_mana=520),
         combat_target=NS(entry_id=1553,attackable=True,dead=False,health=75,
                          reaction=4,level=6,classification='normal'))
    where=NS(position=Vec3(0,0,0),z=0)
    from dataclasses import replace
    of_its_faction=replace(mob('elite',29,kind='elite'),entry=1553)     # only those come to help it
    awareness=NS(survey=lambda *a,**k:(s,(of_its_faction,),()),
                 acquire=lambda *a:s)
    _,plan=survey_pull(initial=s,capture=lambda:s,driver=NS(awareness=awareness),
        player_position=lambda _:where,target_position=lambda _:Vec3(28,0,0),
        quest_entries=(1553,1554))
    assert not plan.allowed and 'elite' in plan.reason


def test_neutral_quest_rotation_requires_exact_source_permission():
    from dataclasses import replace
    from wotlkbuddy.combat.runtime import selected_action
    from test_horde_combat_v019 import snap
    from types import SimpleNamespace as NS
    s=snap()
    s=replace(s,player=replace(s.player,target_guid='0xF130000611000601'),
        combat_target=replace(s.combat_target,entry_id=1553,reaction=4,
            health=75,max_health=75,attackable=True,dead=False),
        action_spells=(NS(spell_id=143,name='Fireball',key='2',cooldown_ms=0,usable=True,in_range=True),),
        current_cast_remaining_ms=0)
    assert selected_action(s) is None
    assert selected_action(s,quest_entry=1554) is None
    assert selected_action(s,quest_entry=1553).name=='Fireball'


def test_manageable_equal_level_pair_approved_but_risky_pair_rejected():
    from dataclasses import replace
    p=SimpleNamespace(level=11,health=192,max_health=192)
    r=SimpleNamespace(mana=450,max_mana=520)
    a=replace(mob('a',20,level=11),health=140)
    b=replace(mob('b',29,level=10),health=160)
    ok=lambda *pack: assess_encounter(p,r,Vec3(0,0,0),pack[0],pack).allowed
    assert ok(a,b)
    assert not ok(a,replace(b,classification='elite'))
    assert not ok(a,replace(b,level=12))                     # one above him: one at a time
    p.health=100
    assert not ok(a,b)


def test_single_potential_hostile_can_be_approached_with_defense_armed():
    from dataclasses import replace
    from wotlkbuddy.questing.threat_scan import weaker_corridor
    p=SimpleNamespace(level=11,health=192,max_health=192)
    r=SimpleNamespace(mana=490,max_mana=520)
    state=SimpleNamespace(player=p,resources=r)
    a=replace(mob('a',20,level=10,kind='unknown'),health=135)
    assert weaker_corridor(state,(a,),(),[a.position])
    assert not weaker_corridor(state,(a,),(object(),),[a.position])
    # A lone enemy is beyond him only past three times his health.
    assert weaker_corridor(state,(replace(a,health=500),),(),[a.position])
    assert not weaker_corridor(state,(replace(a,health=600),),(),[a.position])


def test_target_acquisition_failure_alone_does_not_remember_pack():
    from wotlkbuddy.questing.threat_scan import acquire_travel_target
    state=SimpleNamespace(player=SimpleNamespace(target_guid='',in_combat=False))
    driver=SimpleNamespace(dangerous_hunt_positions=[])
    awareness=SimpleNamespace(acquire=lambda *a:state)
    args=dict(awareness=awareness,driver=driver,fresh=lambda s:s,max_targets=7,
              pack_positions=[Vec3(20,0,0)],log=lambda _:None)
    assert acquire_travel_target(state,[(20,'a',1533)],weak=True,**args)==(state,None,None)
    assert not driver.dangerous_hunt_positions
    import pytest
    from wotlkbuddy.live.control import LiveControlError
    with pytest.raises(LiveControlError,match='could not acquire'):
        acquire_travel_target(state,[(20,'a',1533)],weak=False,**args)
    # Stronger/unassessed groups still interrupt travel; failed acquisition
    # alone is not evidence that this geographic corridor is unsafe.
    assert not driver.dangerous_hunt_positions


def test_close_objective_preserves_existing_manageable_trio_budget():
    from wotlkbuddy.questing.threat_scan import weaker_corridor
    state=SimpleNamespace(player=SimpleNamespace(level=14,health=237,max_health=237,
                                                dead=False,in_combat=False),
                          resources=SimpleNamespace(mana=640,max_mana=673),
                          mage_supplies=SimpleNamespace(bandage_totals=(0,5)+(0,)*12))
    enemies=tuple(Enemy(str(i),1540,'Scarlet Vanguard',Vec3(20,i,0),9,'normal',210)
                  for i in range(3))
    positions=[m.position for m in enemies]
    driver=SimpleNamespace(objective_clearance_active=True)
    assert weaker_corridor(state,enemies,(),positions,driver)
    assert not weaker_corridor(state,enemies,(object(),),positions,driver)


def test_assist_range_follows_the_realm_ten_yard_radius():
    """Live 20261212-051451: a fourth Moonrage 12y from the target, counted
    at the old 13y radius, turned Grimson the Pale's guards into 'four'."""
    p=SimpleNamespace(level=18,health=362,max_health=362)
    r=SimpleNamespace(mana=966,max_mana=966)
    target=Enemy('t',1782,'Moonrage Darksoul',Vec3(0,0,0),13,'normal',273)
    beside=Enemy('b',1779,'Moonrage Glutton',Vec3(9,0,0),13,'normal',273)
    apart=Enemy('a',1782,'Moonrage Darksoul',Vec3(0,12.5,0),13,'normal',273)
    plan=assess_encounter(p,r,Vec3(-30,0,0),target,(target,beside,apart),(1972,))
    assert {e.guid for e in plan.enemies}=={'t','b'}


def test_a_creature_that_flees_for_help_brings_its_whole_camp():
    # Live 20261213-051047 at Lordamere Lake: a Vile Fin Lakestalker 22 yards
    # out was pulled as if alone; it fled to four friends and he died.
    from wotlkbuddy.navigation.assist import assist_radius
    assert assist_radius(1909) == 30
    player = SimpleNamespace(level=19, health=377, max_health=377)
    resources = SimpleNamespace(mana=993, max_mana=993)
    pulled = Enemy('l1', 1909, 'Vile Fin Lakestalker', Vec3(22, 0, 0), 19, 'normal', 404)
    camp = (pulled,
            Enemy('l2', 1909, 'Vile Fin Lakestalker', Vec3(40, 8, 0), 18, 'normal', 377),
            Enemy('l3', 1909, 'Vile Fin Lakestalker', Vec3(45, -10, 0), 19, 'normal', 404),
            Enemy('o1', 1908, 'Vile Fin Oracle', Vec3(48, 5, 0), 20, 'normal', 433),
            Enemy('o2', 1908, 'Vile Fin Oracle', Vec3(50, 0, 0), 20, 'normal', 433))
    plan = assess_encounter(player, resources, Vec3(0, 0, 0), pulled, camp)
    assert not plan.allowed and len(plan.enemies) == 5
