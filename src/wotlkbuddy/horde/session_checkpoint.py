"""Advisory, character-scoped checkpoints. Live journal and navigation win.

Never persist active input, selected combat targets, dead-enemy assertions,
queued loot, spell readiness, or executable route suffixes.
"""
import hashlib
import json
from math import isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic, time

from wotlkbuddy.game.types import Vec3

TTL=300.
MAX_BYTES=256*1024
SCHEMA=1


def checkpoint_path(args,guid,root=None):
    # Separate installations/configurations as well as characters. No realm
    # identifier is exposed by the current telemetry; this is local scope.
    scope=[guid]+[str(getattr(args,key,None)) for key in
                  ('nav_dll','profiles_root','spawns_db','profile')]
    digest=hashlib.sha256(json.dumps(scope).encode()).hexdigest()[:32]
    directory=Path(root) if root is not None else Path.cwd()/'logs'/'checkpoints'
    return directory/(digest+'.json')


def point_data(point):
    return [point.x,point.y,point.z]


def read_point(value):
    if (not isinstance(value,list) or len(value)!=3 or
            not all(type(v) in (int,float) and isfinite(v) and abs(v)<=100000 for v in value)):
        raise ValueError('Invalid checkpoint point')
    return Vec3(*value)


def snapshot_entrance(memory,age):
    return {'map':memory.map_id,'entry':memory.entry,'guid':memory.guid,
            'target':point_data(memory.target),'age':age,
            'reached':[point_data(p) for p in memory.reached[-24:]],
            'blocked':[[point_data(p),heading] for p,heading in memory.blocked_edges[-24:]]}


def snapshot(args,state,map_id,*,clock=time,ticks=monotonic):
    from wotlkbuddy.horde.quest_priority import quest_progress
    guid=state.player.guid
    terrain=getattr(args,'_hunt_memory',{}).get(guid,{}).get('hunt_terrain')
    anchors=[]
    entrances=[]
    stamp=ticks()
    if terrain is not None:
        anchors=[[mid,point_data(p)] for mid,p in terrain.anchors[-24:] if mid==map_id]
        entrances=[snapshot_entrance(m,max(0.,stamp-at))
                   for at,m in terrain.entrance_archive.values()
                   if m.map_id==map_id and 0<=stamp-at<TTL][-12:]
        if terrain.entrance is not None and terrain.entrance.map_id==map_id:
            entrances.append(snapshot_entrance(terrain.entrance,0.))
    journal=[{'id':q.quest_id,'complete':q.complete,'progress':quest_progress(q)}
             for q in state.quests]
    deferrals=[]
    for (owner,qid),record in getattr(args,'_quest_deferrals',{}).items():
        if owner==guid and record[0]>stamp:
            deferrals.append([qid,min(TTL,record[0]-stamp),record[1],record[2]])
    return {'schema':SCHEMA,'saved':clock(),'guid':guid,'map':map_id,
            'level':state.player.level,'journal':journal,'anchors':anchors,
            'entrances':entrances[-12:],'deferrals':deferrals[-128:]}


def write_checkpoint(path,data):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    payload=json.dumps(data,allow_nan=False,separators=(',',':'))
    if len(payload.encode())>MAX_BYTES:
        raise ValueError('Checkpoint exceeds size budget')
    tmp=None
    try:
        with NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,
                                delete=False,suffix='.tmp') as handle:
            tmp=Path(handle.name)
            handle.write(payload)
            handle.flush()
        tmp.replace(path)
    finally:
        if tmp is not None and tmp.exists():
            tmp.unlink()


def read_checkpoint(path,guid,map_id,*,clock=time):
    path=Path(path)
    if not path.is_file() or path.stat().st_size>MAX_BYTES:
        return None
    with path.open(encoding='utf-8') as handle:
        data=json.loads(handle.read(MAX_BYTES+1))
    if not isinstance(data,dict):
        return None
    saved=data.get('saved')
    if (data.get('schema')!=SCHEMA or data.get('guid')!=guid or data.get('map')!=map_id or
            type(saved) not in (int,float) or not 0<=clock()-saved<=TTL):
        return None
    return data


def restore_entrances(terrain,rows,map_id,age,stamp):
    from wotlkbuddy.horde.entrance_model import EntranceMemory
    for row in rows[-12:]:
        total=age+row['age']
        if row['map']!=map_id or not 0<=total<TTL:
            continue
        if type(row['entry']) is not int or row['entry']<=0 or not isinstance(row['guid'],str):
            continue
        memory=EntranceMemory(map_id,row['entry'],row['guid'],read_point(row['target']))
        memory.reached=[read_point(p) for p in row['reached'][-24:]]
        memory.blocked_edges=[(read_point(p),h) for p,h in row['blocked'][-24:]
                              if type(h) in (float,int) and isfinite(h) and abs(h)<=3.15]
        terrain.entrance_archive[(map_id,memory.entry,memory.guid)]=(stamp-total,memory)


def restore(args,state,map_id,data,*,clock=time,ticks=monotonic):
    from wotlkbuddy.horde.quest_priority import quest_progress
    from wotlkbuddy.horde.encounter_readiness import capability_signature
    guid=state.player.guid
    age=clock()-data['saved']
    if (data['guid']!=guid or data['map']!=map_id or not 0<=age<=TTL):
        return
    terrain=getattr(args,'_hunt_memory',{}).get(guid,{}).get('hunt_terrain')
    stamp=ticks()
    if terrain is not None:
        terrain.anchors[:]=[(map_id,read_point(p)) for mid,p in data['anchors'][-24:] if mid==map_id]
        restore_entrances(terrain,data['entrances'],map_id,age,stamp)
    # Disk journal is historical only. Restore cooldowns solely when the
    # live quest remains unfinished with unchanged level and progress.
    journal={q.quest_id:q for q in state.quests}
    memory=getattr(args,'_quest_deferrals',None)
    if memory is not None:
        for qid,remaining,level,progress in data['deferrals'][-128:]:
            q=journal.get(qid)
            if (q is not None and not q.complete and level==state.player.level and
                    quest_progress(q)==progress and 0<remaining-age<=TTL):
                memory[(guid,qid)]=(stamp+remaining-age,level,progress,capability_signature(state))


def checkpoint_phase_start(args,state,where,log):
    clear_death_checkpoint(args,state,log)
    identity=getattr(args,'_session_identity',None)
    if not identity or identity.get('checkpoint_loaded') or state.player.in_combat:
        return
    identity['checkpoint_loaded']=True
    path=checkpoint_path(args,state.player.guid)
    identity['checkpoint_path']=path
    identity['checkpoint_map']=where.map_id
    try:
        data=read_checkpoint(path,state.player.guid,where.map_id)
        if data is not None:
            restore(args,state,where.map_id,data)
            log('Restored recent advisory checkpoint; live journal and route validation remain authoritative')
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
        log(f'Ignoring unavailable or invalid checkpoint: {exc}')


def checkpoint_phase_end(args,state,where,log):
    identity=getattr(args,'_session_identity',None)
    if (not identity or not identity.get('checkpoint_path') or state.truncated
            or state.player.guid!=identity.get('guid') or state.player.in_combat):
        return
    try:
        write_checkpoint(identity['checkpoint_path'],snapshot(args,state,where.map_id))
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
        log(f'Checkpoint write skipped: {exc}')


def checkpoint_completed_phase(args,capture,log):
    """Read-only, best-effort checkpoint after the activity has released input."""
    identity=getattr(args,'_session_identity',None)
    if not identity or not identity.get('checkpoint_path'):
        return
    from wotlkbuddy.live.codec import TelemetryError
    from wotlkbuddy.live.control import LiveControlError
    from wotlkbuddy.live.world_position import verified_live_position,WorldPositionError
    try:
        state=capture()
        if (state.truncated or state.player.dead or state.player.in_combat
                or state.player.guid!=identity.get('guid')):
            return
        _,where=verified_live_position(state,pid=getattr(args,'pid',None))
        checkpoint_phase_end(args,state,where,log)
    except (OSError,TelemetryError,LiveControlError,WorldPositionError) as exc:
        log(f'Checkpoint observation skipped: {exc}')


def corpse_checkpoint_path(args,guid,root=None):
    return checkpoint_path(args,guid,root).with_suffix('.corpse.json')


def remember_death_checkpoint(args,state,where,log,*,root=None):
    """Persist measured body XYZ before release, independently of quest state."""
    if (getattr(state,'truncated',True) or not state.player.guid or not state.player.dead
            or not getattr(state,'death_state',None) or state.death_state.ghost):
        return
    path=corpse_checkpoint_path(args,state.player.guid,root)
    try:
        write_checkpoint(path,{'schema':SCHEMA,'guid':state.player.guid,
            'map':where.map_id,'body':point_data(where.position)})
    except (OSError,ValueError,TypeError) as exc:
        log(f'Corpse checkpoint write failed: {exc}')


def clear_death_checkpoint(args,state,log,*,root=None):
    if getattr(state,'truncated',True) or getattr(state.player,'dead',True) or not state.player.guid:
        return
    try:
        corpse_checkpoint_path(args,state.player.guid,root).unlink(missing_ok=True)
    except OSError as exc:
        log(f'Corpse checkpoint cleanup failed: {exc}')


def restore_death_checkpoint(args,state,where,log,*,root=None):
    """Trust saved Z only if the current ghost marker corroborates body XY."""
    from wotlkbuddy.live.lua_corpse_position import ZONE_SPANS
    from math import hypot
    death=getattr(state,'death_state',None)
    if (getattr(state,'truncated',True) or not state.player.dead or not death or not death.ghost
            or not state.player.guid):
        return None
    path=corpse_checkpoint_path(args,state.player.guid,root)
    try:
        if not path.is_file() or path.stat().st_size>4096:
            return None
        data=json.loads(path.read_text(encoding='utf-8'))
        if (data['schema']!=SCHEMA or data['guid']!=state.player.guid
                or data['map']!=where.map_id):
            return None
        body=read_point(data['body'])
        zone=ZONE_SPANS.get(death.corpse_map_name)
        if zone is None or zone[0]!=where.map_id:
            return None
        px,py=state.player.map_x,state.player.map_y
        cx,cy=death.corpse_map_x,death.corpse_map_y
        if (not all(isfinite(v) and 0<=v<=1 for v in (px,py,cx,cy))
                or (px==py==0) or (cx==cy==0)):
            return None
        x=where.x-(cy-py)*zone[2]
        y=where.y-(cx-px)*zone[1]
        if hypot(body.x-x,body.y-y)>3:
            log('Saved corpse checkpoint differs from live marker; ignoring saved elevation')
            return None
        log(f'Restored recorded corpse floor Z={body.z:.2f} from verified death checkpoint')
        return (where.map_id,body.x,body.y,body.z)
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
        log(f'Ignoring invalid corpse checkpoint: {exc}')
        return None
