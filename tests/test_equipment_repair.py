"""Verify repair readiness, wallet/durability evidence and deferred attempts."""
from types import SimpleNamespace as NS
import pytest
from wotlkbuddy.questing.repair import repair_at_merchant, maintain_equipment


class Merchant:
    def __init__(self, repair=True):
        self.repair=repair
        self.sequence=0
        self.time=0.
        self.open=False
        self.durability=30
        self.cash=250
        self.commands=[]
    def capture(self):
        self.sequence+=1
        return NS(sequence=self.sequence,truncated=False,
                  player=NS(guid='player',target_guid='0xF130000DC2000001',
                            target_name='Constance Brisboise',dead=False,in_combat=False),
                  resources=NS(class_token='MAGE',durability_percent=self.durability,
                               money_copper=self.cash),merchant_open=self.open,dialog=None)
    def emergency_stop_requested(self): return False
    def wow_is_foreground(self): return True
    def interact(self): self.open=True
    def now(self): return self.time
    def sleep(self,seconds): self.time+=seconds
    def chat(self,cmd):
        self.commands.append(cmd)
        if cmd.startswith('/wbtrepair ') and self.repair:
            self.durability=100
            self.cash-=25
        elif cmd=='/click MerchantFrameCloseButton':
            self.open=False


def transaction(m):
    return repair_at_merchant(npc_name='Constance Brisboise',npc_id=3522,
        capture=m.capture,driver=m,log=lambda _:None,sleep=m.sleep,now=m.now)


def test_repair_is_confirmed_and_merchant_closed():
    m=Merchant()
    assert transaction(m)==dict(status='repaired',before=30,after=100,copper=25,npc_id=3522)
    assert m.commands==['/wbtrepair 3522 250','/click MerchantFrameCloseButton']
    assert not m.open


def test_unconfirmed_repair_does_not_repeat():
    m=Merchant(repair=False)
    assert transaction(m)['status']=='deferred'
    assert m.commands.count('/wbtrepair 3522 250')==1
    assert not m.open


def trip(m,vendors,monkeypatch,**more):
    """maintain_equipment with a smith at each of these distances; returns (result, log, visits)."""
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing import repair
    said,visits=[],[]
    monkeypatch.setattr(repair,'service_candidates',lambda **kw:tuple(
        NS(name='Ott',entry=3539,position=Vec3(yards,0,0)) for yards in vendors))
    monkeypatch.setattr(repair,'visit_service_npc',lambda **kw:visits.append(kw['destination_hint'].x))
    monkeypatch.setattr(repair,'repair_at_merchant',lambda **kw:dict(status='repaired'))
    result=maintain_equipment(profile=NS(min_durability=.2),profiles_root='',
        location=lambda:(m.capture(),NS(position=Vec3(0,0,0),map_id=0)),cap=m.capture,driver=m,pid=1,nav=None,
        db=None,hud=NS(set=lambda **kw:None),set_native_status=lambda _:None,log=said.append,**more)
    return result,said,visits


@pytest.mark.parametrize('durability, yards, goes', [
    (100,30,False),
    (95,30,False),      # less than one death's wear
    (60,170,True),      # live 20261225-203901: Tarren Mill, twice, 170 yards from the smith
    (60,860,False),     # far off: not yet
    (21,860,False),
    (20,860,True),      # two more deaths and a piece breaks
    (0,860,True),
    (-1,30,False),      # not reported
])
def test_when_he_goes_to_the_smith(durability,yards,goes,monkeypatch):
    m=Merchant()
    m.durability=durability
    result,_,visits=trip(m,(yards,),monkeypatch)
    assert (visits==[yards]) is goes and (result is not None) is goes


def test_out_of_money_or_out_of_reach_never_stops_the_quest(monkeypatch):
    m=Merchant()
    m.durability=10
    assert trip(m,(),monkeypatch)[0]['status']=='deferred'
    m.cash=0
    assert trip(m,(30,),monkeypatch)[0]['status']=='deferred'
    assert not m.commands


def test_the_log_says_how_worn_he_is_once_for_every_change(monkeypatch):
    m,memory=Merchant(),{}
    m.durability=60
    lines=[len([l for l in trip(m,(860,),monkeypatch,memory=memory)[1] if '60%' in l]) for _ in range(2)]
    assert lines==[1,0]
    m.durability=0
    assert any('gives nothing until it is repaired' in l for l in trip(m,(),monkeypatch,memory=memory)[1])


def test_a_repair_does_not_wait_for_the_quest_and_a_ride_into_town_asks_for_one(monkeypatch):
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing import goal_commitment, hearth_travel, repair
    from wotlkbuddy.questing.session_inventory import SessionInventory
    asked=[]
    monkeypatch.setattr(repair,'maintain_equipment',lambda **kw:asked.append(kw['driver'].repair_in_town) or dict(status='repaired'))
    monkeypatch.setattr(goal_commitment,'errand_waits',lambda *a:True)
    inventory=SessionInventory({})
    for name in ('discover_item_quests','potions_for_a_fight','replenish_armor'):
        monkeypatch.setattr(inventory,name,lambda **kw:None,raising=False)
    restocked=[]
    monkeypatch.setattr(inventory,'replenish_potions',lambda **kw:restocked.append(kw['town']),raising=False)
    driver=NS()
    inventory.prepare_services(NS(only='none'),quest_profile=None,profiles_root='',pid=1,cap=lambda:None,driver=driver,
        nav=None,db=None,location=None,hud=None,set_native_status=None,log=lambda _:None)
    assert asked==[None] and restocked==[True]      # and potions, since he stands in town now
    far,town=NS(position=Vec3(900,0,0)),NS(position=Vec3(0,0,0))
    kw=dict(driver=driver,log=lambda _:None,capture=lambda:'later',world_position=lambda s:(1,'at the smith'))
    monkeypatch.setattr(hearth_travel,'quickest_way',lambda *a,**k:('state',town))
    assert hearth_travel.consider_hearth('state',far,None,**kw)==('later','at the smith') and len(asked)==2
    assert hearth_travel.consider_hearth('state',town,None,**kw)==('state',town) and len(asked)==2     # he did not ride
