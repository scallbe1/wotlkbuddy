"""Persist only live-confirmed taxi node IDs, scoped to realm and character."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import tempfile

MAX_BYTES=1024*1024


def _key(realm,character_guid):
    if not isinstance(realm,str) or not realm.strip() or not isinstance(character_guid,str) or not character_guid.strip():
        raise ValueError('Explicit realm and character GUID required')
    return json.dumps([realm,character_guid],ensure_ascii=False,separators=(',',':'))


def observed_nodes(network,observation,*,map_id,team,source_id):
    """Map exact unique visible names to IDs. Never persist transient UI indices."""
    if observation is None or not observation.complete or observation.riding:
        return frozenset()
    by_name={}
    for node in network.nodes.values():
        if node.map_id==map_id and node.supports(team):
            by_name.setdefault(node.name,[]).append(node.node_id)
    current=[r for r in observation.rows if r.kind=='CURRENT']
    if len(current)!=1 or by_name.get(current[0].name)!=[source_id]:
        return frozenset()
    result={source_id}
    for row in observation.rows:
        if row.kind not in ('CURRENT','REACHABLE','DISTANT'):
            continue
        ids=by_name.get(row.name,[])
        if len(ids)==1 and sum(r.name==row.name for r in observation.rows)==1:
            result.add(ids[0])
    return frozenset(result)


@dataclass(frozen=True)
class TaxiDiscoveryStore:
    path: Path

    def _load(self):
        try:
            with Path(self.path).open('rb') as stream:
                raw=stream.read(MAX_BYTES+1)
        except FileNotFoundError:
            return {}
        if len(raw)>MAX_BYTES:
            raise ValueError('Taxi discovery cache too large')
        data=json.loads(raw)
        if not isinstance(data,dict):
            raise ValueError('Invalid taxi discovery cache')
        for ids in data.values():
            if not isinstance(ids,list) or any(type(i) is not int or not 0<i<2**31 for i in ids):
                raise ValueError('Invalid cached taxi node IDs')
        return data

    def known(self,realm,character_guid):
        return frozenset(self._load().get(_key(realm,character_guid),[]))

    def record(self,realm,character_guid,network,observation,*,map_id,team,source_id):
        return self.add(realm,character_guid,
            observed_nodes(network,observation,map_id=map_id,team=team,source_id=source_id))

    def add(self,realm,character_guid,nodes):
        key=_key(realm,character_guid)
        verified=frozenset(nodes)
        data=self._load()
        previous=frozenset(data.get(key,[]))
        if not verified-previous:
            return previous
        result=previous|verified
        data[key]=sorted(result)
        raw=json.dumps(data,ensure_ascii=False,sort_keys=True).encode('utf-8')
        if len(raw)>MAX_BYTES:
            raise ValueError('Taxi discovery cache too large')
        path=Path(self.path)
        path.parent.mkdir(parents=True,exist_ok=True)
        temporary=None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as stream:
                temporary=Path(stream.name)
                stream.write(raw)
            os.replace(temporary,path)
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)
        return result
