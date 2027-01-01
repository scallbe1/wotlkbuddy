"""Discover flight nodes during ordinary local quest progression."""
import csv
from math import inf
from pathlib import Path
from time import monotonic,sleep as real_sleep
from wotlkbuddy.questing import service_travel
from wotlkbuddy.questing.flightmasters import (flightmaster_for_node, flightmaster_rows,
                            nearby_flightmasters)
from wotlkbuddy.questing.combat import creature_entry_from_guid
from wotlkbuddy.questing.taxi_execution import guard
from wotlkbuddy.navigation.taxi_discovery import observed_nodes,TaxiDiscoveryStore
from wotlkbuddy.navigation.taxi_network import TaxiNetwork
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.faction_catalog import character_team
from wotlkbuddy.questing.activity_priority_hud import restores_priority, show_activity_priority

LOCAL_YARDS=80.
ROUTE_YARDS=120.
# A flightmaster visit is a shop visit, not a fight: it waits for quiet, but it
# does not need a full bar of mana to be worth walking to.
TRIP_HEALTH=.6
WALK_YARDS_PER_SECOND=3.
TRIP_BUDGET_FLOOR=120.
TRIP_BUDGET_CEILING=900.
ZONE_RETRY_SECONDS=600.
# A hand-in goes before a walk across the zone, not before the flight master of the town he is about to leave.
IN_THIS_TOWN_YARDS=400.
# Beyond this distance an errand is a journey, not a stroll across the street.
SERVICE_APPROACH_YARDS=service_travel.LOCAL_RADIUS


def local_flight_catalog(db):
    from wotlkbuddy.questing.worlddata import repository_spawn_path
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


def flightmaster_check(master,owner,driver):
    def verified(s):
        guard(s,owner,driver)
        if (s.player.target_name!=master.name or
                creature_entry_from_guid(s.player.target_guid)!=master.entry):
            raise LiveControlError('Flightmaster target changed')
        return s
    return verified


def open_taxi_map(state,master,*,capture,driver,owner,sleep=real_sleep,log=lambda _:None):
    """Open the exact NPC's taxi map; the complete live view, or None.

    Live 20261212-145837: the first talk to Timothy Cunningham (the click
    that discovers a new flight path) opened no verifiable map in 6s. Talk
    once more if nothing opened, and say what was on screen if it still fails.
    """
    verified=flightmaster_check(master,owner,driver)
    verified(state)
    if not state.taxi.visible:
        driver.interact()
    selected=False
    talked_again=False
    for attempt in range(40):
        sleep(.25)
        state=verified(capture())
        if state.taxi.complete:
            return state
        if (not selected and state.dialog and state.dialog.kind=='gossip'
                and state.gossip_services_complete):
            matches=[o for o in state.gossip_services if o.kind.lower()=='taxi']
            if len(matches)==1 and 1<=matches[0].index<=32:
                driver.chat(f'/run SelectGossipOption({matches[0].index})')
                selected=True
        nothing_open=not state.taxi.visible and (state.dialog is None or state.dialog.kind=='none')
        if attempt==12 and nothing_open and not talked_again:
            log(f'{master.name}: nothing opened after the first talk (a new flight path is '
                'discovered on that click); talking again')
            driver.interact()
            talked_again=True
    gossip=[(o.index,o.kind) for o in getattr(state,'gossip_services',())]
    log(f'{master.name}: taxi map not verified; on screen: taxi visible={state.taxi.visible}, '
        f'complete={state.taxi.complete}, dialog={getattr(state.dialog,"kind",None)}, '
        f'gossip options={gossip}')
    return None


def close_taxi_map(master,*,capture,driver,owner,log,sleep=real_sleep):
    """Close the taxi map or gossip. Never raises for a stuck window."""
    verified=flightmaster_check(master,owner,driver)
    state=verified(capture())
    if state.taxi.visible and not state.taxi.riding:
        # 3.3.5 has no TaxiFrameCloseButton (the button is TaxiCloseButton);
        # clicking the wrong name did nothing, and raising from ``finally``
        # threw away the nodes just verified -- three walks to the Sepulcher
        # bat in one night. Close by API.
        driver.chat('/run CloseTaxiMap()')
        for _ in range(12):
            sleep(.25)
            state=verified(capture())
            if not state.taxi.visible:
                return
        log('Taxi map still open after CloseTaxiMap(); leaving it to the next interaction')
    elif state.dialog and state.dialog.kind=='gossip':
        driver.chat('/run CloseGossip()')


def observe_flightmaster(state,candidate,network,*,capture,driver,owner,log,sleep=real_sleep):
    """Open only the exact NPC taxi service; confirm current node and close map."""
    master=candidate.master
    team=character_team(state)
    if team is None:
        raise LiveControlError('Character faction unknown; flight nodes cannot be verified')
    try:
        opened=open_taxi_map(state,master,capture=capture,driver=driver,owner=owner,sleep=sleep,log=log)
        if opened is not None:
            known=observed_nodes(network,opened.taxi,map_id=candidate.node.map_id,
                team=team,source_id=candidate.node.node_id)
            if known:
                log(f'Flightpath verified: {candidate.node.name}; {len(known)} known nodes observed')
                return known,opened.taxi
        log(f'{master.name}: current flight node not verified; deferring discovery')
        return frozenset(),None
    finally:
        close_taxi_map(master,capture=capture,driver=driver,owner=owner,log=log,sleep=sleep)


def continuous_objective_phase(args):
    """Continuous questing owns flight discovery; a manual mode does not."""
    return (getattr(args,'only',None)=='objectives' and
            bool(getattr(args,'_continuous_training_check',False)))


def visit_possible(state):
    """Shared gate: an NPC errand waits for a quiet moment."""
    return not (state.truncated or state.player.dead or state.player.in_combat or
                state.resources is None or getattr(state,'taxi',None) is None or
                state.taxi.riding or state.taxi.visible or
                (state.dialog and state.dialog.kind!='none'))


def discovery_context(db,memo,guid,log):
    """Catalog, known set and per-realm store, loaded once per run."""
    catalog=memo.get('catalog')
    if catalog is None:
        try:
            catalog=local_flight_catalog(db)
        except (OSError,ValueError) as exc:
            log(f'Flight discovery catalog unavailable: {exc}')
            return None
        if catalog is None:
            return None
        memo['catalog']=catalog
    network,masters=catalog
    from os import environ
    # Without a realm name the learned nodes used to live only for one run,
    # so every run walked back to the same flightmaster. Default the key.
    realm=environ.get('WOTLKBUDDY_REALM','').strip() or 'default'
    store=TaxiDiscoveryStore(Path.home()/'.wotlkbuddy'/'taxi-discovery.json')
    known=memo.setdefault('known',set())
    if store is not None:
        known.update(store.known(realm,guid))
    return network,masters,known,store,realm


@restores_priority
def learn_flightmaster(candidate,network,*,cap,driver,nav,db,pid,owner,known,store,realm,
                       log,budget=90.,far=False):
    """Walk to one flightmaster and record only what the live taxi map confirms.

    ``far`` is the zone sweep: a node across the zone needs the staged
    town-service travel that potion runs use, because ``visit_npc`` resolves a
    spawn only within a 100 yard lookup and can never aim at a bat 900 yards
    away. Whatever the distance, an errand he cannot complete is deferred rather
    than fatal -- a repeated optional failure must not end the objective phase,
    or the run has nothing left to do and stands still.
    """
    show_activity_priority(driver,'flightpath',getattr(candidate,'approach_yards',None),
                           detail=getattr(getattr(candidate,'node',None),'name',None))
    from wotlkbuddy.questing.npc_visit import visit_npc
    learned=[]
    def talk(arrived):
        # Live 20270101-163018: he stood before Tal in Thunder Bluff and left for the inn without a word;
        # the talk came after the walk to the inn and back.
        learned.append(confirm_flightmaster(arrived,candidate,network,cap=cap,driver=driver,owner=owner,
                                            known=known,store=store,realm=realm,log=log))
        return arrived
    try:
        if far:
            from wotlkbuddy.questing.service_travel import visit_service_npc
            visit_service_npc(npc_name=candidate.master.name,
                npc_id=candidate.master.entry,pid=pid,capture=cap,driver=driver,
                nav=nav,spawns=db,visit=visit_npc,service=talk,
                destination_hint=candidate.spawn.position,log=log)
        else:
            arrived=visit_npc(npc_name=candidate.master.name,
                npc_id=candidate.master.entry,pid=pid,capture=cap,driver=driver,
                nav=nav,spawns=db,radius=LOCAL_YARDS,
                destination_hint=candidate.spawn.position,log=log,_travel_budget=budget)
            talk(arrived)
    except LiveControlError as exc:
        current=cap()
        if (current.player.dead or current.player.guid!=owner or
                driver.emergency_stop_requested() or not driver.wow_is_foreground()):
            raise
        log(f'Flight visit deferred: {exc}')
    return learned[0] if learned else None


def confirm_flightmaster(arrived,candidate,network,*,cap,driver,owner,known,store,realm,log):
    """Talk to the flightmaster he stands before and record what the taxi map shows. True when it showed the node."""
    nodes,observation=observe_flightmaster(arrived,candidate,network,capture=cap,
        driver=driver,owner=owner,log=log)
    known.update(nodes)
    here=candidate.node.node_id
    if not nodes and not any(here in (e.source,e.destination) and known&{e.source,e.destination}
                             for e in network.edges):
        # The talk teaches the node, but with nowhere to fly to yet the client
        # opens no map (live 20261226-233720, Vhulgra: he knew no other on Kalimdor).
        known.add(here)
        if store is not None:
            store.add(realm,owner,(here,))
        log(f'{candidate.node.name}: learned by talking; no flight connects it to one he knows yet, so no map opens')
    if store is not None and nodes:
        store.record(realm,owner,network,observation,map_id=candidate.node.map_id,
            team=character_team(arrived),source_id=candidate.node.node_id)
    return bool(nodes)


def load_flight_memo(args,state,*,driver,db,log):
    """Make known flight paths usable for travel even while discovery waits.

    Live 20261213-031527: discovery waited for A Recipe For Death, so the
    known Sepulcher and Undercity bats were never loaded and the hand-in
    was planned as a 2,400-yard walk.
    """
    memory=getattr(args,'_hunt_memory',None)
    if not isinstance(memory,dict) or getattr(driver,'flight_memo',None) is not None:
        return
    memo=memory.setdefault(state.player.guid,{}).setdefault('flight_discovery',{})
    if discovery_context(db,memo,state.player.guid,log) is None:
        return
    memo['db']=db
    driver.flight_memo=memo


def discover_local_flightpath(args,*,location,cap,driver,nav,db,pid,log):
    if not continuous_objective_phase(args):
        return
    state,where=location()
    if (not visit_possible(state) or state.player.health<.8*state.player.max_health or
            state.resources.mana<.65*state.resources.max_mana):
        return
    memory=getattr(args,'_hunt_memory',None)
    if not isinstance(memory,dict):
        return
    memo=memory.setdefault(state.player.guid,{}).setdefault('flight_discovery',{})
    context=discovery_context(db,memo,state.player.guid,log)
    if context is None:
        return
    memo['db']=db
    driver.flight_memo=memo  # flight travel reads the same catalog and known nodes
    network,masters,known,store,realm=context
    team=character_team(state)
    if team is None:
        return
    candidates=nearby_flightmasters(network,masters,db,where.map_id,where.position,team,radius=LOCAL_YARDS)
    retries=memo.setdefault('retry',{})
    candidate=select_local_node(candidates,known,retries,where,nav,monotonic)
    if candidate is None:
        return
    retries[candidate.node.node_id]=monotonic()+600
    log(f'Discovering nearby flightpath: {candidate.node.name}, {candidate.approach_yards:.1f}y')
    learn_flightmaster(candidate,network,cap=cap,driver=driver,nav=nav,db=db,pid=pid,
        owner=state.player.guid,known=known,store=store,realm=realm,log=log)


def trip_budget(yards):
    """Seconds allowed to reach a node, generous because routes are not straight."""
    return min(TRIP_BUDGET_CEILING,max(TRIP_BUDGET_FLOOR,yards/WALK_YARDS_PER_SECOND))


def discover_zone_flightpath(args,*,location,cap,driver,nav,db,pid,log,work_yards=None):
    """Walk to an unlearned flight node in the zone he is standing in.

    The opportunistic search fires only when questing already walks past a node,
    so in Silverpine -- one node, a few hundred yards off the quest ground -- the
    bat is never learned. Zone-wide discovery is the difference between knowing a
    route exists and being able to fly it later.
    """
    if not continuous_objective_phase(args):
        return
    state,where=location()
    if not visit_possible(state) or state.player.health<TRIP_HEALTH*state.player.max_health:
        return
    memory=getattr(args,'_hunt_memory',None)
    if not isinstance(memory,dict):
        return
    memo=memory.setdefault(state.player.guid,{}).setdefault('flight_discovery',{})
    context=discovery_context(db,memo,state.player.guid,log)
    if context is None:
        return
    memo['db']=db
    driver.flight_memo=memo  # flight travel reads the same catalog and known nodes
    network,masters,known,store,realm=context
    team=character_team(state)
    if team is None:
        return
    pending=network.nodes_in_zone(state.player.zone_name,team,known=known,
        map_id=where.map_id)
    if not pending:
        return
    ready=[q for q in getattr(state,'quests',()) if q.complete]
    retries=memo.setdefault('zone_retry',{})
    now=monotonic()
    if ready:
        pending=tuple(n for n in pending if n.position.distance_to(where.position)<=IN_THIS_TOWN_YARDS
                      and retries.get(n.node_id,0)<=now)
    if not pending:
        # Live 20261212-145837: 32y from Gunther Arcanus with Return the Book
        # complete, the sweep walked him 1080y back to The Bulwark instead.
        # Quest XP first; the sweep waits until the hand-ins are done.
        log(f'Flight sweep waits: {len(ready)} completed quest(s) to hand in first')
        return
    work=work_yards(state,where) if work_yards is not None else inf
    for node in sorted(pending,key=lambda n:n.position.distance_to(where.position)):
        if retries.get(node.node_id,0)>now:
            continue
        candidate=flightmaster_for_node(masters,db,node,approach_from=where.position)
        if candidate is None:
            # No single flagged spawn at the DBC point. Remember that rather than
            # re-running the spawn search on every cycle.
            retries[node.node_id]=now+ZONE_RETRY_SECONDS
            continue
        if candidate.approach_yards>work:
            # Live 20261226-233720: with a quest camp 1014y away he set out for
            # Zoram'gar, 3705y across Ashenvale, and stood planning for two minutes.
            log(f'Flight sweep: {node.name} is {candidate.approach_yards:.0f} yards away and his nearest quest '
                f'work {work:.0f}; quests first')
            return
        log(f'Flight sweep: {node.name} at {candidate.approach_yards:.0f} yards '
            f'({len(pending)} unlearned in {state.player.zone_name})')
        learned=learn_flightmaster(candidate,network,cap=cap,driver=driver,nav=nav,db=db,
            pid=pid,owner=state.player.guid,known=known,store=store,realm=realm,log=log,
            budget=trip_budget(candidate.approach_yards),
            far=candidate.approach_yards>LOCAL_YARDS)
        if learned is False:
            # He reached and talked to the flight master, which teaches the
            # node in game; only the map check failed. Do not walk back this
            # run: the next flight master he opens confirms it.
            retries[node.node_id]=float('inf')
            log(f'Flight sweep: {node.name} was learned when he talked to '
                f'{candidate.master.name}; it will be confirmed at the next flight master')
        elif learned is None:
            # A refused visit retries later. Dying on the road raises past here
            # and leaves no stamp, so the next safe pass tries again.
            retries[node.node_id]=monotonic()+ZONE_RETRY_SECONDS
        return
