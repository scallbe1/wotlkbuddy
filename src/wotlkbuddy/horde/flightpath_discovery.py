"""Discover flight nodes during ordinary local quest progression."""
import csv
from pathlib import Path
from time import monotonic,sleep as real_sleep
from wotlkbuddy.horde.flightmasters import flightmaster_rows,nearby_flightmasters
from wotlkbuddy.horde.combat import creature_entry_from_guid
from wotlkbuddy.horde.taxi_execution import guard
from wotlkbuddy.navigation.taxi_discovery import observed_nodes,TaxiDiscoveryStore
from wotlkbuddy.navigation.taxi_network import TaxiNetwork
from wotlkbuddy.live.control import LiveControlError

LOCAL_YARDS=80.
ROUTE_YARDS=120.


def local_flight_catalog(db):
    from wotlkbuddy.horde.worlddata import repository_spawn_path
    directory=Path(getattr(db,'path',repository_spawn_path())).parent
    templates=directory/'Flightmasters.local.tsv'
    source=directory/'realm-source'/'dbc.tar.gz'
    if not templates.is_file() or not source.is_file():
        return None
    with templates.open(encoding='utf-8-sig',newline='') as stream:
        masters=flightmaster_rows(csv.DictReader(stream,delimiter='\t'))
    return TaxiNetwork.load(source),masters


def select_local_node(candidates,known,retries,where,nav,now):
    for candidate in candidates:
        if (candidate.node.node_id in known or retries.get(candidate.node.node_id,0)>now()
                or abs(candidate.spawn.position.z-where.position.z)>5):
            continue
        try:
            route=nav.find_path(where.map_id,where.position,candidate.spawn.position)
            if not route or route[0].distance_to(where.position)>4 or route[-1].distance_to(candidate.spawn.position)>4:
                continue
            if sum(a.distance_to(b) for a,b in zip(route,route[1:]))<=ROUTE_YARDS:
                return candidate
        except (OSError,ValueError,RuntimeError,TimeoutError):
            continue
    return None


def observe_flightmaster(state,candidate,network,*,capture,driver,owner,log,sleep=real_sleep):
    """Open only the exact NPC taxi service; confirm current node and close map."""
    master=candidate.master
    def verified(s):
        guard(s,owner,driver)
        if (s.player.target_name!=master.name or
                creature_entry_from_guid(s.player.target_guid)!=master.entry):
            raise LiveControlError('Flightmaster target changed')
        return s
    verified(state)
    if not state.taxi.visible:
        driver.interact()
    selected=False
    try:
        for _ in range(24):
            sleep(.25)
            state=verified(capture())
            if state.taxi.complete:
                known=observed_nodes(network,state.taxi,map_id=candidate.node.map_id,
                    team='horde',source_id=candidate.node.node_id)
                if known:
                    log(f'Flightpath verified: {candidate.node.name}; {len(known)} known nodes observed')
                    return known,state.taxi
                break
            if (not selected and state.dialog and state.dialog.kind=='gossip'
                    and state.gossip_services_complete):
                matches=[o for o in state.gossip_services if o.kind.lower()=='taxi']
                if len(matches)==1 and 1<=matches[0].index<=32:
                    driver.chat(f'/run SelectGossipOption({matches[0].index})')
                    selected=True
        log(f'{master.name}: current flight node not verified; deferring discovery')
        return frozenset(),None
    finally:
        state=verified(capture())
        if state.taxi.visible and not state.taxi.riding:
            driver.chat('/click TaxiFrameCloseButton')
            for _ in range(12):
                sleep(.25)
                state=verified(capture())
                if not state.taxi.visible:
                    break
            else:
                raise LiveControlError('Taxi map did not close')
        elif state.dialog and state.dialog.kind=='gossip':
            driver.chat('/run CloseGossip()')


def discover_local_flightpath(args,*,location,cap,driver,nav,db,pid,log):
    if getattr(args,'only',None)!='objectives' or not getattr(args,'_continuous_training_check',False):
        return
    state,where=location()
    if (state.truncated or state.player.dead or state.player.in_combat or
            state.resources is None or getattr(state,'taxi',None) is None or
            state.taxi.riding or state.taxi.visible or
            (state.dialog and state.dialog.kind!='none') or
            state.player.health<.8*state.player.max_health or
            state.resources.mana<.65*state.resources.max_mana):
        return
    memory=getattr(args,'_hunt_memory',None)
    if not isinstance(memory,dict):
        return
    memo=memory.setdefault(state.player.guid,{}).setdefault('flight_discovery',{})
    catalog=memo.get('catalog')
    if catalog is None:
        try:
            catalog=local_flight_catalog(db)
        except (OSError,ValueError) as exc:
            log(f'Flight discovery catalog unavailable: {exc}')
            return
        if catalog is None:
            return
        memo['catalog']=catalog
    network,masters=catalog
    from os import environ
    realm=environ.get('WOTLKBUDDY_REALM','').strip()
    store=TaxiDiscoveryStore(Path.home()/'.wotlkbuddy'/'taxi-discovery.json') if realm else None
    known=memo.setdefault('known',set())
    if store is not None:
        known.update(store.known(realm,state.player.guid))
    candidates=nearby_flightmasters(network,masters,db,where.map_id,where.position,'horde',radius=LOCAL_YARDS)
    retries=memo.setdefault('retry',{})
    candidate=select_local_node(candidates,known,retries,where,nav,monotonic)
    if candidate is None:
        return
    retries[candidate.node.node_id]=monotonic()+600
    from wotlkbuddy.horde.npc_visit import visit_npc,NpcTargetUnavailable
    from wotlkbuddy.horde.hunt_routes import EncounterRouteUnavailable
    log(f'Discovering nearby flightpath: {candidate.node.name}, {candidate.approach_yards:.1f}y')
    try:
        arrived=visit_npc(npc_name=candidate.master.name,npc_id=candidate.master.entry,
            pid=pid,capture=cap,driver=driver,nav=nav,spawns=db,radius=LOCAL_YARDS,
            destination_hint=candidate.spawn.position,log=log,_travel_budget=90)
    except (NpcTargetUnavailable,EncounterRouteUnavailable) as exc:
        log(f'Local flightmaster deferred: {exc}')
        return
    nodes,observation=observe_flightmaster(arrived,candidate,network,capture=cap,
        driver=driver,owner=state.player.guid,log=log)
    known.update(nodes)
    if store is not None and nodes:
        store.record(realm,state.player.guid,network,observation,
            map_id=where.map_id,team='horde',source_id=candidate.node.node_id)
