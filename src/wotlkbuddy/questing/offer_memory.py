"""Persist bounded negative NPC offer observations across process restarts."""
import hashlib
import json
import os
from pathlib import Path
from time import time

from wotlkbuddy.questing.training_goals import goal_path


def offer_context(profile,state,db,map_id,root=None):
    player=state.player
    name=getattr(player,'name',None)
    if profile is None or not name or not player.guid:
        return None
    path=goal_path(player.guid,name,root if root is not None else
                   Path.home()/'.wotlkbuddy'/'offer-checks')
    done=sorted(qid for qid,flag in getattr(state,'quest_completions',()) if flag)
    active=sorted(q.quest_id for q in state.quests)
    fingerprint=hashlib.sha256(repr((player.guid,name,player.level,map_id,
        profile.source_path,str(getattr(db,'path','')),done,active)).encode()).hexdigest()
    return path,fingerprint


def read_checks(context,wall):
    path,signature=context
    try:
        raw=json.loads(path.read_text(encoding='utf-8'))
        if raw['signature']!=signature:
            return {}
        return {int(entry):float(stamp) for entry,stamp in raw['entries'].items()
                if 0<=wall-float(stamp)<1800 and 0<int(entry)<2**24}
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return {}


def restore_offer_checks(memory,context,player,stamp,*,wall=time):
    if memory is None or context is None:
        return
    marker=('offer_context',player.guid)
    if memory.get(marker)==context[1]:
        return
    if marker in memory:
        for key in list(memory):
            if isinstance(key,tuple) and (key[0]==player.guid or
                    key[0]=='no_offer' and key[1]==player.guid):
                memory.pop(key,None)
    memory[marker]=context[1]
    real_now=wall()
    for entry,observed in read_checks(context,real_now).items():
        key=(player.guid,player.level,entry)
        memory[('no_offer',*key)]=stamp-(real_now-observed)


def save_offer_check(context,entry,*,wall=time):
    if context is None:
        return
    path,signature=context
    stamp=wall()
    entries=read_checks(context,stamp)
    entries[entry]=stamp
    try:
        path.parent.mkdir(parents=True,exist_ok=True)
        temporary=path.with_suffix('.tmp')
        temporary.write_text(json.dumps({'signature':signature,'entries':entries}),encoding='utf-8')
        os.replace(temporary,path)
    except OSError:
        # Persistence is advisory; an unavailable disk must not stop questing.
        return
