"""Verified root, bounded movement, crowd-control and geometry regression tests."""
from time import monotonic
from types import SimpleNamespace as NS
from wotlkbuddy.combat.frost_kite import frost_kite
from wotlkbuddy.combat.crowd_control import LinkedFight, CONTROL_RULES
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.codec import ActionSpell
from wotlkbuddy.live.control import _MOVEMENT_SCANCODES
import pytest


@pytest.fixture(autouse=True)
def nova_mechanics(monkeypatch):
    """These cases test how the root and the walk back work, so the Nova is cast.
    Whether to cast it against one melee enemy is tested below."""
    monkeypatch.setattr('wotlkbuddy.combat.mage_tactics.lone_melee_fight', lambda *a: False)



class Arena:
    def __init__(self, *, root=True, clear=True, extra=False):
        self.root=root
        self.clear=clear
        self.extra=extra
        self.x=0
        self.commands=[]
        self.rooted=False
        self.driver=NS(awareness=NS(survey=self.survey),
                       combat_position=self.position,
                       direct_path_clear=lambda a,b:self.clear,
                       cast_frost_nova=self.cast, keyboard=self,
                       emergency_stop_requested=lambda:False,
                       wow_is_foreground=lambda:True)
    def state(self):
        return NS(truncated=False,player=NS(guid='owner',target_guid='attacker',
                    dead=False,in_combat=True,health=70,max_health=100),
                  resources=NS(class_token='MAGE'),
                  combat_target=NS(entry_id=1504,dead=False,attackable=True,
                    attacks_player=True,reaction=2,health=80,max_health=100),
                  target_auras=('Frost Nova',) if self.rooted else (),
                  current_cast_remaining_ms=0,fireball_cast_remaining_ms=0,
                  action_spells=(ActionSpell(10,122,'Frost Nova',True,None,
                                             25000 if self.rooted else 0),))
    def position(self,state):
        return NS(position=Vec3(self.x,0,0),x=self.x,y=0,z=0,map_id=0,facing_rad=0)
    def survey(self,state,where,probe=False):
        assert not probe
        # Unrooted attackers keep up with him; rooted ones stay put.
        selected=NS(guid='attacker',entry=1504,position=Vec3(4 if self.rooted else self.x+4,0,0))
        other=NS(guid='other',entry=1505,position=Vec3(-4,0,0))
        return state,(selected,other) if self.extra else (selected,),()
    def cast(self,state,spell_id):
        assert spell_id==122
        self.commands.append('nova')
        self.rooted=self.root
    def key_down(self,key):
        self.commands.append('down')
        self.x-=2
    def key_up(self,key):
        self.commands.append('up')
    def run(self):
        return frost_kite(self.state(),driver=self.driver,
                          fresh=lambda s,*args:self.state(),log=lambda _:None,
                          sleep=lambda _:None,now=lambda:100)


def test_verified_root_allows_one_backward_pulse_then_damage():
    a=Arena()
    a.run()
    assert a.commands==['nova','down','up']
    assert a.x==-2
    a.run()
    assert a.commands.count('nova')==1


def test_unconfirmed_root_steps_back_once_and_stops_when_the_attacker_keeps_up():
    a=Arena(root=False)
    a.run()
    assert a.commands==['nova','down','up']


def test_unconfirmed_root_keeps_backing_off_while_the_gap_grows():
    # Live 20261213-031527: the selected bear was outside the nova, the
    # rooted one beside him; he stood still until he died.
    a=Arena(root=False)
    a.survey=lambda state,where,probe=False:(state,(NS(guid='attacker',entry=1504,position=Vec3(4,0,0)),),())
    a.driver.awareness.survey=a.survey
    a.run()
    assert a.commands.count('down')==2 and a.x==-4


def test_blocked_geometry_with_one_attacker_at_good_health_prevents_nova():
    a=Arena(clear=False)
    a.run()
    assert not a.commands


def test_two_melee_attackers_in_reach_get_the_nova():
    # The old rule held the Nova whenever a second creature stood nearby; live,
    # two Moonrage Gluttons in melee killed the mage with Nova ready.
    a=Arena(extra=True)
    a.run()
    assert a.commands[0]=='nova'


def test_polymorphed_linked_fight_prevents_nova():
    a=Arena()
    a.driver.linked_fight=LinkedFight(None,None,CONTROL_RULES['MAGE'][0],200)
    a.run()
    assert not a.commands


def test_linked_nova_keeps_distant_sheep_out_of_aoe_and_retreats():
    a=Arena()
    primary=NS(guid='attacker',entry=1504,position=Vec3(4,0,0))
    secondary=NS(guid='sheep',entry=1506,position=Vec3(16,0,0))
    extra=NS(guid='add',entry=1505,position=Vec3(5,1,0))
    a.driver.linked_fight=LinkedFight(primary,secondary,CONTROL_RULES['MAGE'][0],200,
                                       remaining=(extra,))
    a.driver.awareness.survey=lambda state,where,probe=False:(state,(primary,secondary,extra),())
    a.run()
    assert a.commands==['nova','down','up']
    assert a.x==-2


def test_a_live_sheep_inside_the_blast_holds_the_nova():
    # Verified against the 3.3.5 spell data: Frost Nova "Blasts enemies near the
    # caster for 21 to 23 Frost damage", and Polymorph says "Any damage will
    # transform the target back into its normal form". A caged add standing in
    # the radius therefore pops when Nova goes off, which returns a creature
    # that has been regenerating health for the whole window. Hold the spell.
    a=Arena()
    primary=NS(guid='attacker',entry=1504,position=Vec3(4,0,0))
    secondary=NS(guid='sheep',entry=1506,position=Vec3(6,0,0))
    a.driver.linked_fight=LinkedFight(primary,secondary,CONTROL_RULES['MAGE'][0],
                                      monotonic()+20)
    a.driver.awareness.survey=lambda state,where,probe=False:(state,(primary,secondary),())
    a.run()
    assert not a.commands


def test_a_caster_attacker_is_not_rooted_because_a_root_stops_feet_not_casting():
    # Dalaran Apprentice 1867 casts Frostbolt on the player. Both Novas at the
    # camp bought the apprentice another Fireball in return, and the melee case
    # right below it must stay exactly as it was.
    a=Arena()
    original=a.state
    def state():
        s=original()
        s.combat_target.entry_id=1867
        return s
    a.state=state
    notes=[]
    frost_kite(state(),driver=a.driver,fresh=lambda s,*args:state(),
               log=notes.append,sleep=lambda _:None,now=lambda:100)
    assert not a.commands
    assert any('Frost Nova held' in note for note in notes)
    melee=Arena()
    melee.run()
    assert melee.commands[:1]==['nova']


def test_a_spent_sheep_no_longer_holds_the_nova():
    # Once the cage window has closed there is nothing left to protect, and the
    # root is worth more than a polymorph that is already gone.
    a=Arena()
    primary=NS(guid='attacker',entry=1504,position=Vec3(4,0,0))
    secondary=NS(guid='sheep',entry=1506,position=Vec3(6,0,0))
    a.driver.linked_fight=LinkedFight(primary,secondary,CONTROL_RULES['MAGE'][0],
                                      monotonic()-1)
    a.driver.awareness.survey=lambda state,where,probe=False:(state,(primary,secondary),())
    a.run()
    assert a.commands[:1]==['nova']


class WoundedArena(Arena):
    """A low-health mage with a second cat standing behind him."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.keys = []

    def state(self):
        state = super().state()
        state.player.health = 30
        return state

    def key_down(self, key):
        self.keys.append(key)
        super().key_down(key)


def test_a_rooted_cluster_does_not_stop_the_back_pedal():
    # Observed live: the root was confirmed, then 'Frost retreat skipped: no
    # verified retreat direction' four times over eight seconds while melee kept
    # hitting. The cats inside the blast are rooted by the same spell that made
    # the step necessary, so they cannot close and must not veto it. The cat
    # behind him used to force a sideways shuffle instead of real distance.
    a = WoundedArena(extra=True)
    a.rooted = True
    a.run()
    assert a.keys[:1] == [_MOVEMENT_SCANCODES['backward']]
    assert a.x < 0


def test_an_unrooted_cluster_is_rooted_first_then_backed_off():
    # Two melee attackers in reach at low health: Nova both, then step back.
    a = WoundedArena(extra=True)
    a.rooted = False
    a.run()
    assert a.commands[0] == 'nova'
    assert a.x < 0


def test_linked_nova_still_refuses_a_pack_outside_the_root_radius():
    a=Arena()
    primary=NS(guid='attacker',entry=1504,position=Vec3(4,0,0))
    secondary=NS(guid='sheep',entry=1506,position=Vec3(20,0,0))
    outsider=NS(guid='add',entry=1505,position=Vec3(11,0,0))
    a.driver.linked_fight=LinkedFight(primary,secondary,CONTROL_RULES['MAGE'][0],200)
    a.driver.awareness.survey=lambda state,where,probe=False:(state,(primary,secondary,outsider),())
    a.run()
    assert not a.commands


def test_retreat_requires_increasing_separation_from_nearby_hostiles():
    from wotlkbuddy.questing.threat_scan import safe_departure
    driver=NS(hunt_travel_kind='retreat')
    origin=Vec3(0,0,0)
    enemies=(NS(position=Vec3(4,0,0)),NS(position=Vec3(5,1,0)))
    assert safe_departure(driver,origin,(Vec3(-2,0,0),Vec3(-8,0,0)),enemies,())
    assert not safe_departure(driver,origin,(Vec3(3,0,0),Vec3(-8,0,0)),enemies,())
    assert not safe_departure(driver,origin,(Vec3(-8,0,0),),enemies,(NS(),))


def test_already_separated_attacker_needs_no_backpedal():
    a=Arena()
    a.driver.awareness.survey=lambda state,where,probe=False:(
        state,(NS(guid='attacker',entry=1504,position=Vec3(6.2,0,0)),),())
    a.run()
    assert a.commands==['nova']


def test_one_pulse_is_bounded_even_at_point_blank():
    from wotlkbuddy.combat.mage_tactics import retreat_duration
    assert .35<=retreat_duration(.5)<=1.
    assert retreat_duration(4.)<retreat_duration(1.)


def recovery_arena(*,lose_root=False,damage=False,bandaged=False):
    a=Arena()
    original=a.state
    a.hp=35
    a.used=False
    def state():
        s=original()
        s.player.health=a.hp
        s.recently_bandaged=bandaged or a.used
        s.mage_supplies=NS(bandage_bag=0,bandage_slot=14,bandage_item_id=2581,
                           bandage_quantity=19 if a.used else 20)
        return s
    def chat(command):
        a.commands.append(command)
        if command.startswith('/use '):
            a.used=True
    def fresh(s,*args):
        if a.used:
            a.hp=20 if damage else min(100,a.hp+8)
            if lose_root:
                a.rooted=False
        return state()
    a.driver.chat=chat
    a.state=state
    a.run=lambda:frost_kite(state(),driver=a.driver,fresh=fresh,log=lambda _:None,
                            sleep=lambda _:None,now=lambda:100)
    return a


def test_below_forty_percent_nova_retreat_then_bandage():
    a=recovery_arena()
    result=a.run()
    assert a.commands[:5]==['nova','down','up','down','up']
    assert a.commands[5:]==['/stopattack','/use [target=player] 0 14','/stopcasting']
    assert result.player.health>35 and a.x==-4
    a.run()
    assert a.commands.count('/use [target=player] 0 14')==1


def test_rooted_bandage_interrupts_on_damage_or_lost_root():
    for a in (recovery_arena(lose_root=True),recovery_arena(damage=True)):
        a.run()
        assert a.used
        assert a.commands[-1]=='/stopcasting'


def test_rooted_bandage_requires_space_control_and_no_recently_bandaged():
    recent=recovery_arena(bandaged=True)
    no_root=recovery_arena()
    no_root.root=False
    blocked=recovery_arena()
    blocked.clear=False
    for a in (recent,no_root,blocked):
        a.run()
        assert not a.used


def test_two_close_enemies_trigger_nova_at_full_health_without_target_switch(monkeypatch):
    from wotlkbuddy.combat import mage_tactics
    a=Arena()
    original=a.state
    def state():
        s=original()
        s.player.health=100
        return s
    a.state=state
    primary=NS(guid='attacker',entry=1504,position=Vec3(4,0,0))
    add=NS(guid='other',entry=1505,position=Vec3(5,1,0))
    a.driver.awareness.survey=lambda s,w,probe=False:(s,(primary,add),())
    def no_sheep(*args,**kwargs):
        raise AssertionError('Nova must take precedence over target cycling')
    monkeypatch.setattr(mage_tactics,'reactive_control',no_sheep)
    mage_tactics.reactive_control_and_kite(state(),driver=a.driver,
        fresh=lambda s,*args:state(),log=lambda _:None,sleep=lambda _:None)
    # Without Blizzard he backs out of melee reach (8 yards), not to 12:
    # the step from 8 to 12 cost about 1.3 s of casting (live 20261220-122215).
    assert a.commands==['nova']+['down','up']*2
    assert a.x==-4


def test_with_blizzard_he_backs_up_to_twelve_yards_for_room_to_aim(monkeypatch):
    from wotlkbuddy.combat import mage_tactics
    a=Arena()
    original=a.state
    def state():
        s=original()
        s.player.health=100
        s.action_spells=(*s.action_spells,NS(name='Blizzard',usable=False,in_range=None,cooldown_ms=0,spell_id=10))
        return s
    a.state=state
    primary=NS(guid='attacker',entry=1504,position=Vec3(4,0,0))
    add=NS(guid='other',entry=1505,position=Vec3(5,1,0))
    a.driver.awareness.survey=lambda s,w,probe=False:(s,(primary,add),())
    monkeypatch.setattr(mage_tactics,'reactive_control',lambda s,**k:s)
    mage_tactics.reactive_control_and_kite(state(),driver=a.driver,
        fresh=lambda s,*args:state(),log=lambda _:None,sleep=lambda _:None)
    assert a.commands==['nova']+['down','up']*3
    assert a.x==-6


def test_single_enemy_at_full_health_does_not_waste_nova():
    a=Arena()
    original=a.state
    def state():
        s=original()
        s.player.health=100
        return s
    a.state=state
    a.run()
    assert not a.commands


class WallArena(Arena):
    """Straight back is walled off; flanks carry the clearance.

    Movement follows the held key and the recorded pulse duration, so the
    existing displacement/separation verification applies unchanged.
    """
    def __init__(self, *, flank_clear=True, back_clear=False, hp=70):
        super().__init__()
        self.y=0.0
        self.hp=hp
        self.back_clear=back_clear
        self.flank_clear=flank_clear
        self.used=False
        self.last_duration=.45
        self.driver.direct_path_clear=self.path_clear
        self.driver.keyboard=self
        self.driver.chat=self.chat
    def path_clear(self,start,end):
        return self.back_clear if end.x<start.x else self.flank_clear
    def chat(self,command):
        self.commands.append(command)
        if command.startswith('/use '):
            self.used=True
    def key_down(self,key):
        assert self.rooted
        self.commands.append(('down',key))
    def key_up(self,key):
        self.commands.append(('up',key))
        move=4.5*self.last_duration*.9
        if key==_MOVEMENT_SCANCODES['backward']:
            self.x-=move
        elif key==_MOVEMENT_SCANCODES['strafe-left']:
            self.y+=move
        elif key==_MOVEMENT_SCANCODES['strafe-right']:
            self.y-=move
    def sleep(self,duration):
        self.last_duration=duration
    def position(self,state):
        return NS(position=Vec3(self.x,self.y,0),x=self.x,y=self.y,z=0,map_id=0,facing_rad=0)
    def state(self):
        s=super().state()
        s.player.health=self.hp
        s.recently_bandaged=False
        s.mage_supplies=NS(bandage_bag=0,bandage_slot=14,bandage_item_id=2581,
                           bandage_quantity=20)
        return s
    def run(self):
        self.last_duration=.45
        return frost_kite(self.state(),driver=self.driver,
                          fresh=lambda s,*args:self.state(),log=lambda _:None,
                          sleep=self.sleep,now=lambda:100)


def test_walled_back_retreats_through_a_clear_flank():
    a=WallArena()
    a.run()
    assert a.commands[0]=='nova'
    assert ('down',_MOVEMENT_SCANCODES['strafe-left']) in a.commands
    assert a.y>0 and a.x==0
    assert not a.used


def test_clear_backward_step_is_still_preferred():
    a=WallArena(back_clear=True)
    a.run()
    assert ('down',_MOVEMENT_SCANCODES['backward']) in a.commands
    assert a.x<0 and a.y==0


def test_no_clear_direction_prevents_the_nova():
    a=WallArena(flank_clear=False)
    a.run()
    assert not a.commands


def test_walled_back_bandages_through_the_flank_at_critical_health():
    a=WallArena(hp=35)
    a.run()
    assert a.commands[0]=='nova'
    assert a.used
    assert '/use [target=player] 0 14' in a.commands
    assert a.y>0 and a.x==0
    assert a.commands[-1]=='/stopcasting'


def test_actual_backward_collision_replans_to_clear_flank():
    a=WallArena(back_clear=True,hp=35)
    original=a.key_up
    def release(key):
        if key==_MOVEMENT_SCANCODES['backward']:
            a.commands.append(('up',key))  # Mesh clear, actual wall collision.
        else:
            original(key)
    a.key_up=release
    a.run()
    assert ('down',_MOVEMENT_SCANCODES['backward']) in a.commands
    assert ('down',_MOVEMENT_SCANCODES['strafe-left']) in a.commands
    assert a.x==0 and a.y>0 and a.used
    assert a.commands.count(('down',_MOVEMENT_SCANCODES['backward']))==1


class SlopeArena(WallArena):
    """A back-pedal that gains height, as on the slopes of the Silverpine road."""

    def __init__(self, *, climb):
        super().__init__(back_clear=True, hp=70)
        self.climb=climb
        self.z=0.0
        self.notes=[]
    def key_up(self,key):
        before=self.z
        super().key_up(key)
        if key==_MOVEMENT_SCANCODES['backward'] and self.z==before:
            self.z=before+self.climb
    def position(self,state):
        return NS(position=Vec3(self.x,self.y,self.z),x=self.x,y=self.y,z=self.z,
                  map_id=0,facing_rad=0)
    def run(self):
        self.last_duration=.45
        return frost_kite(self.state(),driver=self.driver,
                          fresh=lambda s,*args:self.state(),log=self.notes.append,
                          sleep=self.sleep,now=lambda:100)


def test_a_retreat_up_a_slope_continues_and_is_reported_as_verified():
    # Stopping here cost the rest of the 8-second root window plus the 25-second
    # Frost Nova cooldown that followed it.
    a=SlopeArena(climb=1.4)
    a.run()
    assert not any('Frost retreat stopped' in note for note in a.notes)
    assert any('Frost retreat: verified separation' in note for note in a.notes)


def test_a_height_gain_larger_than_the_travel_still_stops_the_retreat():
    a=SlopeArena(climb=4.0)
    a.run()
    assert any('height change' in note for note in a.notes)
    assert not any('Frost retreat: verified separation' in note for note in a.notes)


def test_a_second_hostile_in_the_radius_casts_the_root_even_against_a_caster():
    """A root stops feet and not spells, which is exactly what an arriving
    second attacker is.  Live 20261215-145927: twelve holds, zero casts, and he
    died in the patrols in front of the keep with nothing keeping the second
    mob out of the fight."""
    a = Arena(extra=True)
    original = a.state
    def state():
        s = original()
        s.combat_target.entry_id = 1867          # Dalaran Apprentice: casts
        return s
    a.state = state
    notes = []
    frost_kite(state(), driver=a.driver, fresh=lambda s, *args: state(),
               log=notes.append, sleep=lambda _: None, now=lambda: 100)
    assert 'nova' in a.commands
    assert not any('Frost Nova held' in note for note in notes)


def test_two_casters_in_the_radius_still_hold_the_root():
    """A root stops feet and not casting, so with nothing melee inside the
    blast the cast buys nothing and the veto stays. The fix is to hold it for
    the right reason, not to stop holding it."""
    a = Arena(extra=True)
    original = a.state
    def state():
        s = original()
        s.combat_target.entry_id = 1867
        return s
    a.state = state
    a.driver.awareness.survey = lambda state, where, probe=False: (
        state, (NS(guid='attacker', entry=1867, position=Vec3(4, 0, 0)),
                NS(guid='other', entry=1867, position=Vec3(-4, 0, 0))), ())
    notes = []
    frost_kite(state(), driver=a.driver, fresh=lambda s, *args: state(),
               log=notes.append, sleep=lambda _: None, now=lambda: 100)
    assert not a.commands
    assert any('Frost Nova held' in note for note in notes)


def second_guard(entry, *, extra=False, lose_root=False):
    """After Fire Blast kills the first guard, the second still has the original root."""
    a=recovery_arena(lose_root=lose_root)
    a.hp=48
    a.rooted=True
    a.driver.last_frost_kite=96
    original=a.state
    def state():
        snapshot=original()
        snapshot.combat_target.entry_id=entry
        return snapshot
    selected=NS(guid='attacker',entry=entry,position=Vec3(7.2,0,0))
    other=NS(guid='another',entry=1939,position=Vec3(4,0,0))
    enemies=(selected,other) if extra else (selected,)
    a.driver.awareness.survey=lambda s,w,probe=False:(s,enemies,())
    a.state=state
    def fresh(s,*args):
        if a.used:
            a.rooted=not lose_root
            if a.rooted:
                a.hp=min(100,a.hp+4)
        return state()
    a.run=lambda:frost_kite(state(),driver=a.driver,fresh=fresh,log=lambda _:None,
                            sleep=lambda _:None,now=lambda:100)
    return a


def test_bandage_during_remaining_root_after_first_brute_dies():
    from wotlkbuddy.combat.survival import ladder_report
    a=second_guard(1939)
    assert 'attacker melee' in ladder_report(a.state())
    result=a.run()
    assert a.commands[:2]==['/stopattack','/use [target=player] 0 14']
    assert result.player.health>48
    assert a.x==0


def test_second_guard_recovery_requires_safe_root():
    for a in (second_guard(1940),second_guard(1939,extra=True)):
        a.run()
        assert not a.used
    a=second_guard(1939,lose_root=True)
    a.run()
    assert a.used and a.commands[-1]=='/stopcasting'


def test_pair_haste_requires_live_digit_and_ready_cooldown():
    from wotlkbuddy.combat.mage_tactics import haste_pair_opener
    a=Arena()
    s=a.state()
    s.actionbar_page=1
    s.spell_targeting=False
    s.player_auras=()
    attempts=[]
    a.driver.cast_icy_veins=lambda state,sid:attempts.append(sid)
    def activate():
        return haste_pair_opener(s,a.driver,lambda *_:s,lambda _:None)
    activate()
    s.action_spells=(ActionSpell(7,12472,'Icy Veins',True,None,3000),)
    activate()
    s.action_spells=(ActionSpell(7,12472,'Icy Veins',True,None,0),)
    s.current_cast_remaining_ms=500
    activate()
    s.current_cast_remaining_ms=0
    activate()
    s.player_auras=('Icy Veins',)
    activate()
    assert attempts==[12472]


def test_add_above_stairs_beyond_nova_changes_retreat_and_blocks_bandage():
    for a in (Arena(),recovery_arena()):
        landing=NS(guid='stairs',entry=1942,position=Vec3(8,3,2.7))
        def survey(state,where,probe=False):
            _,enemies,_=a.survey(state,where,probe)
            return state,(*enemies,landing),()
        a.driver.awareness.survey=survey
        a.run()
        assert a.commands[0]=='nova'
        assert not any(command.startswith('/use') for command in a.commands)
        if not hasattr(a,'used'):
            assert a.x==-4      # out of melee reach; no Blizzard to make room for
