"""Offline measurements of manual fights. No changes to live policy."""
from collections import Counter, deque
import json
from math import dist
from statistics import median


def target_range(row):
    for mob in row['mobs']:
        if mob['guid'].lower() == row['target'].lower():
            return round(dist(row['xyz'], mob['xyz']), 2)


def begin(row, history, previous_end):
    candidates = [r for r in history if r['target'] and r['cast'] and r['map']==row['map']
                  and r['target_info'] and r['target_info']['attackable']]
    opening = candidates[0] if candidates else row
    nearby = [dist(opening['xyz'],m['xyz']) for m in opening['mobs']
              if m['guid'].lower()!=opening['target'].lower() and m.get('relation_hint')=='hostile']
    return dict(start=row['t'], map=row['map'], opening_xyz=opening['xyz'],
                observed_opening_target=opening['target'], opening_range_yards=target_range(opening),
                opening_cast=opening['cast'], start_hp=row['hp'], start_mana=row['mana'],
                other_hostiles_within_30=sum(d<=30 for d in nearby),
                nearest_other_hostile_yards=round(min(nearby),2) if nearby else None,
                seconds_since_previous_fight=None if previous_end is None else round(row['t']-previous_end,2),
                minimum_hp=row['hp'], cast_starts=[], targets=[], attackers=[], casts=[], damage_in=0, damage_out=0,
                healing_received=0, kills=[], nova_windows=[], bandage_observed=False)


def observe(fight, row):
    fight['minimum_hp'] = min(fight['minimum_hp'], row['hp'])
    targets = fight['targets']
    if row['target'] and (not targets or targets[-1]['guid'] != row['target']):
        targets.append(dict(t=row['t'],guid=row['target'],name=row['target_name'],yards=target_range(row)))
    for event in row['events']:
        kind, npc, direction = event['kind'], event['npc'], event['direction']
        if kind.endswith('_DAMAGE') and direction in ('in','out'):
            fight['damage_'+direction] += event['amount']
            if direction=='in' and npc and npc not in fight['attackers']:
                fight['attackers'].append(npc)
        if kind.endswith('_HEAL') and direction in ('in','self'):
            fight['healing_received'] += event['amount']
        if kind=='PARTY_KILL' and npc:
            fight['kills'].append(npc)
        if kind=='SPELL_CAST_START' and direction=='out':
            fight['cast_starts'].append(dict(t=event['t'],name=event['name'],selected=row['target']))
        if kind=='SPELL_CAST_SUCCESS' and direction!='in':
            fight['casts'].append(dict(t=event['t'],name=event['name'],npc=npc))
            if event['name']=='Frost Nova' or event['spell']==122:
                fight['nova_windows'].append(dict(t=event['t'],xyz=row['xyz'],max_displacement_5s=0))
    for window in fight['nova_windows'][-1:]:
        if 0<=row['t']-window['t']<=5 and row['map']==fight['map']:
            window['max_displacement_5s']=max(window['max_displacement_5s'],
                                             round(dist(row['xyz'],window['xyz']),2))


def finish(fight,row,outcome):
    fight.update(end=row['t'],duration_s=round(row['t']-fight['start'],2),
                 end_hp=row['hp'],end_mana=row['mana'],end_xyz=row['xyz'],outcome=outcome)


def analyze(stream):
    history=deque()
    fights, journal, gaps = [], [], []
    previous=active=None
    count=lost=0
    spells=Counter()
    starts=Counter()
    for line in stream:
        if not line.strip():
            continue
        row=json.loads(line)
        count+=1
        lost+=row['events_lost']
        starts.update(e['name'] for e in row['events'] if e['kind']=='SPELL_CAST_START' and e['direction']=='out')
        spells.update(e['name'] for e in row['events']
                      if e['kind']=='SPELL_CAST_SUCCESS' and e['direction']!='in')
        if previous is not None:
            if row['t']-previous['t']>2 or previous['map']!=row['map']:
                gaps.append([previous['t'],row['t']])
                if active:
                    finish(active,previous,'gap')
                    active=None
                history.clear()
            if previous['quests']!=row['quests']:
                before={q['quest_id']:q for q in previous['quests']}
                after={q['quest_id']:q for q in row['quests']}
                journal.append(dict(t=row['t'],added=sorted(after.keys()-before.keys()),
                    removed=sorted(before.keys()-after.keys()),
                    updated=sorted(k for k in before.keys() & after.keys() if before[k]!=after[k])))
        while history and row['t']-history[0]['t']>4:
            history.popleft()
        if row['combat'] and not row['dead'] and active is None:
            active=begin(row,history,fights[-1]['end'] if fights else None)
            for earlier in history:
                for e in earlier['events']:
                    if e['kind']=='SPELL_CAST_START' and e['direction']=='out':
                        active['cast_starts'].append(dict(t=e['t'],name=e['name'],selected=earlier['target']))
                    if e['kind']=='SPELL_CAST_SUCCESS' and e['direction']=='out' and e['npc']:
                        active['casts'].append(dict(t=e['t'],name=e['name'],npc=e['npc']))
            fights.append(active)
            history.clear()
        if active:
            if previous and previous['bandaged'] is False and row['bandaged']:
                active['bandage_observed']=True
                active['bandage_hp']=row['hp']
            observe(active,row)
            if row['dead'] or not row['combat']:
                finish(active,row,'death' if row['dead'] else 'combat ended')
                active=None
        elif not row['dead']:
            history.append(row)
        else:
            history.clear()
        previous=row
    if not count:
        raise ValueError('Empty recording')
    if active:
        finish(active,previous,'recording ended')
    ranges=[f['opening_range_yards'] for f in fights if f['opening_range_yards'] is not None]
    outcomes={}
    for fight in fights:
        key=str(len(fight['attackers']))
        group=outcomes.setdefault(key,dict(fights=0,deaths=0,confirmed_kills=0))
        group['fights']+=1
        group['deaths']+=int(fight['outcome']=='death')
        group['confirmed_kills']+=len(fight['kills'])
    return dict(by_distinct_npcs_dealing_damage=outcomes,samples=count,seconds=previous['t'],events_lost=lost,gaps=gaps,
                median_observed_opening_yards=median(ranges) if ranges else None,
                spell_starts=dict(starts),spell_successes=dict(spells),journal_changes=journal,fights=fights)
