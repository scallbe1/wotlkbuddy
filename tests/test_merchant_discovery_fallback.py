from types import SimpleNamespace as NS
import pytest
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import npc_catalog, merchant
from wotlkbuddy.questing.npc_visit import NpcTargetUnavailable
from wotlkbuddy.questing.worlddata import Spawn


def test_merchants_combine_catalogs_and_rank_by_distance(monkeypatch):
    def spec(entry,name,x):
        return NS(entry=entry,name=name,kind='vendor',world_position=Vec3(x,0,0))
    profile=NS(vendors=(spec(3547,'Hamlin Atkins',40),),source_path='profile.xml')
    monkeypatch.setattr(npc_catalog,'load_vendor_catalog',
        lambda *args,**kwargs:(spec(2135,'Abe Winters',20),))
    monkeypatch.setattr(npc_catalog,'_curated_vendor_identities',
        lambda:((2118,'Abigail Shiel','general'),))
    spawns=NS(find=lambda entry,m,limit:[Spawn(entry,m,{3547:40,2135:20,2118:10}[entry],0,0)])
    options=npc_catalog.nearby_service_npcs(profile=profile,spawns=spawns,
        origin=Vec3(0,0,0),map_id=0,role='merchant',profiles_root='profiles')
    assert [v.entry for v in options]==[2118,2135,3547]


@pytest.mark.parametrize('failure',[NpcTargetUnavailable('NPC not verified after targeting'),EncounterRouteUnavailable('NPC destination unavailable: partial path')])
def test_unselectable_merchant_falls_back_to_another(monkeypatch,failure):
    state=NS(truncated=False,player=NS(guid='player',dead=False,in_combat=False),
             resources=NS(free_bag_slots=1),merchant_open=False,dialog=None)
    driver=NS(emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True)
    world=NS(position=Vec3(0,0,0),map_id=0)
    options=tuple(npc_catalog.NpcDestination(name,entry,Vec3(x,0,0),x,'catalog','merchant')
                  for name,entry,x in [('Hamlin Atkins',3547,10),('Abigail Shiel',2118,20)])
    monkeypatch.setattr(merchant,'verified_live_position',lambda s,pid:(pid,world))
    monkeypatch.setattr(merchant,'nearby_service_npcs',lambda **kw:options)
    visits=[]
    def visit(**kw):
        visits.append(kw['npc_id'])
        if kw['npc_id']==3547:
            raise failure
    monkeypatch.setattr(merchant,'visit_npc',visit)
    monkeypatch.setattr(merchant,'sell_at_verified_merchant',lambda **kw:kw['npc_id'])
    assert merchant.free_bag_space(profile=None,profiles_root='profiles',pid=1,
        capture=lambda:state,driver=driver,nav=None,spawns=None)==2118
    assert visits==[3547,2118]


def test_overlong_route_does_not_prevent_later_merchant_selection(monkeypatch):
    from wotlkbuddy.questing.npc_visit import verified_npc_route
    state=NS(truncated=False,player=NS(guid='player',dead=False,in_combat=False),
             resources=NS(free_bag_slots=1),merchant_open=False,dialog=None)
    driver=NS(emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True)
    world=NS(position=Vec3(0,0,0),map_id=0)
    options=tuple(npc_catalog.NpcDestination(f'Vendor {i}',4604+i,
        Vec3(351+i,0,0),351+i,'catalog','merchant') for i in range(17))
    monkeypatch.setattr(merchant,'verified_live_position',lambda s,pid:(pid,world))
    monkeypatch.setattr(merchant,'nearby_service_npcs',lambda **kw:options)
    visits=[]
    def visit(**kw):
        visits.append(kw['npc_id'])
        destination=kw['destination_hint']
        raw=[world.position,Vec3(-300,0,0),destination] if len(visits)<17 else [world.position,destination]
        verified_npc_route(raw,world.position,destination)
    monkeypatch.setattr(merchant,'visit_npc',visit)
    monkeypatch.setattr(merchant,'sell_at_verified_merchant',lambda **kw:kw['npc_id'])
    assert merchant.free_bag_space(profile=None,profiles_root='profiles',pid=1,
        capture=lambda:state,driver=driver,nav=None,spawns=None)==4620
    assert visits==[option.entry for option in options]


def test_all_rejected_merchants_return_recoverable_route_unavailability(monkeypatch):
    from wotlkbuddy.questing.npc_visit import verified_npc_route
    state=NS(truncated=False,player=NS(guid='player',dead=False,in_combat=False),
             resources=NS(free_bag_slots=1),merchant_open=False,dialog=None)
    driver=NS(emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True)
    world=NS(position=Vec3(0,0,0),map_id=0)
    target=npc_catalog.NpcDestination('Abigail Sawyer',4604,Vec3(351,0,0),
        351,'catalog','merchant')
    monkeypatch.setattr(merchant,'verified_live_position',lambda s,pid:(pid,world))
    monkeypatch.setattr(merchant,'nearby_service_npcs',lambda **kw:(target,))
    def visit(**kw):
        verified_npc_route([world.position,Vec3(-300,0,0),target.position],
            world.position,target.position)
    monkeypatch.setattr(merchant,'visit_npc',visit)
    with pytest.raises(EncounterRouteUnavailable,match='No reachable responsive merchant.*distance outside bounded travel limits'):
        merchant.free_bag_space(profile=None,profiles_root='profiles',pid=1,
            capture=lambda:state,driver=driver,nav=None,spawns=None)


def test_invalid_live_coordinates_still_fail_closed():
    from wotlkbuddy.questing.npc_visit import verified_npc_route
    from wotlkbuddy.live.control import LiveControlError
    origin=Vec3(float('nan'),0,0)
    dest=Vec3(351,0,0)
    with pytest.raises(LiveControlError,match='Invalid live start') as err:
        verified_npc_route([origin,dest],origin,dest)
    assert not isinstance(err.value,EncounterRouteUnavailable)
