"""Verified root, bounded movement, crowd-control and geometry regression tests."""
from types import SimpleNamespace as NS
from wotlkbuddy.combat.frost_kite import frost_kite
from wotlkbuddy.combat.crowd_control import LinkedFight, CONTROL_RULES
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.codec import ActionSpell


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
        selected=NS(guid='attacker',entry=1504,position=Vec3(4,0,0))
        other=NS(guid='other',entry=1505,position=Vec3(-4,0,0))
        return state,(selected,other) if self.extra else (selected,),()
    def cast(self,state,spell_id):
        assert spell_id==122
        self.commands.append('nova')
        self.rooted=self.root
    def key_down(self,key):
        assert self.rooted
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


def test_unconfirmed_root_never_moves():
    a=Arena(root=False)
    a.run()
    assert a.commands==['nova']


def test_blocked_geometry_or_other_creature_prevents_nova():
    for a in (Arena(clear=False),Arena(extra=True)):
        a.run()
        assert not a.commands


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


def test_linked_nova_refuses_to_break_nearby_sheep():
    a=Arena()
    primary=NS(guid='attacker',entry=1504,position=Vec3(4,0,0))
    secondary=NS(guid='sheep',entry=1506,position=Vec3(8,0,0))
    a.driver.linked_fight=LinkedFight(primary,secondary,CONTROL_RULES['MAGE'][0],200)
    a.driver.awareness.survey=lambda state,where,probe=False:(state,(primary,secondary),())
    a.run()
    assert not a.commands


def test_retreat_requires_increasing_separation_from_nearby_hostiles():
    from wotlkbuddy.horde.threat_scan import safe_departure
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
