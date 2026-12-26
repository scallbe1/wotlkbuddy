"""Explain why an active journal objective was not selected for execution.

These diagnostics are read-only. No unsupported step is ever converted into
combat authorization, and uncertain journal/profile matches stay blocked.
"""
from __future__ import annotations

from wotlkbuddy.questing.combat import profile_journal
from wotlkbuddy.questing.combat import next_kill_objective
from wotlkbuddy.questing.profile import QuestingProfile, condition_value
from wotlkbuddy.questing.quest_metadata import character_tokens
from wotlkbuddy.live.codec import ClientTelemetry
from wotlkbuddy.live.control import LiveControlError


def unresolved_profile_objectives(
    profile: QuestingProfile, telemetry: ClientTelemetry, *, map_id: int,
) -> tuple[dict, ...]:
    """Return unresolved active XML objectives with actual journal evidence."""
    race,cls=character_tokens(telemetry)
    journal = {q.quest_id: q for q in telemetry.quests}
    completed = {qid for qid, done in telemetry.quest_completions if done}
    issues = []
    seen = set()
    for step in profile.steps:
        if (step.kind != 'objective' or step.quest_id not in journal or
                journal[step.quest_id].complete or step.quest_id in seen):
            continue
        seen.add(step.quest_id)
        quest = journal[step.quest_id]
        definition = next((q for q in profile.quests
                           if q.quest_id == step.quest_id), None)
        steps = [x for x in profile.steps
                 if x.kind == 'objective' and x.quest_id == step.quest_id]
        checks = [(condition, condition_value(
            condition, level=telemetry.player.level,
            race=race, class_name=cls, map_id=map_id,
            active_quests=set(journal), completed_quests=completed))
            for x in steps for condition in x.conditions]
        reason = 'Objective is active but not selectable'
        if step.quest_id in completed:
            reason = 'Server reports quest completed while journal says incomplete'
        elif any(not x.supported for x in steps):
            reason = 'QuestOrder contains unsupported objective action'
        elif any(value is not True for _, value in checks):
            reason = 'QuestOrder condition cannot be verified true'
        elif definition is None:
            reason = 'Quest definition missing from active profile XML'
        elif len(definition.objectives) != len(profile_journal(definition, quest).objectives):
            reason = ('Journal/XML objective count mismatch: '
                      f'{len(quest.objectives)} live vs '
                      f'{len(definition.objectives)} XML')
        elif any(x.objective_type == 'KillMob' for x in steps):
            try:
                match = next_kill_objective(profile, telemetry, step.quest_id)
            except LiveControlError as exc:
                reason = str(exc)
            else:
                if match is None:
                    reason = 'No kill left for now: done, or the target is still too strong for him'
                else:
                    spec, _ = match
                    if not any(x.objective_type == 'KillMob'
                               and x.entry == spec.entry for x in steps):
                        reason = 'Next journal kill does not match QuestOrder mob entry'
                    else:
                        reason = 'Kill objective passed first validation; selection filters rejected it'
        issues.append({
            'quest_id': quest.quest_id,
            'title': quest.title,
            'reason': reason,
            'profile_steps': [
                {'type': x.objective_type, 'entry': x.entry,
                 'count': x.count, 'supported': x.supported}
                for x in steps
            ],
            'xml_objectives': [
                {'type': x.kind, 'entry': x.entry, 'count': x.count}
                for x in definition.objectives
            ] if definition else [],
            'journal_objectives': [
                {'index': o.index, 'type': o.kind,
                 'done': o.done, 'description': o.description}
                for o in quest.objectives
            ],
            'conditions': [
                {'expression': condition, 'result': value}
                for condition, value in checks
            ]
        })
    return tuple(issues)


def delivery_only(profile,quest):
    from wotlkbuddy.questing.delivery_readiness import can_visit_receiver
    return can_visit_receiver(profile,quest)


def active_journal_coverage(profile,state,selected=None):
    """Account for every active journal quest without inventing executable work."""
    definitions={q.quest_id:q for q in getattr(profile,'quests',())}
    steps={}
    for step in getattr(profile,'steps',()):
        steps.setdefault(step.quest_id,[]).append(step)
    from wotlkbuddy.questing.group_quests import waits_for_level
    from wotlkbuddy.questing.kill_order import quest_comes_later
    selected_id=getattr(selected,'quest_id',None)
    rows=[]
    for q in state.quests:
        actions=steps.get(q.quest_id,[])
        objective_steps=[s for s in actions if s.kind=='objective']
        turnins=[s for s in actions if s.kind=='turnin' and s.supported]
        if q.complete:
            status='ready_to_turn_in' if turnins else 'missing_turnin'
        elif delivery_only(profile,q):
            status='ready_to_turn_in'
        elif q.quest_id==selected_id:
            status='selected'
        elif waits_for_level(q.quest_id,getattr(getattr(state,'player',None),'level',None)):
            status=f'waits_for_level_{waits_for_level(q.quest_id,state.player.level)}'
        elif not actions and q.quest_id not in definitions:
            status='outside_profile'
        elif not objective_steps:
            status='missing_objective_steps'
        elif not any(s.supported for s in objective_steps):
            status='unsupported_objective'
        elif q.quest_id not in definitions:
            status='missing_definition'
        else:
            later=quest_comes_later(definitions[q.quest_id],q,getattr(getattr(state,'player',None),'level',None),alone=True)
            status=f'its_strongest_target_waits_for_level_{later}' if later else 'pending'
        rows.append({'quest_id':q.quest_id,'title':q.title,'status':status,
                     'complete':q.complete,
                     'objectives':[o.description for o in getattr(q,'objectives',())]})
    return rows


def report_active_journal(profile,state,selected,report,log,*,db=None,current=None):
    rows=active_journal_coverage(profile,state,selected)
    report['active_journal_coverage']=rows
    if db is not None and current is not None:
        from wotlkbuddy.questing.realm_objectives import realm_objective_candidates
        candidates=realm_objective_candidates(db,state,current.map_id,current.position)
        if candidates:
            report['realm_objective_candidates']=candidates
            gaps={r['quest_id'] for r in rows if r['status'] not in
                  ('selected','pending','ready_to_turn_in')}
            for candidate in candidates:
                if candidate['quest_id'] in gaps:
                    log(f"Realm objective evidence for quest {candidate['quest_id']}: "
                        + ', '.join(f"{o['kind']} {o['entry']} x{o['count']}" for o in candidate['objectives'])
                        + '; execution not yet verified')
    if not rows:
        return
    from wotlkbuddy.questing.quest_priority import quest_hotspots,zone_flag
    cross_zone=selected is not None and zone_flag(profile,quest_hotspots(profile,selected.quest_id))
    log('Active journal audit: '+'; '.join(
        f"{r['quest_id']} {r['title']} [{r['status']}]" for r in rows))
    if cross_zone:
        pending=[r for r in rows if not r['complete'] and r['status']!='selected'
                 and zone_flag(profile,quest_hotspots(profile,r['quest_id']))==0]
        if pending:
            log('Cross-zone objective selected with unfinished or unmapped journal quests: '
                + ', '.join(f"{r['quest_id']} {r['title']} ({r['status']})" for r in pending))
    for row in rows:
        if row['status'] not in ('selected','pending','ready_to_turn_in'):
            log(f"Journal coverage gap: {row['quest_id']} {row['title']}: {row['status']}; "
                'quest retained, no unverified action attempted')
